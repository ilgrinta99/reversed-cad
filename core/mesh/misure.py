"""Le misure di un pezzo, lette dalla sua mesh.

Un disegno quota due cose diverse, e qui si tengono distinte:

* gli **elementi**: fori, tasche, rilievi, cupole. Sono gli anelli interni delle
  facce piane: hanno una forma, un centro e una profondità, e vanno in tabella;
* i **livelli**: le coordinate di tutti gli altri spigoli diritti, dall'angolo del
  pezzo. Sono le quote a coordinata delle viste.

Insieme bastano a rifare il pezzo. Quello che non rientra in nessuno dei due — le
superfici curve che non stanno in un elemento — esce in `curve`, e chi compone la
tavola lo deve spiegare con un raggio o dichiarare non quotato.

Nessuna stima: ogni numero viene da vertici del file.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from core.mesh.curve2d import fit_ellisse, primitive, senza_allineati
from core.mesh.mesh import Mesh
from core.mesh.patches import fit_sphere
from core.mesh.topologia import VIVO, Topologia

#: Due coordinate più vicine di così sono la stessa: il file ha tre decimali.
STESSO = 6e-3
PARALLELO = math.cos(math.radians(0.5))
#: Spigoli a meno di così fra loro si quotano una volta, sul più lungo: sono la
#: sporcizia di un progetto fatto a mano, e due quote a tre centesimi non si leggono.
#: Lo scarto resta scritto nel livello, e la tavola lo dichiara.
RIUNITI = 0.05
#: Una coordinata che viene solo da spigoli più corti di così non si quota: sono le
#: briciole dei booleani. Si contano, e la tavola dice quante sono.
DETTAGLIO = 1.0
#: Scarto massimo di un vertice da un cilindro o da una sfera per dichiararne il raggio.
SCARTO_CILINDRO = 0.01
#: Quanto il taglio di una cupola può scostarsi da un'ellisse per quotarla per punti.
SCARTO_TAGLIO = 0.06


@dataclass(eq=False)
class Bocca:
    """Dove un elemento si affaccia su una faccia piana."""
    centro: np.ndarray
    n: np.ndarray                 # uscente dalla faccia
    anello: np.ndarray            # (k, 3)


@dataclass(eq=False)
class Elemento:
    tipo: str                     # foro | tasca | rilievo | cupola
    forma: dict                   # t: cerchio(d) ellisse/rettangolo/asola/sagoma(l, w[, r, ang])
    bocche: list[Bocca]
    profondita: float
    passante: bool = False
    fondi: list[float] = field(default_factory=list)
    gradini: list[tuple[float, float, float]] = field(default_factory=list)
    asse: np.ndarray | None = None
    inclinazione: float = 0.0
    sbocco: tuple[float, float] | None = None    # profondità minima e massima, se obliquo
    profilo: str = ""             # come è fatta la superficie di una cupola; vuoto = libera
    punti: list[tuple[float, float, float]] = field(default_factory=list)   # (h, l, w)
    libera: float = 0.0           # mm² di superficie curva che la forma non descrive
    facce: np.ndarray | None = None

    @property
    def centro(self) -> np.ndarray:
        return self.bocche[0].centro

    @property
    def n(self) -> np.ndarray:
        return self.bocche[0].n


@dataclass(eq=False)
class Livello:
    asse: int
    valore: float
    segmenti: list[tuple[np.ndarray, np.ndarray]]
    scarto: float = 0.0           # distanza dello spigolo riunito più lontano


@dataclass(eq=False)
class Curva:
    """Una superficie curva che non sta in nessun elemento."""
    facce: np.ndarray
    vertici: np.ndarray
    area: float
    sfera: tuple[np.ndarray, float] | None = None


@dataclass(eq=False)
class Misure:
    topo: Topologia
    elementi: list[Elemento]
    livelli: list[Livello]
    curve: list[Curva]
    minuti: int = 0               # coordinate di dettagli sotto DETTAGLIO, non quotate


def rileva(t: Topologia | Mesh) -> Misure:
    if isinstance(t, Mesh):
        t = Topologia.da_mesh(t)
    piane = {int(r) for r in np.nonzero(t.piane)[0]}
    anelli = {r: _anelli(t, r) for r in piane}
    vicini = _vicini(t)
    chiuse = _oltre_gli_anelli(t, anelli, vicini)
    elementi: list[Elemento] = []
    for r, giri in anelli.items():
        for g in giri[1:]:
            e = _elemento(t, r, g, piane, chiuse, vicini)
            if e is None:
                continue                     # un buco nella mesh, non nel pezzo
            # Un foro passante si affaccia due volte: è uno. Resta la bocca su cui è
            # dritto, e a parità la più grande: quella della svasatura.
            i = next((i for i, x in enumerate(elementi) if e.passante and x.passante
                      and x.n @ e.n < 0 and len(np.intersect1d(x.facce, e.facce))), None)
            if i is None:
                elementi.append(e)
            elif (-e.inclinazione, len(e.facce)) > (-elementi[i].inclinazione, len(elementi[i].facce)):
                e.bocche += elementi[i].bocche
                elementi[i] = e
            else:
                elementi[i].bocche += e.bocche
    for e in elementi:
        if e.tipo == "cupola":
            _rifinisci_cupola(t, e, [x for x in elementi if x is not e and x.tipo != "cupola"])
    livelli, minuti = _livelli(t, anelli, piane, elementi)
    return Misure(t, elementi, livelli, _curve(t, piane, elementi), minuti)


# ------------------------------------------------------------- facce e anelli


def _base(n: np.ndarray) -> np.ndarray:
    """Riferimento della faccia. Su una faccia ortogonale gli assi del foglio sono
    quelli del pezzo: un rettangolo dritto resta dritto."""
    k = int(np.abs(n).argmax())
    if abs(n[k]) > PARALLELO:
        i, j = [q for q in range(3) if q != k]
        return np.stack([np.eye(3)[i], np.eye(3)[j]])
    u = np.cross([0, 0, 1.0], n) if abs(n[2]) < 0.999 else np.array([1.0, 0, 0])
    u /= np.linalg.norm(u)
    return np.stack([u, np.cross(n, u)])


def _normale(t: Topologia, facce) -> np.ndarray:
    n = (t.N[facce] * t.A[facce][:, None]).sum(0)
    return n / np.linalg.norm(n)


def _anelli(t: Topologia, regione: int) -> list[np.ndarray]:
    """I contorni della faccia come indici di vertice; il primo è quello esterno."""
    facce = np.nonzero(t.piano == regione)[0]
    F = t.F[facce]
    lati = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    presenti = {(int(a), int(b)) for a, b in lati}
    bordo = [(a, b) for a, b in presenti if (b, a) not in presenti]
    n = _normale(t, facce)
    B = np.stack([np.cross(np.cross(n, _base(n)[0]), n), np.cross(n, _base(n)[0])])
    P = t.V @ B.T
    dopo: dict[int, list[int]] = {}
    for a, b in bordo:
        dopo.setdefault(a, []).append(b)
    giri = []
    while dopo:
        inizio = next(iter(dopo))
        giro, a, prima = [inizio], inizio, None
        while True:
            uscite = dopo[a]
            if len(uscite) == 1 or prima is None:
                b = uscite.pop()
            else:
                # Un vertice toccato due volte: si gira il più a destra possibile,
                # così due contorni che si sfiorano restano due.
                d0 = P[a] - P[prima]
                def svolta(x):
                    d = P[x] - P[a]
                    return math.atan2(d0[0] * d[1] - d0[1] * d[0], d0 @ d)
                b = min(uscite, key=svolta)
                uscite.remove(b)
            if not dopo[a]:
                del dopo[a]
            if b == inizio or b not in dopo:
                break
            giro.append(b)
            prima, a = a, b
        if len(giro) > 2:
            giri.append(np.array(giro))

    def area(g):
        q = P[g] - P[g[0]]
        r = np.roll(q, -1, axis=0)
        return 0.5 * float((q[:, 0] * r[:, 1] - r[:, 0] * q[:, 1]).sum())
    return sorted(giri, key=lambda g: -area(g))


def _vicini(t: Topologia) -> np.ndarray:
    """(F, 3) la faccia al di là di ogni lato, -1 se non c'è."""
    out = np.full((len(t.F), 3), -1)
    chi = {(int(a), int(b)): i for i, (a, b) in enumerate(t.spigoli)}
    doppi: dict[tuple[int, int], list[int]] = {}
    for i, (a, b) in enumerate(t.spigoli):
        doppi.setdefault((int(a), int(b)), []).append(i)
    for f, tri in enumerate(t.F):
        for j in range(3):
            a, b = int(tri[j]), int(tri[(j + 1) % 3])
            k = (min(a, b), max(a, b))
            for i in doppi[k] if len(doppi[k]) > 1 else (chi[k],):
                f1, f2 = t.facce_spigolo[i]
                if f1 == f or f2 == f:
                    out[f, j] = f2 if f1 == f else f1
                    break
    return out


