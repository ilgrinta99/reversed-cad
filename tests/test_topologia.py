"""Distinguere gli spigoli del pezzo da quelli della tassellazione."""

import numpy as np
import pytest

from core.mesh.topologia import DOLCE, VIVO, Topologia
from tests import solidi as S


def test_un_cilindro_ha_solo_i_due_bordi_vivi():
    t = Topologia.da_mesh(S.mesh(S.estruso(S.cerchio(0, 0, 10, 20), 0, 20)))
    assert (t.classe == VIVO).sum() == 40       # 20 lati sopra e 20 sotto
    assert (t.classe == DOLCE).sum() == 20
    assert t.chiusa and len(np.unique(t.superficie)) == 3


def test_volume_esatto_anche_lontano_dall_origine():
    t = Topologia.da_mesh(S.mesh(S.estruso(S.rettangolo(1e4, 1e4, 1e4 + 40, 1e4 + 30), 0, 10)))
    assert t.volume == pytest.approx(12000, abs=1e-6)


def test_due_scatole_che_condividono_uno_spigolo_restano_due_corpi():
    t = Topologia.da_mesh(S.mesh(S.estruso(S.rettangolo(0, 0, 10, 10), 0, 5),
                                 S.estruso(S.rettangolo(10, 10, 20, 20), 0, 5)))
    assert len(np.unique(t.corpo)) == 2 and t.chiusa


def test_un_prisma_esagonale_non_e_un_cilindro():
    t = Topologia.da_mesh(S.mesh(S.estruso(S.cerchio(0, 0, 10, 6), 0, 20)))
    assert (t.classe == DOLCE).sum() == 0


def test_un_raccordo_fitto_non_si_scioglie_nella_faccia_accanto():
    """Strisce da pochi centesimi: ognuna quasi nel piano della precedente, ma
    l'ultima è a 90° dalla prima. La faccia finisce dove finisce il suo piano."""
    n, r = 60, 0.8
    arco = [(40 - r + r * np.cos(t), 10 - r + r * np.sin(t)) for t in np.linspace(0, np.pi / 2, n)]
    t = Topologia.da_mesh(S.mesh(S.estruso([(0, 0), (40, 0)] + arco + [(0, 10)], 0, 5)))
    sopra = (t.V[t.F][:, :, 1] > 9.999).all(1)
    regione = t.piano[sopra][0]
    y = t.V[t.F[t.piano == regione]][:, :, 1]
    assert y.min() > 9.99


def test_un_piano_che_taglia_un_cilindro_quasi_di_striscio_ha_il_suo_spigolo():
    """20° fra piano e superficie, strisce da 7,5°: è uno spigolo, non una striscia in più."""
    from tests.solidi import cilindro, cubo, topo_da
    c = cilindro(0, 0, 0, 20, 10)
    quota = 10 * np.cos(np.radians(20))
    t = topo_da(c - cubo(-20, quota, -1, 20, 20, 21))
    lunghi = [t.classe[i] for i, (a, b) in enumerate(t.spigoli)
              if abs(t.V[a][1] - quota) < 1e-6 and abs(t.V[b][1] - quota) < 1e-6
              and abs(t.V[a][2] - t.V[b][2]) > 1]
    assert lunghi and all(c == VIVO for c in lunghi if c != 0)
