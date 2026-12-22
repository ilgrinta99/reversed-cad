"""La tavola finita contro la mesh di partenza.

Chi disegna non può essere anche chi certifica: qui non si rilegge quello che il
progetto credeva di fare, si riprendono **le linee e i numeri che stanno sul foglio**
e si riportano sul modello. Ogni prova dice quanto ha guardato e lo scarto peggiore
che ha trovato; una sola prova fallita e la tavola non è «pronta».
"""

from __future__ import annotations

import math

import numpy as np

from core.drafting.progetto import Progetto, misura_elemento, misura_forma, numero
from core.drafting.quotatura import CORNICE, Tavola, VistaInTavola, collisioni, ingombro
from core.drafting.vista import riferimento
from core.mesh.misure import STESSO, Elemento
from core.mesh.sections import cross_section, polygon_area

#: Quanto una linea disegnata può scostarsi dallo spigolo della mesh, in mm del pezzo.
LINEA = 0.02
#: Un numero scritto è arrotondato al centesimo: mezzo centesimo più la fusione dei vertici.
NUMERO = 0.005 + STESSO
#: Frazione dell'area di una sezione.
AREA = 1e-3


def controlla(coppie, tavola: Tavola) -> dict:
    """`coppie` = [(Pezzo, Progetto)] come date a `componi`. Il risultato è JSON."""
    prove = [_viste(coppie, tavola), _sezioni(coppie, tavola), _quote(coppie, tavola),
             _elementi(coppie, tavola.nomi), _testi(coppie, tavola), _foglio(tavola),
             _completezza(coppie, tavola.nomi), _mesh(coppie, tavola.nomi)]
    motivi = [m for p in prove for m in p.pop("motivi")]
    return {"pronto": all(p["ok"] for p in prove), "motivi": motivi, "prove": prove,
            "pezzi": len(coppie), "fogli": len(tavola.fogli)}


def _prova(nome, che_cosa, quanti, scarto, motivi) -> dict:
    return {"nome": nome, "che_cosa": che_cosa, "ok": not motivi, "quanti": int(quanti),
            "scarto_mm": None if scarto is None else round(float(scarto), 4), "motivi": motivi}


# ------------------------------------------------------------------ geometria


def _punti_disegnati(tavola: Tavola, v: VistaInTavola):
    """Le linee «spigolo» del foglio dentro la vista, riportate in mm del pezzo.

    Di ogni primitiva: i punti, e la freccia che un arco vero ha rispetto alle corde
    della mesh che riassume (zero per le linee dritte).
    """
    x0, y0, x1, y1 = v.vista.disegno["bbox"]
    s = v.scala
    zona = np.array([x0 * s + v.x, y0 * s + v.y, x1 * s + v.x, y1 * s + v.y]) + (-0.8, -0.8, 0.8, 0.8)
    for p in tavola.fogli[v.foglio].p:
        if p[0] == "text" or p[-1] != "spigolo":
            continue
        raggio = 0.0
        if p[0] == "line":
            Q = np.array([[p[1], p[2]], [(p[1] + p[3]) / 2, (p[2] + p[4]) / 2], [p[3], p[4]]])
        elif p[0] in ("arc", "circle"):
            a1, a2 = (0.0, 360.0) if p[0] == "circle" else (p[4], p[5])
            th = np.radians(np.linspace(a1, a2 if a2 > a1 else a2 + 360.0, 25))
            Q = np.c_[p[1] + p[3] * np.cos(th), p[2] + p[3] * np.sin(th)]
            raggio = p[3] / s
        else:
            continue
        if (Q >= zona[:2]).all() and (Q <= zona[2:]).all():
            yield (Q - (v.x, v.y)) / s, raggio


def _vertici(topo) -> np.ndarray:
    """I vertici di questo pezzo: la tabella può contenere anche quelli degli altri."""
    return topo.V[np.unique(topo.F)]


