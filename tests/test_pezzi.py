"""Che cosa è un pezzo: corpi che si toccano sono uno, corpi staccati sono due."""

import numpy as np
import pytest

from core.mesh.pezzi import pezzi
from tests import solidi as S


def scatola(x0, y0, x1, y1, z0=0, z1=10):
    return S.estruso(S.rettangolo(x0, y0, x1, y1), z0, z1)


def test_corpi_a_contatto_nello_stesso_gruppo_sono_un_pezzo():
    m = S.mesh(scatola(0, 0, 20, 20) + scatola(5, 5, 8, 8, 10, 20), nomi=["a"])
    trovati = pezzi(m)
    assert len(trovati) == 1 and trovati[0].quantita == 1 and trovati[0].corpi == 2


def test_corpi_staccati_sono_pezzi_diversi():
    assert len(pezzi(S.mesh(scatola(0, 0, 20, 20), scatola(30, 0, 40, 20)))) == 2


def test_un_inserto_che_non_tocca_non_e_saldato_alla_scatola():
    """Sta nell'ingombro della scatola ma non la tocca: è un altro pezzo."""
    vaso = S.con_tasca(S.rettangolo(0, 0, 40, 40), 0, 20, S.rettangolo(5, 5, 35, 35), 5)
    assert len(pezzi(S.mesh(vaso, scatola(15, 15, 25, 25, 8, 15)))) == 2


def test_gruppi_diversi_restano_pezzi_diversi_anche_se_appoggiati():
    m = S.mesh(scatola(0, 0, 20, 20), scatola(0, 0, 20, 20, 10, 12), nomi=["base", "tappo"])
    assert len(pezzi(m)) == 2


def test_pezzi_identici_si_contano_una_volta_sola():
    trovati = pezzi(S.mesh(scatola(0, 0, 20, 10), scatola(50, 0, 70, 10), scatola(0, 30, 5, 35)))
    assert [p.quantita for p in trovati] == [2, 1]
    assert trovati[0].topo.volume == 2000


def test_un_pezzo_girato_sul_piano_si_raddrizza_e_lo_dichiara():
    m = S.mesh(S.ruota(scatola(-20, -10, 20, 10), 2, 30))
    p = pezzi(m)[0]
    lati = sorted((p.topo.alto - p.topo.basso).round(6))
    assert lati == [10, 20, 40]
    assert abs(p.rotazione_z) == 30


def test_un_pezzo_dritto_non_si_tocca():
    p = pezzi(S.mesh(scatola(3, 4, 23, 14)))[0]
    assert p.rotazione_z == 0
    assert np.allclose(p.topo.basso, 0)      # origine del disegno nell'angolo


def test_corpi_compenetrati_diventano_un_solido_solo():
    """La somma dei volumi conterebbe due volte la parte in comune."""
    m = S.mesh(scatola(0, 0, 20, 20) + scatola(15, 5, 30, 8, 2, 8), nomi=["a"])
    p = pezzi(m)[0]
    assert abs(p.topo.volume - (4000 + 10 * 3 * 6)) < 1e-6
    assert len(np.unique(p.topo.corpo)) == 1 and p.topo.chiusa


def test_una_camera_interna_resta_vuota():
    dentro = [t[::-1] for t in scatola(5, 5, 15, 15, 2, 8)]
    p = pezzi(S.mesh(scatola(0, 0, 20, 20) + dentro, nomi=["a"]))[0]
    assert abs(p.topo.volume - (4000 - 600)) < 1e-6


def test_una_mesh_orientata_al_contrario_si_rivolta():
    p = pezzi(S.mesh([t[::-1] for t in scatola(0, 0, 20, 20)]))[0]
    sopra = p.topo.N[p.topo.baricentri[:, 2] > 9.99]
    assert (sopra[:, 2] > 0.99).all()


def test_un_pezzo_bucato_non_guasta_gli_altri():
    """Due corpi compenetrati si fondono anche se nel file c'è un altro pezzo aperto."""
    from core.mesh.mesh import costruisci
    from tests.solidi import cubo, topo_da
    a, b, c = (topo_da(s) for s in (cubo(0, 0, 0, 20, 20, 20), cubo(10, 5, 5, 30, 15, 15),
                                    cubo(60, 0, 0, 65, 5, 5)))
    V = np.vstack([a.V, b.V, c.V])
    F = np.vstack([a.F, b.F + len(a.V), c.F[1:] + len(a.V) + len(b.V)])
    grande, aperto = pezzi(costruisci(V, F))
    assert grande.topo.chiusa and not aperto.topo.chiusa
    assert grande.topo.volume == pytest.approx(8000 + 1000)
