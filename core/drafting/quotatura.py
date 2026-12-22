"""Impaginazione: dal progetto delle viste ai fogli finiti.

Due regole governano tutto. **Un testo non tocca niente**: né un altro testo né una
linea; `collisioni()` lo controlla su ogni foglio, e il controllo finale lo ripete.
**Una linea di quota parte dal punto quotato**: le etichette vicine si allontanano
fra loro, le linee si piegano, i punti no.

Le coordinate si danno a gradini da uno zero comune (ISO 129-1, quotatura per
coordinate): regge venti quote su un lato, dove le catene non reggono.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from core.drafting.progetto import (Progetto, VistaQuotata, misura_elemento, misura_forma, nome_elemento,
                                    nota_elemento, numero, profondita_elemento)
from core.drafting.sheet import Foglio, larghezza_testo
from core.drafting.vista import punti_primitiva

#: Scale normalizzate (ISO 5455), dalla più grande.
SCALE = (50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100, 1 / 200, 1 / 500, 1 / 1000)
A3 = (420.0, 297.0)
#: Cornice: margine di archiviazione a sinistra, 10 mm sugli altri lati (ISO 5457).
CORNICE = (20.0, 10.0, 410.0, 287.0)
COLONNA = 152.0
CARTIGLIO_H = 38.0
TESTO = 2.5
PASSO = 3.7                     # fra due quote a coordinate
ARIA = 0.5                      # attorno a un testo
NON_DETTO = "non indicato"


@dataclass
class VistaInTavola:
    pezzo: int
    foglio: int
    id: str
    nome: str
    scala: float
    x: float                    # dove cade sul foglio lo zero (u, w) della vista
    y: float
    vista: VistaQuotata


@dataclass
class Tavola:
    fogli: list[Foglio]
    viste: list[VistaInTavola]
    nomi: list[str] = field(default_factory=list)         # dei pezzi, come sul foglio
    dove: list[str] = field(default_factory=list)         # in che fogli stanno: «2–3»


def scala_testo(s: float) -> str:
    return f"{s:g}:1" if s >= 1 else f"1:{round(1 / s):g}"


def distanzia(p, passo: float) -> np.ndarray:
    """Posizioni ordinate, distanti almeno `passo`, più vicine possibile a quelle date."""
    p = np.asarray(p, float) - np.arange(len(p)) * passo
    gruppi: list[list[float]] = []                       # [somma, quanti]
    for v in p:
        gruppi.append([v, 1])
        while len(gruppi) > 1 and gruppi[-2][0] / gruppi[-2][1] > gruppi[-1][0] / gruppi[-1][1]:
            s, n = gruppi.pop()
            gruppi[-1][0] += s
            gruppi[-1][1] += n
    q = np.concatenate([np.full(int(n), s / n) for s, n in gruppi]) if gruppi else p
    return q + np.arange(len(p)) * passo


# ----------------------------------------------------------------- geometria


def scatola_testo(x, y, s, h, anc="start", rot=0.0, grassetto=False) -> tuple:
    """L'ingombro di una riga di testo: dalla virgola alla testa delle maiuscole."""
    l = larghezza_testo(s, h, grassetto)
    a = {"start": 0.0, "middle": -l / 2, "end": -l}[anc]
    giu, su = -0.15 * h, 0.74 * h
    if abs(rot) < 1e-6:
        return (x + a, y + giu, x + a + l, y + su)
    return (x - su, y + a, x - giu, y + a + l)           # 90°: si legge da destra


def _tocca_segmenti(b, S, aria=0.0) -> np.ndarray:
    """Quali segmenti (n, 4) attraversano la scatola (Liang-Barsky)."""
    if len(S) == 0:
        return np.zeros(0, bool)
    x0, y0, x1, y1 = b[0] - aria, b[1] - aria, b[2] + aria, b[3] + aria
    d = S[:, 2:] - S[:, :2]
    t0, t1 = np.zeros(len(S)), np.ones(len(S))
    ok = np.ones(len(S), bool)
    for k, lo, hi in ((0, x0, x1), (1, y0, y1)):
        fermo = np.abs(d[:, k]) < 1e-12
        ok &= ~fermo | ((S[:, k] > lo) & (S[:, k] < hi))
        dk = np.where(fermo, 1.0, d[:, k])
        a, c = (lo - S[:, k]) / dk, (hi - S[:, k]) / dk
        t0 = np.where(fermo, t0, np.maximum(t0, np.minimum(a, c)))
        t1 = np.where(fermo, t1, np.minimum(t1, np.maximum(a, c)))
    return ok & (t0 < t1 - 1e-9)


def _incroci(p, q, S) -> int:
    """Quanti segmenti incrocia il tratto p-q, escluso quel che tocca in partenza."""
    if len(S) == 0:
        return 0
    d = np.subtract(q, p)
    n = math.hypot(*d)
    if n < 1e-9:
        return 0
    p = np.asarray(p) + d / n * 0.3
    d = np.subtract(q, p)
    e = S[:, 2:] - S[:, :2]
    den = d[0] * e[:, 1] - d[1] * e[:, 0]
    den = np.where(np.abs(den) < 1e-12, np.inf, den)
    v = S[:, :2] - p
    t = (v[:, 0] * e[:, 1] - v[:, 1] * e[:, 0]) / den
    s = (v[:, 0] * d[1] - v[:, 1] * d[0]) / den
    return int(((t > 0) & (t < 1) & (s >= 0) & (s <= 1) & np.isfinite(den)).sum())


def _compatibili(prove: list[list[tuple]]) -> list:
    """Una scelta per ogni estremo, senza che la lettera di uno tocchi un altro.

    Se non ce n'è una per tutti, None a chi resta fuori: meglio dichiararlo che
    scrivere una lettera barrata.
    """
    def bene(x, y) -> bool:
        a, b = x[0], y[0]
        return not (a[0] - 0.5 < b[2] and b[0] < a[2] + 0.5 and a[1] - 0.5 < b[3] and b[1] < a[3] + 0.5
                    or _tocca_segmenti(a, np.array(y[1]), 0.3).any()
                    or _tocca_segmenti(b, np.array(x[1]), 0.3).any())
    passi = 0

    def cerca(i, scelti):
        nonlocal passi
        if i == len(prove):
            return scelti
        for p in prove[i]:
            passi += 1
            if passi > 4000:
                return None
            if all(bene(p, q) for q in scelti) and (r := cerca(i + 1, [*scelti, p])) is not None:
                return r
        return None
    if (tutti := cerca(0, [])) is not None:
        return tutti
    out: list = []
    for p in prove:
        out.append(next((x for x in p if all(bene(x, y) for y in out if y)), None))
    return out