def _distanze(Q, S) -> tuple[np.ndarray, np.ndarray]:
    """Di ogni punto: la distanza dal segmento più vicino e la lunghezza di quello."""
    fuori, lunghi = np.full(len(Q), np.inf), np.zeros(len(Q))
    d = S[:, 2:] - S[:, :2]
    ll = np.maximum((d * d).sum(1), 1e-300)
    for i in range(0, len(Q), 256):
        q = Q[i:i + 256, None] - S[None, :, :2]
        t = np.clip((q * d[None]).sum(2) / ll[None], 0, 1)
        dist = np.linalg.norm(q - d[None] * t[:, :, None], axis=2)
        k = dist.argmin(1)
        fuori[i:i + 256] = dist[np.arange(len(k)), k]
        lunghi[i:i + 256] = np.sqrt(ll[k])
    return fuori, lunghi


def _spigoli_mesh(topo, v: VistaInTavola) -> np.ndarray:
    """Tutti gli spigoli della mesh visti da lì, e se è una sezione anche il taglio."""
    M = riferimento(v.vista.u, v.vista.w)
    Q = topo.V @ M.T
    S = np.hstack([Q[topo.spigoli[:, 0], :2], Q[topo.spigoli[:, 1], :2]])
    if v.vista.piano is not None:
        T = Q[topo.F]
        z = T[:, :, 2] - v.vista.piano
        k = np.nonzero((z.min(1) < 0) & (z.max(1) > 0))[0]
        S = np.vstack([S, _taglio(T[k], z[k])])
    return S


def _taglio(T, z) -> np.ndarray:
    capi = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        passa = (z[:, i] < 0) != (z[:, j] < 0)
        f = np.where(passa, z[:, i] / np.where(passa, z[:, i] - z[:, j], 1.0), np.nan)
        capi.append(T[:, i, :2] + (T[:, j, :2] - T[:, i, :2]) * f[:, None])
    C = np.stack(capi, 1)
    ordine = np.argsort(np.isnan(C[:, :, 0]), axis=1, kind="stable")
    C = np.take_along_axis(C, ordine[:, :, None], 1)
    return np.hstack([C[:, 0], C[:, 1]])


def _viste(coppie, tavola) -> dict:
    """Ogni linea del foglio cade su uno spigolo della mesh, e gli ingombri tornano."""
    peggio, quante, motivi = 0.0, 0, []
    for v in tavola.viste:
        topo = coppie[v.pezzo][0].topo
        linee = list(_punti_disegnati(tavola, v))
        quante += len(linee)
        if not linee:
            motivi.append(f"{v.nome}: nessuna linea sul foglio")
            continue
        Q = np.vstack([q for q, _ in linee])
        r = np.concatenate([np.full(len(q), g) for q, g in linee])
        d, corda = _distanze(Q, _spigoli_mesh(topo, v))
        # Fra due vertici l'arco vero sta fuori dalla corda della sua freccia.
        freccia = np.where(r > 0, corda ** 2 / (8 * np.maximum(r, 1e-9)), 0.0)
        eccesso = np.maximum(0.0, d - np.minimum(freccia, 0.1 * np.maximum(r, 0)))
        peggio = max(peggio, float(eccesso.max()))
        if eccesso.max() > LINEA:
            motivi.append(f"{v.nome}: una linea è a {numero(eccesso.max())} mm dal modello")
        if v.vista.piano is None:
            M = riferimento(v.vista.u, v.vista.w)
            P = _vertici(topo) @ M[:2].T
            scarto = max(np.abs(Q.min(0) - P.min(0)).max(), np.abs(Q.max(0) - P.max(0)).max())
            peggio = max(peggio, float(scarto))
            if scarto > LINEA:
                motivi.append(f"{v.nome}: l'ingombro disegnato non è quello del modello")
    return _prova("Viste", "linee disegnate, riportate sul modello", quante, peggio, motivi)


def _sezioni(coppie, tavola) -> dict:
    """L'area campita contro quella che dà un altro algoritmo di taglio."""
    motivi, quante = [], 0
    for v in tavola.viste:
        if v.vista.piano is None:
            continue
        quante += 1
        topo = coppie[v.pezzo][0].topo
        n = np.cross(v.vista.u, v.vista.w)
        k = int(np.abs(n).argmax())
        # Un nonnulla più in là, perché il taglio non cada su un vertice.
        vera = _area_netta(cross_section(topo.V, topo.F, k, v.vista.piano * n[k] + 1.3e-6))
        disegnata = _area_netta([np.array(p) for corpo in v.vista.disegno["sezione_corpi"] for p in corpo])
        if abs(vera - disegnata) > AREA * max(vera, 1.0):
            motivi.append(f"{v.nome}: area {numero(disegnata)} mm² invece di {numero(vera)}")
    return _prova("Sezioni", "aree di taglio ricalcolate", quante, None, motivi)


