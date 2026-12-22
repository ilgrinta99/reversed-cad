"""Viste e sezioni della mesh vera, con rimozione esatta delle linee nascoste.

La tavola deve mostrare il pezzo, non una sua ricostruzione. Qui si proiettano gli
spigoli vivi della mesh e i contorni apparenti delle superfici curve, e di ogni
segmento si calcola **analiticamente** quale tratto è coperto da quale triangolo:
niente campionamento, niente risoluzione di un'immagine, niente FreeCAD.

Lo stesso JSON di primitive che usciva dall'HLR di TechDraw entra nel compositore
(`quotatura.py`): `l` segmento, `a` arco, `c` cerchio, `e` ellisse, `p` polilinea.
"""

from __future__ import annotations

import math

import numpy as np

from core.mesh.curve2d import primitive, punti_ellisse
from core.mesh.topologia import BORDO, DOLCE, PIATTO, VIVO, Topologia

#: (u = destra sul foglio, w = alto). L'osservatore sta in u × w.
DIREZIONI = {
    "fronte": ((1, 0, 0), (0, 0, 1)),        # osservatore in -Y
    "retro": ((-1, 0, 0), (0, 0, 1)),        # +Y
    "destra": ((0, 1, 0), (0, 0, 1)),        # +X
    "sinistra": ((0, -1, 0), (0, 0, 1)),     # -X
    "alto": ((1, 0, 0), (0, 1, 0)),          # +Z
    "basso": ((1, 0, 0), (0, -1, 0)),        # -Z
    "iso": ((1, 1, 0), (-1, 1, 2)),
}

#: Quanto un triangolo deve stare davanti a un segmento per coprirlo. Più della
#: risoluzione del file: due corpi appoggiati si compenetrano di qualche micron.
EPS_Z = 5e-3
#: Due linee più vicine di così, sul modello, sono la stessa linea.
EPS_LINEA = 4e-3
#: Tratti più corti di così sono giunzioni numeriche, non geometria.
TRATTO_MINIMO = 1e-2
#: Distanza a cui si guarda di qua e di là di una linea per sapere se è un gradino.
LATO = 2e-2

BLOCCO = 192


def riferimento(u, w) -> np.ndarray:
    """Righe: destra, alto, verso l'osservatore."""
    u, w = np.asarray(u, float), np.asarray(w, float)
    u, w = u / np.linalg.norm(u), w / np.linalg.norm(w)
    return np.stack([u, w, np.cross(u, w)])


