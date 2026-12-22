"""Topologia di una mesh: quali spigoli sono del pezzo e quali della tassellazione.

Una mesh esportata è fatta di triangoli, e un triangolo non distingue lo spigolo
di una scatola dalla sfaccettatura di un cilindro. Tutto quello che segue — viste,
quote, controlli — ha bisogno di quella distinzione, e la prende da qui.

Ogni spigolo interno riceve una classe:

* `PIATTO`  — i due triangoli sono lo stesso piano;
* `DOLCE`   — sfaccettatura di una superficie curva: non è una linea del pezzo;
* `VIVO`    — spigolo vero;
* `BORDO`   — la mesh lì è aperta (un pezzo chiuso non ne ha).

Nessun numero di un pezzo: solo tolleranze di lettura, dichiarate.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np

from core.mesh.mesh import Mesh, salda

PIATTO, DOLCE, VIVO, BORDO = 0, 1, 2, 3

#: Sotto questo angolo due triangoli adiacenti sono complanari.
ANGOLO_PIATTO = 0.5

#: Scarto dal piano del vicino sotto il quale l'angolo non significa niente: è la
#: risoluzione del file (Tinkercad scrive tre decimali) e un triangolo sottile può
#: avere una normale qualsiasi restando nel piano.
SCARTO_PIATTO = 2e-3

#: Oltre questo angolo lo spigolo è vivo comunque. Un cilindro Tinkercad ha 20 lati
#: di fabbrica (18°) e se ne fanno anche da 12 (30°).
ANGOLO_VIVO = 31.0

#: Quante facce piane distinte deve avere una superficie sfaccettata per essere
#: letta come curva. Un tetto a due falde ne ha due: il colmo è una linea vera.
FACCE_DI_UNA_CURVA = 6


@dataclass(frozen=True)
class Topologia:
    V: np.ndarray
    F: np.ndarray
    N: np.ndarray               # normali unitarie delle facce
    A: np.ndarray               # aree
    spigoli: np.ndarray         # (E, 2) vertici
    facce_spigolo: np.ndarray   # (E, 2) facce; -1 se manca la seconda
    classe: np.ndarray          # (E,)
    angolo: np.ndarray          # (E,) diedro in gradi
    corpo: np.ndarray           # (F,) componente connessa
    piano: np.ndarray           # (F,) regione complanare
    superficie: np.ndarray      # (F,) regione delimitata da spigoli vivi
    chiusa: bool
    piane: np.ndarray           # per regione: è una faccia piana del pezzo, non una striscia
    viva: np.ndarray            # maschera: facce del file sopravvissute alla saldatura

    @classmethod
    def da_mesh(cls, mesh: Mesh) -> "Topologia":
        return cls.da_triangoli(mesh.vertices, mesh.faces)

    @classmethod
    def da_triangoli(cls, vertici: np.ndarray, facce: np.ndarray) -> "Topologia":
        V, F, viva = salda(np.asarray(vertici, dtype=float), np.asarray(facce, dtype=int))
        N, A = _normali(V, F)
        coppie, ff, chiusa = _adiacenze(F)
        interni = ff[:, 1] >= 0
        f1, f2 = ff[interni, 0], ff[interni, 1]
        angolo = np.full(len(coppie), 180.0)
        angolo[interni] = np.degrees(np.arccos(np.clip((N[f1] * N[f2]).sum(1), -1, 1)))

        # Una regione piana cresce dal suo triangolo più grande e si confronta sempre
        # con *quel* piano: passando di vicino in vicino, un raccordo fitto si
        # scioglierebbe un micron alla volta nella faccia accanto.
        piano = _regioni_piane(V, F, N, A, coppie, ff)
        piatto = np.zeros(len(coppie), dtype=bool)
        piatto[interni] = piano[f1] == piano[f2]

        forse = interni & ~piatto & (angolo <= ANGOLO_VIVO)
        gruppo = _etichette(len(F), ff[piatto | forse])
        quante = np.zeros(gruppo.max() + 1 if len(gruppo) else 0, dtype=int)
        if len(piano):
            primi = np.unique(piano, return_index=True)[1]
            np.add.at(quante, gruppo[primi], 1)
        dolce = forse.copy()
        if forse.any():
            dolce[forse] = quante[gruppo[ff[forse, 0]]] >= FACCE_DI_UNA_CURVA

        piane = _facce_piane(N, A, piano, ff, dolce, interni & ~piatto & ~dolce)
        dolce &= ~_spigoli_di_piano(V, coppie, ff, angolo, piano, piane, dolce)

        classe = np.full(len(coppie), VIVO)
        classe[dolce] = DOLCE
        classe[piatto] = PIATTO
        classe[~interni] = BORDO
        return cls(V=V, F=F, N=N, A=A, spigoli=coppie, facce_spigolo=ff, classe=classe,
                   angolo=angolo, corpo=_etichette(len(F), ff[interni]), piano=piano,
                   superficie=_etichette(len(F), ff[piatto | dolce]), chiusa=chiusa,
                   viva=viva, piane=piane)

    # -- viste derivate ----------------------------------------------------

    @cached_property
    def baricentri(self) -> np.ndarray:
        return self.V[self.F].mean(axis=1)

    @property
    def basso(self) -> np.ndarray:
        return self.V[np.unique(self.F)].min(axis=0)

    @property
    def alto(self) -> np.ndarray:
        return self.V[np.unique(self.F)].max(axis=0)

    @property
    def volume(self) -> float:
        # Riferito a un vertice e non all'origine: lontano dall'origine la somma
        # perderebbe cifre proprio dove serve confrontarla.
        t = self.V[self.F] - self.V[self.F[0, 0]]
        return float(abs(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum()) / 6.0)

    def sotto(self, facce: np.ndarray) -> "Topologia":
        """La topologia di un sottoinsieme di facce (un pezzo, un corpo)."""
        return Topologia.da_triangoli(self.V, self.F[facce])

    def trasformata(self, R: np.ndarray, t: np.ndarray | None = None) -> "Topologia":
        """Lo stesso pezzo in un altro riferimento. La topologia non cambia."""
        from dataclasses import replace
        V = self.V @ np.asarray(R, dtype=float).T
        return replace(self, V=V if t is None else V + t, N=self.N @ np.asarray(R).T)


def _normali(V, F):
    if len(F) == 0:
        return np.zeros((0, 3)), np.zeros(0)
    c = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    n = np.linalg.norm(c, axis=1)
    return c / np.maximum(n, 1e-300)[:, None], n / 2.0


def _adiacenze(F):
    """Spigoli unici con le due facce che li condividono, e se la mesh è chiusa.

    Uno spigolo con più di due facce (due corpi che si toccano lungo una linea)
    si scompone in coppie, appaiando percorrenze opposte: ogni superficie resta
    connessa con sé stessa e non con l'altra che la sfiora.
    """
    if len(F) == 0:
        return np.zeros((0, 2), int), np.zeros((0, 2), int), False
    n = len(F)
    orientati = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    padrone = np.tile(np.arange(n), 3)
    ordinati = np.sort(orientati, axis=1)
    diretto = orientati[:, 0] == ordinati[:, 0]
    unici, indice, conta = np.unique(ordinati, axis=0, return_inverse=True, return_counts=True)
    indice = indice.reshape(-1)
    ordine = np.lexsort((~diretto, indice))
    inizio = np.concatenate([[0], np.cumsum(conta)[:-1]])

    due = conta == 2
    coppie = [unici[due]]
    facce = [np.stack([padrone[ordine[inizio[due]]], padrone[ordine[inizio[due] + 1]]], axis=1)]
    for e in np.nonzero(~due)[0]:
        blocco = ordine[inizio[e]:inizio[e] + conta[e]]
        avanti = [padrone[k] for k in blocco if diretto[k]]
        indietro = [padrone[k] for k in blocco if not diretto[k]]
        while avanti or indietro:
            a = avanti.pop() if avanti else indietro.pop()
            b = indietro.pop() if indietro else -1
            coppie.append(unici[e][None])
            facce.append(np.array([[a, b]]))
    ff = np.concatenate(facce)
    return np.concatenate(coppie), ff, bool((ff[:, 1] >= 0).all())


def _regioni_piane(V, F, N, A, coppie, ff) -> np.ndarray:
    vicini: list[list[int]] = [[] for _ in range(len(F))]
    for a, b in ff:
        if b >= 0:
            vicini[a].append(int(b))
            vicini[b].append(int(a))
    limite = np.cos(np.radians(ANGOLO_PIATTO))
    et = np.full(len(F), -1)
    k = 0
    for seme in np.argsort(-A):
        if et[seme] >= 0:
            continue
        n, o = N[seme], V[F[seme, 0]]
        fuori = np.abs((V - o) @ n)
        et[seme] = k
        fronte = [int(seme)]
        while fronte:
            for g in vicini[fronte.pop()]:
                if et[g] >= 0:
                    continue
                cos, s = float(N[g] @ n), fuori[F[g]].max()
                # La normale di un triangolo sottile non significa niente: per lui
                # conta solo che i vertici stiano nel piano.
                if (cos > limite and s < 5 * SCARTO_PIATTO) or (cos > 0 and s < SCARTO_PIATTO):
                    et[g] = k
                    fronte.append(g)
        k += 1
    return et


def _facce_piane(N, A, piano, ff, dolce, vivo) -> np.ndarray:
    """Quali regioni complanari sono facce del pezzo e quali strisce di una curva.

    Una striscia confina attraverso spigoli dolci con strisce larghe come lei; una
    faccia vera confina con strisce molto più piccole. Fuori dagli assi non basta —
    su una cupola tagliata le faccette hanno aree diversissime — e si chiede in più
    che la regione faccia spigolo con almeno due facce dritte.
    """
    area = np.bincount(piano, A)
    n = np.stack([np.bincount(piano, A * N[:, k]) for k in range(3)], 1)
    dritta = np.abs(n).max(1) / np.maximum(np.linalg.norm(n, axis=1), 1e-300) \
        > np.cos(np.radians(ANGOLO_PIATTO))
    grande = np.zeros(len(area))
    a, b = piano[ff[dolce, 0]], piano[ff[dolce, 1]]
    np.maximum.at(grande, a, area[b])
    np.maximum.at(grande, b, area[a])
    larga = (area > 2.0 * grande) & (area > 1e-4)
    sicure = (area > 4.0 * grande) & larga & (dritta | (area > 20.0 * grande))
    p, q = piano[ff[vivo, 0]], piano[ff[vivo, 1]]
    accanto: dict[int, set[int]] = {}
    for x, y in np.concatenate([np.stack([p, q], 1), np.stack([q, p], 1)]):
        if sicure[y] and dritta[y]:
            accanto.setdefault(int(x), set()).add(int(y))
    due = np.array([len(accanto.get(r, ())) >= 2 for r in range(len(area))], bool)
    return sicure | (larga & due)


def _spigoli_di_piano(V, coppie, ff, angolo, piano, piane, dolce) -> np.ndarray:
    """Spigoli dolci fra una faccia piana e una curva che non le è tangente.

    Un raccordo tangente comincia con un passo non più grande dei suoi; se il primo
    angolo è più grande, lì c'è una linea.
    """
    out = np.zeros(len(coppie), bool)
    k = np.nonzero(dolce)[0]
    if len(k) == 0:
        return out
    lung = np.linalg.norm(V[coppie[k, 0]] - V[coppie[k, 1]], axis=1)
    p, q = piano[ff[k, 0]], piano[ff[k, 1]]
    fra_strisce = ~piane[p] & ~piane[q]
    passo: dict[int, list[tuple[float, float]]] = {}
    for i in np.nonzero(fra_strisce)[0]:
        for r in (int(p[i]), int(q[i])):
            passo.setdefault(r, []).append((float(lung[i]), float(angolo[k[i]])))
    for i in np.nonzero(piane[p] != piane[q])[0]:
        striscia = int(q[i]) if piane[p[i]] else int(p[i])
        if striscia in passo:
            tipico = max(passo[striscia])[1]       # l'angolo sul lato più lungo
            out[k[i]] = angolo[k[i]] > 1.5 * tipico + 1.0
    return out


def _etichette(n: int, coppie: np.ndarray) -> np.ndarray:
    """Componenti connesse, per propagazione del minimo con salto di puntatore."""
    et = np.arange(n)
    if len(coppie) == 0:
        return et
    a, b = coppie[:, 0], coppie[:, 1]
    while True:
        m = np.minimum(et[a], et[b])
        nuovo = et.copy()
        np.minimum.at(nuovo, et[a], m)
        np.minimum.at(nuovo, et[b], m)
        np.minimum.at(nuovo, a, m)
        np.minimum.at(nuovo, b, m)
        while True:
            salto = nuovo[nuovo]
            if (salto == nuovo).all():
                break
            nuovo = salto
        if (nuovo == et).all():
            break
        et = nuovo
    return np.unique(et, return_inverse=True)[1].reshape(-1)
