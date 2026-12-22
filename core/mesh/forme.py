"""Le forme base di una superficie curva: sfera, ellissoide, cono, toro, rivoluzione.

Una forma vale solo se ci stanno sopra **tutti** i vertici della superficie: è la
differenza fra misurare e assomigliare. Dove due solidi si incontrano i vertici
cadono sulle corde delle facce, un po' dentro la forma vera: quello scarto è noto —
la freccia della corda — e si ammette solo verso l'interno.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from core.mesh.topologia import Topologia

#: Scarto ammesso fra un vertice e la forma, in mm.
VICINO = 0.02
#: Quota minima di vertici che devono starci sopra esattamente.
ESATTI = 0.6


@dataclass(eq=False)
class Forma:
    """`t`: sfera | ellissoide | cono | toro | rivoluzione.

    d1, d2, h: sfera = diametro; ellissoide = i tre diametri; cono = base, punta,
    altezza; toro = diametro della linea media, diametro del tubo; rivoluzione =
    diametro massimo, —, altezza (il resto è in `punti`: altezza e diametro).
    """
    t: str
    facce: np.ndarray
    centro: np.ndarray
    asse: int = 2
    d1: float = 0.0
    d2: float = 0.0
    h: float = 0.0
    intera: bool = True
    parte: bool = False           # continua liscia in altre superfici: è un raccordo
    quante: int = 1
    punti: list[tuple[float, float]] = field(default_factory=list)

    @property
    def nome(self) -> str:
        if self.t == "sfera":
            return "sfera" if self.intera else "raccordo sferico" if self.parte else "calotta sferica"
        if self.t == "cono" and self.d2 > 0.01:
            return "tronco di cono"
        return "solido di rivoluzione" if self.t == "rivoluzione" else self.t

    def residui(self, P: np.ndarray) -> np.ndarray:
        """Distanza (con segno, positiva in fuori) dei punti dalla forma scritta."""
        Q = P - self.centro
        if self.t == "sfera":
            return np.linalg.norm(Q, axis=1) - self.d1 / 2
        if self.t == "ellissoide":
            s = np.array([self.d1, self.d2, self.h]) / 2
            k = np.linalg.norm(Q / s, axis=1)
            return (k - 1) * np.linalg.norm(Q, axis=1) / np.maximum(k, 1e-9)
        z = Q[:, self.asse]
        rho = np.linalg.norm(np.delete(Q, self.asse, axis=1), axis=1)
        if self.t == "toro":
            return np.hypot(rho - self.d1 / 2, z) - self.d2 / 2
        if self.t == "cono":
            pend = (self.d2 - self.d1) / 2 / self.h
            return (rho - (self.d1 / 2 + pend * z)) / np.hypot(1, pend)
        q = np.array(self.punti)
        return rho - np.interp(z, q[:, 0], q[:, 1]) / 2

    def scarto(self, t: Topologia) -> float:
        """Lo scarto dei vertici che la forma descrive: quelli sulle intersezioni no."""
        P = t.V[np.unique(t.F[self.facce])]
        r = np.abs(self.residui(P))
        if self.t == "rivoluzione":              # fra un punto e l'altro la tabella non parla
            z = (P - self.centro)[:, self.asse]
            return max(float(r[np.abs(z - q) < 2e-3].max(initial=np.inf if not
                       (np.abs(z - q) < 2e-3).any() else 0.0)) for q, _ in self.punti)
        return float(np.quantile(r, ESATTI))


def riconosci(t: Topologia, facce: np.ndarray) -> Forma | None:
    P = t.V[np.unique(t.F[facce])]
    if len(P) < 7 or np.linalg.matrix_rank(P - P.mean(0), tol=0.05) < 3:
        return None
    L = np.linalg.norm(t.V[t.F[facce]] - np.roll(t.V[t.F[facce]], 1, axis=1), axis=2).max()
    for prova in (_cono, _sfera, _ellissoide, _toro):
        f = prova(P, facce)
        if f is not None and _torna(f, P, L):
            if f.t == "sfera":
                area = float(t.A[facce].sum())
                f.intera = area > 0.9 * np.pi * f.d1 ** 2
            return f
    return _rivoluzione(t, P, facce)


def _torna(f: Forma, P, lato: float) -> bool:
    r = f.residui(P)
    piccolo = f.d2 / 2 if f.t == "toro" else min(x for x in (f.d1, f.d2, f.h) if x > 0) / 2
    freccia = min(lato ** 2 / (8 * max(piccolo, 1e-6)), 0.1 * piccolo)
    # I soli vertici non bastano: base e punta di un cono stanno anche su una sfera.
    # Ma una sfera vera non ha facce lunghe quanto il suo raggio.
    if f.t != "cono" and lato > piccolo:
        return False
    # Un vertice d'incontro sta sulla corda: dentro la forma, mai fuori.
    return bool((np.abs(r) < VICINO / 2).mean() > ESATTI and r.max() < VICINO
                and r.min() > -VICINO - freccia)


def _affina(P, x, residuo):
    """Minimi quadrati, scartando via via i vertici che stanno sulle corde."""
    buoni = np.ones(len(P), bool)
    for _ in range(4):
        for _ in range(25):
            r = residuo(P[buoni], x)
            J = np.stack([(residuo(P[buoni], x + d) - r) / 1e-6 for d in np.eye(len(x)) * 1e-6], 1)
            passo = np.linalg.lstsq(J, -r, rcond=None)[0]
            x = x + passo
            if np.abs(passo).max() < 1e-9 or not np.isfinite(x).all():
                break
        if not np.isfinite(x).all():
            return None
        r = np.abs(residuo(P, x))
        nuovi = r <= max(0.002, 2 * float(np.median(r)))
        if nuovi.sum() < len(x) + 2 or (nuovi == buoni).all():
            break
        buoni = nuovi
    return x


def _sfera(P, facce):
    A = np.c_[2 * P, np.ones(len(P))]
    s = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)[0]
    r2 = s[3] + s[:3] @ s[:3]
    if r2 <= 0:
        return None
    x = _affina(P, np.r_[s[:3], np.sqrt(r2)],
                lambda q, x: np.linalg.norm(q - x[:3], axis=1) - x[3])
    if x is None or not 0 < x[3] < 1e4:
        return None
    return Forma("sfera", facce, x[:3], d1=2 * float(x[3]))


def _ellissoide(P, facce):
    if len(P) < 12:
        return None
    m = P.mean(0)
    Q = P - m
    s = np.linalg.lstsq(np.c_[Q ** 2, Q], np.ones(len(Q)), rcond=None)[0]
    a, b = s[:3], s[3:]
    if (a <= 1e-12).any():
        return None
    c = -b / (2 * a)
    k = 1 + (a * c * c).sum()
    d = 2 * np.sqrt(k / a)
    return Forma("ellissoide", facce, m + c, d1=float(d[0]), d2=float(d[1]), h=float(d[2]))


def _cono(P, facce):
    for k in range(3):
        z, piano = P[:, k], np.delete(P, k, axis=1)
        base, cima = _anello(z, piano, z.min()), _anello(z, piano, z.max())
        if base is None or cima is None or abs(base[1] - cima[1]) < 0.01:
            continue
        if np.linalg.norm(base[0] - cima[0]) > VICINO:
            continue
        # Il centro è quello della base larga; l'altezza va dalla base verso la punta.
        su = base[1] > cima[1]
        (c, r1), (_, r2) = (base, cima) if su else (cima, base)
        o = np.insert(c, k, z.min() if su else z.max())
        return Forma("cono", facce, o, k, 2 * r1, 2 * r2, float(np.ptp(z)) * (1 if su else -1))
    return None


def _anello(z, piano, quota):
    q = piano[np.abs(z - quota) < 1e-3]
    if len(q) == 1:
        return q[0], 0.0
    if len(q) < 5:
        return None
    s = np.linalg.lstsq(np.c_[2 * q, np.ones(len(q))], (q ** 2).sum(1), rcond=None)[0]
    r = np.linalg.norm(q - s[:2], axis=1)
    return (s[:2], float(r.mean())) if np.ptp(r) < VICINO else None


def _toro(P, facce):
    if len(P) < 20:
        return None
    for k in np.argsort(np.ptp(P, axis=0)):
        def residuo(q, x, k=k):
            v = q - x[:3]
            return np.hypot(np.linalg.norm(np.delete(v, k, axis=1), axis=1) - x[3], v[:, k]) - x[4]
        piano = np.delete(P, k, axis=1)
        s = np.linalg.lstsq(np.c_[2 * piano, np.ones(len(P))], (piano ** 2).sum(1), rcond=None)[0]
        R = np.sqrt(max(s[2] + s[:2] @ s[:2], 1e-9))
        x = _affina(P, np.r_[np.insert(s[:2], k, (P[:, k].min() + P[:, k].max()) / 2),
                             R, np.ptp(P[:, k]) / 2], residuo)
        if x is None or not 0 < x[4] < x[3] < 1e4 or np.abs(residuo(P, x)).max() > 0.3 * x[4]:
            continue
        return Forma("toro", facce, x[:3], int(k), 2 * float(x[3]), 2 * float(x[4]))
    return None


def _rivoluzione(t, P, facce):
    """Un profilo che gira attorno a un asse, un diametro solo per ogni altezza."""
    for k in range(3):
        z = P[:, k]
        lo, hi = float(z.min()), float(z.max())
        piano = np.delete(P, k, axis=1)
        quote = np.unique(np.round(z, 3))
        if len(quote) < 3 or len(P) < 5 * (len(quote) - 1):
            continue
        anelli = [_anello(z, piano, q) for q in quote]
        if any(a is None for a in anelli):
            continue
        C = np.array([a[0] for a in anelli])
        if np.ptp(C, axis=0).max() > VICINO:
            continue
        profilo = np.array([[q - lo, 2 * a[1]] for q, a in zip(quote, anelli)])
        # In tabella vanno al massimo nove righe: quelle che bastano a ricalcare il
        # profilo si scelgono una alla volta, dove la spezzata sbaglia di più.
        scelti = [0, len(profilo) - 1]
        while len(scelti) < min(9, len(profilo)):
            q = profilo[sorted(scelti)]
            e = np.abs(np.interp(profilo[:, 0], q[:, 0], q[:, 1]) - profilo[:, 1])
            if e.max() < 0.01:
                break
            scelti.append(int(e.argmax()))
        c = np.insert(C.mean(0), k, lo)
        f = Forma("rivoluzione", facce, c, k, float(profilo[:, 1].max()), 0.0, hi - lo,
                  punti=[tuple(map(float, p)) for p in profilo[sorted(scelti)]])
        return f
    return None
