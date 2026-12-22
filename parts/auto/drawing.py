"""Dal file caricato alla tavola controllata.

La tavola nasce dalla mesh e da nient'altro: né la ricostruzione parametrica né le
risposte alle ambiguità ci entrano, quindi non può contenere le loro
approssimazioni. Qui si mettono in fila i passi — pezzi, misure, viste, fogli,
controllo — e si scrivono i file; come si fa ciascuno lo sa `core/`.
"""

from __future__ import annotations

import json
import time
import unicodedata
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np

from core.drafting.controllo import controlla
from core.drafting.progetto import progetta
from core.drafting.quotatura import componi
from core.drafting.sheet import non_scrivibili, scrivi_dxf, scrivi_pdf, scrivi_svg
from core.mesh.loader import load_mesh
from core.mesh.mesh import MeshNonLeggibile
from core.mesh.misure import rileva
from core.mesh.pezzi import pezzi

CARTIGLIO_FILE = "cartiglio.json"
CONTROLLO_FILE = "controllo.json"
MESH_STL = "pezzo.stl"

#: Le voci del cartiglio che compila chi disegna. Restano vuote finché non le scrive
#: qualcuno: materiale e tolleranze una mesh non li contiene.
VOCI = ("titolo", "materiale", "tolleranza", "autore")


def cartiglio(run_dir: Path, mesh_name: str) -> dict:
    """Le voci salvate, con il nome del file come titolo finché non ce n'è uno.

    `pezzi` sono i nomi dei pezzi, nell'ordine della distinta; vuoto = «Pezzo 1», 2…
    """
    try:
        salvate = json.loads((run_dir / CARTIGLIO_FILE).read_text())
    except (OSError, ValueError):
        salvate = {}
    salvate = salvate if isinstance(salvate, dict) else {}
    voci = {k: str(salvate.get(k, "")).strip() for k in VOCI}
    voci["titolo"] = voci["titolo"] or _titolo_del_file(mesh_name)
    return {**voci, "pezzi": _nomi(salvate.get("pezzi"))}


def _titolo_del_file(mesh_name: str) -> str:
    return unicodedata.normalize("NFC", Path(mesh_name).stem)[:80].strip()


def illeggibili(voci: dict, mesh_name: str) -> str:
    """I caratteri che il PDF non sa scrivere, fra quelli che ha scritto l'utente."""
    testi = [str(voci.get(k, "")) for k in VOCI] + _nomi(voci.get("pezzi"))
    return non_scrivibili("".join(t for t in testi if t != _titolo_del_file(mesh_name)))


def _nomi(nomi) -> list[str]:
    """Nomi su una riga; i vuoti in coda non si salvano."""
    puliti = [" ".join(unicodedata.normalize("NFC", str(n or "")).split()) for n in nomi] if isinstance(nomi, list) else []
    while puliti and not puliti[-1]:
        puliti.pop()
    return puliti


def salva_cartiglio(run_dir: Path, voci: dict) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / CARTIGLIO_FILE).write_text(json.dumps(
        {**{k: str(voci.get(k, "")).strip() for k in VOCI}, "pezzi": _nomi(voci.get("pezzi"))},
        ensure_ascii=False, indent=2))


