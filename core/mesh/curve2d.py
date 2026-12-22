"""Da una catena di punti 2D alle curve che la spiegano: segmenti, archi, cerchi, ellissi.

La mesh porta poligoni; il pezzo ha cerchi e raccordi. Qui si riconosce una curva
solo quando **tutti** i vertici ci stanno sopra entro la risoluzione del file: se
non ci stanno, la catena resta una polilinea e nessuno le attribuisce un raggio.
"""

from __future__ import annotations

import math

import numpy as np

#: Scarto massimo (non medio) di un vertice dalla curva, in mm. Tinkercad scrive
#: tre decimali: tre volte quella risoluzione è rumore, oltre è un'altra forma.
SCARTO_MAX = 3e-3
SCARTO_RETTA = 1.5e-3
#: Un arco si riconosce da almeno cinque vertici: per tre ne passa sempre uno.
PUNTI_ARCO = 5
#: Sotto otto vertici un poligono chiuso è un poligono (un esagono non è un cerchio).
PUNTI_CERCHIO = 8
PASSO_MAX_DEG = 46.0
RAGGIO_MAX = 5000.0
#: Una curva tassellata ha passi simili. Un passo interno molto più lungo degli
#: altri è un lato del pezzo che capita su un cerchio, non un tratto di arco.
PASSO_IRREGOLARE = 3.2
LATO_VERO = 5.0
CORDA = 0.3
#: Scarto dei vertici da un quarto di ellisse per dichiararlo un raccordo.
SCARTO_RACCORDO = 0.03


def fit_cerchio(P: np.ndarray) -> tuple[float, float, float, float] | None:
    """Centro, raggio e scarto massimo. None se i punti sono allineati."""
    o = P.mean(axis=0)
    Q = P - o
    A = np.c_[2 * Q, np.ones(len(Q))]
    sol, _, rango, _ = np.linalg.lstsq(A, (Q ** 2).sum(1), rcond=1e-12)
    if rango < 3:
        return None
    r2 = sol[2] + sol[0] ** 2 + sol[1] ** 2
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    scarto = float(np.abs(np.hypot(Q[:, 0] - sol[0], Q[:, 1] - sol[1]) - r).max())
    return float(sol[0] + o[0]), float(sol[1] + o[1]), r, scarto


def fit_ellisse(P: np.ndarray) -> dict | None:
    """Ellisse di orientamento qualsiasi: centro, semiassi, angolo del maggiore, scarto."""
    if len(P) < 6:
        return None
    o = P.mean(axis=0)
    k = float(np.abs(P - o).max()) or 1.0
    x, y = ((P - o) / k).T
    A = np.c_[x * x, x * y, y * y, x, y]
    sol, _, rango, _ = np.linalg.lstsq(A, np.ones(len(P)), rcond=1e-12)
    if rango < 5:
        return None
    a, b, c, d, e = sol
    M = np.array([[a, b / 2], [b / 2, c]])
    if np.linalg.det(M) <= 0:
        return None
    centro = np.linalg.solve(2 * M, -np.array([d, e]))
    val = 1 + centro @ M @ centro
    autoval, autovet = np.linalg.eigh(M / val)
    if (autoval <= 0).any():
        return None
    semi = 1 / np.sqrt(autoval)              # crescente in autoval: maggiore per primo
    L = ((P - o) / k - centro) @ autovet
    # Distanza punto-ellisse al primo ordine: |f| / |grad f|.
    f = (L ** 2 * autoval).sum(1) - 1
    g = 2 * np.linalg.norm(L * autoval, axis=1)
    scarto = float((np.abs(f) / np.maximum(g, 1e-12)).max() * k)
    ang = math.degrees(math.atan2(autovet[1, 0], autovet[0, 0])) % 180.0
    return {"c": (centro * k + o).tolist(), "semi": (semi * k).tolist(),
            "ang": 0.0 if ang > 179.99 else ang, "scarto": scarto}