class _Coperture:
    """I triangoli rivolti all'osservatore, pronti a rispondere «cosa c'è davanti?»."""

    def __init__(self, T: np.ndarray, bordo: np.ndarray):
        P = T[:, :, :2]
        e = np.roll(P, -1, axis=1) - P
        area = e[:, 0, 0] * e[:, 1, 1] - e[:, 0, 1] * e[:, 1, 0]
        buoni = area > 1e-9
        T, P, e, bordo, area = T[buoni], P[buoni], e[buoni], bordo[buoni], area[buoni]
        self.P = P
        self.len = np.maximum(np.linalg.norm(e, axis=2), 1e-12)
        self.e = e / self.len[:, :, None]
        # Verso l'interno di una superficie il triangolo confina con un altro che
        # copre: lì il margine è negativo, o una linea nascosta che corre lungo
        # lo spigolo comune risulterebbe visibile fra i due.
        self.margine = np.where(bordo, 1e-4, -1e-8)
        a = T[:, 1] - T[:, 0]
        b = T[:, 2] - T[:, 0]
        n = np.cross(a, b)
        self.n = n / np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]
        self.kx = -n[:, 0] / n[:, 2]
        self.ky = -n[:, 1] / n[:, 2]
        self.k0 = T[:, 0, 2] - self.kx * T[:, 0, 0] - self.ky * T[:, 0, 1]
        self.lo, self.hi = P.min(1), P.max(1)

    def occlusi(self, A: np.ndarray, B: np.ndarray) -> list[list[tuple[float, float]]]:
        """Per ogni segmento 3D (in vista) gli intervalli di parametro coperti."""
        out: list[list[tuple[float, float]]] = [[] for _ in A]
        if len(self.P) == 0:
            return out
        for k in range(0, len(A), BLOCCO):
            a, b = A[k:k + BLOCCO], B[k:k + BLOCCO]
            lo = np.minimum(a, b)[:, None, :2]
            hi = np.maximum(a, b)[:, None, :2]
            s, t = np.nonzero(((lo <= self.hi[None]) & (hi >= self.lo[None])).all(2))
            if len(s) == 0:
                continue
            a, b = a[s], b[s]
            t0, t1 = np.zeros(len(s)), np.ones(len(s))
            for j in range(3):
                e, p, m = self.e[t, j], self.P[t, j], self.margine[t, j]
                _restringi(e[:, 0] * (a[:, 1] - p[:, 1]) - e[:, 1] * (a[:, 0] - p[:, 0]) - m,
                           e[:, 0] * (b[:, 1] - p[:, 1]) - e[:, 1] * (b[:, 0] - p[:, 0]) - m,
                           t0, t1)
            _restringi(self._z(t, a) - a[:, 2] - EPS_Z, self._z(t, b) - b[:, 2] - EPS_Z, t0, t1)
            ok = t1 - t0 > 1e-9
            for i, x, y in zip(s[ok], t0[ok], t1[ok]):
                out[k + i].append((float(x), float(y)))
        return out

    def _z(self, t, p):
        return self.kx[t] * p[:, 0] + self.ky[t] * p[:, 1] + self.k0[t]

    def prima(self, Q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Il triangolo più vicino all'osservatore sopra ogni punto 2D, e la sua quota."""
        chi, z = np.full(len(Q), -1), np.full(len(Q), -np.inf)
        for k in range(0, len(Q), BLOCCO):
            q = Q[k:k + BLOCCO]
            s, t = np.nonzero(((q[:, None] <= self.hi[None]) & (q[:, None] >= self.lo[None])).all(2))
            if len(s) == 0:
                continue
            p = q[s]
            g = self.e[t][:, :, 0] * (p[:, None, 1] - self.P[t][:, :, 1]) \
                - self.e[t][:, :, 1] * (p[:, None, 0] - self.P[t][:, :, 0])
            dentro = (g >= -1e-6).all(1)
            s, t, p = s[dentro], t[dentro], p[dentro]
            zz = self._z(t, p)
            ordine = np.argsort(zz)
            z[k + s[ordine]] = zz[ordine]
            chi[k + s[ordine]] = t[ordine]
        return chi, z


def _restringi(q0, q1, t0, t1) -> None:
    """Interseca [t0, t1] con {t : q0 + (q1-q0) t >= 0}, in posto."""
    d = q1 - q0
    entra = (q0 < 0) & (q1 >= 0)
    esce = (q0 >= 0) & (q1 < 0)
    t0[entra] = np.maximum(t0[entra], -q0[entra] / d[entra])
    t1[esce] = np.minimum(t1[esce], -q0[esce] / d[esce])
    t1[(q0 < 0) & (q1 < 0)] = -1.0


def _complemento(coperti, lunghezza) -> tuple[list, list]:
    """(visibili, nascosti) come intervalli, senza i tratti sotto il minimo."""
    minimo = TRATTO_MINIMO / max(lunghezza, 1e-12)
    uniti: list[list[float]] = []
    for a, b in sorted(coperti):
        if uniti and a <= uniti[-1][1] + minimo:
            uniti[-1][1] = max(uniti[-1][1], b)
        else:
            uniti.append([a, b])
    uniti = [[0.0 if a < minimo else a, 1.0 if b > 1 - minimo else b]
             for a, b in uniti if b - a > min(minimo, 0.5)]
    vis, t = [], 0.0
    for a, b in uniti:
        if a - t > 0:
            vis.append((t, a))
        t = b
    if t < 1.0:
        vis.append((t, 1.0))
    return vis, [tuple(x) for x in uniti]


# ------------------------------------------------------------------ proiezione


def proietta(t: Topologia, u, w, *, nascosti: bool = True) -> dict:
    """La vista del pezzo intero."""
    return Ripresa(t, u, w).disegno(nascosti=nascosti)


def seziona(t: Topologia, u, w, piano: float) -> dict:
    """La vista di quel che resta tolto tutto ciò che sta davanti al piano."""
    return Ripresa(t, u, w, piano).disegno()


class Ripresa:
    """Un pezzo guardato da una direzione, intero o tagliato da un piano.

    `piano` è la quota `n · p`, con `n` verso l'osservatore. Se cade su un vertice
    si sposta di qualche decina di nanometri: in posizione generica ogni triangolo
    tagliato dà esattamente un segmento e i contorni si chiudono sempre.
    """

    def __init__(self, t: Topologia, u, w, piano: float | None = None):
        self.t, self.M = t, riferimento(u, w)
        self.Q = t.V @ self.M.T
        self.davanti = t.N @ self.M[2] > 1e-6
        # Chi copre: i triangoli rivolti all'osservatore (tutti, se la mesh è aperta).
        F, bordo = _coprenti(t, self.Q, self.davanti)
        self.contorni: list[list[np.ndarray]] = []
        if piano is not None:
            z = np.unique(self.Q[:, 2])
            for passo in range(200):
                prova = piano - passo * 3.7e-5
                if len(z) == 0 or np.abs(z - prova).min() > 1e-5:
                    piano = prova
                    break
            F, bordo = _taglia_triangoli(F, bordo, piano)
            self.contorni = _contorni(t, self.Q, piano)
        self.piano = piano
        self.cop = _Coperture(F, bordo)

    def vede(self, bocca) -> bool:
        """La faccia attorno alla bocca di un elemento è in vista, almeno per un terzo.

        Non tutt'intorno: una colonnina davanti a una tasca ne copre un lato, e la
        tasca si riconosce lo stesso. Le sue misure stanno in tabella.
        """
        if bocca.n @ self.M[2] < 0.3:
            return False
        P = bocca.anello
        d = np.roll(P, -1, axis=0) - P
        lung = np.linalg.norm(d, axis=1)
        fuori = np.cross(bocca.n, d / np.maximum(lung, 1e-12)[:, None])
        q = (P + d / 2 + 0.05 * fuori) @ self.M.T
        if self.piano is not None and (q[:, 2] > self.piano).any():
            return False
        _, z = self.cop.prima(q[:, :2])
        ok = np.abs(z - q[:, 2]) < 0.05
        for corpo in self.contorni:
            ok &= ~dentro(q[:, :2], corpo)
        return bool(lung[ok].sum() > 0.35 * lung.sum())

    def disegno(self, nascosti: bool = True) -> dict:
        t, Q, piano, contorni, cop = self.t, self.Q, self.piano, self.contorni, self.cop
        davanti = self.davanti
        # Le linee candidate: spigoli vivi, bordi aperti, contorni apparenti. Questi
        # ultimi anche fra facce quasi complanari: su una cupola il colmo è fatto di
        # quelle, e il profilo ci passa. Su una parete piana i due versi coincidono.
        f1, f2 = t.facce_spigolo[:, 0], t.facce_spigolo[:, 1]
        apparente = ((t.classe == DOLCE) | (t.classe == PIATTO)) & (davanti[f1] != davanti[f2])
        linee = (t.classe == VIVO) | (t.classe == BORDO) | apparente
        A, B = Q[t.spigoli[linee, 0]], Q[t.spigoli[linee, 1]]
        if piano is not None:
            A, B = _taglia_segmenti(A, B, piano)
        lungo = np.linalg.norm(B[:, :2] - A[:, :2], axis=1)
        A, B, lungo = A[lungo > 1e-6], B[lungo > 1e-6], lungo[lungo > 1e-6]
        coperti = cop.occlusi(A, B)
        if piano is not None:
            for i, extra in enumerate(_dietro_il_taglio(A, B, contorni, piano)):
                coperti[i] += extra

        vis, nas = [], []
        for a, b, l, c in zip(A, B, lungo, coperti):
            v, n = _complemento(c, l)
            vis += [(a + (b - a) * x, a + (b - a) * y) for x, y in v]
            nas += [(a + (b - a) * x, a + (b - a) * y) for x, y in n]
        visibili = _senza_giunte(vis, cop, contorni)
        if contorni:
            visibili = np.vstack([_segmenti_di_taglio(contorni), visibili])
        visibili = _unici(visibili)
        fuori = {
            "visibili": _senza_briciole(_in_primitive(visibili)),
            "nascosti": [],
            "sezione": [p.tolist() for corpo in contorni for p in corpo],
            "sezione_corpi": [[p.tolist() for p in corpo] for corpo in contorni],
        }
        # L'ingombro si prende dai punti della mesh, non dalle curve che li spiegano.
        tutte = visibili
        if nascosti and nas and piano is None:
            n2 = np.array([[a[0], a[1], b[0], b[1]] for a, b in nas])
            n2 = _unici(_sottrai(n2, visibili))
            fuori["nascosti"] = _in_primitive(n2)
            tutte = np.vstack([visibili, n2])
        P = tutte.reshape(-1, 2)
        fuori["bbox"] = [float(v) for v in (*P.min(0), *P.max(0))] if len(P) else [0.0] * 4
        return fuori


def _senza_briciole(primitive: list[dict], corta: float = 0.3) -> list[dict]:
    """Toglie i trattini di decimi che non chiudono niente.

    Dove una cupola è quasi piatta il contorno apparente si accende su un triangolo
    e si spegne subito: resta un puntino che sul foglio sembra un difetto di stampa.
    Un dettaglio vero, per piccolo che sia, si chiude su sé stesso o tocca altre linee.
    """
    P = [punti_primitiva(p) for p in primitive]
    corte = [i for i, q in enumerate(P) if primitive[i]["t"] != "c"
             and np.ptp(q, axis=0).max() < corta]
    if not corte:
        return primitive
    S = np.vstack([np.hstack([q[:-1], q[1:]]) for q in P])
    di = np.concatenate([np.full(len(q) - 1, i) for i, q in enumerate(P)])
    # Pezzetti attaccati fra loro si giudicano insieme: un arco minuto è una catena
    # di pezzetti, e consumarla da un capo la cancellerebbe tutta.
    tocca = {}
    for i in corte:
        capi = [_distanze_da_segmenti(e, S) < 0.05 for e in (P[i][0], P[i][-1])]
        tocca[i] = set(di[capi[0] | capi[1]].tolist()) - {i}
    via, visti = set(), set()
    for i in corte:
        if i in visti:
            continue
        gruppo, fronte = {i}, [i]
        while fronte:
            for g in tocca[fronte.pop()]:
                if g in tocca and g not in gruppo:
                    gruppo.add(g)
                    fronte.append(g)
        visti |= gruppo
        insieme = np.vstack([P[g] for g in sorted(gruppo)])
        lungo = np.ptp(insieme, axis=0).max()
        solo = all(tocca[g] <= gruppo for g in gruppo)
        chiuso = lungo > 0.05 and np.linalg.norm(insieme[0] - insieme[-1]) < 0.05
        if solo and lungo < corta and not chiuso:
            via |= gruppo
    return [p for i, p in enumerate(primitive) if i not in via]


def _distanze_da_segmenti(p, S) -> np.ndarray:
    v = S[:, 2:] - S[:, :2]
    s = np.clip(((p - S[:, :2]) * v).sum(1) / np.maximum((v * v).sum(1), 1e-300), 0, 1)
    return np.linalg.norm(p - S[:, :2] - v * s[:, None], axis=1)


def _coprenti(t: Topologia, Q, davanti):
    vicino = np.full((len(t.F), 3), -1)
    for lato, altro in ((0, 1), (1, 0)):
        f, g = t.facce_spigolo[:, lato], t.facce_spigolo[:, altro]
        ok = f >= 0
        for j in range(3):
            a, b = t.F[f, j], t.F[f, (j + 1) % 3]
            qui = ok & (np.minimum(a, b) == t.spigoli[:, 0]) & (np.maximum(a, b) == t.spigoli[:, 1])
            vicino[f[qui], j] = g[qui]
    confina = (vicino >= 0) & davanti[vicino]
    scelte = davanti if t.chiusa else np.abs(t.N[:, 0]) >= 0
    T = Q[t.F[scelte]]
    bordo = ~confina[scelte]
    if not t.chiusa:
        # Facce voltate: si riorientano, perché su una mesh aperta copre anche il retro.
        dietro = ~davanti[scelte]
        T[dietro] = T[dietro][:, ::-1]
        bordo[:] = False
    return T, bordo


# ---------------------------------------------------------------------- taglio


def _taglia_segmenti(A, B, d):
    za, zb = A[:, 2] - d, B[:, 2] - d
    tieni = (za < 0) | (zb < 0)
    A, B, za, zb = A[tieni].copy(), B[tieni].copy(), za[tieni], zb[tieni]
    for P, R, zp, zr in ((A, B, za, zb), (B, A, zb, za)):
        su = zp > 0
        P[su] += (R[su] - P[su]) * (zp[su] / (zp[su] - zr[su]))[:, None]
    return A, B


def _taglia_triangoli(T, bordo, d):
    z = T[:, :, 2] - d
    sotto = (z < 0).sum(1)
    interi = sotto == 3
    fuori, orli = [T[interi]], [bordo[interi]]
    for quanti in (1, 2):
        k = np.nonzero(sotto == quanti)[0]
        if len(k) == 0:
            continue
        # Si ruota il triangolo perché il vertice solo (dentro o fuori) sia il primo.
        solo = (z[k] < 0) if quanti == 1 else (z[k] >= 0)
        r = solo.argmax(1)
        idx = (r[:, None] + np.arange(3)) % 3
        P = np.take_along_axis(T[k], idx[:, :, None], 1)
        o = np.take_along_axis(bordo[k], idx, 1)
        zz = np.take_along_axis(z[k], idx, 1)
        s1 = P[:, 0] + (P[:, 1] - P[:, 0]) * (zz[:, 0] / (zz[:, 0] - zz[:, 1]))[:, None]
        s2 = P[:, 0] + (P[:, 2] - P[:, 0]) * (zz[:, 0] / (zz[:, 0] - zz[:, 2]))[:, None]
        si, no = np.ones(len(k), bool), np.zeros(len(k), bool)
        if quanti == 1:
            fuori.append(np.stack([P[:, 0], s1, s2], 1))
            orli.append(np.stack([o[:, 0], si, o[:, 2]], 1))
        else:
            fuori += [np.stack([s1, P[:, 1], P[:, 2]], 1), np.stack([s1, P[:, 2], s2], 1)]
            orli += [np.stack([o[:, 0], o[:, 1], no], 1), np.stack([no, o[:, 2], si], 1)]
    return np.concatenate(fuori), np.concatenate(orli)


def _contorni(t: Topologia, Q, d) -> list[list[np.ndarray]]:
    """Gli anelli del taglio, raggruppati per corpo.

    Si concatenano per *spigolo* della mesh, non per vicinanza: ogni spigolo
    tagliato sta in due triangoli e basta, quindi l'anello è esatto.
    """
    z = Q[:, 2] - d
    a, b = t.spigoli[:, 0], t.spigoli[:, 1]
    taglia = np.nonzero((z[a] < 0) != (z[b] < 0))[0]
    if len(taglia) == 0:
        return []
    s = z[a[taglia]] / (z[a[taglia]] - z[b[taglia]])
    punti = {int(e): Q[a[e], :2] + (Q[b[e], :2] - Q[a[e], :2]) * k for e, k in zip(taglia, s)}
    per_faccia: dict[int, list[int]] = {}
    for e in taglia:
        for f in t.facce_spigolo[e]:
            if f >= 0:
                per_faccia.setdefault(int(f), []).append(int(e))
    passi: dict[int, list[tuple[int, int]]] = {}
    for f, lati in per_faccia.items():
        if len(lati) == 2:
            passi.setdefault(lati[0], []).append((lati[1], f))
            passi.setdefault(lati[1], []).append((lati[0], f))
    visti: set[int] = set()
    corpi: dict[int, list[np.ndarray]] = {}
    for inizio in passi:
        if inizio in visti:
            continue
        anello, corrente = [inizio], inizio
        visti.add(inizio)
        while True:
            dopo = [e for e, _ in passi[corrente] if e not in visti]
            if not dopo:
                break
            corrente = dopo[0]
            visti.add(corrente)
            anello.append(corrente)
        if len(anello) > 2:
            P = np.array([punti[e] for e in anello])
            tieni = np.linalg.norm(P - np.roll(P, 1, axis=0), axis=1) > 1e-7
            corpi.setdefault(int(t.corpo[passi[inizio][0][1]]), []).append(P[tieni])
    return [corpi[k] for k in sorted(corpi)]


def dentro(Q: np.ndarray, anelli: list[np.ndarray]) -> np.ndarray:
    """Punti interni agli anelli, regola pari-dispari."""
    out = np.zeros(len(Q), bool)
    for P in anelli:
        R = np.roll(P, -1, axis=0)
        su = (P[None, :, 1] > Q[:, None, 1]) != (R[None, :, 1] > Q[:, None, 1])
        dy = R[:, 1] - P[:, 1]
        x = P[None, :, 0] + (Q[:, None, 1] - P[None, :, 1]) * \
            ((R[:, 0] - P[:, 0]) / np.where(dy == 0, 1.0, dy))[None]
        out ^= ((su & (Q[:, None, 0] < x)).sum(1) % 2).astype(bool)
    return out


def _dietro_il_taglio(A, B, contorni, d):
    """Il materiale sezionato è pieno: copre tutto quello che gli sta dietro."""
    out: list[list[tuple[float, float]]] = [[] for _ in A]
    if not contorni or len(A) == 0:
        return out
    dietro = np.nonzero(np.minimum(A[:, 2], B[:, 2]) < d - EPS_Z)[0]
    for corpo in contorni:
        P = np.vstack(corpo)
        R = np.vstack([np.roll(p, -1, axis=0) for p in corpo])
        E = R - P
        for i in dietro:
            a, v = A[i, :2], B[i, :2] - A[i, :2]
            den = v[0] * E[:, 1] - v[1] * E[:, 0]
            ok = np.abs(den) > 1e-12
            m = P[ok] - a
            s = (m[:, 0] * E[ok, 1] - m[:, 1] * E[ok, 0]) / den[ok]
            r = (m[:, 0] * v[1] - m[:, 1] * v[0]) / den[ok]
            ts = np.unique(np.r_[0.0, s[(r >= -1e-9) & (r <= 1 + 1e-9) & (s > 0) & (s < 1)], 1.0])
            medi = (ts[:-1] + ts[1:]) / 2
            q = a + v * medi[:, None]
            zz = A[i, 2] + (B[i, 2] - A[i, 2]) * medi
            for x, y, c in zip(ts[:-1], ts[1:], dentro(q, corpo) & (zz < d - EPS_Z)):
                if c:
                    out[i].append((float(x), float(y)))
    return out


def _segmenti_di_taglio(contorni) -> np.ndarray:
    """I lati del taglio, senza le giunte fra corpi appoggiati."""
    S = np.vstack([np.hstack([p, np.roll(p, -1, axis=0)]) for corpo in contorni for p in corpo])
    if len(contorni) == 1:
        return S
    lati = _di_fianco(S)
    pieno = [np.any([dentro(q, corpo) for corpo in contorni], axis=0) for q in lati]
    return S[~(pieno[0] & pieno[1])]


# --------------------------------------------------------------------- pulizia


def _di_fianco(S: np.ndarray, t: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    v = S[:, 2:] - S[:, :2]
    n = np.c_[-v[:, 1], v[:, 0]] / np.maximum(np.linalg.norm(v, axis=1), 1e-12)[:, None]
    m = S[:, :2] + v * t
    return m + n * LATO, m - n * LATO


def _senza_giunte(vis, cop: _Coperture, contorni) -> np.ndarray:
    """Toglie le linee che non separano niente.

    Dove due corpi sono a filo la mesh ha uno spigolo vero e il pezzo una faccia
    sola. Si guarda di qua e di là della linea: stesso piano, nessuna linea.
    """
    if not vis:
        return np.zeros((0, 4))
    S = np.array([[a[0], a[1], b[0], b[1]] for a, b in vis])
    giunta = np.ones(len(S), bool)
    lati = _di_fianco(S, 0.5), _di_fianco(S, 0.23), _di_fianco(S, 0.79)
    for tutti1, tutti2 in lati:
        # Quasi nessuna linea è una giunta: dal secondo giro si guardano solo le altre.
        resta = np.nonzero(giunta)[0]
        if len(resta) == 0:
            break
        q1, q2 = tutti1[resta], tutti2[resta]
        (c1, z1), (c2, z2) = cop.prima(q1), cop.prima(q2)
        colpiti = (c1 >= 0) & (c2 >= 0)
        uguale = np.zeros(len(resta), bool)
        k = np.nonzero(colpiti)[0]
        if len(k):
            n1, n2 = cop.n[c1[k]], cop.n[c2[k]]
            parallele = (n1 * n2).sum(1) > math.cos(math.radians(0.5))
            # La quota del secondo, letta sul piano del primo: stesso piano o gradino.
            attesa = cop._z(c1[k], np.c_[q2[k], np.zeros(len(k))])
            uguale[k] = parallele & (np.abs(attesa - z2[k]) < EPS_Z)
        if contorni:
            for corpo in contorni:
                uguale &= ~(dentro(q1, corpo) | dentro(q2, corpo))
        giunta[resta] = uguale
    return S[~giunta]


def _sottrai(S: np.ndarray, C: np.ndarray, precedenti: bool = False) -> np.ndarray:
    """Toglie dai segmenti S i tratti già percorsi da quelli di C.

    Con `precedenti`, C è S stesso e ognuno si confronta solo con chi lo precede.
    """
    if len(S) == 0 or len(C) == 0:
        return S
    lo = np.minimum(C[:, :2], C[:, 2:]) - EPS_LINEA
    hi = np.maximum(C[:, :2], C[:, 2:]) + EPS_LINEA
    out = []
    for i, s in enumerate(S):
        fine = i if precedenti else len(C)
        a, b = s[:2], s[2:]
        L = float(np.hypot(*(b - a)))
        if L < 1e-9:
            continue
        v = (b - a) / L
        vicini = np.nonzero((lo[:fine] <= np.maximum(a, b)).all(1)
                            & (hi[:fine] >= np.minimum(a, b)).all(1))[0]
        coperti = []
        if len(vicini):
            p, q = C[vicini, :2] - a, C[vicini, 2:] - a
            dp, dq = v[0] * p[:, 1] - v[1] * p[:, 0], v[0] * q[:, 1] - v[1] * q[:, 0]
            su = (np.abs(dp) < EPS_LINEA) & (np.abs(dq) < EPS_LINEA)
            t1, t2 = p[su] @ v, q[su] @ v
            for x, y in zip(np.minimum(t1, t2), np.maximum(t1, t2)):
                x, y = max(0.0, x), min(L, y)
                if y - x > 1e-6:
                    coperti.append((x / L, y / L))
        vis, _ = _complemento(coperti, L)
        # Un residuo più corto del minimo è l'arrotondamento dei due estremi.
        out += [np.r_[a + (b - a) * x, a + (b - a) * y] for x, y in vis
                if not coperti or (y - x) * L > TRATTO_MINIMO]
    return np.array(out) if out else np.zeros((0, 4))


def _unici(S: np.ndarray) -> np.ndarray:
    if len(S) == 0:
        return S
    L = np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1])
    S = S[np.argsort(-L, kind="stable")]
    return _sottrai(S, S, precedenti=True)