# -------------------------------------------------------------------- elementi


def _oltre_gli_anelli(t, anelli, vicini) -> np.ndarray:
    """Le adiacenze, senza i passaggi attraverso gli anelli interni.

    Il foro nel fondo di una tasca è un elemento suo: chi percorre la tasca non ci
    deve entrare.
    """
    out = vicini.copy()
    lati = {(r, int(a), int(b)) for r, giri in anelli.items() for g in giri[1:]
            for a, b in zip(g, np.roll(g, -1))}
    for f, r in enumerate(t.piano):
        for j in range(3):
            if (int(r), int(t.F[f, j]), int(t.F[f, (j + 1) % 3])) in lati:
                out[f, j] = -1
    return out


def _elemento(t, regione, giro, piane, chiuse, vicini) -> Elemento | None:
    facce_piano = np.nonzero(t.piano == regione)[0]
    n = _normale(t, facce_piano)
    B = _base(n)
    P3 = t.V[giro]
    z0 = float((P3 @ n).mean())
    pareti = _oltre(t, giro, regione, vicini)
    if not len(pareti) or t.A[pareti].sum() <= 0:
        return None
    sotto = (t.V[t.F[pareti]] @ n - z0).mean(1)
    cavo = bool(np.average(sotto, weights=t.A[pareti]) < 0)

    # Un foro obliquo taglia la faccia più largo di com'è: la forma vera è quella
    # perpendicolare all'asse, e l'asse lo dicono le pareti.
    asse = _asse_delle_pareti(t, pareti, piane, n)
    obliquo = asse is not None
    if not obliquo:
        asse = n
    pol = _proietta_lungo(P3, asse, n, z0) @ B.T
    dentro = _allaga(t, pareti, pol, asse, n, z0, B, chiuse, regione, cavo)
    h = np.abs(t.V[t.F[dentro]] @ n - z0)
    fondi = _fondi(t, dentro, n, z0, piane)
    lontani = _bordo_lontano(t, dentro, giro, vicini, chiuse, np.abs(t.V @ n - z0) < STESSO)
    forma = _forma(pol)
    centro = _centro(pol, forma) @ B + n * z0
    if obliquo:
        M = np.stack([np.cross(np.cross(asse, _base(n)[0]), asse), np.cross(asse, _base(n)[0])])
        M /= np.linalg.norm(M, axis=1)[:, None]
        forma = _forma(P3 @ M.T)
        forma.pop("c", None)
    e = Elemento(tipo="", forma=forma, bocche=[Bocca(centro, n, P3)], profondita=float(h.max()),
                 facce=dentro,
                 fondi=fondi if len(fondi) > 1 else [])
    if fondi:
        e.profondita = fondi[-1]
    if obliquo:
        e.asse = asse
        e.inclinazione = math.degrees(math.acos(min(1.0, float(asse @ n))))
    if cavo:
        e.passante = not fondi and len(lontani) > 0
        e.tipo = "foro" if e.passante or forma["t"] == "cerchio" else "tasca"
        if e.passante:
            d = np.abs(t.V[lontani] @ n - z0)
            if d.max() - d.min() > STESSO:
                e.sbocco = (float(d.min()), float(d.max()))
            e.profondita = float(d.max())
    else:
        curvo = any(int(r) not in piane for r in np.unique(t.piano[dentro])
                    if abs(_normale(t, np.nonzero(t.piano == r)[0]) @ n) > 0.05)
        e.tipo = "cupola" if curvo and not fondi else "rilievo"
    if forma["t"] == "cerchio" and not obliquo and e.tipo != "cupola":
        e.gradini = _gradini(t, dentro, n, z0, centro, piane, e.profondita)
    if e.tipo != "cupola" and not e.gradini:
        storte = np.array([int(t.piano[f]) not in piane for f in dentro]) \
            & (np.abs(t.N[dentro] @ asse) > 0.05)
        area = float(t.A[dentro][storte].sum())
        e.libera = area if area > 0.02 * float(t.A[dentro].sum()) else 0.0
    return e


