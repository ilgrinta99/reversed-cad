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