def _area_netta(anelli) -> float:
    """Pieni meno vuoti: un anello dentro un numero dispari di altri è un vuoto."""
    from core.drafting.vista import dentro
    tot = 0.0
    for i, p in enumerate(anelli):
        if len(p) < 3:
            continue
        # Un punto appena dentro l'anello, così due contorni che si toccano non ingannano.
        a, b = p[0], p[1]
        m = (a + b) / 2
        t = np.array([-(b - a)[1], (b - a)[0]]) / max(np.linalg.norm(b - a), 1e-12) * 1e-5
        q = m + t if dentro(np.array([m + t]), [p])[0] else m - t
        fuori = sum(bool(dentro(np.array([q]), [r])[0]) for j, r in enumerate(anelli) if j != i and len(r) > 2)
        tot += abs(polygon_area(p)) * (-1 if fuori % 2 else 1)
    return tot


# --------------------------------------------------------------------- numeri


def _quote(coppie, tavola) -> dict:
    """Ogni quota a coordinate cade su un vertice; ogni ingombro è quello della mesh."""
    peggio, quante, motivi = 0.0, 0, []
    for v in tavola.viste:
        V = _vertici(coppie[v.pezzo][0].topo)
        for q in v.vista.quote:
            quante += 1
            d = float(np.abs(V[:, q.asse] - q.valore).min())
            peggio = max(peggio, d)
            if d > STESSO:
                motivi.append(f"{v.nome}: la quota {numero(q.valore)} su {'XYZ'[q.asse]} non cade "
                              "su nessuno spigolo")
        for q in v.vista.ingombri:
            quante += 1
            d = abs(float(np.ptp(V[:, q.asse])) - q.valore)
            peggio = max(peggio, d)
            if d > 1e-6:
                motivi.append(f"{v.nome}: l'ingombro {numero(q.valore)} non è quello del modello")
        for f in v.vista.fondi:
            quante += 1
            d = _scarto_fondo(coppie[v.pezzo][0].topo, v, f)
            if math.isfinite(d):
                peggio = max(peggio, d)
            if d > LINEA:
                motivi.append(f"{v.nome}: la profondità «{f.testo}» non torna sul modello")
        centri = [e.elemento for e in v.vista.elementi]
        M = riferimento(v.vista.u, v.vista.w)
        for asse, fila in ((0, v.vista.centri_x), (1, v.vista.centri_y)):
            for q in fila:
                quante += 1
                attesi = [float(np.abs(V[:, q.asse] - q.valore).min())]
                for e in centri:
                    P = e.bocche[0].anello @ M[asse]
                    attesi.append(abs((P.min() + P.max()) / 2 - q.su))
                d = min(attesi)
                peggio = max(peggio, d)
                if d > LINEA:
                    motivi.append(f"{v.nome}: la posizione {numero(q.valore)} su {'XYZ'[q.asse]} "
                                  "non è il centro di nessun elemento")
    return _prova("Quote", "coordinate e ingombri contro i vertici", quante, peggio, motivi)


def _scarto_fondo(topo, v: VistaInTavola, f) -> float:
    """La profondità scritta in sezione, rimisurata sul contorno tagliato della mesh.

    Tre cose: il richiamo tocca il bordo del materiale, appena sopra c'è il vuoto, e alla
    profondità dichiarata c'è davvero la faccia su cui la tasca si apre. Che sia la
    profondità di *quella* tasca lo dice l'elemento, rimisurato in `_elementi`.
    """
    M = riferimento(v.vista.u, v.vista.w)
    T = topo.V[topo.F] @ M.T
    z = T[:, :, 2] - v.vista.piano
    k = np.nonzero((z.min(1) < 0) & (z.max(1) > 0))[0]
    S = _taglio(T[k], z[k])
    p, verso = np.asarray(f.punto, float), np.asarray(f.verso, float)
    tocca = float(_distanze(p[None], S)[0][0])
    if _nel_pieno(p + verso * min(0.02, f.profondita / 2), S):
        return math.inf
    tocca = max(tocca, abs(f.profondita - f.elemento.profondita))
    capi = np.vstack([S[:, :2], S[:, 2:]]) @ verso
    return max(tocca, float(np.abs(capi - (p @ verso + f.profondita)).min()))