def senza_allineati(P: np.ndarray, chiusa: bool, tol: float = 1.2e-3) -> np.ndarray:
    """Toglie i vertici che stanno sulla corda fra i vicini.

    Le operazioni booleane lasciano vertici a metà di una corda: non sono sul
    cerchio, sono sul poligono, e un fit che li comprende sbaglia il raggio.
    """
    P = list(map(np.asarray, P))
    cambiato = True
    while cambiato and len(P) > 3:
        cambiato = False
        i = 0 if chiusa else 1
        while i < len(P) - (0 if chiusa else 1) and len(P) > 3:
            a, p, b = P[i - 1], P[i], P[(i + 1) % len(P)]
            ab = b - a
            n = math.hypot(*ab)
            if n > 1e-12 and abs(ab[0] * (p[1] - a[1]) - ab[1] * (p[0] - a[0])) / n < tol \
                    and (p - a) @ (b - p) >= 0:
                P.pop(i)
                cambiato = True
            else:
                i += 1
    return np.array(P)


def chiusa_come_curva(P: np.ndarray) -> dict | None:
    """Cerchio o ellisse, se tutto l'anello ci sta sopra."""
    for Q in (P, senza_allineati(P, True)):
        if len(Q) < PUNTI_CERCHIO:
            continue
        c = fit_cerchio(Q)
        if c and c[3] <= SCARTO_MAX and _passo(Q, c) <= PASSO_MAX_DEG:
            return {"t": "c", "c": [c[0], c[1]], "r": c[2]}
        e = fit_ellisse(Q)
        if e and e["scarto"] <= SCARTO_MAX and len(Q) >= 10 and _giro_completo(Q, e):
            return {"t": "e", "c": e["c"], "semi": e["semi"], "ang": e["ang"]}
    return None


def _passo(P, c) -> float:
    th = np.sort(np.degrees(np.arctan2(P[:, 1] - c[1], P[:, 0] - c[0])))
    return float(np.max(np.diff(np.r_[th, th[0] + 360.0])))


def _giro_completo(P, e) -> bool:
    """I vertici stanno tutt'intorno all'ellisse, non ammucchiati su un lato."""
    ca, sa = math.cos(math.radians(e["ang"])), math.sin(math.radians(e["ang"]))
    L = (P - np.array(e["c"])) @ np.array([[ca, -sa], [sa, ca]]) / np.array(e["semi"])
    th = np.sort(np.degrees(np.arctan2(L[:, 1], L[:, 0])))
    return float(np.max(np.diff(np.r_[th, th[0] + 360.0]))) <= PASSO_MAX_DEG


def _arco_da(P: np.ndarray, i: int) -> tuple[int, tuple] | None:
    """L'arco più lungo che parte dal vertice i: indice finale e cerchio."""
    def prova(j):
        Q = P[i:j + 1]
        c = fit_cerchio(Q)
        if c is None or c[3] > SCARTO_MAX or c[2] > RAGGIO_MAX:
            return None
        th = np.unwrap(np.arctan2(Q[:, 1] - c[1], Q[:, 0] - c[0]))
        d = np.diff(th)
        if not ((d > 0).all() or (d < 0).all()) or np.abs(d).max() > math.radians(PASSO_MAX_DEG):
            return None
        if np.abs(d).max() > PASSO_IRREGOLARE * np.median(np.abs(d)):
            return None
        freccia = c[2] * (1 - math.cos(min(math.pi, abs(th[-1] - th[0]) / 2)))
        return (c, th) if freccia > 5 * SCARTO_MAX else None

    j = i + PUNTI_ARCO - 1
    if j >= len(P):
        return None
    buono = prova(j)
    if buono is None:
        return None
    while j + 1 < len(P):
        nuovo = prova(j + 1)
        if nuovo is None:
            break
        buono, j = nuovo, j + 1
    return j, buono


