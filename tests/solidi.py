"""Solidi di prova a geometria nota: qui la risposta giusta si sa a priori."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from ezdxf.math.triangulation import mapbox_earcut_2d

from core.mesh.mesh import Mesh, costruisci


def rettangolo(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def ellisse(cx, cy, a, b, n=48):
    return [(cx + a * math.cos(2 * math.pi * k / n), cy + b * math.sin(2 * math.pi * k / n))
            for k in range(n)]


def cerchio(cx, cy, r, n=48):
    return ellisse(cx, cy, r, r, n)


def asola(cx, cy, lunghezza, larghezza, n=24):
    r, m = larghezza / 2, (lunghezza - larghezza) / 2
    destra = [(cx + m + r * math.cos(t), cy + r * math.sin(t))
              for t in np.linspace(-math.pi / 2, math.pi / 2, n)]
    return destra + [(2 * cx - x, 2 * cy - y) for x, y in destra]


def _antiorario(p):
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))
    return p if area > 0 else p[::-1]


def _tappo(fuori, fori, z, su):
    tri = []
    for t in mapbox_earcut_2d(fuori, fori):
        t = _antiorario([(p[0], p[1]) for p in t])
        tri.append([(x, y, z) for x, y in (t if su else t[::-1])])
    return tri


def _parete(anello, z0, z1, esterna=True):
    p = _antiorario(list(anello))
    p = p if esterna else p[::-1]
    out = []
    for a, b in zip(p, p[1:] + p[:1]):
        out += [[(*a, z0), (*b, z0), (*b, z1)], [(*a, z0), (*b, z1), (*a, z1)]]
    return out


def estruso(fuori, z0, z1, fori=()):
    """Estrusione di un profilo con fori passanti. Triangoli orientati verso fuori."""
    fuori, fori = list(fuori), [list(f) for f in fori]
    tri = _tappo(fuori, fori, z1, True) + _tappo(fuori, fori, z0, False)
    tri += _parete(fuori, z0, z1)
    for f in fori:
        tri += _parete(f, z0, z1, esterna=False)
    return tri


def con_tasca(fuori, z0, z1, tasca, fondo):
    """Un prisma con una tasca cieca aperta in alto, dal piano z1 fino a z=fondo."""
    return (_tappo(list(fuori), [list(tasca)], z1, True)
            + _tappo(list(fuori), [], z0, False) + _parete(fuori, z0, z1)
            + _parete(tasca, fondo, z1, esterna=False) + _tappo(list(tasca), [], fondo, True))


def ruota(tri, asse, gradi):
    c, s = math.cos(math.radians(gradi)), math.sin(math.radians(gradi))
    i, j = [k for k in range(3) if k != asse]
    if asse == 1:
        i, j = j, i
    out = []
    for t in tri:
        nuovo = []
        for p in t:
            q = list(p)
            q[i], q[j] = c * p[i] - s * p[j], s * p[i] + c * p[j]
            nuovo.append(tuple(q))
        out.append(nuovo)
    return out


def mesh(*solidi, nomi=None) -> Mesh:
    tri = [t for s in solidi for t in s]
    v = np.asarray(tri, dtype=float).reshape(-1, 3)
    f = np.arange(len(v)).reshape(-1, 3)
    gruppo = np.concatenate([np.full(len(s), i) for i, s in enumerate(solidi)])
    return costruisci(v, f, group_names=tuple(nomi) if nomi else (),
                      face_group=gruppo if nomi else None, salda_vertici=True)


def scrivi_obj(m: Mesh, path: Path) -> Path:
    path.write_text("o pezzo\n" + "".join("v %.6f %.6f %.6f\n" % tuple(v) for v in m.vertices)
                    + "".join("f %d %d %d\n" % tuple(int(i) + 1 for i in f) for f in m.faces))
    return path


def topo_da(m):
    """Topologia di un Manifold: per i solidi che nascono da un booleano."""
    from core.mesh.topologia import Topologia
    k = m.to_mesh64()
    return Topologia.da_triangoli(np.asarray(k.vert_properties)[:, :3],
                                  np.asarray(k.tri_verts).astype(int))


def cubo(x0, y0, z0, x1, y1, z1):
    from manifold3d import Manifold
    return Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def cilindro(cx, cy, z0, z1, r, r2=None, n=48):
    from manifold3d import Manifold
    return Manifold.cylinder(z1 - z0, r, r if r2 is None else r2, n).translate((cx, cy, z0))
