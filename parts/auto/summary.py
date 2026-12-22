"""Il run raccontato in italiano comune, dai file che il run ha prodotto.

La pipeline produce numeri esatti e li nomina con precisione: `c1_cupola1_
semiasse_x`, «feature non ricostruibili», «scostamento p90». Sono i nomi giusti
per chi il pezzo lo deve fabbricare, e restano dove sono. Ma sono anche il motivo
per cui chi apre l'app per la prima volta non capisce se le cose sono andate bene.

Questo modulo non calcola niente di nuovo: rilegge `controllo.json` per la tavola,
`analysis.json`, `recipe.json` e `deviation.json` per la ricostruzione, e ne ricava tre frasi e qualche riga d'elenco.
Se un file non c'è, la frase corrispondente non c'è — non si inventa uno stato.

Sta in `parts/auto/` e non in `core/` perché legge la *ricetta*, che è il formato
del ricostruttore automatico; e in Python perché le parole con cui si descrive il
lavoro sono parte del lavoro, non della presentazione.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from parts.auto.drawing import CONTROLLO_FILE

#: Sotto questa distanza (mm) il centro di una feature è quello del foro in ricetta.
TOLLERANZA_POSIZIONE = 1e-3

#: Sotto questo scostamento mediano il modello ricalca la mesh: è la tolleranza
#: di progetto sulle feature piane (docs/CONVENTIONS.md).
BENE_MM = 0.10

#: Sopra questo scostamento mediano il modello è un'approssimazione grossolana e
#: va detto senza giri di parole: mezzo millimetro è la soglia con cui il progetto
#: giudica una superficie curva ricostruita male.
MALE_MM = 0.50

#: Sotto questa frazione di dettagli ricostruiti il modello resta «parziale» anche
#: con uno scostamento minimo. Le due cose misurano cose diverse: lo scostamento
#: pesa i *punti* della mesh, quindi una cupola fitta di triangoli lo tiene basso
#: anche se dieci smussi sono rimasti fuori. Dirlo «fedele» sarebbe vero e
#: fuorviante insieme.
COPERTURA_PIENA = 0.80

#: Come si chiama, in italiano comune, ogni feature del repertorio.
NOMI = {
    "prisma": ("corpo", "corpi"),
    "cavita": ("cavità", "cavità"),
    "cupola": ("cupola", "cupole"),
    "foro": ("foro", "fori"),
    "asola": ("asola", "asole"),
    "finestra": ("apertura", "aperture"),
    "libera": ("forma libera", "forme libere"),
    "sfera": ("calotta sferica", "calotte sferiche"),
    "cilindro": ("superficie cilindrica", "superfici cilindriche"),
    "arco": ("smusso", "smussi"),
}


def _nome(kind: str, quanti: int) -> str:
    singolare, plurale = NOMI.get(kind, (kind, kind))
    return singolare if quanti == 1 else plurale


def _leggi(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _nel_modello(feature: dict, recipe: dict | None) -> bool:
    """Il solido costruito porta davvero questa feature?

    `buildable` dice se il repertorio *saprebbe* costruirla; non dice se è stata
    costruita. Un'asola con la decisione «asole = fori» finisce nella ricetta pur
    restando `buildable=False`, e un corpo escluso dalla decisione «corpi =
    principale» non c'è pur essendo un prisma. Elencare fra le omesse una feature
    che il solido contiene è la stessa bugia di tacerne una che non contiene, al
    contrario: qui si guarda la ricetta.
    """
    if recipe is None:
        return bool(feature.get("buildable"))
    corpo = next((b for b in recipe.get("bodies", [])
                  if b.get("name") == feature.get("body")), None)
    if corpo is None:
        return False                       # il corpo non è nel modello: niente lo è
    kind = feature.get("kind")
    if kind in ("prisma", "cavita"):
        return kind != "cavita" or bool(corpo.get("cavity"))
    if kind not in ("foro", "asola", "finestra", "cupola"):
        return False                       # libera, sfera, cilindro, arco
    p = feature.get("params", {})
    try:
        centro = [float(p[f"centro_{a}"]) for a in "xyz"]
    except (KeyError, TypeError, ValueError):
        return False
    posti = ([c.get("centro", ()) for c in corpo.get("caps", [])] if kind == "cupola"
             else [b.get("center", ()) for b in corpo.get("bores", [])])
    return any(
        all(abs(c - float(d)) <= TOLLERANZA_POSIZIONE for c, d in zip(centro, posto))
        for posto in posti if len(posto) == 3
    )


def riassumi(run_dir: Path) -> dict[str, Any]:
    """Il verdetto sulla tavola, e sotto `modello` quello sulla ricostruzione.

    Sono due cose separate: la tavola è misurata sul file caricato e può essere
    pronta anche se la ricostruzione parametrica ha lasciato fuori mezzo pezzo.
    """
    modello = riassumi_modello(run_dir)
    controllo = _leggi(run_dir / CONTROLLO_FILE)
    if controllo is None:
        return {"stato": "da_disegnare", "frasi": [], "motivi": [], "pezzi": [], "prove": [],
                "modello": modello}
    pezzi, prove = controllo["pezzi"], controllo["prove"]
    if len(pezzi) == 1:
        p = pezzi[0]
        prima = "Un pezzo" + (f" ripetuto {p['quantita']} volte" if p["quantita"] > 1 else "")
        prima += ", " + " × ".join(_mm(v) for v in p["ingombro"]) + " mm."
    else:
        prima = f"{len(pezzi)} pezzi diversi, {sum(p['quantita'] for p in pezzi)} in tutto."
    frasi = [prima]
    if controllo["pronto"]:
        peggio = f"{max((p['scarto_mm'] or 0.0 for p in prove), default=0.0):.3f}".replace(".", ",")
        frasi.append(f"{sum(p['quanti'] for p in prove)} controlli superati: linee e quote "
                     f"ricalcano il file, con uno scarto massimo di {peggio} mm.")
    return {"stato": "pronto" if controllo["pronto"] else "da_verificare", "frasi": frasi,
            "motivi": controllo["motivi"], "pezzi": pezzi, "prove": prove,
            "fogli": controllo["fogli"], "modello": modello}


def _mm(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def riassumi_modello(run_dir: Path) -> dict[str, Any]:
    """Tre frasi e due elenchi: cosa c'è nel file, cosa è stato ricostruito, quanto somiglia."""
    analysis = _leggi(run_dir / "analysis.json")
    recipe = _leggi(run_dir / "recipe.json")
    deviation = _leggi(run_dir / "deviation.json")
    if analysis is None:
        return {"stato": "da_analizzare", "frasi": [], "trovato": [], "mancante": []}

    corpi = len(analysis.get("bodies", []))
    features = [f for f in analysis.get("features", []) if f.get("kind") != "prisma"]
    dentro = [f for f in features if _nel_modello(f, recipe)]
    fuori = [f for f in features if not _nel_modello(f, recipe)]

    frasi = [
        f"Il file contiene {corpi} {'pezzo' if corpi == 1 else 'pezzi'} "
        f"e {len(features)} {'dettaglio' if len(features) == 1 else 'dettagli'} "
        f"(fori, cavità, curve).",
    ]
    if recipe is not None:
        frasi.append(
            "Li ho ricostruiti tutti." if not fuori else
            f"Ne ho ricostruiti {len(dentro)} su {len(features)}; "
            f"{_elenco(_conta(fuori))} {'resta' if len(fuori) == 1 else 'restano'} "
            f"fuori dal modello."
        )
    if deviation is not None:
        frasi.append(_frase_scostamento(deviation))

    copertura = len(dentro) / len(features) if features else 1.0
    return {
        "stato": _stato(_mediana(deviation), copertura,
                        recipe is not None, deviation is not None),
        "frasi": frasi,
        "trovato": _conta(dentro),
        "mancante": _conta(fuori),
        "scostamento_mm": _mediana(deviation),
    }