def _oltre(t, giro, regione, vicini) -> np.ndarray:
    """Le facce appena al di là del contorno."""
    insieme = {(int(a), int(b)) for a, b in zip(giro, np.roll(giro, -1))}
    out = set()
    for f in np.nonzero(t.piano == regione)[0]:
        for j in range(3):
            if (int(t.F[f, j]), int(t.F[f, (j + 1) % 3])) in insieme and vicini[f, j] >= 0:
                out.add(int(vicini[f, j]))
    return np.array(sorted(out))


def _asse_delle_pareti(t, pareti, piane, n) -> np.ndarray | None:
    """L'asse di un foro obliquo, se le pareti sono un cilindro (anche ellittico).

    Le normali di un cilindro stanno tutte nel piano perpendicolare all'asse.
    None se le pareti sono dritte rispetto alla faccia, o se non sono un cilindro.
    """
    if any(int(p) in piane for p in np.unique(t.piano[pareti])):
        return None
    f = np.nonzero(np.isin(t.piano, np.unique(t.piano[pareti])))[0]
    if len(f) < 6:
        return None
    N = t.N[f] * np.sqrt(t.A[f])[:, None]
    valori, vettori = np.linalg.eigh(N.T @ N)
    asse = vettori[:, 0] * (1.0 if vettori[:, 0] @ n > 0 else -1.0)
    storte = np.sqrt(np.average((t.N[f] @ asse) ** 2, weights=t.A[f]))
    cos = float(asse @ n)
    if storte > 0.01 or cos < 0.1 or cos > math.cos(math.radians(0.3)) \
            or valori[1] < 0.05 * valori[2]:
        return None
    return asse