def _retta_da(P: np.ndarray, i: int) -> int:
    j = i + 1
    while j + 1 < len(P):
        a, b = P[i], P[j + 1]
        ab = b - a
        n = math.hypot(*ab)
        if n < 1e-12:
            break
        M = P[i + 1:j + 1] - a
        if np.abs(ab[0] * M[:, 1] - ab[1] * M[:, 0]).max() / n > SCARTO_RETTA:
            break
        j += 1
    return j


def _lungo(P, i, j) -> float:
    return float(np.linalg.norm(np.diff(P[i:j + 1], axis=0), axis=1).sum())


def primitive(P: np.ndarray, chiusa: bool) -> list[dict]:
    """Scompone una catena nelle primitive `l`, `a`, `c`, `e`, `p` della tavola."""
    P = np.asarray(P, dtype=float)
    if chiusa:
        curva = chiusa_come_curva(P)
        if curva:
            return [curva]
        # Si parte da dove la catena gira di più: iniziare a metà di un lato o di
        # un arco lo spezzerebbe in due.
        av = P - np.roll(P, 1, axis=0)
        dv = np.roll(P, -1, axis=0) - P
        gira = np.abs(np.arctan2(av[:, 0] * dv[:, 1] - av[:, 1] * dv[:, 0], (av * dv).sum(1)))
        k = int(gira.argmax())
        if gira[k] < math.radians(35):       # nessun angolo: si parte dal tratto più lungo
            k = int(np.linalg.norm(dv, axis=1).argmax())
        P = np.vstack([np.roll(P, -k, axis=0), P[k]])

    P = np.vstack([senza_allineati(P[:-1], False), P[-1]]) if len(P) > 4 and chiusa \
        else senza_allineati(P, False)
    pezzi: list[tuple[str, int, int, tuple | None]] = []
    i = 0
    while i < len(P) - 1:
        j = _retta_da(P, i)
        arco = _arco_da(P, i)
        if arco and _lungo(P, i, arco[0]) > _lungo(P, i, j):
            pezzi.append(("a", i, arco[0], arco[1]))
            i = arco[0]
        else:
            pezzi.append(("l", i, j, None))
            i = j
    return [p for gruppo in _corse(P, pezzi) for p in gruppo]


def _corse(P, pezzi):
    """Raggruppa i pezzi che si susseguono senza spigolo.

    Una corsa che è un quarto di ellisse è un raccordo solo, comunque si sia
    spezzata. Se non lo è, tre o più corde di seguito sono una curva libera, e gli
    archi restano archi.
    """
    def direzione(p, fine):
        kind, i, j, arco = p
        if kind == "a":
            c, th = arco
            t = th[-1] if fine else th[0]
            s = 1.0 if th[-1] > th[0] else -1.0
            return np.array([-math.sin(t), math.cos(t)]) * s
        v = P[j] - P[i]
        return v / max(math.hypot(*v), 1e-12)

    def corda(p):
        """Il passo del pezzo: una corda, o la corda media di un arco."""
        return _lungo(P, p[1], p[2]) / (p[2] - p[1])

    liscie: list[list] = []
    for p in pezzi:
        if liscie:
            prima = liscie[-1][-1]
            liscio = direzione(prima, True) @ direzione(p, False) > math.cos(math.radians(31))
            l1, l2 = corda(prima), corda(p)
            # Un lato molto più lungo delle corde accanto è un lato — ma fra briciole
            # di centesimi il rapporto non dice niente.
            if liscio and (max(l1, l2) < CORDA or max(l1, l2) < LATO_VERO * min(l1, l2)):
                liscie[-1].append(p)
                continue
        liscie.append([p])
    for corsa in liscie:
        pts = P[corsa[0][1]:corsa[-1][2] + 1]
        r = raccordo(pts) if len(corsa) > 1 else None
        if r:
            yield [{"t": "p", "pts": pts.tolist(), "raccordo": r}]
            continue
        e = arco_di_ellisse(pts) if len(corsa) > 1 else None
        if e:
            yield [{"t": "p", "pts": pts.tolist(), "arco_ellisse": e}]
            continue
        k = 0
        while k < len(corsa):
            n = k
            while n < len(corsa) and corsa[n][0] == "l":
                n += 1
            if n - k >= 3:
                yield [{"t": "p", "pts": P[corsa[k][1]:corsa[n - 1][2] + 1].tolist()}]
                k = n
            else:
                yield _pezzo(P, corsa[k])
                k += 1