def _elenco(conteggio: list[dict[str, Any]], massimo: int = 3) -> str:
    """«12 smussi, 4 forme libere e altri 2 tipi»: un elenco che sta in una riga."""
    voci = [f"{c['quanti']} {c['nome']}" for c in conteggio[:massimo]]
    resto = len(conteggio) - massimo
    if resto > 0:
        voci.append("un altro tipo" if resto == 1 else f"altri {resto} tipi")
    if len(voci) == 1:
        return voci[0]
    return ", ".join(voci[:-1]) + " e " + voci[-1]


def _stato(mediana: float | None, copertura: float, ha_ricetta: bool,
           ha_confronto: bool) -> str:
    if not ha_ricetta:
        return "analizzato"
    if not ha_confronto or mediana is None:
        return "costruito"
    if mediana > MALE_MM:
        return "grossolano"
    if mediana <= BENE_MM and copertura >= COPERTURA_PIENA:
        return "fedele"
    return "parziale"


def _mediana(deviation: dict | None) -> float | None:
    if not deviation:
        return None
    stats = deviation.get("stats") or {}
    valore = stats.get("mediana_mm")
    return float(valore) if valore is not None else None


def _frase_scostamento(deviation: dict) -> str:
    """Lo scostamento detto in millimetri e in giudizio, non solo in cifre.

    «mediana 0.027 mm» è il numero giusto e non dice niente a chi non sa rispetto
    a cosa. Il giudizio non sostituisce la cifra: la accompagna.
    """
    mediana = _mediana(deviation)
    if mediana is None:
        return "Il confronto con il file di partenza non ha prodotto una misura."
    quanto = f"{mediana:.3f} mm".replace(".", ",")
    if mediana <= BENE_MM:
        return (f"Il modello ricalca il file di partenza: si discosta di {quanto} "
                f"nella metà dei punti misurati.")
    if mediana <= MALE_MM:
        return (f"Il modello è una semplificazione: si discosta di {quanto} nella "
                f"metà dei punti misurati.")
    return (f"Il modello è una semplificazione grossolana: si discosta di {quanto} "
            f"nella metà dei punti misurati.")


def _conta(features: list[dict]) -> list[dict[str, Any]]:
    """Quante feature per tipo, con il nome in italiano comune."""
    conteggio: dict[str, int] = {}
    for f in features:
        conteggio[f.get("kind", "?")] = conteggio.get(f.get("kind", "?"), 0) + 1
    return [{"kind": kind, "quanti": n, "nome": _nome(kind, n)}
            for kind, n in sorted(conteggio.items(), key=lambda kv: -kv[1])]