def _proietta_lungo(P, asse, n, z0):
    """Porta i punti sul piano della bocca muovendosi lungo l'asse dell'elemento."""
    s = (P @ n - z0) / (asse @ n)
    return P - s[:, None] * asse


def _allaga(t, semi, pol, asse, n, z0, B, vicini, regione, cavo) -> np.ndarray:
    """Le facce dell'elemento: quelle che si raggiungono restando nella sua impronta."""
    Q = _proietta_lungo(t.V, asse, n, z0) @ B.T
    h = t.V @ n - z0
    # Una bombatura può essere più larga poco sopra la base: le sue strisce curve
    # restano sue anche se sporgono un poco dall'impronta.
    # Uno sformo di un grado sposta l'uscita di un foro di qualche centesimo.
    ok = _dentro_o_vicino(Q, pol, RIUNITI) & ((h < STESSO) if cavo else (h > -STESSO))
    buone = ok[t.F].all(1) & (t.piano != regione)
    if not cavo:
        largo = _dentro_o_vicino(Q, pol, 0.08 * float(np.ptp(pol, axis=0).max())) & (h > -STESSO)
        buone |= largo[t.F].all(1) & ~t.piane[t.piano]
    visti = {int(f) for f in semi}
    fronte = list(visti)
    while fronte:
        f = fronte.pop()
        for g in vicini[f]:
            if g >= 0 and int(g) not in visti and buone[g]:
                visti.add(int(g))
                fronte.append(int(g))
    return np.array(sorted(visti))


def _dentro_o_vicino(Q, pol, tol) -> np.ndarray:
    lo, hi = pol.min(0) - tol, pol.max(0) + tol
    out = np.zeros(len(Q), bool)
    k = np.nonzero(((Q >= lo) & (Q <= hi)).all(1))[0]
    if len(k) == 0:
        return out
    q, R = Q[k], np.roll(pol, -1, axis=0)
    su = (pol[None, :, 1] > q[:, None, 1]) != (R[None, :, 1] > q[:, None, 1])
    dy = R[:, 1] - pol[:, 1]
    x = pol[None, :, 0] + (q[:, None, 1] - pol[None, :, 1]) * \
        ((R[:, 0] - pol[:, 0]) / np.where(dy == 0, 1.0, dy))[None]
    dentro = ((su & (q[:, None, 0] < x)).sum(1) % 2).astype(bool)
    e = R - pol
    s = np.clip(((q[:, None] - pol[None]) * e[None]).sum(2)
                / np.maximum((e * e).sum(1), 1e-300)[None], 0, 1)
    d = np.linalg.norm(q[:, None] - pol[None] - e[None] * s[:, :, None], axis=2).min(1)
    out[k] = dentro | (d <= tol)
    return out


def _fondi(t, facce, n, z0, piane) -> list[float]:
    """Le profondità delle facce piane parallele alla bocca, dalla meno alla più fonda."""
    out: list[float] = []
    for r in np.unique(t.piano[facce]):
        if int(r) in piane:
            f = facce[t.piano[facce] == r]
            if _normale(t, f) @ n > PARALLELO:
                out.append(abs(float((t.V[t.F[f]] @ n).mean()) - z0))
    out = sorted(v for v in out if v > STESSO)
    return [v for i, v in enumerate(out) if i == 0 or v - out[i - 1] > STESSO]