def _segmenti_di(pr) -> np.ndarray:
    t = pr[0]
    if t == "line":
        return np.array([pr[1:5]])
    if t == "fill":
        P = np.array(pr[1])
        return np.hstack([P, np.roll(P, -1, axis=0)])
    if t in ("circle", "arc"):
        a1, a2 = (0.0, 360.0) if t == "circle" else (pr[4], pr[5])
        if a2 <= a1:
            a2 += 360.0
        n = max(8, int((a2 - a1) / 5))
        th = np.radians(np.linspace(a1, a2, n + 1))
        P = np.c_[pr[1] + pr[3] * np.cos(th), pr[2] + pr[3] * np.sin(th)]
        return np.hstack([P[:-1], P[1:]])
    return np.zeros((0, 4))


def _scatola_di(pr) -> tuple:
    return scatola_testo(pr[1], pr[2], pr[3], pr[4], pr[5], pr[6], pr[8])


def collisioni(f: Foglio) -> list[str]:
    """I testi del foglio toccati da un altro testo o da una linea."""
    segs = [_segmenti_di(p) for p in f.p if p[0] != "text"]
    S = np.vstack(segs) if segs else np.zeros((0, 4))
    testi = [(p[3], _scatola_di(p)) for p in f.p if p[0] == "text"]
    out = []
    for i, (s, b) in enumerate(testi):
        if _tocca_segmenti(b, S, -0.02).any():
            out.append(f"«{s}» attraversato da una linea")
        for s2, c in testi[i + 1:]:
            if b[0] < c[2] and c[0] < b[2] and b[1] < c[3] and c[1] < b[3]:
                out.append(f"«{s}» sopra «{s2}»")
    return out


def ingombro(f: Foglio) -> tuple:
    b = [_scatola_di(p) for p in f.p if p[0] == "text"]
    for p in f.p:
        if p[0] != "text":
            S = _segmenti_di(p)
            b.append((S[:, [0, 2]].min(), S[:, [1, 3]].min(), S[:, [0, 2]].max(), S[:, [1, 3]].max()))
    b = np.array(b) if b else np.zeros((1, 4))
    return (*b[:, :2].min(0), *b[:, 2:].max(0))


# --------------------------------------------------------------- una vista