def _nel_pieno(q, S) -> bool:
    """Quanti bordi incontra una semiretta uscente da `q`: dispari, è dentro il materiale."""
    d = np.array([math.cos(0.7371), math.sin(0.7371)])
    n = np.array([-d[1], d[0]])
    a, b = (S[:, :2] - q) @ n, (S[:, 2:] - q) @ n
    passa = (a < 0) != (b < 0)
    t = a[passa] / (a[passa] - b[passa])
    P = S[passa, :2] + (S[passa, 2:] - S[passa, :2]) * t[:, None]
    return bool(((P - q) @ d > 0).sum() % 2)


def _elementi(coppie, nomi) -> dict:
    """Diametri, lati e profondità rimisurati sulle facce, senza ripassare dai fit."""
    peggio, quanti, motivi = 0.0, 0, []
    for nome, (p, g) in zip(nomi, coppie):
        for v in g.viste:
            for s in v.elementi:
                quanti += 1
                d = _scarto_elemento(p.topo, s.elemento)
                peggio = max(peggio, d)
                if d > LINEA:
                    motivi.append(f"{nome}, {s.sigla} {misura_elemento(s.elemento)}: "
                                  f"rimisurato, si scosta di {numero(d)} mm")
        for i, f in enumerate(g.forme, 1):
            quanti += 1
            d = f.scarto(p.topo)
            peggio = max(peggio, d)
            if d > LINEA:
                motivi.append(f"{nome}, S{i} {misura_forma(f)}: rimisurato, si scosta di "
                              f"{numero(d)} mm")
    return _prova("Elementi", "fori, tasche e rilievi rimisurati", quanti, peggio, motivi)


def _scarto_elemento(topo, e: Elemento) -> float:
    b = e.bocche[0]
    d = 0.0
    P = b.anello - b.centro
    if e.tipo == "cupola":
        P = topo.V[np.unique(topo.F[e.facce])] - b.centro
        P = P - np.outer(P @ b.n, b.n)
    if e.forma["t"] == "cerchio":
        r = np.linalg.norm(P - np.outer(P @ b.n, b.n), axis=1)
        d = abs(2 * float(r.max()) - e.forma["d"])
    elif not e.inclinazione:
        i, j = [q for q in range(3) if q != int(np.abs(b.n).argmax())]
        ang = math.radians(e.forma.get("ang", 0.0))
        c, s = math.cos(ang), math.sin(ang)
        l = float(np.ptp(P[:, i] * c + P[:, j] * s))
        w = float(np.ptp(-P[:, i] * s + P[:, j] * c))
        d = min(max(abs(l - e.forma["l"]), abs(w - e.forma["w"])),
                max(abs(w - e.forma["l"]), abs(l - e.forma["w"])))
    V = topo.V[np.unique(topo.F[e.facce])]
    h = np.abs((V - b.centro) @ b.n)
    if e.fondi:
        profonde = [abs(float(np.abs(h - f).min())) for f in (*e.fondi, e.profondita)]
        return max(d, *profonde)
    return max(d, float(np.abs(h - e.profondita).min()))


