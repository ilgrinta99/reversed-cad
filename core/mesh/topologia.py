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
        angolo = np.full(len(coppie), 180.0)
        f1, f2 = ff[interni, 0], ff[interni, 1]
        angolo[interni] = np.degrees(np.arccos(np.clip((N[f1] * N[f2]).sum(1), -1, 1)))

        # Il triangolo più grande dice dov'è il piano; quanto se ne scosta il
        # vertice opposto dell'altro dice se il diedro è vero o è rumore.
        grande = np.where(A[f1] >= A[f2], f1, f2)
        piccolo = np.where(A[f1] >= A[f2], f2, f1)
        a = coppie[interni, 0]
        scarto = np.abs(((V[F[piccolo]] - V[a][:, None]) * N[grande][:, None]).sum(2)).max(1)
        ripiegato = angolo[interni] > 90.0
        piatto = np.zeros(len(coppie), dtype=bool)
        piatto[interni] = (angolo[interni] < ANGOLO_PIATTO) | \
            ((scarto < SCARTO_PIATTO) & ~ripiegato)

        forse = interni & ~piatto & (angolo <= ANGOLO_VIVO)
        piano = _etichette(len(F), ff[piatto])
        gruppo = _etichette(len(F), ff[piatto | forse])
        quante = np.zeros(gruppo.max() + 1 if len(gruppo) else 0, dtype=int)
        if len(piano):
            primi = np.unique(piano, return_index=True)[1]
            np.add.at(quante, gruppo[primi], 1)
        dolce = forse.copy()
        if forse.any():
            dolce[forse] = quante[gruppo[ff[forse, 0]]] >= FACCE_DI_UNA_CURVA

        classe = np.full(len(coppie), VIVO)
        classe[dolce] = DOLCE
        classe[piatto] = PIATTO
        classe[~interni] = BORDO
        return cls(V=V, F=F, N=N, A=A, spigoli=coppie, facce_spigolo=ff, classe=classe,
                   angolo=angolo, corpo=_etichette(len(F), ff[interni]), piano=piano,
                   superficie=_etichette(len(F), ff[piatto | dolce]), chiusa=chiusa,
                   viva=viva)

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