class _Blocco(Foglio):
    """Una vista con le sue quote, attorno allo zero della vista, in mm di carta."""

    def __init__(self, v: VistaQuotata, s: float):
        super().__init__(0, 0)
        self.v, self.s = v, s
        self.testi: list[tuple] = []
        self._segs: list[np.ndarray] = []
        self._S = np.zeros((0, 4))
        self.richiami = np.zeros((0, 4))
        self.box = tuple(c * s for c in v.disegno["bbox"])

    # -- registro di quel che occupa spazio
    @property
    def S(self) -> np.ndarray:
        if self._segs:
            self._S = np.vstack([self._S, *self._segs])
            self._segs = []
        return self._S

    def _nuovi(self, n0: int) -> None:
        for p in self.p[n0:]:
            if p[0] == "text":
                self.testi.append(_scatola_di(p))
            else:
                self._segs.append(_segmenti_di(p))

    def segna(self, azione, *a, **k) -> None:
        n0 = len(self.p)
        azione(*a, **k)
        self._nuovi(n0)

    def libero(self, b, aria=ARIA) -> bool:
        if any(b[0] - aria < c[2] and c[0] < b[2] + aria and b[1] - aria < c[3] and c[1] < b[3] + aria
               for c in self.testi):
            return False
        return not _tocca_segmenti(b, self.S, aria).any()

    def freccia(self, p, verso, st="misura", l=2.5) -> None:
        """Punta piena in `p`, che guarda verso `verso`."""
        n = math.hypot(*verso)
        ux, uy = verso[0] / n, verso[1] / n
        bx, by = p[0] - ux * l, p[1] - uy * l
        k = 0.17 * l
        self.p.append(("fill", [(p[0], p[1]), (bx - uy * k, by + ux * k), (bx + uy * k, by - ux * k)], st))

    # -- disegno
    def disegna(self) -> None:
        d, s = self.v.disegno, self.s
        if d["sezione_corpi"]:
            for k, corpo in enumerate(d["sezione_corpi"]):
                self.segna(self.tratteggio, [[(x * s, y * s) for x, y in p] for p in corpo],
                           2.0, 45.0 if k % 2 == 0 else 135.0, "campitura")
        for p in d["nascosti"]:
            self.segna(self._primitiva, p, "coperto")
        for p in d["visibili"]:
            self.segna(self._primitiva, p, "spigolo")

    def _primitiva(self, p, st) -> None:
        s = self.s
        if p["t"] == "l":
            self.linea(p["a"][0] * s, p["a"][1] * s, p["b"][0] * s, p["b"][1] * s, st)
        elif p["t"] == "c":
            self.cerchio(p["c"][0] * s, p["c"][1] * s, p["r"] * s, st)
        elif p["t"] == "a":
            self.arco(p["c"][0] * s, p["c"][1] * s, p["r"] * s, p["a1"], p["a2"], st)
        else:
            self.polilinea((punti_primitiva(p) * s).tolist(), st)

    def quota(self) -> None:
        self._assi_dei_fori()
        lati = self._coordinate()
        self._ingombri(lati)
        self._tracce()
        for c in sorted(self.v.curve, key=lambda c: c.raggio):
            testo = f"{c.quante}× {c.testo}" if c.quante > 1 else c.testo
            self._etichetta([testo], fisso=(c.punto * self.s, c.verso))
        for f in self.v.fondi:
            self._etichetta([f.testo], fisso=(f.punto * self.s, f.verso))
        for e in sorted(self.v.elementi, key=lambda e: np.ptp(e.contorno, axis=0).max()):
            misura = misura_elemento(e.elemento)
            lunghi = [f"{e.sigla}  {misura}"] if len(misura) <= 9 else []
            self._etichetta([*lunghi, e.sigla], contorno=e.contorno * self.s)
        self._titolo()

    def _assi_dei_fori(self) -> None:
        for e in self.v.elementi:
            if e.elemento.forma["t"] not in ("cerchio", "ellisse", "asola") and e.elemento.tipo != "cupola":
                continue
            c = e.centro * self.s
            m = np.ptp(e.contorno, axis=0) * self.s / 2 + 1.2
            self.segna(self.linea, c[0] - m[0], c[1], c[0] + m[0], c[1], "mezzeria")
            self.segna(self.linea, c[0], c[1] - m[1], c[0], c[1] + m[1], "mezzeria")

    def _coordinate(self) -> dict[str, float]:
        """Le file di quote; restituisce fin dove arriva ogni lato occupato."""
        s, (x0, y0, x1, y1) = self.s, self.box
        lati: dict[str, float] = {}
        larga = None                       # la fila sotto o sopra la vista: (verso, da, a)
        for quote, basso, alto, nomi in (
                (self.v.quote_x + self.v.centri_x, y0, y1, ("giu", "su")),
                (self.v.quote_y + self.v.centri_y, x0, x1, ("sx", "dx"))):
            quote = sorted(quote, key=lambda q: q.su)
            if not quote:
                continue
            da, a = np.array([[q.da * s, q.a * s] for q in quote]).T
            # Il lato verso cui le linee attraversano meno pezzo.
            vicino_basso = (da - basso).sum() <= (alto - a).sum() + 1e-6
            segno = -1.0 if vicino_basso else 1.0
            orlo = basso if vicino_basso else alto
            largo = max(larghezza_testo(numero(q.valore), TESTO) for q in quote)
            p = np.array([q.su * s for q in quote])
            fila = distanzia(p, PASSO)
            # La piega cresce con lo spostamento: linee più inclinate di 45° si confondono.
            stacco = 14.0 if self._trace_su(nomi) else 5.0
            piega = max(2.5, min(9.0, 0.7 * float(np.abs(fila - p).max())))
            if nomi[0] == "giu":
                larga = (segno, fila.min() - TESTO, fila.max() + TESTO)
            elif larga and (fila.max() > y1 if larga[0] > 0 else fila.min() < y0):
                # Tutte e due le file escono dallo stesso angolo: questa si fa più in là.
                stacco = max(stacco, (x0 - larga[1] if segno < 0 else larga[2] - x1) + 2.0)
            r0 = orlo + segno * stacco
            r1 = r0 + segno * piega
            r2 = r1 + segno * 2.0
            for q, pi, fi, lo, hi in zip(quote, p, fila, da, a):
                inizio = (lo if vicino_basso else hi) + segno * 0.8
                if abs(q.valore) < 1e-9:
                    inizio = orlo + segno * 0.8
                punti = [(pi, inizio), (pi, r0), (fi, r1), (fi, r2)]
                testo = numero(q.valore)
                if nomi[0] == "giu":
                    self.segna(self.polilinea, punti, "misura")
                    self.segna(self.testo, fi + 0.3 * TESTO, r2 + segno * 0.8, testo, TESTO,
                               "end" if segno < 0 else "start", 90.0, "misura")
                else:
                    self.segna(self.polilinea, [(y, x) for x, y in punti], "misura")
                    self.segna(self.testo, r2 + segno * 0.8, fi - 0.3 * TESTO, testo, TESTO,
                               "end" if segno < 0 else "start", 0.0, "misura")
            lati[nomi[0] if vicino_basso else nomi[1]] = abs(r2 - orlo) + 0.8 + largo
        return lati

    def _trace_su(self, nomi) -> bool:
        orizzontali = nomi == ("sx", "dx")
        return any(o == orizzontali for _, o, _, _ in self.v.tracce)

    def _ingombri(self, lati) -> None:
        s, (x0, y0, x1, y1) = self.s, self.box
        for q in self.v.ingombri:
            orizz = self.v.assi[0] == q.asse
            nomi = ("giu", "su") if orizz else ("sx", "dx")
            lato = nomi[1] if nomi[0] in lati else nomi[0]
            if lato in lati:                          # tutti e due occupati: oltre la fila
                lato = min(nomi, key=lambda n: lati.get(n, 0))
            segno = -1.0 if lato in ("giu", "sx") else 1.0
            orlo = {"giu": y0, "su": y1, "sx": x0, "dx": x1}[lato]
            via = lati.get(lato, 0.0) + (19.0 if self._trace_su(nomi) else 8.0)
            linea = orlo + segno * via
            a, b = (x0, x1) if orizz else (y0, y1)
            testo = numero(q.valore)
            P = (lambda t, r: (t, r)) if orizz else (lambda t, r: (r, t))
            for t in (a, b):
                self.segna(self.linea, *P(t, orlo + segno * 0.8), *P(t, linea + segno * 1.5), "misura")
            largo = larghezza_testo(testo, TESTO)
            dentro = b - a > largo + 7.0
            fuori = 0.0 if b - a > 7.0 else 5.0
            self.segna(self.linea, *P(a - fuori, linea), *P(b + fuori, linea), "misura")
            for t, verso in ((a, -1.0), (b, 1.0)):
                verso = verso if not fuori else -verso
                self.segna(self.freccia, P(t, linea), P(verso, 0.0))
            if dentro:
                t, anc = (a + b) / 2, "middle"
            else:
                t, anc = b + max(fuori, 2.0) + 1.0, "start"
            if orizz:
                self.segna(self.testo, t, linea + 0.8 if dentro else linea - 0.3 * TESTO, testo, TESTO,
                           anc, 0.0, "misura")
            else:
                self.segna(self.testo, linea - 0.8 if dentro else linea + 0.3 * TESTO, t, testo, TESTO,
                           anc, 90.0, "misura")

    def _tracce(self) -> None:
        """Il piano di sezione: mezzeria da parte a parte, estremi grossi, frecce e lettera.

        Due sezioni vicine si contendono lo stesso posto: gli estremi di tutte le tracce si
        scelgono insieme, allungando quelli che servono, finché nessuna lettera è toccata.
        """
        s, (x0, y0, x1, y1) = self.s, self.box
        capi = []
        for lettera, orizz, quota, verso in self.v.tracce:
            q = quota * s
            a, b = (x0, x1) if orizz else (y0, y1)
            P = (lambda t, r: (t, r)) if orizz else (lambda t, r: (r, t))
            self.segna(self.linea, *P(a - 2.0, q), *P(b + 2.0, q), "mezzeria")
            capi += [(lettera, P, q, verso, a, -1.0), (lettera, P, q, verso, b, 1.0)]
        # Solo gli estremi dallo stesso lato si danno fastidio.
        lati: dict[tuple, list] = {}
        for capo in capi:
            lati.setdefault((capo[1](1.0, 0.0), capo[5]), []).append(capo)
        for gruppo in lati.values():
            prove = [self._estremi(*capo) for capo in gruppo]
            for (lettera, P, _, verso, _, _), scelto in zip(gruppo, _compatibili(prove)):
                if scelto is None:                    # il controllo se ne accorge
                    continue
                _, (grossa, gambo), punta, (tx, ty) = scelto
                self.segna(self.linea, *grossa, "spigolo")
                self.segna(self.linea, *gambo, "misura")
                self.segna(self.freccia, punta, P(0.0, verso))
                self.segna(self.testo, tx, ty, lettera, 3.5, "middle", 0.0, "spigolo", True)

    def _estremi(self, lettera, P, q, verso, t0, segno) -> list[tuple]:
        """Dove può stare quell'estremo, dal migliore: (scatola, tratti, punta, testo).

        Accanto al pezzo; se le quote non lasciano posto, oltre le quote, sulla stessa
        linea: la traccia si legge dai suoi estremi.
        """
        out = []
        e = ingombro(self)
        k = 0 if P(1.0, 0.0)[0] else 1
        oltre = (e[k + 2] if segno > 0 else e[k]) + segno * 2.0
        dove = [(t0 + segno * 2.0, t0 + segno * (1.5 + lungo)) for lungo in (6.0, 8.0, 10.0, 12.0, 4.0)]
        dove += [(oltre + segno * 9.0 * i, oltre + segno * (9.0 * i + 5.0)) for i in range(6)]
        for inizio, fine in dove:
            punta = q + verso * 5.0
            tratti = [(*P(inizio, q), *P(fine, q)), (*P(fine, q), *P(fine, punta))]
            if any(_tocca_segmenti(b, np.array(tratti), 0.3).any() for b in self.testi):
                continue
            for x, y in (P(fine + segno * 2.2, q + verso * 2.5), P(fine, punta + verso * 2.2),
                         P(fine - segno * 2.2, q + verso * 2.5), P(fine + segno * 2.2, q - verso * 1.5)):
                b = scatola_testo(x, y - 1.2, lettera, 3.5, "middle", 0.0, True)
                if self.libero(b, 0.3) and not _tocca_segmenti(b, np.array(tratti), 0.3).any():
                    out.append((b, tratti, P(fine, punta), (x, y - 1.2)))
        return out

    def _etichetta(self, testi, contorno=None, fisso=None) -> None:
        """Una sigla con la sua freccia, nel posto libero che incrocia meno linee."""
        dirs = [(math.cos(math.radians(a)), math.sin(math.radians(a)))
                for a in range(15, 361, 15) if a % 90]
        S, prove = self.S, []
        for k, testo in enumerate(testi):
            h = TESTO
            for ux, uy in dirs:
                if fisso is not None:
                    P, verso = np.asarray(fisso[0]), np.asarray(fisso[1])
                    storto = 1.0 - (ux * verso[0] + uy * verso[1])
                    if storto > 0.9:
                        continue
                else:
                    P = contorno[int((contorno @ (ux, uy)).argmax())]
                    storto = 0.0
                for dist in (4.0, 6.0, 8.5, 11.5, 15.0, 19.0, 24.0, 30.0, 38.0, 48.0, 60.0, 80.0):
                    E = (P[0] + ux * dist, P[1] + uy * dist)
                    lato = 1.0 if ux > 0 else -1.0
                    b = scatola_testo(E[0] + lato * 2.0, E[1] - 0.3 * h, testo, h, "start" if ux > 0 else "end")
                    prove.append((dist + 14.0 * k + 8.0 * storto, P, E, lato, testo, b))
        prove.sort(key=lambda p: p[0])
        migliore = None
        for costo, P, E, lato, testo, b in prove:
            if migliore and costo >= migliore[0]:
                break
            if not self.libero(b):
                continue
            leader = np.array([[*P, *E], [*E, E[0] + lato * 1.2, E[1]]])
            if any(_tocca_segmenti(c, leader, 0.3).any() for c in self.testi):
                continue
            costo += 1.5 * _incroci(P, E, S) + 20.0 * _incroci(P, E, self.richiami)
            if migliore is None or costo < migliore[0]:
                migliore = (costo, P, E, lato, testo, leader)
        if migliore is None:                 # non è mai successo: si scrive comunque, e si vede
            _, P, E, lato, testo, b = prove[-1]
            leader = np.array([[*P, *E], [*E, E[0] + lato * 1.2, E[1]]])
        else:
            _, P, E, lato, testo, leader = migliore
        self.segna(self.polilinea, [tuple(P), E, (E[0] + lato * 1.2, E[1])], "misura")
        self.segna(self.freccia, P, (P[0] - E[0], P[1] - E[1]), "misura", 2.0)
        self.segna(self.testo, E[0] + lato * 2.0, E[1] - 0.3 * TESTO, testo, TESTO,
                   "start" if lato > 0 else "end", 0.0, "misura")
        self.richiami = np.vstack([self.richiami, leader])

    def _titolo(self) -> None:
        x0, _, x1, _ = self.box
        su = ingombro(self)[3]
        self.segna(self.testo, (x0 + x1) / 2, su + 3.0, self.v.nome, 3.0, "middle", 0.0, "spigolo", True)

    @property
    def estensione(self) -> tuple:
        if not hasattr(self, "_est") or self._est[0] != len(self.p):
            self._est = (len(self.p), ingombro(self))
        return self._est[1]


