"""Dalla mesh ai pezzi da disegnare.

Un file esportato contiene *corpi* (superfici connesse), non pezzi. Quattro
colonnine appoggiate dentro una scatola sono quattro corpi e un pezzo solo; un
coperchio messo di fianco è un altro pezzo. La differenza la fa il contatto.

Il nome di gruppo del file, quando c'è, separa: Tinkercad scrive un oggetto per
ogni forma del progetto, e due oggetti appoggiati restano due oggetti.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import manifold3d
import numpy as np

from core.mesh.mesh import Mesh
from core.mesh.topologia import Topologia

#: Distanza sotto la quale due corpi si toccano, in mm.
CONTATTO = 0.05
#: Quota di pareti verticali che deve avere la stessa direzione per raddrizzare.
MAGGIORANZA = 0.5


@dataclass(frozen=True)
class Pezzo:
    topo: Topologia           # origine nell'angolo basso-sinistro-avanti
    quantita: int
    corpi: int
    rotazione_z: float        # gradi applicati per raddrizzarlo sul foglio
    gruppo: str               # nome nel file, se c'è


def pezzi(mesh: Mesh) -> list[Pezzo]:
    """I pezzi, dal più grande, con i ripetuti contati una volta."""
    out: list[Pezzo] = []
    for topo, quanti, nome in solidi(mesh):
        topo, gradi = _raddrizza(topo)
        topo = topo.trasformata(np.eye(3), -topo.basso)
        for i, p in enumerate(out):
            if p.corpi == quanti and _uguali(p.topo, topo):
                out[i] = Pezzo(p.topo, p.quantita + 1, p.corpi, p.rotazione_z, p.gruppo)
                break
        else:
            out.append(Pezzo(topo, 1, quanti, gradi, nome))
    return sorted(out, key=lambda p: -float(np.prod(p.topo.alto - p.topo.basso)))


def solidi(mesh: Mesh) -> list[tuple[Topologia, int, str]]:
    """I solidi del file dove il file li mette: (solido, corpi che lo formano, nome)."""
    t = Topologia.da_mesh(mesh)
    if not len(t.F):
        return []
    gruppo = _gruppo_per_faccia(mesh, t)
    corpi = [np.nonzero(t.corpo == k)[0] for k in range(int(t.corpo.max()) + 1)]
    return [(_solido(t, facce), quanti,
             mesh.group_names[gruppo[facce[0]]] if mesh.group_names and gruppo[facce[0]] >= 0 else "")
            for facce, quanti in _unisci(t, corpi, gruppo)]


def _gruppo_per_faccia(mesh: Mesh, t: Topologia) -> np.ndarray:
    if mesh.group_names and len(mesh.face_group) == len(t.viva):
        return np.asarray(mesh.face_group)[t.viva]
    return np.full(len(t.F), -1)


def _unisci(t, corpi, gruppo):
    padre = list(range(len(corpi)))

    def radice(i):
        while padre[i] != i:
            i = padre[i]
        return i

    lo = [t.V[t.F[f]].min((0, 1)) for f in corpi]
    hi = [t.V[t.F[f]].max((0, 1)) for f in corpi]
    for i in range(len(corpi)):
        for j in range(i):
            if radice(i) == radice(j) or gruppo[corpi[i][0]] != gruppo[corpi[j][0]]:
                continue
            if (lo[i] > hi[j] + CONTATTO).any() or (lo[j] > hi[i] + CONTATTO).any():
                continue
            if si_toccano(t.V[t.F[corpi[i]]], t.V[t.F[corpi[j]]]):
                padre[radice(i)] = radice(j)
    insiemi: dict[int, list[int]] = {}
    for i in range(len(corpi)):
        insiemi.setdefault(radice(i), []).append(i)
    return [(np.sort(np.concatenate([corpi[k] for k in g])), len(g)) for g in insiemi.values()]


def _solido(t: Topologia, facce: np.ndarray) -> Topologia:
    """Il pezzo come solido unico, orientato verso l'esterno.

    I corpi di un progetto Tinkercad si compenetrano: una colonnina entra nella
    parete a cui è appoggiata. Le facce dentro il materiale non esistono nel pezzo,
    e la somma dei volumi conterebbe due volte la parte comune: si fondono.
    """
    if not t.chiusa:
        solo = t.sotto(facce)
        if not solo.chiusa:
            return solo                     # senza un dentro e un fuori non si fonde
        t, facce = solo, np.arange(len(solo.F))
    corpi = [t.F[facce[t.corpo[facce] == k]] for k in np.unique(t.corpo[facce])]
    pieni, vuoti = [], []
    for F in corpi:
        (pieni if _volume(t.V, F) > 0 else vuoti).append(F)
    # Una superficie rivolta in dentro è una camera solo se sta dentro un altro
    # corpo; altrimenti è un corpo scritto con l'orientamento opposto.
    camere = []
    for F in vuoti:
        q = t.V[F[:1, 0]]
        if any(interni(q, t.V[G]).any() for G in corpi if G is not F):
            camere.append(F)
        else:
            pieni.append(F[:, ::-1])
    if len(pieni) == 1:
        return Topologia.da_triangoli(t.V, np.vstack(pieni + camere))
    solidi = [_manifold(t.V, F) for F in pieni]
    for F in camere:
        camera = _manifold(t.V, F[:, ::-1])
        q = t.V[F[:1, 0]]
        solidi = [s - camera if interni(q, t.V[G]).any() else s for s, G in zip(solidi, pieni)]
    unione = manifold3d.Manifold.batch_boolean(solidi, manifold3d.OpType.Add)
    if unione.status() != manifold3d.Error.NoError or unione.is_empty():
        raise ValueError(f"i corpi del pezzo non si fondono in un solido: {unione.status()}")
    m = unione.to_mesh64()
    return Topologia.da_triangoli(np.asarray(m.vert_properties)[:, :3],
                                  np.asarray(m.tri_verts).astype(int))


def _volume(V, F) -> float:
    T = V[F] - V[F[0, 0]]
    return float(np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() / 6.0)


def _manifold(V, F):
    usati, idx = np.unique(F, return_inverse=True)
    m = manifold3d.Manifold(manifold3d.Mesh64(
        vert_properties=np.ascontiguousarray(V[usati]),
        tri_verts=np.ascontiguousarray(idx.reshape(-1, 3).astype(np.uint64))))
    if m.status() != manifold3d.Error.NoError:
        raise ValueError(f"un corpo del pezzo non è un solido chiuso: {m.status()}")
    return m


def si_toccano(A: np.ndarray, B: np.ndarray) -> bool:
    """Un vertice o un baricentro di uno è sulla superficie, o dentro, l'altro."""
    for P, T in ((A, B), (B, A)):
        Q = np.unique(np.vstack([P.reshape(-1, 3), P.mean(1)]), axis=0)
        lo, hi = T.min((0, 1)) - CONTATTO, T.max((0, 1)) + CONTATTO
        Q = Q[((Q >= lo) & (Q <= hi)).all(1)]
        for k in range(0, len(Q), 256):
            q = Q[k:k + 256]
            if (distanza(q, T) <= CONTATTO).any() or interni(q, T).any():
                return True
    return False