def _testi(coppie, tavola) -> dict:
    """Ogni numero che il progetto prevede è scritto davvero, sul foglio giusto."""
    motivi, quanti = [], 0
    for v in tavola.viste:
        scritti = [p[3] for p in tavola.fogli[v.foglio].p if p[0] == "text"]
        attesi = [numero(q.valore) for q in (*v.vista.quote, *v.vista.centri_x, *v.vista.centri_y,
                                             *v.vista.ingombri)]
        attesi += [c.testo for c in v.vista.curve] + [f.testo for f in v.vista.fondi]
        for lettera, *_ in v.vista.tracce:
            quanti += 1
            if scritti.count(lettera) < 2:
                motivi.append(f"SEZIONE {lettera}-{lettera}: in {v.nome} manca la lettera che dice "
                              "dove passa il taglio")
        for a in attesi:
            quanti += 1
            if not any(a == s or s.endswith("× " + a) for s in scritti):
                motivi.append(f"{v.nome}: manca la scritta {a}")
        for e in v.vista.elementi:
            quanti += 1
            if not any(s.split("  ")[0] == e.sigla for s in scritti):
                motivi.append(f"{v.nome}: manca la sigla {e.sigla}")
    if len(coppie) > 1:                    # la distinta manda al foglio giusto
        righe: dict[tuple, list] = {}
        for f in tavola.fogli[:min(v.foglio for v in tavola.viste)]:
            for p in sorted((p for p in f.p if p[0] == "text"), key=lambda p: p[1]):
                righe.setdefault((id(f), round(p[2], 1)), []).append(p[3])
        for k, nome in enumerate(tavola.nomi):
            quanti += 1
            fogli = [v.foglio for v in tavola.viste if v.pezzo == k]
            sul_foglio = [p[3] for p in tavola.fogli[fogli[0]].p if p[0] == "text"]
            if not any(s.startswith(nome) for s in sul_foglio):
                motivi.append(f"{nome}: il nome non è sul suo foglio")
            # Le celle dopo il nome: quantità, ingombro, volume, foglio. Una distinta
            # lunga va su due colonne, e il nome può stare a metà della riga.
            if not any((c == nome or c.startswith(nome + " (")) and j + 4 < len(r)
                       and r[j + 4].split("–")[0] == str(fogli[0] + 1)
                       for r in righe.values() for j, c in enumerate(r)):
                motivi.append(f"{nome}: la distinta non dice in che foglio sta")
    tutti = [p[3] for f in tavola.fogli for p in f.p if p[0] == "text"]
    for _, g in coppie:
        for v in g.viste:
            for e in v.elementi:
                quanti += 1
                if misura_elemento(e.elemento) not in tutti:
                    motivi.append(f"{e.sigla}: la misura non è in tabella")
        for i, f in enumerate(g.forme, 1):
            quanti += 1
            if misura_forma(f) not in tutti:
                motivi.append(f"S{i}: la misura non è in tabella")
    return _prova("Testi", "numeri scritti sul foglio", quanti, None, motivi)


# --------------------------------------------------------------------- foglio


def _foglio(tavola) -> dict:
    motivi, quanti = [], 0
    for i, f in enumerate(tavola.fogli, 1):
        quanti += sum(p[0] == "text" for p in f.p)
        motivi += [f"foglio {i}: {c}" for c in collisioni(f)]
        x0, y0, x1, y1 = ingombro(f)
        if x0 < CORNICE[0] - 0.1 or y0 < CORNICE[1] - 0.1 or x1 > CORNICE[2] + 0.1 or y1 > CORNICE[3] + 0.1:
            motivi.append(f"foglio {i}: qualcosa esce dalla cornice")
    return _prova("Leggibilità", "testi liberi da linee e da altri testi", quanti, None, motivi)


def _completezza(coppie, nomi) -> dict:
    motivi, quanti = [], 0
    for nome, (_, g) in zip(nomi, coppie):
        quanti += len(g.misure.elementi) + len(g.misure.livelli) + len(g.misure.curve)
        testa = f"{nome}: " if len(coppie) > 1 else ""
        motivi += [testa + s for s in g.scoperti]
    return _prova("Completezza", "elementi, spigoli e curve con la loro quota", quanti, None, motivi)


def _mesh(coppie, nomi) -> dict:
    motivi = []
    for nome, (p, _) in zip(nomi, coppie):
        testa = f"{nome}: " if len(coppie) > 1 else ""
        if not p.topo.chiusa:
            motivi.append(testa + "il modello 3D ha dei buchi, non è un solido chiuso")
        elif p.topo.volume <= 0:
            motivi.append(testa + "il modello 3D non racchiude un volume")
    return _prova("Modello", "solidi chiusi", len(coppie), None, motivi)
