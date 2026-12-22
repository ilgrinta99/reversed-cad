"""Analisi automatica: il pezzo è quello che la mesh dimostra di essere.

Gli altri plugin di `parts/` sanno in anticipo che pezzo stanno guardando: hanno
un elenco di quote e un catalogo di ambiguità scritti prima di vedere il file.
Questo no. Qui l'unica specifica è la mesh caricata: `measure()` la misura
(`core.mesh.analysis`), ne ricava le quote che esistono davvero e le domande che
quella geometria solleva (`core.mesh.ambiguity`), e le restituisce al runner.
Due mesh diverse producono due tabelle diverse e due elenchi di domande diversi —
che è tutto il punto.

Il ricostruttore parametrico è volutamente elementare e dichiara i propri limiti:
prisma esterno, raccordo verticale, cavità, fori cilindrici, asole e vani
rettangolari. Quello che non sa
fare non lo approssima: lo elenca fra le feature non ricostruibili, e diventa una
domanda. Il confronto modello ↔ mesh misura poi quanto è costato ignorarlo.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from core.compare import deviation
from core.freecad.runner import run_script
from core.mesh.ambiguity import read as read_ambiguities
from core.mesh.analysis import analyze
from core.mesh.loader import load_mesh
from core.mesh.pezzi import solidi
from core.mesh.topologia import Topologia
from core.plugin import RunContext, StepResult, registry
from core.provenance import DecisionSet, Registry
from parts.auto import drawing

_HERE = Path(__file__).parent
ANALYSIS_FILE = "analysis.json"
RECIPE_FILE = "recipe.json"


class AutoPart:
    id = "auto"
    name = "Analisi automatica della mesh"
    description = (
        "Nessun pezzo da scegliere: la mesh viene misurata così com'è. Le quote "
        "e le ambiguità nascono dall'analisi di questo file, non da un catalogo "
        "deciso prima."
    )
    wired = True
    #: La tavola si misura sulla mesh: non usa il registro né le decisioni.
    tavola_dal_registro = False

    # -- dichiarazioni -----------------------------------------------------

    def declare_dimensions(self) -> Registry:
        """Vuoto, e non è una mancanza.

        Dichiarare quote prima di aver visto la mesh significherebbe sapere già
        che pezzo è. Il registro si riempie in `measure()`, con quello che la
        mesh dimostra.
        """
        return Registry()

    def declare_decisions(self) -> DecisionSet:
        """Vuoto per lo stesso motivo: le ambiguità sono di questa mesh."""
        return DecisionSet()

    # -- step --------------------------------------------------------------

    def measure(self, ctx: RunContext, registry_: Registry) -> StepResult:
        analysis = analyze(ctx.mesh_path, log=ctx.log)
        reading = read_ambiguities(analysis)

        report = ctx.artifact(ANALYSIS_FILE)
        report.write_text(json.dumps(analysis.to_dict(), indent=2, ensure_ascii=False))

        buildable = [f for f in analysis.features if f.buildable]
        blocked = [f for f in analysis.features if not f.buildable]
        ctx.log(f"{len(reading.registry)} quote misurate, "
                f"{len(reading.decisions)} ambiguità da risolvere")
        for decision in reading.decisions:
            ctx.log(f"  ambiguità {decision.id}: {decision.title}")

        return StepResult(
            artifacts={"analysis": report},
            metrics={
                "vertices": int(len(analysis.mesh)),
                "triangles": int(len(analysis.mesh.faces)),
                "corpi": len(analysis.bodies),
                "quote": len(reading.registry),
                "ambiguita": len(reading.decisions),
                "feature_ricostruibili": len(buildable),
                "feature_non_ricostruibili": len(blocked),
            },
            notes=reading.notes,
            dimensions=reading.registry,
            decisions=reading.decisions,
        )

    def build(self, ctx: RunContext, registry_: Registry) -> StepResult:
        recipe = self._recipe(ctx, registry_)
        path = ctx.artifact(RECIPE_FILE)
        path.write_text(json.dumps(recipe, indent=2, ensure_ascii=False))
        params = ctx.artifact("params.json")
        params.write_text(json.dumps(registry_.values(), indent=2, ensure_ascii=False))

        ctx.log(f"costruzione di {len(recipe['bodies'])} corpi")
        run_script(_HERE / "build_script.py", [str(path), str(ctx.run_dir)],
                   timeout_s=ctx.timeout_s, on_line=ctx.log)
        return StepResult(
            artifacts={"recipe": path, "params": params,
                       "step": ctx.run_dir / "model.step",
                       "stl": ctx.run_dir / "model.stl"},
            metrics={"corpi": len(recipe["bodies"]),
                     "fori": sum(len(b["bores"]) for b in recipe["bodies"])},
        )

    def draw(self, ctx: RunContext, registry_: Registry) -> StepResult:
        """La tavola quotata, dalla mesh e basta. Vedi `parts/auto/drawing.py`."""
        artefatti, esito = drawing.disegna(
            ctx.mesh_path, ctx.run_dir, drawing.cartiglio(ctx.run_dir, ctx.mesh_path.name),
            ctx.log)
        return StepResult(
            artifacts=artefatti,
            metrics={"fogli": esito["fogli"], "pezzi": len(esito["pezzi"]),
                     "pronto": esito["pronto"]},
            notes=esito["motivi"],
        )

    def step(self, ctx: RunContext, registry_: Registry) -> StepResult:
        """Il modello caricato in STEP, senza ricostruirlo. Vedi `step_script.py`."""
        trovati = solidi(load_mesh(ctx.mesh_path))
        if not trovati or not all(t.chiusa and t.volume > 0 for t, _, _ in trovati):
            raise ValueError("Il modello 3D non è un solido chiuso: lo STEP non si può scrivere.")
        dati, fuori = ctx.artifact("solidi.json"), ctx.artifact("pezzo.step")
        esito = ctx.artifact("step.json")
        dati.write_text(json.dumps({"solidi": [_gusci(t) for t, _, _ in trovati]}))
        fuori.unlink(missing_ok=True)
        try:
            run_script(_HERE / "step_script.py", [str(dati), str(fuori), str(esito)],
                       timeout_s=ctx.timeout_s, on_line=ctx.log)
        finally:
            dati.unlink(missing_ok=True)
        return StepResult(artifacts={"step": fuori}, metrics=json.loads(esito.read_text()))

    def compare(self, ctx: RunContext, model_path: Path) -> StepResult:
        """Distanza fra i punti della mesh e la superficie del solido costruito.

        Il solido è un'unione di prismi: la distanza punto → superficie è
        analitica, e non serve FreeCAD per calcolarla. Dove il modello ignora una
        feature — una cupola, un'asola — lo scostamento salta fuori qui, con il
        suo valore: è il modo in cui una semplificazione dichiarata resta
        verificabile invece che nascosta.
        """
        mesh = load_mesh(ctx.mesh_path)
        recipe = json.loads((ctx.run_dir / RECIPE_FILE).read_text())
        samples = _surface_samples(mesh)
        distances = _distance_to_recipe(samples, recipe)

        out = ctx.artifact("deviation.json")
        points = [[float(p[0]), float(p[1]), float(p[2]), float(d)]
                  for p, d in zip(samples, distances)]
        stats = deviation.write(out, points, {
            body["name"]: {
                "stats": deviation.stats_from(_distance_to_body(samples, body)),
                "campionati": len(points), "totali": len(points), "worst": [],
            }
            for body in recipe["bodies"]
        })
        for key, value in stats.items():
            ctx.log(f"{key}: {value:.4f}")
        return StepResult(
            artifacts={"deviation": out},
            metrics={k: round(v, 4) for k, v in stats.items()},
            notes=["Lo scostamento comprende le feature che il ricostruttore non "
                   "rappresenta: è la misura di quanto costa la semplificazione, "
                   "non un errore nascosto."],
        )

    # -- ricetta -----------------------------------------------------------

    def _recipe(self, ctx: RunContext, registry_: Registry) -> dict:
        """Traduce quote approvate e analisi in istruzioni per il costruttore.

        `registry_.values()` è il cancello: se una quota non è né misurata né
        approvata, qui si solleva e la build non parte. Le posizioni (dove sta un
        foro, dove comincia un corpo) restano quelle misurate e sono in
        `analysis.json` con il nome di chi le ha prodotte: in tabella stanno le
        quote su cui misura e uso *possono* divergere.
        """
        if ctx.chosen("superfici_libere") == "fermati":
            raise ValueError(
                "decisione «superfici_libere» = fermati: la mesh contiene superfici "
                "che il ricostruttore parametrico non rappresenta, e si è scelto di "
                "non costruire un solido che le ignori."
            )
        values = registry_.values()
        analysis = json.loads((ctx.run_dir / ANALYSIS_FILE).read_text())

        wanted = analysis["bodies"]
        if ctx.chosen("corpi") == "principale":
            wanted = wanted[:1]
            ctx.log("decisione «corpi» = principale: gli altri corpi restano fuori")
        slots_as_bores = any(ctx.chosen(f"{b['key']}_asole") == "fori"
                             for b in analysis["bodies"])

        bodies = []
        for body in wanted:
            key = body["key"]
            size = [values.get(f"{key}_ingombro_{axis}") for axis in "xyz"]
            if any(v is None for v in size):
                continue
            bodies.append({
                "name": body["name"],
                # Prefisso delle quote di questo corpo nel registro: e' con questo
                # che la tavola risale al numero da scrivere accanto a una linea.
                "key": key,
                "origin": body["bbox_min"],
                "size": size,
                "fillet": _fillet(values, key),
                "cavity": _cavity(values, body, key),
                "caps": _caps(values, analysis, key),
                "bores": _bores(values, analysis, key, slots_as_bores),
            })
        if not bodies:
            raise ValueError("nessun corpo con ingombro approvato: niente da costruire")
        return {"bodies": bodies, "source": str(ctx.mesh_path.name)}


def _fillet(values: dict[str, float], key: str) -> float | None:
    """Raggio del raccordo verticale, se una quota lo definisce senza ambiguità."""
    radii = [v for k, v in values.items()
             if k.startswith(f"{key}_raccordo_") and k.endswith("_r")]
    return min(radii) if radii else None


def _cavity(values: dict[str, float], body: dict, key: str) -> dict | None:
    depth = values.get(f"{key}_cavita_profondita")
    floor = values.get(f"{key}_fondo_spessore")
    if depth is None or floor is None:
        return None
    walls = {side: values[f"{key}_parete_{side.split('-')[0].lower()}_{side.split('-')[1]}"]
             for side in body["walls"]
             if f"{key}_parete_{side.split('-')[0].lower()}_{side.split('-')[1]}" in values}
    if not walls:
        return None
    out = {"depth": depth, "floor": floor, "walls": walls}
    box = body.get("cavity_box")
    if box is not None:
        # I quattro lati interni misurati: la tasca cade dove la mesh la porta,
        # anche quando una sporgenza gonfia l'ingombro del corpo.
        out["bounds"] = [float(v) for v in box]
    return out


def _caps(values: dict[str, float], analysis: dict, key: str) -> list[dict]:
    """Le cupole del corpo, con i semiassi e l'altezza presi dal registro.

    Il centro del bordo e il verso vengono dall'analisi come per ogni altra
    posizione: sono *dove* sta la feature, non *quanto* misura. Se una delle tre
    quote non è nel registro la cupola non si costruisce — e resta dichiarata
    fra le feature che il modello non porta, come qualunque altra.
    """
    body = next((b for b in analysis["bodies"] if b["key"] == key), None)
    if body is None:
        return []
    out = []
    for index, feature in enumerate(
            [f for f in analysis["features"]
             if f["kind"] == "cupola" and f["body"] == body["name"]], start=1):
        params = feature["params"]
        asse = feature["note"].split()[-1][0]
        semi = {}
        for nome in "XYZ":
            quota = values.get(f"{key}_cupola{index}_semiasse_{nome.lower()}")
            if quota is not None:
                semi[nome] = quota
        altezza = values.get(f"{key}_cupola{index}_altezza")
        if altezza is None or len(semi) != 2:
            continue
        out.append({
            "axis": asse,
            "verso": int(params.get("verso", 1)),
            "semi": semi,
            "altezza": altezza,
            "centro": [params["centro_x"], params["centro_y"], params["centro_z"]],
        })
    return out


def _bores(values: dict[str, float], analysis: dict, key: str,
           slots_as_bores: bool) -> list[dict]:
    """I fori e le asole del corpo, come li vuole il costruttore.

    Un'asola si costruisce come asola — due testate e un corpo — a meno che la
    decisione non dica di trattarla come un foro circolare: in quel caso porta il
    suo diametro e resta un cerchio. Nessuna delle due strade la fa sparire.
    """
    out = []
    body = next((b for b in analysis["bodies"] if b["key"] == key), None)
    if body is None:
        return out
    for feature in analysis["features"]:
        if feature["body"] != body["name"]:
            continue
        if feature["kind"] not in ("foro", "asola", "finestra"):
            continue
        index = feature["label"].rsplit(" ", 1)[-1]
        prefix = f"{key}_{feature['kind']}{index}"
        params = feature["params"]
        if feature["kind"] == "finestra":
            foro = _finestra(values, feature, prefix)
        else:
            diameter = values.get(f"{prefix}_diametro") or values.get(f"{prefix}_larghezza")
            depth = values.get(f"{prefix}_profondita")
            if diameter is None or depth is None or "centro_x" not in params:
                continue
            # Un foro inclinato porta la sua direzione misurata; uno coordinato
            # porta solo il nome dell'asse, ed è la stessa cosa scritta più corta.
            direzione = [params[f"direzione_{k}"] for k in "xyz"] \
                if all(f"direzione_{k}" in params for k in "xyz") else None
            foro = {
                "kind": feature["kind"],
                "dim": prefix,
                "axis": None if direzione else feature["note"].split()[-1],
                "direction": direzione,
                "diameter": diameter,
                "depth": depth,
                "center": [params["centro_x"], params["centro_y"], params["centro_z"]],
            }
            if feature["kind"] == "asola" and not slots_as_bores:
                lungo = [params.get(f"lungo_{k}") for k in "xyz"]
                lunghezza = values.get(f"{prefix}_lunghezza")
                if lunghezza is not None and all(v is not None for v in lungo):
                    foro["slot"] = True
                    foro["length"] = lunghezza
                    foro["long"] = lungo
        if foro is not None:
            out.append(foro)
    return out


def _finestra(values: dict[str, float], feature: dict, prefix: str) -> dict | None:
    """Un vano rettangolare, come lo taglia il costruttore: la scatola misurata.

    La scatola porta già tutti e tre gli intervalli — sezione e profondità — in
    coordinate di mesh: al costruttore non serve ricavarla dall'ingombro del
    corpo, che è esattamente il passaggio in cui una sporgenza la sbaglierebbe.
    """
    params = feature["params"]
    asse = str(feature["note"].split()[-1]).upper()
    if asse not in "XYZ" or "centro_x" not in params:
        return None
    k = "XYZ".index(asse)
    centro = [float(params["centro_x"]), float(params["centro_y"]),
              float(params["centro_z"])]
    spans = [0.0, 0.0, 0.0]
    for axis in "XYZ":
        if axis == asse:
            span = values.get(f"{prefix}_profondita")
        else:
            span = values.get(f"{prefix}_{axis.lower()}")
        if span is None:
            return None
        spans["XYZ".index(axis)] = float(span)
    box = [centro[i] - spans[i] / 2.0 for i in range(3)] \
        + [centro[i] + spans[i] / 2.0 for i in range(3)]
    return {
        "kind": "finestra",
        "dim": prefix,
        "axis": asse,
        "rect": box,
        "depth": spans[k],
        "center": centro,
        "misure": {f"larghezza_{a.lower()}": values.get(f"{prefix}_{a.lower()}")
                   for a in "XYZ" if a != asse},
    }


# -- geometria di supporto --------------------------------------------------


def _surface_samples(mesh) -> np.ndarray:
    """Vertici più baricentri: un vertice di spigolo da solo misura zero ovunque."""
    if len(mesh.faces) == 0:
        return mesh.vertices
    centroids = mesh.vertices[mesh.faces].mean(axis=1)
    return np.vstack([mesh.vertices, centroids])


def _distance_to_box(points: np.ndarray, low: np.ndarray, high: np.ndarray) -> np.ndarray:
    centre = (low + high) / 2.0
    half = (high - low) / 2.0
    q = np.abs(points - centre) - half
    outside = np.linalg.norm(np.maximum(q, 0.0), axis=1)
    inside = np.minimum(np.max(q, axis=1), 0.0)
    return np.abs(outside + inside)


def _distance_to_recipe(points: np.ndarray, recipe: dict) -> np.ndarray:
    """Distanza dalla superficie più vicina fra quelle dei corpi costruiti."""
    best = None
    for body in recipe["bodies"]:
        d = _distance_to_body(points, body)
        best = d if best is None else np.minimum(best, d)
    return best if best is not None else np.zeros(len(points))


def _distance_to_body(points: np.ndarray, body: dict) -> np.ndarray:
    """Distanza dalla superficie di un corpo: prisma, cavità e cupole.

    La cavità conta quanto il prisma. Senza, un punto sul fondo interno risultava
    lontano quanto è spesso il fondo — e la tavola dichiarava uno scostamento che
    era solo il modello di confronto a non sapere che lì il pezzo è vuoto.
    """
    low = np.asarray(body["origin"], dtype=float)
    high = low + np.asarray(body["size"], dtype=float)
    best = _distance_to_box(points, low, high)
    cavity = body.get("cavity")
    if cavity:
        bounds = cavity.get("bounds")
        if bounds:
            x0, y0, x1, y1 = (float(v) for v in bounds)
        else:
            walls = cavity.get("walls", {})
            x0 = float(low[0]) + float(walls.get("X-min", 0.0))
            y0 = float(low[1]) + float(walls.get("Y-min", 0.0))
            x1 = float(high[0]) - float(walls.get("X-max", 0.0))
            y1 = float(high[1]) - float(walls.get("Y-max", 0.0))
        dentro_low = np.array([x0, y0, float(low[2]) + float(cavity["floor"])])
        dentro_high = np.array([x1, y1, float(high[2])])
        if (dentro_high > dentro_low).all():
            best = np.minimum(best, _distance_to_box(points, dentro_low, dentro_high))
    for cap in body.get("caps", []):
        best = np.minimum(best, _distance_to_cap(points, cap))
    return best


def _distance_to_cap(points: np.ndarray, cap: dict) -> np.ndarray:
    """Distanza dalla superficie di una cupola, lungo il suo asse.

    Approssimazione dichiarata: si misura lo scarto *lungo l'asse* diviso il
    modulo del gradiente — la stessa distanza punto-superficie che `patches.py`
    usa per accettare il fit. Fuori dal bordo la cupola non c'è, e il punto resta
    al prisma: qui si restituisce infinito e ci pensa il minimo.
    """
    k = "XYZ".index(cap["axis"])
    i, j = [q for q in range(3) if q != k]
    verso = 1.0 if float(cap.get("verso", 1)) >= 0 else -1.0
    centro = np.asarray([float(v) for v in cap["centro"]])
    semi = [float(cap["semi"]["XYZ"[q]]) for q in (i, j)]
    altezza = float(cap["altezza"])
    du = (points[:, i] - centro[i]) / semi[0]
    dv = (points[:, j] - centro[j]) / semi[1]
    t = du ** 2 + dv ** 2
    atteso = centro[k] - verso * altezza * (1.0 - t)
    # Pendenza della superficie nei due assi trasversali, per passare dallo
    # scarto lungo l'asse alla distanza dalla superficie.
    gu = 2.0 * altezza * du / semi[0]
    gv = 2.0 * altezza * dv / semi[1]
    distance = np.abs(points[:, k] - atteso) / np.sqrt(1.0 + gu ** 2 + gv ** 2)
    return np.where(t <= 1.0, distance, np.inf)


def _gusci(t: Topologia) -> dict:
    """Le superfici chiuse di un solido: quelle rivolte in dentro sono camere."""
    pieni, camere = [], []
    for k in np.unique(t.corpo):
        F = t.F[t.corpo == k]
        a, b, c = (t.V[F[:, i]] - t.V[F[0, 0]] for i in range(3))
        (pieni if np.einsum("ij,ij->", a, np.cross(b, c)) > 0 else camere).append(F.tolist())
    return {"V": t.V.tolist(), "pieni": pieni, "camere": camere, "volume": float(t.volume)}


plugin = registry.register(AutoPart())