def raccordo(P: np.ndarray) -> tuple[float, float] | None:
    """I semiassi, se la polilinea è un quarto di ellisse fra due lati ad angolo retto.

    Tinkercad scala i raccordi insieme al pezzo: escono ellittici. I semiassi sono
    l'ingombro della curva, e si dichiarano solo se tutti i vertici ci stanno sopra.
    """
    d = np.abs(P[-1] - P[0])
    if d.min() < 0.05 or len(P) < 4:
        return None
    lo, hi = P.min(0), P.max(0)
    if (np.abs((hi - lo) - d) > 6e-3).any():
        return None
    for cx in (lo[0], hi[0]):
        for cy in (lo[1], hi[1]):
            q = (P - (cx, cy)) / d
            if np.abs(np.hypot(q[:, 0], q[:, 1]) - 1).max() * d.max() < SCARTO_RACCORDO:
                return float(d[0]), float(d[1])
    return None


def arco_di_ellisse(P: np.ndarray) -> tuple[float, float] | None:
    """I semiassi dell'ellisse ad assi dritti su cui stanno tutti i punti di un arco."""
    # Se i vertici interni sono un cerchio, i due estremi non votano: dove un altro
    # solido taglia l'arco cadono a metà di una corda, e accorcerebbero il raggio.
    c = fit_cerchio(P[1:-1]) if len(P) >= PUNTI_ARCO + 3 else None
    if c and c[3] < 1e-3 and np.abs(np.hypot(P[:, 0] - c[0], P[:, 1] - c[1]) - c[2]).max() < SCARTO_RACCORDO:
        return c[2], c[2]
    if len(P) < 8:
        return None
    o = P.mean(axis=0)
    k = float(np.abs(P - o).max())
    Q = (P - o) / k
    A = np.c_[Q ** 2, Q]
    sol, _, rango, _ = np.linalg.lstsq(A, np.ones(len(Q)), rcond=1e-10)
    q = sol[:2]
    if rango < 4 or (q == 0).any():
        return None
    c = -sol[2:] / (2 * q)
    s = (1 + (q * c * c).sum()) / q
    if (s <= 0).any():
        return None
    v = Q - c
    scarto = np.abs((v ** 2 / s).sum(1) - 1) / (2 * np.linalg.norm(v / s, axis=1))
    giro = np.unwrap(np.arctan2(v[:, 1] / math.sqrt(s[1]), v[:, 0] / math.sqrt(s[0])))
    # Un arco corto sta su mille ellissi: sotto i 40° i semiassi non si leggono.
    if scarto.max() * k > SCARTO_RACCORDO / 3 or abs(giro[-1] - giro[0]) < math.radians(40):
        return None
    return float(math.sqrt(s[0]) * k), float(math.sqrt(s[1]) * k)


def _pezzo(P, pezzo) -> list[dict]:
    kind, i, j, arco = pezzo
    if kind == "l":
        return [{"t": "l", "a": P[i].tolist(), "b": P[j].tolist()}]
    c, th = arco
    a1, a2 = (th[0], th[-1]) if th[-1] > th[0] else (th[-1], th[0])
    return [{"t": "a", "c": [c[0], c[1]], "r": c[2],
             "a1": math.degrees(a1), "a2": math.degrees(a2)}]


def punti_ellisse(p: dict, n: int = 96) -> list[tuple[float, float]]:
    ca, sa = math.cos(math.radians(p["ang"])), math.sin(math.radians(p["ang"]))
    a, b = p["semi"]
    return [(p["c"][0] + a * math.cos(t) * ca - b * math.sin(t) * sa,
             p["c"][1] + a * math.cos(t) * sa + b * math.sin(t) * ca)
            for t in (2 * math.pi * k / n for k in range(n))]