def distanza(Q: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Distanza di ogni punto dalla superficie T (triangoli). Esatta."""
    a, b, c = T[None, :, 0], T[None, :, 1], T[None, :, 2]
    q = Q[:, None]
    n = np.cross(b - a, c - a)
    nn = np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-300)
    n = n / nn
    piano = ((q - a) * n).sum(2)
    dentro = np.ones(piano.shape, bool)
    d = np.full(piano.shape, np.inf)
    for p, r in ((a, b), (b, c), (c, a)):
        e = r - p
        dentro &= (np.cross(np.broadcast_to(e, (len(Q),) + e.shape[1:]), q - p) * n).sum(2) >= 0
        s = np.clip(((q - p) * e).sum(2) / np.maximum((e * e).sum(2), 1e-300), 0, 1)
        d = np.minimum(d, np.linalg.norm(q - p - e * s[:, :, None], axis=2))
    valido = nn[:, :, 0] > 1e-12
    return np.where(dentro & valido, np.abs(piano), d).min(1)


def interni(Q: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Punti dentro una superficie chiusa (angolo solido totale)."""
    a, b, c = (T[None, :, k] - Q[:, None] for k in range(3))
    la, lb, lc = (np.linalg.norm(v, axis=2) for v in (a, b, c))
    num = (a * np.cross(b, c)).sum(2)
    den = la * lb * lc + (a * b).sum(2) * lc + (b * c).sum(2) * la + (c * a).sum(2) * lb
    return np.abs(2 * np.arctan2(num, den).sum(1)) > 2 * math.pi


def _raddrizza(t: Topologia) -> tuple[Topologia, float]:
    """Gira il pezzo attorno a Z se le sue pareti piane sono oblique rispetto agli assi."""
    vert = np.abs(t.N[:, 2]) < 1e-3
    # Solo le pareti piane vere: le sfaccettature di un cilindro puntano ovunque.
    area_piano = np.bincount(t.piano, t.A)
    sup = np.zeros(int(t.superficie.max()) + 1)
    np.maximum.at(sup, t.superficie, area_piano[t.piano])
    totale = np.bincount(t.superficie, t.A)
    vert &= (sup / np.maximum(totale, 1e-12))[t.superficie] > 0.999
    if not vert.any():
        return t, 0.0
    ang = np.degrees(np.arctan2(t.N[vert, 1], t.N[vert, 0])) % 90.0
    pesi = t.A[vert]
    guida = ang[pesi.argmax()]
    vicini = np.abs((ang - guida + 45) % 90 - 45) < 0.05
    if pesi[vicini].sum() < MAGGIORANZA * pesi.sum():
        return t, 0.0
    scarti = (ang[vicini] - guida + 45) % 90 - 45
    gradi = float(guida + np.average(scarti, weights=pesi[vicini]))
    gradi = gradi - 90 if gradi > 45 else gradi
    gradi = round(gradi, 3)
    if abs(gradi) < 0.02:
        return t, 0.0
    c, s = math.cos(math.radians(gradi)), math.sin(math.radians(gradi))
    return t.trasformata(np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]])), -gradi


def _uguali(a: Topologia, b: Topologia, tol: float = 5e-3) -> bool:
    """Stessa forma nella stessa posa: ogni vertice dell'uno sta su uno dell'altro."""
    if np.abs(a.alto - b.alto).max() > tol or abs(a.volume - b.volume) > 1e-3 * max(a.volume, 1e-9):
        return False
    for P, T in ((a, b), (b, a)):
        Q = P.V[np.unique(P.F)]
        for k in range(0, len(Q), 256):
            if (distanza(Q[k:k + 256], T.V[T.F]) > tol).any():
                return False
    return True