def _blocco(v: VistaQuotata, s: float) -> _Blocco:
    b = _Blocco(v, s)
    b.disegna()
    b.quota()
    return b


# --------------------------------------------------------------------- tabelle


@dataclass
class _Tabella:
    titolo: str
    colonne: list[tuple[str, str]]            # (intestazione, allineamento)
    righe: list[list[str]]
    h: float = 4.6

    def altezza(self, n=None) -> float:
        return 6.5 + (5.0 if self.colonne[0][0] else 0.0) + self.h * (len(self.righe) if n is None else n)

    def dividi(self, spazio: float):
        """(quel che ci sta, il resto)."""
        n = int((spazio - self.altezza(0)) / self.h + 1e-9)
        if n >= len(self.righe):
            return self, None
        if n < 3:
            return None, self
        t = self.titolo if "(segue)" in self.titolo else self.titolo + " (segue)"
        return (_Tabella(self.titolo, self.colonne, self.righe[:n], self.h),
                _Tabella(t, self.colonne, self.righe[n:], self.h))

    def disegna(self, f: Foglio, x: float, y: float, w: float) -> float:
        """Disegna con il bordo alto a `y`; restituisce il bordo basso."""
        h = 2.1
        testata = bool(self.colonne[0][0])
        larghe = [max([larghezza_testo(c, h, True)] + [larghezza_testo(r[i], h) for r in self.righe])
                  for i, (c, _) in enumerate(self.colonne)]
        # L'aria fra le colonne è quella che avanza; se manca, si stringe il corpo.
        k = min(1.0, (w - 2.2 * len(larghe)) / max(sum(larghe), 1e-9))
        h, larghe = h * k, [l * k for l in larghe]
        aria = min(6.0, (w - sum(larghe)) / len(larghe))
        resto = w - sum(larghe) - aria * len(larghe)
        f.testo(x + 1.0, y - 4.2, self.titolo, 2.8, "start", 0.0, "spigolo", True)
        alto = y - 6.5
        basso = y - self.altezza()
        righe = [alto] + ([alto - 5.0] if testata else [])
        y0 = righe[-1]
        for yy in (*righe, *(y0 - self.h * (i + 1) for i in range(len(self.righe)))):
            f.linea(x, yy, x + w, yy, "misura")
        xx = x
        for i, (c, anc) in enumerate(self.colonne):
            largo = larghe[i] + aria + (resto if i == len(self.colonne) - 1 else 0.0)
            f.linea(xx, alto, xx, basso, "misura")
            tx = {"start": xx + aria / 2, "end": xx + larghe[i] + aria / 2,
                  "middle": xx + largo / 2}[anc]
            if testata:
                f.testo(tx, alto - 3.4, c, h, anc, 0.0, "spigolo", True)
            for j, r in enumerate(self.righe):
                f.testo(tx, y0 - self.h * j - self.h / 2 - 0.3 * h, r[i], h, anc, 0.0, "misura")
            xx += largo
        f.linea(x + w, alto, x + w, basso, "misura")
        return basso


