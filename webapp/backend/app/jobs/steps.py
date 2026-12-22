"""Gli step della pipeline, come job.

Ogni step: carica il run, chiama il plugin del pezzo, salva quel che è cambiato.
Il cancello sulle quote (`registry.values()`) sta dentro `build` e `draw`, dove
serve — non è aggirabile passando da un altro endpoint. Fa eccezione la tavola che si
misura direttamente sulla mesh: non legge il registro, quindi non ne ha uno da superare.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from core.plugin import RunContext, StepResult, registry as part_registry
from core.provenance import UnapprovedDimensions
from webapp.backend.app.jobs.queue import Job, queue
from webapp.backend.app.storage.runs import Run, get_run, save_run

Logger = Callable[[str], None]


def _context(run: Run, log: Logger) -> RunContext:
    return RunContext(
        run_id=run.id,
        mesh_path=run.mesh_path,
        run_dir=run.dir,
        references=run.references,
        decisions=run.decisions,
        log=log,
        timeout_s=float(os.environ.get("TEISER_JOB_TIMEOUT_S", "600")),
    )


def _relative(result: StepResult, run: Run) -> dict[str, Any]:
    """Gli artefatti escono dall'API come percorsi relativi al run: il client non
    deve conoscere il filesystem del server."""
    out = result.to_dict()
    out["artifacts"] = {
        name: str(Path(path).resolve().relative_to(run.dir.resolve()))
        for name, path in result.artifacts.items()
    }
    return out


def submit_analyze(run_id: str) -> Job:
    def work(log: Logger) -> dict[str, Any]:
        run = get_run(run_id)
        plugin = part_registry.get(run.part_id)
        ctx = _context(run, log)
        log(f"mesh: {run.mesh_path.name}")
        result = plugin.measure(ctx, run.registry)

        # Un'analisi ad hoc non riempie un registro dichiarato prima: lo scopre.
        # Recepirlo qui, e non dentro il plugin, è ciò che permette a una
        # rianalisi di non cancellare le decisioni già prese.
        if result.dimensions is not None:
            perse = run.registry.adopt(result.dimensions)
            log(f"{len(run.registry)} quote dalla mesh"
                + (f", {len(perse)} non più presenti" if perse else ""))
        if result.decisions is not None:
            cadute = run.decisions.adopt(result.decisions)
            aperte = len(run.decisions.pending())
            log(f"{len(run.decisions)} ambiguità rilevate, {aperte} da risolvere"
                + (f", {len(cadute)} non più aperte" if cadute else ""))

        # Le decisioni già risolte si riapplicano ora: prima della misura, le
        # opzioni del tipo «usa la misura» non avevano ancora un numero da usare.
        risolte = [d for d in run.decisions if d.resolved]
        if risolte:
            run.decisions.apply_all(run.registry)
            log(f"{len(risolte)} decisioni già registrate riapplicate alle quote")
        save_run(run)

        blocking = run.registry.blocking()
        if blocking:
            log(f"{len(blocking)} quote restano da decidere: "
                + ", ".join(d.id for d in blocking))
        else:
            log("tutte le quote sono misurate o approvate")
        payload = _relative(result, run)
        payload["provenance"] = run.registry.to_dict()
        return payload

    return queue.submit(run_id, "analyze", work)


def submit_build(run_id: str) -> Job:
    def work(log: Logger) -> dict[str, Any]:
        run = get_run(run_id)
        plugin = part_registry.get(run.part_id)
        ctx = _context(run, log)
        try:
            run.registry.assert_buildable()
        except UnapprovedDimensions as exc:
            # Non si stima e non si va avanti: è la regola non negoziabile.
            log(str(exc))
            raise
        log(f"{len(run.registry)} quote verificate, costruzione in corso")
        result = plugin.build(ctx, run.registry)
        save_run(run)
        return _relative(result, run)

    return queue.submit(run_id, "build", work)


def submit_draw(run_id: str) -> Job:
    def work(log: Logger) -> dict[str, Any]:
        run = get_run(run_id)
        plugin = part_registry.get(run.part_id)
        # Chi disegna dal registro passa dal cancello; chi disegna dalla mesh non usa
        # nessun valore del registro, e non ha niente da farsi approvare.
        if getattr(plugin, "tavola_dal_registro", True):
            run.registry.assert_buildable()
        result = plugin.draw(_context(run, log), run.registry)
        save_run(run)
        return _relative(result, run)

    return queue.submit(run_id, "draw", work)


def submit_step(run_id: str) -> Job:
    def work(log: Logger) -> dict[str, Any]:
        run = get_run(run_id)
        plugin = part_registry.get(run.part_id)
        if not hasattr(plugin, "step"):
            raise ValueError("questo pezzo esporta lo STEP con la build")
        return _relative(plugin.step(_context(run, log), run.registry), run)

    return queue.submit(run_id, "step", work)


def submit_compare(run_id: str, model_name: str = "model.stl") -> Job:
    def work(log: Logger) -> dict[str, Any]:
        run = get_run(run_id)
        plugin = part_registry.get(run.part_id)
        model_path = run.dir / model_name
        if not model_path.is_file():
            raise FileNotFoundError(
                f"nessun modello da confrontare in {model_name}: eseguire prima la build"
            )
        result = plugin.compare(_context(run, log), model_path)
        return _relative(result, run)

    return queue.submit(run_id, "compare", work)


SUBMITTERS: dict[str, Callable[[str], Job]] = {
    "analyze": submit_analyze,
    "build": submit_build,
    "draw": submit_draw,
    "step": submit_step,
    "compare": submit_compare,
}