def _bordo_lontano(t, facce, giro, vicini, chiuse, a_bocca) -> np.ndarray:
    """I vertici dove l'elemento finisce senza essere la sua bocca né un altro elemento.

    Uno spigolo tutto sul piano della bocca (`a_bocca`) è bocca anche se il contorno
    lo scrive in un altro modo: un foro non sbocca da dove entra.
    """
    bocca = {(min(int(a), int(b)), max(int(a), int(b))) for a, b in zip(giro, np.roll(giro, -1))}
    dentro = np.zeros(len(t.F), bool)
    dentro[facce] = True
    out = set()
    for f in facce:
        for j in range(3):
            g = vicini[f, j]
            a, b = int(t.F[f, j]), int(t.F[f, (j + 1) % 3])
            if (g < 0 or not dentro[g]) and (chiuse[f, j] >= 0 or g < 0) \
                    and (min(a, b), max(a, b)) not in bocca and not (a_bocca[a] and a_bocca[b]):
                out |= {a, b}
    return np.array(sorted(out), int)


def _gradini(t, facce, n, z0, centro, piane, profondita):
    """I tronchi di un foro o perno tondo: (Ø iniziale, Ø finale, lunghezza)."""
    out = []
    for s in np.unique(t.superficie[facce]):
        f = np.array([x for x in facce[t.superficie[facce] == s] if int(t.piano[x]) not in piane])
        if len(f) == 0:
            continue
        P = t.V[np.unique(t.F[f])] - centro
        h = np.abs(P @ n)
        r = np.linalg.norm(P - (P @ n)[:, None] * n, axis=1)
        a, b = h < h.min() + STESSO, h > h.max() - STESSO
        if np.ptp(r[a]) > SCARTO_CILINDRO or np.ptp(r[b]) > SCARTO_CILINDRO:
            return []
        # Un tronco è un cono o un cilindro: il raggio cambia in proporzione. Un
        # bordo arrotondato no, e chiamarlo svasatura sarebbe falso.
        if np.ptp(h) > STESSO:
            attesi = r[a].mean() + (r[b].mean() - r[a].mean()) * (h - h.min()) / np.ptp(h)
            if np.abs(r - attesi).max() > SCARTO_CILINDRO:
                return []
        out.append((float(h.min()), 2 * float(r[a].mean()), 2 * float(r[b].mean()),
                    float(np.ptp(h))))
    out.sort()
    tronchi = [(a, b, l) for _, a, b, l in out]
    return tronchi if len(tronchi) > 1 or any(abs(a - b) > STESSO for a, b, _ in tronchi) else []


def _rifinisci_cupola(t, e, altri) -> None:
    """Forma e profilo della cupola, senza le pareti dei fori che la attraversano."""
    for x in altri:
        e.facce = np.setdiff1d(e.facce, x.facce)
    n, B = e.n, _base(e.n)
    z0 = float((e.bocche[0].anello @ n).mean())
    e.profilo, e.punti = _profilo_cupola(t, e.facce, n, z0, B, e.profondita)
    l, w = np.ptp(t.V[np.unique(t.F[e.facce])] @ B.T, axis=0)
    if e.forma["t"] == "cerchio":
        e.forma["d"] = float(max(l, w))
    else:
        e.forma.update(l=float(l), w=float(w), ang=0.0)


def _profilo_cupola(t, facce, n, z0, B, altezza):
    """Sferica se lo è; altrimenti per punti: le due larghezze a varie altezze.

    Una formula che «quasi» torna sarebbe un numero inventato. Le larghezze sono
    tagli della mesh, e descrivono la cupola solo se ogni taglio è un'ellisse
    sullo stesso centro: se non lo è, il profilo resta libero e si dichiara.
    """
    P = t.V[np.unique(t.F[facce])]
    s = fit_sphere(P)
    if s and np.abs(np.linalg.norm(P - s[0], axis=1) - s[1]).max() <= max(SCARTO_CILINDRO, 0.005 * s[1]):
        return f"sferica SR{s[1]:.2f}".replace(".", ","), []
    passo = next(p for p in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 1e9) if altezza / p <= 8)
    T, h = t.V[t.F[facce]], t.V[t.F[facce]] @ n - z0
    punti, centri = [], []
    for k in range(int(altezza / passo) + 1):
        quota = max(k * passo, 0.01)              # alla base si taglia appena sopra
        if altezza - quota < 0.15 * passo:
            break
        Q = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            taglia = (h[:, i] < quota) != (h[:, j] < quota)
            a, b = h[taglia, i], h[taglia, j]
            f = ((quota - a) / (b - a))[:, None]
            Q.append(T[taglia, i] + (T[taglia, j] - T[taglia, i]) * f)
        Q = np.vstack(Q) @ B.T
        e = fit_ellisse(Q) if len(Q) >= 12 else None
        if e is None or e["scarto"] > SCARTO_TAGLIO * max(1.0, float(np.ptp(Q, axis=0).max()) / 40):
            return "", []
        centri.append(e["c"])
        l, w = np.ptp(Q, axis=0)
        punti.append((k * passo, float(l), float(w)))
    if np.ptp(np.array(centri), axis=0).max() > 2 * SCARTO_TAGLIO:
        return "", []
    return "profilo per punti", punti + [(altezza, 0.0, 0.0)]