def _a_capo(testo: str, h: float, w: float) -> list[str]:
    righe, ora = [], ""
    for parola in testo.split():
        prova = f"{ora} {parola}".strip()
        if ora and larghezza_testo(prova, h) > w:
            righe.append(ora)
            ora = "  " + parola if testo.startswith("•") else parola
        else:
            ora = prova
    return righe + [ora]


@dataclass
class _Note:
    titolo: str
    voci: list[str]
    w: float = COLONNA

    @property
    def righe(self) -> list[str]:
        return [r for v in self.voci for r in _a_capo("• " + v, 2.1, self.w - 3.0)]

    def altezza(self) -> float:
        return 7.0 + 3.3 * len(self.righe)

    def dividi(self, spazio: float):
        return (self, None) if self.altezza() <= spazio else (None, self)

    def disegna(self, f: Foglio, x, y, w) -> float:
        f.testo(x + 1.0, y - 4.2, self.titolo, 2.8, "start", 0.0, "spigolo", True)
        for i, r in enumerate(self.righe):
            f.testo(x + 1.0, y - 8.2 - 3.3 * i, r, 2.1, "start", 0.0, "misura")
        return y - self.altezza()


def _tabelle(g: Progetto) -> list:
    out: list = []
    siglati = [e for v in g.viste for e in v.elementi]
    if siglati or g.forme:
        siglati.sort(key=lambda e: (e.sigla[0] != "F", e.sigla[0], int(e.sigla[1:])))
        righe = []
        for e in siglati:
            c = e.elemento.centro
            righe.append([e.sigla, nome_elemento(e.elemento), misura_elemento(e.elemento),
                          *(numero(v) for v in c), profondita_elemento(e.elemento),
                          nota_elemento(e.elemento)])
        for i, f in enumerate(g.forme, 1):
            molte = f.quante > 1
            righe.append([f"S{i}", f.nome, misura_forma(f),
                          *(("–",) * 3 if molte else (numero(v) for v in f.centro)), "",
                          f"{f.quante} uguali, sugli angoli" if molte else
                          "centro della base" if f.t in ("cono", "rivoluzione") else "centro"
                          + (f", asse {'XYZ'[f.asse]}" if f.t == "toro" else "")])
        colonne = [("Sigla", "start"), ("Elemento", "start"), ("Misura", "start"), ("X", "end"),
                   ("Y", "end"), ("Z", "end"), ("Profondità", "start"), ("Note", "start")]
        if not any(r[-1] for r in righe):
            colonne, righe = colonne[:-1], [r[:-1] for r in righe]
        out.append(_Tabella("ELEMENTI", colonne, righe))
    for e in siglati:
        if e.elemento.punti:
            out.append(_Tabella(
                f"PROFILO DELLA CUPOLA {e.sigla} (larghezze alle varie altezze)",
                [("", "start")] + [("", "end")] * len(e.elemento.punti),
                [["altezza"] + [numero(p[0]) for p in e.elemento.punti],
                 ["asse 1"] + [numero(p[1]) for p in e.elemento.punti],
                 ["asse 2"] + [numero(p[2]) for p in e.elemento.punti]]))
    for i, f in enumerate(g.forme, 1):
        if f.punti:
            out.append(_Tabella(
                f"PROFILO DEL SOLIDO S{i} (diametri alle varie altezze, asse {'XYZ'[f.asse]})",
                [("", "start")] + [("", "end")] * len(f.punti),
                [["altezza"] + [numero(p[0]) for p in f.punti],
                 ["diametro"] + [numero(p[1]) for p in f.punti]]))
    return out


def _note(g: Progetto, soprattutto=()) -> list:
    out = []
    if g.scoperti or soprattutto:
        out.append(_Note("DA VERIFICARE", [*soprattutto, *g.scoperti]))
    voci = ["Quote in millimetri, misurate sul modello 3D e arrotondate al centesimo.",
            "X, Y, Z: coordinate dallo spigolo in basso a sinistra davanti; per gli elementi, "
            "il centro della bocca."]
    if any(l.scarto > 0.005 for l in g.misure.livelli):
        voci.append("Spigoli distanti meno di 0,05 mm hanno una quota sola, quella del più lungo.")
    if g.misure.minuti:
        voci.append(f"{g.misure.minuti} spigoli più corti di 1 mm sono disegnati e non quotati.")
    if any(not v.disegno["nascosti"] and v.piano is None for v in g.viste) and len(g.viste) > 3:
        voci.append("Spigoli nascosti omessi dove le sezioni li mostrano.")
    if g.solo_in_tabella:
        voci.append(f"La profondità di {', '.join(g.solo_in_tabella)} è scritta solo in tabella.")
    out.append(_Note("NOTE", voci))
    return out


# ---------------------------------------------------------------------- fogli