def disegna(mesh_path: Path, run_dir: Path, voci: dict,
            log: Callable[[str], None] = lambda m: None) -> tuple[dict[str, Path], dict]:
    """Scrive i file della tavola. Restituisce i percorsi e l'esito del controllo."""
    # La chiave porta data e peso del file: cambiare il cartiglio non rimisura nulla.
    st = mesh_path.stat()
    try:
        coppie = _misurate(mesh_path, st.st_mtime_ns, st.st_size, log=_Muto(log))
    except MeshNonLeggibile:
        raise
    except Exception as exc:
        # Chi legge è davanti al portale: la frase è per lui, il resto per chi ripara.
        raise RuntimeError("Questo modello ha una forma che non riesco a misurare. "
                           f"Dettaglio tecnico: {type(exc).__name__}, {exc}") from exc
    dati = {**voci, "file": mesh_path.name, "data": date.today().isoformat()}

    log("Impagino i fogli…")
    tavola = componi(coppie, dati)
    log("Controllo ogni linea e ogni numero contro il modello…")
    esito = controlla(coppie, tavola)
    if not esito["pronto"]:
        # Chi riceve il PDF non vede il portale: i dubbi vanno scritti anche lì.
        gia = {s for _, g in coppie for s in g.scoperti}
        nuovi = [m for m in esito["motivi"] if not any(m.endswith(s) for s in gia)]
        if nuovi:
            tavola = componi(coppie, dati, avvisi={0: nuovi[:8]})
            dopo = controlla(coppie, tavola)
            dopo["motivi"] = list(dict.fromkeys([*esito["motivi"], *dopo["motivi"]]))
            esito = {**dopo, "pronto": False}

    esito["pezzi"] = [_scheda(nome, tavola, k, p, g)
                      for k, (nome, (p, g)) in enumerate(zip(tavola.nomi, coppie))]
    for vecchio in run_dir.glob("drawing_p*.svg"):
        vecchio.unlink()
    file = {"pdf": run_dir / "drawing.pdf", "dxf": run_dir / "drawing.dxf",
            "controllo": run_dir / CONTROLLO_FILE, "mesh": run_dir / MESH_STL}
    scrivi_pdf(tavola.fogli, str(file["pdf"]), voci.get("titolo") or mesh_path.stem)
    scrivi_dxf(tavola.fogli, str(file["dxf"]))
    for i, f in enumerate(tavola.fogli, 1):
        file[f"svg_p{i}"] = run_dir / f"drawing_p{i}.svg"
        scrivi_svg([f], str(file[f"svg_p{i}"]))
    _scrivi_stl(load_mesh(mesh_path), file["mesh"])
    file["controllo"].write_text(json.dumps(esito, ensure_ascii=False, indent=2))
    log("Tavola pronta: ogni controllo è passato." if esito["pronto"] else
        f"Tavola da verificare: {len(esito['motivi'])} punti aperti.")
    return file, esito


class _Muto:
    """Il log non fa parte della chiave: due chiamate con log diversi sono la stessa."""

    def __init__(self, log):
        self.log = log

    def __eq__(self, altro):
        return isinstance(altro, _Muto)

    def __hash__(self):
        return 0


@lru_cache(maxsize=4)
def _misurate(mesh_path: Path, _data: int, _peso: int, log: _Muto):
    dice = log.log
    dice("Leggo il file…")
    try:
        trovati = pezzi(load_mesh(mesh_path))
    except MeshNonLeggibile as exc:
        raise MeshNonLeggibile(str(exc).replace(str(mesh_path), mesh_path.name)) from None
    if not trovati:
        raise MeshNonLeggibile("Il file non contiene nessuna superficie da disegnare.")
    dice("1 pezzo trovato." if len(trovati) == 1 else f"{len(trovati)} pezzi diversi trovati.")
    coppie = []
    for i, p in enumerate(trovati, 1):
        t0 = time.monotonic()
        m = rileva(p.topo)
        dice(f"Pezzo {i}: {len(m.elementi)} fori, tasche o rilievi misurati.")
        coppie.append((p, progetta(m)))
        dice(f"Pezzo {i}: {len(coppie[-1][1].viste)} viste quotate "
             f"in {time.monotonic() - t0:.0f} s.")
    return coppie


def _scheda(nome: str, tavola, k: int, p, g) -> dict:
    return {"nome": nome, "quantita": p.quantita,
            "foglio": tavola.dove[k],
            "ingombro": [round(float(v), 2) for v in p.topo.alto - p.topo.basso],
            "volume_cm3": round(abs(float(p.topo.volume)) / 1000.0, 2) if p.topo.chiusa else None,
            "elementi": len(g.misure.elementi)}


def _scrivi_stl(mesh, path: Path) -> None:
    """Il modello così com'è, in STL binario: è quello che il visore sa aprire."""
    T = mesh.vertices[mesh.faces]
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    righe = np.zeros(len(T), dtype=[("v", "<f4", (4, 3)), ("a", "<u2")])
    righe["v"][:, 0], righe["v"][:, 1:] = n, T
    with path.open("wb") as fh:
        fh.write(b"\0" * 80 + np.uint32(len(T)).tobytes() + righe.tobytes())
