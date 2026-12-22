"""Le forme base di Tinkercad: riconosciute quando tornano, dichiarate quando no."""

import manifold3d as md
import numpy as np
import pytest

from core.drafting.controllo import controlla
from core.drafting.progetto import misura_forma, progetta
from core.drafting.quotatura import componi
from core.mesh.forme import riconosci
from core.mesh.misure import rileva
from core.mesh.pezzi import Pezzo
from tests.solidi import cubo, topo_da

M = md.Manifold


def progetto(s):
    t = topo_da(s)
    t = t.trasformata(np.eye(3), -t.basso)
    return t, progetta(rileva(t))


def toro(R, r, gradi=360.0):
    return M.revolve(md.CrossSection.circle(r, 24).translate((R, 0)), 48, gradi)


@pytest.mark.parametrize("solido, nome, misura", [
    (M.sphere(10, 48), "sfera", "SØ20"),
    (M.sphere(10, 48).trim_by_plane((0, 0, 1), 0), "calotta sferica", "SR10"),
    (M.sphere(10, 48).scale((1, 1.5, 0.5)), "ellissoide", "20×30×10"),
    (M.cylinder(20, 10, 0, 48), "cono", "Ø20, h 20"),
    (M.cylinder(20, 10, 0, 48).rotate((0, 90, 0)), "cono", "Ø20, h 20"),
    (toro(10, 3), "toro", "Ø26, tubo Ø6"),
])
def test_ogni_forma_ha_la_sua_quota(solido, nome, misura):
    t, g = progetto(solido)
    assert g.scoperti == []
    assert [(f.nome, misura_forma(f)) for f in g.forme] == [(nome, misura)]
    assert g.forme[0].scarto(t) < 0.01


def test_un_paraboloide_si_quota_per_punti():
    z = np.linspace(0, 12, 25)
    P = [(0, 0), *[(10 * np.sqrt(1 - q / 12), q) for q in z]]
    t, g = progetto(M.revolve(md.CrossSection([[(float(a), float(b)) for a, b in P]]), 48))
    assert g.scoperti == []
    f = g.forme[0]
    assert f.nome == "solido di rivoluzione"
    h, d = np.array([p[0] for p in f.punti]), np.array([p[1] for p in f.punti])
    assert np.abs(d / 2 - 10 * np.sqrt(np.maximum(0, 1 - h / 12))).max() < 0.05


def test_gli_angoli_di_una_scatola_arrotondata_sono_una_voce_sola():
    s = M.batch_hull([M.sphere(3, 24).translate((x, y, z))
                      for x in (0, 30) for y in (0, 20) for z in (0, 10)])
    _, g = progetto(s)
    assert g.scoperti == []
    assert [(misura_forma(f), f.quante) for f in g.forme] == [("SR3", 8)]


def test_una_camera_curva_si_mostra_in_sezione():
    _, g = progetto(cubo(0, 0, 0, 30, 30, 30) - M.sphere(10, 32).translate((15, 15, 15)))
    assert g.scoperti == [] and misura_forma(g.forme[0]) == "SØ20"
    assert any(v.piano is not None for v in g.viste)
    assert np.allclose(g.forme[0].centro, 15, atol=0.01)


def test_una_superficie_qualunque_non_prende_un_nome():
    rng = np.random.default_rng(3)
    P = rng.normal(size=(60, 3))
    P = P / np.linalg.norm(P, axis=1)[:, None] * (10 + rng.uniform(-1, 1, 60))[:, None]
    t = topo_da(M.hull_points(P))
    assert riconosci(t, np.arange(len(t.F))) is None


def test_la_tavola_porta_le_forme_e_il_controllo_le_rimisura():
    t, g = progetto(M.cylinder(20, 10, 0, 48))
    coppie = [(Pezzo(topo=t, quantita=1, corpi=1, rotazione_z=0.0, gruppo=""), g)]
    tavola = componi(coppie, {})
    testi = [p[3] for f in tavola.fogli for p in f.p if p[0] == "text"]
    assert "Ø20, h 20" in testi and testi.count("S1") == 2       # in tabella e sulla vista
    assert controlla(coppie, tavola)["motivi"] == []
    g.forme[0].d1 += 0.05
    assert not controlla(coppie, tavola)["pronto"]


def test_un_arco_tagliato_sulle_corde_tiene_il_suo_raggio():
    """Dove il manico entra nella parete l'arco finisce a metà di una corda."""
    from core.mesh.curve2d import arco_di_ellisse
    th = np.radians(np.arange(-90, 91, 7.5))
    P = 6 * np.c_[np.cos(th), np.sin(th)]
    P[0], P[-1] = (P[0] + P[1]) / 2, (P[-1] + P[-2]) / 2
    a, b = arco_di_ellisse(P)
    assert a == pytest.approx(6, abs=1e-6) and b == pytest.approx(6, abs=1e-6)


def test_due_archi_concentrici_hanno_tutti_e_due_il_raggio():
    """Mezzo anello: stesso centro, stessa corda, due raggi diversi."""
    C = md.CrossSection
    anello = (C.circle(10, 48) - C.circle(6, 48)) ^ C.square((20, 40)).translate((0, -20))
    _, g = progetto(M.extrude(anello, 5))
    testi = {c.testo for v in g.viste for c in v.curve}
    assert {"R10", "R6"} <= testi


def test_lo_stesso_raccordo_in_due_viste_ha_una_quota_sola():
    """Il raggio letto in vista e in sezione differisce di un centesimo: è sempre lui."""
    from core.mesh.loader import load_mesh
    from core.mesh.pezzi import pezzi
    from pathlib import Path
    mesh = load_mesh(Path(__file__).parents[1] / "input" / "model.obj")
    for p in pezzi(mesh):
        visti = []
        for v in progetta(rileva(p.topo)).viste:
            k = int(np.abs(np.cross(v.u, v.w)).argmax())
            M = np.array([v.u, v.w])
            for c in v.curve:
                if not c.testo.startswith("S"):
                    posto = np.abs(c.punto @ M)
                    assert not any(k == q and np.abs(posto - x).max() < 0.2 for q, x in visti), c.testo
                    visti.append((k, posto))