def _cornice(f: Foglio) -> None:
    x0, y0, x1, y1 = CORNICE
    f.polilinea([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "cornice", chiusa=True)


def _cartiglio(f: Foglio, dati: dict, pezzo: str, scala: str, n: int, tot: int) -> None:
    """Riquadro delle iscrizioni in basso a destra (ISO 7200), con il primo diedro."""
    x1, y0 = CORNICE[2], CORNICE[1]
    x0, h = x1 - COLONNA, CARTIGLIO_H
    f.polilinea([(x0, y0), (x1, y0), (x1, y0 + h), (x0, y0 + h)], "sottile", chiusa=True)

    def cella(x, y, w, alto, etichetta, valore, corpo=2.6, grassetto=False):
        f.polilinea([(x, y), (x + w, y), (x + w, y + alto), (x, y + alto)], "misura", chiusa=True)
        f.testo(x + 1.2, y + alto - 2.6, etichetta, 1.7, "start", 0.0, "misura")
        valore = valore or NON_DETTO
        k = min(1.0, (w - 2.4) / max(larghezza_testo(valore, corpo, grassetto), 1e-9))
        f.testo(x + 1.2, y + 1.6, valore, corpo * k, "start", 0.0, "spigolo", grassetto)

    r = h / 4
    cella(x0, y0 + 3 * r, 112, r, "Titolo", dati.get("titolo", ""), 4.2, True)
    cella(x0 + 112, y0 + 3 * r, 40, r, "Foglio", f"{n}/{tot}", 4.2, True)
    cella(x0, y0 + 2 * r, 76, r, "Pezzo", pezzo)
    cella(x0 + 76, y0 + 2 * r, 36, r, "Scala", scala, 3.2, True)
    cella(x0 + 112, y0 + 2 * r, 40, r, "Data", dati.get("data", ""))
    cella(x0, y0 + r, 76, r, "Materiale", dati.get("materiale", ""))
    cella(x0 + 76, y0 + r, 76, r, "Tolleranze generali", dati.get("tolleranza", ""))
    cella(x0, y0, 76, r, "File di origine", dati.get("file", ""))
    cella(x0 + 76, y0, 36, r, "Disegnato da", dati.get("autore", ""))
    f.polilinea([(x0 + 112, y0), (x1, y0), (x1, y0 + r), (x0 + 112, y0 + r)], "misura", chiusa=True)
    # Primo diedro: tronco di cono a sinistra, le due circonferenze a destra.
    c = (x0 + 122.0, y0 + r / 2)
    f.polilinea([(c[0] - 4, c[1] - 1.5), (c[0] + 3, c[1] - 3), (c[0] + 3, c[1] + 3), (c[0] - 4, c[1] + 1.5)],
                "spigolo", chiusa=True)
    for rr in (1.5, 3.0):
        f.cerchio(c[0] + 9.5, c[1], rr, "spigolo")
    f.linea(c[0] - 5.5, c[1], c[0] + 14, c[1], "mezzeria")
    f.linea(c[0] + 9.5, c[1] - 4, c[0] + 9.5, c[1] + 4, "mezzeria")
    f.testo(x1 - 2.0, c[1] - 0.9, "mm", 2.6, "end", 0.0, "spigolo")


@dataclass
class _Pagina:
    """Una prova di impaginazione del primo foglio di un pezzo."""
    s: float
    trio: list
    dove: list[tuple]
    tabelle: tuple | None         # (x, y in alto, colonna intera)
    sezioni: list[tuple]
    iso: tuple | None


def _sposta(b, x, y) -> tuple:
    return b[0] + x, b[1] + y, b[2] + x, b[3] + y


def _sovrapposti(a, b, aria=0.0) -> bool:
    return a[0] < b[2] + aria and b[0] < a[2] + aria and a[1] < b[3] + aria and b[1] < a[3] + aria


def _posto(w, h, occupati, preferenza, xs=(), aria=5.0) -> tuple | None:
    """L'angolo in basso a sinistra di un posto libero w × h, il migliore per `preferenza`.

    Si provano solo gli angoli buoni: a filo della cornice o di qualcosa già posato.
    """
    x0, y0, x1, y1 = CORNICE[0] + 3.0, CORNICE[1] + 3.0, CORNICE[2] - 2.0, CORNICE[3] - 1.0
    X = [*xs, x0, x1 - w] + [v for o in occupati for v in (o[2] + aria, o[0] - aria - w)]
    Y = [y0, y1 - h] + [v for o in occupati for v in (o[3] + aria, o[1] - aria - h)]
    liberi = [(x, y) for x in X for y in Y
              if x >= x0 - 1.0 and y >= y0 - 1.0 and x + w <= x1 + 1.0 and y + h <= y1 + 1e-6
              and not any(_sovrapposti((x, y, x + w, y + h), o, aria - 1e-6) for o in occupati)]
    return min(liberi, key=lambda p: preferenza(*p), default=None)


#: La vista 3D più piccola che si legge, sul lato lungo.
ISO_MIN = 45.0


def _zona_iso(iso, occupati) -> tuple | None:
    """Il posto libero più grande per la vista 3D, con le sue proporzioni."""
    x0, y0, x1, y1 = iso["bbox"]
    lungo = max(x1 - x0, y1 - y0)
    for lato in np.arange(170.0, ISO_MIN - 1.0, -5.0):
        w, h = (x1 - x0) * lato / lungo, (y1 - y0) * lato / lungo
        if (p := _posto(w + 10.0, h + 6.0, occupati, lambda x, y: (-y, -x))) is not None:
            return p[0] + 5.0, p[1] + 3.0, p[0] + 5.0 + w, p[1] + 3.0 + h
    return None


class _Compositore:
    def __init__(self, dati: dict):
        self.dati = dati
        self.fogli: list[Foglio] = []
        self.info: list[tuple[str, str]] = []
        self.viste: list[VistaInTavola] = []

    def nuovo(self, pezzo: str, scala: str) -> Foglio:
        f = Foglio(*A3)
        _cornice(f)
        self.fogli.append(f)
        self.info.append((pezzo, scala))
        return f

    def posa(self, k: int, b: _Blocco, x: float, y: float) -> None:
        self.fogli[-1].incolla(b, x, y)
        self.viste.append(VistaInTavola(k, len(self.fogli) - 1, b.v.id, b.v.nome, b.s, x, y, b.v))

    def pezzo(self, k: int, nome: str, g: Progetto, avvisi=()) -> None:
        trio, altre = g.viste[:3], g.viste[3:]
        blocchi = [*_tabelle(g), *_note(g, avvisi)]
        alte = sum(b.altezza() + 3.0 for b in blocchi)
        prove: list[_Pagina] = []
        for s in SCALE:
            # Un foglio solo vale una scala più piccola, non due.
            if prove and s < prove[0].s / 2.6:
                break
            if not _minimo(trio, s):
                continue
            tre = [_blocco(v, s) for v in trio]
            for colonna in (True, False):
                if (p := self._pagina(tre, s, colonna, alte, altre, g.iso)) is not None:
                    prove.append(p)
            if any(p.tabelle and p.iso for p in prove):
                break
        if not prove:
            raise ValueError(f"il pezzo è troppo grande per il foglio alla scala {scala_testo(SCALE[-1])}")
        # Tutto su un foglio; poi la vista 3D; poi le tabelle; a parità, la scala più grande.
        p = max(prove, key=lambda p: (bool(p.tabelle and p.iso), bool(p.tabelle), bool(p.iso),
                                      p.s, bool(p.sezioni)))
        f = self.nuovo(nome, scala_testo(p.s))
        for b, (x, y) in [*zip(p.trio, p.dove), *p.sezioni]:
            self.posa(k, b, x, y)
        if p.tabelle:
            self._colonna(f, blocchi, *p.tabelle)
            blocchi = []
        if p.iso:
            _assonometria(f, g.iso, p.iso)
        resta = None if p.iso else g.iso
        if altre and not p.sezioni:
            resta = self._altre(k, nome, altre, resta)
        self._foglio_tabelle(nome, blocchi)
        if resta:                                  # la vista 3D non manca mai
            x0, y0, x1, y1 = CORNICE
            _assonometria(self.nuovo(nome, "-"), resta,
                          (x0 + 40.0, y0 + CARTIGLIO_H + 20.0, x1 - 40.0, y1 - 20.0))

    def _pagina(self, tre, s, colonna, alte, altre, iso) -> "_Pagina | None":
        """Il primo foglio di un pezzo a quella scala: dove cadono viste, tabelle, sezioni, 3D.

        Con `colonna` le tabelle hanno tutta la fascia di destra; senza, si mettono
        dove le viste lasciano posto, e le viste possono essere più grandi.
        """
        x0, y0, x1, y1 = CORNICE
        if colonna and alte > y1 - y0 - CARTIGLIO_H - 6.0:
            return None
        dove = self._trio(tre, colonna)
        if dove is None:
            return None
        occupati = [_sposta(b.estensione, *d) for b, d in zip(tre, dove)]
        if colonna:
            occupati.append((x1 - COLONNA, y0, x1, y1))
            tabelle = (x1 - COLONNA, y1 - 1.0, True)
        else:
            occupati.append((x1 - COLONNA, y0, x1, y0 + CARTIGLIO_H))
            posto = _posto(COLONNA - 4.0, alte, occupati, lambda x, y: (-y, -x), xs=[x1 - COLONNA + 2.0])
            tabelle = (posto[0] - 2.0, posto[1] + alte, False) if posto else None
            if posto:
                occupati.append((*posto, posto[0] + COLONNA - 4.0, posto[1] + alte))
        # Le sezioni accanto alle viste, alla stessa scala, solo se ci stanno tutte.
        sezioni, con = [], list(occupati)
        for v in altre if self._accanto(altre, s) else ():
            b = _blocco(v, s)
            e = b.estensione
            # Allineata alla vista che ha la stessa orizzontale, se si può.
            sotto = next((d[0] + e[0] for t, d in zip(tre, dove) if t.v.u == v.u), None)
            posto = _posto(e[2] - e[0], e[3] - e[1], con, lambda x, y: (x != sotto, -y, x),
                           xs=[] if sotto is None else [sotto])
            if posto is None:
                sezioni, con = [], list(occupati)
                break
            sezioni.append((b, (posto[0] - e[0], posto[1] - e[1])))
            con.append((*posto, posto[0] + e[2] - e[0], posto[1] + e[3] - e[1]))
        zona = _zona_iso(iso, con)
        if zona is None and sezioni:
            sezioni, zona = [], _zona_iso(iso, occupati)
        return _Pagina(s, tre, dove, tabelle, sezioni, zona)

    @staticmethod
    def _accanto(altre, s) -> bool:
        """Le sezioni stanno accanto alle viste se su un foglio loro non sarebbero più grandi."""
        if not all(_entra(v, s) for v in altre):
            return False
        return len(altre) <= 2 or not any(all(_entra(v, t) for v in altre) for t in SCALE if t > s)

    # -- le tre viste principali, in primo diedro
    def _trio(self, tre, colonna) -> list[tuple] | None:
        x0, y0, x1, y1 = CORNICE
        x1 -= COLONNA if colonna else 0.0
        F, L, T = (b.estensione for b in tre)
        # Vista da sinistra a destra della frontale, dall'alto sotto (primo diedro).
        dx = F[2] - L[0] + 6.0
        dy = F[1] - T[3] - 5.0
        largo = (min(F[0], T[0]), max(F[2], T[2], dx + L[2]))
        alto = (dy + T[1], max(F[3], L[3]))
        w, h = largo[1] - largo[0], alto[1] - alto[0]
        if w > x1 - x0 - 6.0 or h > y1 - y0 - 6.0:
            return None
        gx, gy = (x1 - x0 - w) / 2, (y1 - y0 - h) / 2
        if not colonna:
            gx, gy = min(14.0, gx), min(8.0, gy)
        ox = x0 + gx - largo[0]
        oy = y1 - gy - alto[1]
        dove = [(ox, oy), (ox + dx, oy), (ox, oy + dy)]
        cartiglio = (CORNICE[2] - COLONNA, y0, CORNICE[2], y0 + CARTIGLIO_H)
        if any(_sovrapposti(_sposta(b.estensione, *d), cartiglio, 2.0) for b, d in zip(tre, dove)):
            return None
        return dove

    def _colonna(self, f, blocchi, x, y, intera) -> None:
        if intera:
            f.linea(x, CORNICE[1], x, CORNICE[3], "sottile")
        for b in blocchi:
            y = b.disegna(f, x + 2.0, y, COLONNA - 4.0) - 3.0

    def _foglio_tabelle(self, nome, blocchi) -> None:
        x0, y0, x1, y1 = CORNICE
        w = (x1 - x0 - 12.0) / 2
        while blocchi:
            f = self.nuovo(nome, "-")
            for col, fondo in ((0, y0 + 4.0), (1, y0 + CARTIGLIO_H + 4.0)):
                y = y1 - 3.0
                while blocchi:
                    qui, resto = blocchi[0].dividi(y - fondo)
                    if qui is None:
                        break
                    y = qui.disegna(f, x0 + 4.0 + col * (w + 4.0), y, w) - 4.0
                    blocchi = ([resto] if resto else []) + blocchi[1:]
                    if resto:
                        break

    # -- sezioni e viste in più
    def _altre(self, k, nome, viste, iso=None):
        """Restituisce la vista 3D se nemmeno qui ha trovato posto."""
        for s in SCALE:
            if not all(_entra(v, s) for v in viste):
                continue
            blocchi = [_blocco(v, s) for v in viste]
            pagine = _impila(blocchi)
            if pagine is not None and (len(pagine) <= 2 or len(pagine) < len(viste) / 2):
                break
        else:
            raise ValueError("le sezioni non stanno in nessun foglio")
        for pagina in pagine:
            self.nuovo(nome, scala_testo(s))
            for b, x, y in pagina:
                self.posa(k, b, x, y)
            occupati = [_sposta(b.estensione, x, y) for b, x, y in pagina]
            occupati.append((CORNICE[2] - COLONNA, CORNICE[1], CORNICE[2], CORNICE[1] + CARTIGLIO_H))
            if iso and (zona := _zona_iso(iso, occupati)):
                _assonometria(self.fogli[-1], iso, zona)
                iso = None
        return iso

    def davanti(self, altro: "_Compositore") -> None:
        """Mette i fogli di `altro` prima dei propri."""
        n = len(altro.fogli)
        for v in self.viste:
            v.foglio += n
        self.fogli = altro.fogli + self.fogli
        self.info = altro.info + self.info

    def chiudi(self) -> Tavola:
        for i, (f, (pezzo, scala)) in enumerate(zip(self.fogli, self.info), 1):
            _cartiglio(f, self.dati, pezzo, scala, i, len(self.fogli))
        return Tavola(self.fogli, self.viste)


def _misure_vista(v, s):
    x0, y0, x1, y1 = v.disegno["bbox"]
    return (x1 - x0) * s, (y1 - y0) * s


def _entra(v, s) -> bool:
    w, h = _misure_vista(v, s)
    return w < 370.0 and h < 215.0


def _minimo(trio, s) -> bool:
    """Scarta subito le scale a cui non ci starebbe nemmeno il pezzo senza quote."""
    (w, h), (l, _), (_, p) = (_misure_vista(v, s) for v in trio)
    return w + l + 20.0 < 380.0 and h + p + 20.0 < 268.0


def _impila(blocchi):
    """Le viste a file, da sinistra a destra; None se una non sta da sola nel foglio."""
    x0, y0, x1, y1 = CORNICE
    x0, y0, x1, y1 = x0 + 5.0, y0 + 4.0, x1 - 5.0, y1 - 5.0
    tetto = CORNICE[1] + CARTIGLIO_H + 4.0
    pagine, resto = [], list(blocchi)
    while resto:
        file, y = [], y1
        while resto:
            fila, w, h = [], 0.0, 0.0
            for b in resto:
                e = b.estensione
                nw, nh = w + (8.0 if fila else 0.0) + e[2] - e[0], max(h, e[3] - e[1])
                largo = x1 - x0 - (COLONNA if y - nh < tetto else 0.0)
                if nw > largo or y - nh < y0:
                    break
                fila.append(b)
                w, h = nw, nh
            if not fila:
                break
            file.append((fila, w, h, x1 - x0 - (COLONNA if y - h < tetto else 0.0)))
            resto = resto[len(fila):]
            y -= h + 7.0
        if not file:
            return None
        avanza = max(0.0, (y + 7.0 - (tetto if y + 7.0 > tetto else y0)) / (len(file) + 1))
        # Una fila larga quanto il foglio non scende mai all'altezza del cartiglio.
        sotto = y1
        for i, (_, _, h, largo) in enumerate(file, 1):
            sotto -= h
            if largo > x1 - x0 - COLONNA:
                avanza = min(avanza, max(0.0, (sotto - tetto) / i))
            sotto -= 7.0
        y, pagina = y1, []
        for fila, w, h, largo in file:
            y -= min(avanza, 12.0)
            aria = (largo - w) / (len(fila) + 1)
            x = x0
            for b in fila:
                e = b.estensione
                x += aria
                # Le viste di una fila si allineano sullo zero in basso.
                pagina.append((b, x - e[0], y - h + (h - (e[3] - e[1])) / 2 - e[1]))
                x += e[2] - e[0] + 8.0
            y -= h + 7.0
        pagine.append(pagina)
    return pagine


def _assonometria(f: Foglio, iso: dict, zona) -> None:
    x0, y0, x1, y1 = iso["bbox"]
    zx0, zy0, zx1, zy1 = zona
    s = min((zx1 - zx0) / max(x1 - x0, 1e-9), (zy1 - zy0) / max(y1 - y0, 1e-9))
    cx, cy = (zx0 + zx1) / 2 - (x0 + x1) / 2 * s, (zy0 + zy1) / 2 - (y0 + y1) / 2 * s
    for p in iso["visibili"]:
        P = punti_primitiva(p) * s + (cx, cy)
        f.polilinea(P.tolist(), "sottile")


def _intervallo(fogli) -> str:
    a, b = min(fogli) + 1, max(fogli) + 1
    return str(a) if a == b else f"{a}–{b}"


def _distinta(dati, coppie, nomi, dove) -> _Compositore:
    """I fogli della distinta. `dove`: per ogni pezzo, in che fogli sta (testo)."""
    c = _Compositore(dati)
    f = c.nuovo("Distinta", "-")
    x0, y0, x1, y1 = CORNICE
    righe = []
    for (p, g), nome, foglio in zip(coppie, nomi, dove):
        lati = p.topo.alto - p.topo.basso
        righe.append([nome, str(p.quantita), " × ".join(numero(v) for v in lati),
                      numero(abs(p.topo.volume) / 1000.0), foglio,
                      "" if not g.scoperti else "da verificare"])
    tab = _Tabella("DISTINTA", [("Pezzo", "start"), ("Quantità", "end"), ("Ingombro X × Y × Z", "start"),
                                ("Volume cm³", "end"), ("Foglio", "end"), ("Stato", "start")], righe, 5.2)
    if not any(r[-1] for r in righe):
        tab = _Tabella("DISTINTA", tab.colonne[:-1], [r[:-1] for r in righe], 5.2)
    y = y1 - 4.0
    prima, resto = tab.dividi(y1 - y0 - 100.0)
    alto = prima.disegna(f, x0 + 5.0, y, x1 - x0 - 10.0) - 6.0
    n = min(len(coppie), 8)
    colonne = min(n, 4) if n != 4 else 2
    file = math.ceil(n / colonne)
    zona = (x0 + 6.0, y0 + CARTIGLIO_H + 8.0, x1 - 6.0, alto)
    w, h = (zona[2] - zona[0]) / colonne, (zona[3] - zona[1]) / file
    for i in range(n):
        zx, zy = zona[0] + w * (i % colonne), zona[3] - h * (i // colonne + 1)
        _assonometria(f, coppie[i][1].iso, (zx + 6.0, zy + 11.0, zx + w - 6.0, zy + h - 4.0))
        corpo = 3.0 * min(1.0, (w - 6.0) / max(larghezza_testo(nomi[i], 3.0, True), 1e-9))
        f.testo(zx + w / 2, zy + 4.0, nomi[i], corpo, "middle", 0.0, "spigolo", True)
    if resto:
        c._foglio_tabelle("Distinta", [resto])
    return c


def nomi_dei_pezzi(coppie, scelti=()) -> list[str]:
    """Il nome scritto da chi disegna; dove manca, il numero. Mai due pezzi con lo stesso."""
    unico = len(coppie) == 1 and coppie[0][0].quantita == 1
    dati = [" ".join(str(n).split()) for n in scelti or ()]
    dati += [""] * (len(coppie) - len(dati))
    dati = dati[:len(coppie)]
    nomi = ["" if d else "Pezzo unico" if unico else f"Pezzo {i}" for i, d in enumerate(dati, 1)]
    presi = set(filter(None, nomi))
    for i, d in enumerate(dati):
        if d:
            nome, n = d, 2
            while nome in presi:
                nome, n = f"{d} ({n})", n + 1
            nomi[i] = nome
            presi.add(nome)
    return nomi


def componi(coppie, cartiglio: dict, avvisi: dict[int, list[str]] | None = None) -> Tavola:
    """I fogli di tutti i pezzi: `coppie` = [(Pezzo, Progetto)].

    `cartiglio` porta le voci del riquadro e, sotto `pezzi`, i nomi dei pezzi in ordine.
    `avvisi` sono le voci in più da scrivere fra le cose da verificare, per pezzo.
    """
    c = _Compositore(cartiglio)
    nomi = nomi_dei_pezzi(coppie, cartiglio.get("pezzi"))
    estesi = [n + (f" ({p.quantita} uguali)" if p.quantita > 1 else "") for n, (p, _) in zip(nomi, coppie)]
    dove = []
    for i, ((_, g), nome) in enumerate(zip(coppie, estesi)):
        primo = len(c.fogli)
        c.pezzo(i, nome, g, (avvisi or {}).get(i, ()))
        dove.append((primo, len(c.fogli) - 1))
    if len(coppie) > 1:
        # Quanti fogli prende la distinta non dipende dai numeri che ci si scrivono.
        n = len(_distinta(cartiglio, coppie, estesi, ["888–888"] * len(coppie)).fogli)
        dove = [(a + n, b + n) for a, b in dove]
        c.davanti(_distinta(cartiglio, coppie, estesi, [_intervallo(d) for d in dove]))
    tavola = c.chiudi()
    tavola.nomi, tavola.dove = nomi, [_intervallo(d) for d in dove]
    return tavola