# --------------------------------------------------------------------- forme


def _centro(pol, forma) -> np.ndarray:
    return np.asarray(forma.pop("c")) if "c" in forma else (pol.min(0) + pol.max(0)) / 2


def _forma(pol: np.ndarray) -> dict:
    """La forma di un contorno chiuso, solo se tutto il contorno ci sta sopra."""
    prim = primitive(pol, True)
    tipi = [p["t"] for p in prim]
    if tipi == ["c"]:
        return {"t": "cerchio", "d": 2 * prim[0]["r"], "c": prim[0]["c"]}
    if tipi == ["e"]:
        a, b = prim[0]["semi"]
        return {"t": "ellisse", "l": 2 * a, "w": 2 * b, "ang": prim[0]["ang"], "c": prim[0]["c"]}
    Q = senza_allineati(pol, True)
    if len(Q) == 4:
        r = _rettangolo(Q)
        if r:
            return r
    rette = [p for p in prim if p["t"] == "l"]
    archi = [p for p in prim if p["t"] == "a"]
    if len(rette) == 2 and len(archi) == 2 and len(prim) == 4:
        r1, r2 = archi[0]["r"], archi[1]["r"]
        c1, c2 = np.array(archi[0]["c"]), np.array(archi[1]["c"])
        d = float(np.linalg.norm(c2 - c1))
        if abs(r1 - r2) < 0.01 and d > 0:
            v = (c2 - c1) / d
            ang = math.degrees(math.atan2(v[1], v[0])) % 180.0
            return {"t": "asola", "l": d + r1 + r2, "w": r1 + r2, "r": (r1 + r2) / 2,
                    "ang": _tondo(ang), "c": ((c1 + c2) / 2).tolist()}
    if len(rette) == 4 and len(archi) == 4 and len(prim) == 8 \
            and max(a["r"] for a in archi) - min(a["r"] for a in archi) < 0.01:
        l, w = np.ptp(pol, axis=0)
        if all(abs(p["a"][0] - p["b"][0]) < STESSO or abs(p["a"][1] - p["b"][1]) < STESSO
               for p in rette):
            return {"t": "rettangolo", "l": float(l), "w": float(w), "ang": 0.0,
                    "r": float(np.mean([a["r"] for a in archi]))}
    l, w = np.ptp(pol, axis=0)
    return {"t": "sagoma", "l": float(l), "w": float(w), "ang": 0.0}


def _tondo(ang: float) -> float:
    """Un angolo a meno di un centesimo di grado da 0 o 90 è 0 o 90."""
    for a in (0.0, 90.0, 180.0):
        if abs(ang - a) < 0.02:
            return a % 180.0
    return ang


def _rettangolo(Q) -> dict | None:
    e = np.roll(Q, -1, axis=0) - Q
    L = np.linalg.norm(e, axis=1)
    if L.min() < 1e-6 or abs(L[0] - L[2]) > STESSO or abs(L[1] - L[3]) > STESSO:
        return None
    if abs(e[0] @ e[1]) / L.max() > STESSO:
        return None
    ang = _tondo(math.degrees(math.atan2(e[0][1], e[0][0])) % 180.0)
    l, w = (L[0] + L[2]) / 2, (L[1] + L[3]) / 2
    if ang == 90.0:
        l, w, ang = w, l, 0.0
    return {"t": "rettangolo", "l": float(l), "w": float(w), "ang": ang,
            "c": Q.mean(0).tolist()}


# ------------------------------------------------------------------- livelli