# --------------------------------------------------------- segmenti -> primitive


def _in_primitive(S: np.ndarray) -> list[dict]:
    return [p for catena, chiusa in _catene(S) for p in primitive(catena, chiusa)]


def _catene(S: np.ndarray) -> list[tuple[np.ndarray, bool]]:
    """Unisce i segmenti che proseguono l'uno nell'altro senza spigolo.

    Serve al disegno (un tratteggio su cento segmentini esce continuo) e alle
    quote: un arco si riconosce da una catena, non da una corda.
    """
    if len(S) == 0:
        return []
    estremi = np.vstack([S[:, :2], S[:, 2:]])
    nodo = _nodi(estremi)
    n = len(S)
    dirz = S[:, 2:] - S[:, :2]
    dirz /= np.maximum(np.linalg.norm(dirz, axis=1), 1e-12)[:, None]
    uscente = np.vstack([dirz, -dirz])         # dal nodo verso l'altro capo
    al_nodo: dict[int, list[int]] = {}
    for h, k in enumerate(nodo):
        al_nodo.setdefault(int(k), []).append(h)
    compagno = np.full(2 * n, -1)
    for meta in al_nodo.values():
        coppie = sorted((float(uscente[a] @ uscente[b]), a, b)
                        for i, a in enumerate(meta) for b in meta[i + 1:] if a % n != b % n)
        for prodotto, a, b in coppie:
            # In un nodo semplice si prosegue fino a 47° (un cerchio da otto lati);
            # dove le linee sono più di due, solo se proseguono quasi dritte.
            limite = -math.cos(math.radians(47 if len(meta) == 2 else 20))
            if prodotto < limite and compagno[a] < 0 and compagno[b] < 0:
                compagno[a], compagno[b] = b, a
    visto = np.zeros(n, bool)
    capi = [h for h in range(2 * n) if compagno[h] < 0]
    out = []
    for h in capi + list(range(2 * n)):
        if visto[h % n]:
            continue
        punti = [estremi[h]]
        corrente, chiusa = h, False
        while True:
            visto[corrente % n] = True
            altro = (corrente + n) % (2 * n)
            punti.append(estremi[altro])
            dopo = compagno[altro]
            if dopo < 0:
                break
            if visto[dopo % n]:
                chiusa = dopo == h
                break
            corrente = dopo
        P = np.array(punti)
        out.append((P[:-1], True) if chiusa and len(P) > 3 else (P, False))
    return out


def _nodi(P: np.ndarray) -> np.ndarray:
    """Etichetta uguale per i punti entro `TRATTO_MINIMO`."""
    cella = np.floor(P / TRATTO_MINIMO).astype(np.int64)
    casa: dict[tuple[int, int], list[int]] = {}
    out = np.zeros(len(P), int)
    capi: list[np.ndarray] = []
    for i, (c, p) in enumerate(zip(map(tuple, cella), P)):
        trovato = -1
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in casa.get((c[0] + dx, c[1] + dy), ()):
                    if trovato < 0 and np.hypot(*(capi[k] - p)) <= TRATTO_MINIMO:
                        trovato = k
        if trovato < 0:
            trovato = len(capi)
            capi.append(p)
            casa.setdefault(c, []).append(trovato)
        out[i] = trovato
    return out


def punti_primitiva(p: dict, passo: float = 5.0) -> np.ndarray:
    """La primitiva come polilinea fitta: per ingombri, controlli e collisioni."""
    if p["t"] == "l":
        return np.array([p["a"], p["b"]])
    if p["t"] == "p":
        return np.array(p["pts"])
    if p["t"] == "e":
        q = punti_ellisse(p)
        return np.array(q + q[:1])
    a1, a2 = (0.0, 360.0) if p["t"] == "c" else (p["a1"], p["a2"])
    th = np.radians(np.linspace(a1, a2, max(2, int(abs(a2 - a1) / passo) + 1)))
    return np.c_[p["c"][0] + p["r"] * np.cos(th), p["c"][1] + p["r"] * np.sin(th)]