def _livelli(t, anelli, piane, elementi) -> tuple[list[Livello], int]:
    """Le coordinate degli spigoli diritti che nessun elemento definisce già."""
    di_elemento = _impronte(t, elementi)
    raccolti: list[tuple[int, float, np.ndarray, np.ndarray]] = []
    visti: set[tuple] = set()
    vivi = {(int(a), int(b)) for a, b in t.spigoli[t.classe >= VIVO]}
    for r, giri in anelli.items():
        n = _normale(t, np.nonzero(t.piano == r)[0])
        B = _base(n)
        k = int(np.abs(n).argmax())
        if abs(n[k]) > PARALLELO and not any(r in f for f in di_elemento.regioni):
            # Una faccia tonda non ha spigoli diritti, ma sta a una quota.
            P3 = t.V[giri[0]]
            raccolti.append((k, float(P3[:, k].mean()), P3[0], P3[len(P3) // 2]))
        for g in [g for g in giri if g is giri[0] or di_elemento.sagoma(r, t.V[g])]:
            P3 = t.V[g]
            vivo = np.array([(min(int(a), int(b)), max(int(a), int(b))) in vivi
                             for a, b in zip(g, np.roll(g, -1))])
            for p in primitive(P3 @ B.T, True):
                if p["t"] != "l":
                    continue
                # Si torna ai vertici veri: proiettare sul piano medio sposterebbe
                # la coordinata di qualche micron.
                a, b = (P3[int(np.linalg.norm(P3 @ B.T - np.array(q), axis=1).argmin())]
                        for q in (p["a"], p["b"]))
                chiave = tuple(sorted((tuple(a), tuple(b))))
                if chiave in visti or di_elemento(r, a, b) or not _e_vivo(P3, vivo, a, b):
                    continue
                visti.add(chiave)
                d = np.abs(b - a)
                lungo = d.max()
                for k in range(3):
                    if d[k] <= STESSO and di_elemento.profondita(r, k, a):
                        continue
                    if d[k] <= max(STESSO, 1e-4 * lungo):
                        raccolti.append((k, float((a[k] + b[k]) / 2), a, b))
                    elif (np.delete(d, k).max() > STESSO):
                        raccolti += [(k, float(a[k]), a, b), (k, float(b[k]), a, b)]
    out: list[Livello] = []
    minuti = 0
    for k in range(3):
        valori = sorted((x for x in raccolti if x[0] == k), key=lambda x: x[1])
        fini: list[tuple[float, float, list]] = []      # (valore, lunghezza, spigoli)
        gruppo: list = []
        for x in valori + [None]:
            if gruppo and (x is None or x[1] - gruppo[-1][1] > STESSO):
                # Il valore è quello degli spigoli più lunghi: un frammento di
                # booleano non sposta la quota della faccia.
                pesi = [float(np.linalg.norm(b - a)) for _, _, a, b in gruppo]
                val = float(np.average([v for _, v, _, _ in gruppo], weights=pesi))
                fini.append((val, sum(pesi), [(a, b) for _, _, a, b in gruppo]))
                gruppo = []
            if x is not None:
                gruppo.append(x)
        # Dal più lungo: ognuno assorbe i vicini entro RIUNITI, e mai a catena.
        estremi = {float(t.basso[k]), float(t.alto[k])}
        fini.sort(key=lambda f: (-(min(abs(f[0] - e) for e in estremi) < STESSO), -f[1]))
        scelti: list[Livello] = []
        for val, _, segmenti in fini:
            vicino = next((l for l in scelti if abs(l.valore - val) <= RIUNITI), None)
            if vicino:
                vicino.segmenti += segmenti
                vicino.scarto = max(vicino.scarto, abs(vicino.valore - val))
            elif max(np.linalg.norm(b - a) for a, b in segmenti) < DETTAGLIO \
                    and min(abs(val - e) for e in estremi) > STESSO:
                minuti += 1
            else:
                scelti.append(Livello(k, val, list(segmenti)))
        # L'ingombro si quota sempre, anche se l'estremo è il colmo di una curva.
        for e in (float(t.basso[k]), float(t.alto[k])):
            if all(abs(l.valore - e) > STESSO for l in scelti):
                scelti.append(Livello(k, e, []))
        out += sorted(scelti, key=lambda l: l.valore)
    return out, minuti


def _e_vivo(P3, vivo, a, b) -> bool:
    """Lo spigolo è una linea del pezzo, e non il confine tangente di un raccordo."""
    v = b - a
    L = float(np.linalg.norm(v))
    R = np.roll(P3, -1, axis=0)
    medi = (P3 + R) / 2
    s = (medi - a) @ v / L
    sopra = (np.linalg.norm(medi - a - s[:, None] * v / L, axis=1) < 5e-3) & (s > 0) & (s < L)
    lunghi = np.linalg.norm(R - P3, axis=1)
    return bool(lunghi[sopra & vivo].sum() > 0.5 * lunghi[sopra].sum())


def _impronte(t, elementi):
    """Dice se uno spigolo sta sull'impronta di un elemento: è quotato in tabella."""
    dati = []
    for e in elementi:
        b = e.bocche[0]
        asse = e.asse if e.asse is not None else b.n
        dati.append((e, b, asse, _base(b.n), float((b.anello @ b.n).mean()),
                     {int(r) for r in np.unique(t.piano[e.facce])}))

    def dentro(regione, a, b_) -> bool:
        for e, b, asse, B, z0, regioni in dati:
            if regione not in regioni:
                continue
            if e.tipo == "cupola":
                return True
            if e.forma["t"] == "sagoma":
                continue
            Q = _proietta_lungo(np.stack([a, b_, (a + b_) / 2]), asse, b.n, z0) @ B.T
            pol = b.anello @ B.T
            R = np.roll(pol, -1, axis=0)
            v = R - pol
            s = np.clip(((Q[:, None] - pol[None]) * v[None]).sum(2)
                        / np.maximum((v * v).sum(1), 1e-300)[None], 0, 1)
            if (np.linalg.norm(Q[:, None] - pol[None] - v[None] * s[:, :, None], axis=2)
                    .min(1) < 0.02).all():
                return True
        return False
    def sagoma(regione, P) -> bool:
        """L'anello è la bocca di una sagoma qualsiasi: l'ingombro non la definisce."""
        return any(e.forma["t"] == "sagoma" and e.tipo != "cupola" and len(P) == len(b.anello)
                   and np.allclose(P, b.anello) for e in elementi for b in e.bocche)

    def profondita(regione, k, p) -> bool:
        """La coordinata è la bocca o il fondo di un elemento: è già una profondità."""
        for e, b, _, _, z0, regioni in dati:
            if regione in regioni and abs(b.n[k]) > PARALLELO:
                h = abs(float(p @ b.n) - z0)
                if any(abs(h - q) < STESSO for q in [0.0, e.profondita, *e.fondi]):
                    return True
        return False

    dentro.profondita = profondita
    dentro.regioni = [d[-1] for d in dati]
    dentro.sagoma = sagoma
    return dentro


def _curve(t, piane, elementi) -> list[Curva]:
    curva = np.array([int(r) not in piane for r in t.piano])
    for e in elementi:
        curva[e.facce] = False
    out = []
    for s in np.unique(t.superficie[curva]) if curva.any() else ():
        f = np.nonzero(curva & (t.superficie == s))[0]
        if _ripresa(t, f, elementi):
            continue
        area = float(t.A[f].sum())
        if area < 1e-3:
            continue
        P = t.V[np.unique(t.F[f])]
        c = Curva(f, P, area)
        sfera = fit_sphere(P)
        if sfera and len(P) > 12 and np.abs(
                np.linalg.norm(P - sfera[0], axis=1) - sfera[1]).max() < SCARTO_CILINDRO:
            c.sfera = (sfera[0], sfera[1])
        out.append(c)
    return out


def _ripresa(t, facce, elementi) -> bool:
    """La superficie è la continuazione di un foro oltre un vuoto: stesso asse, stessa
    impronta. Il foro è già quotato, e queste facce sono sue."""
    P = t.V[np.unique(t.F[facce])]
    for e in elementi:
        if e.tipo == "cupola":
            continue
        b = e.bocche[0]
        B, z0 = _base(b.n), float((b.anello @ b.n).mean())
        pol = b.anello @ B.T
        Q = _proietta_lungo(P, e.asse if e.asse is not None else b.n, b.n, z0) @ B.T
        R = np.roll(pol, -1, axis=0)
        v = R - pol
        s = np.clip(((Q[:, None] - pol[None]) * v[None]).sum(2)
                    / np.maximum((v * v).sum(1), 1e-300)[None], 0, 1)
        if (np.linalg.norm(Q[:, None] - pol[None] - v[None] * s[:, :, None], axis=2)
                .min(1) < 0.03).all():
            e.facce = np.union1d(e.facce, facce)
            return True
    return False
