"""Che cosa si disegna: ogni misura del pezzo deve finire in una vista che la mostra."""

import numpy as np
import pytest

from core.drafting.progetto import progetta
from core.mesh.misure import rileva
from tests import solidi as S
from tests.solidi import cilindro, cubo, topo_da


def progetto(solido):
    return progetta(rileva(solido if not hasattr(solido, "to_mesh64") else topo_da(solido)))


def test_una_piastra_forata_sta_in_tre_viste_senza_sezioni():
    p = progetto(cubo(0, 0, 0, 40, 30, 10) - cilindro(10, 12, -1, 11, 4))
    assert [v.id for v in p.viste] == ["fronte", "sinistra", "alto"]
    assert p.scoperti == []
    assert [e.sigla for v in p.viste for e in v.elementi] == ["F1"]
    assert next(v for v in p.viste if v.elementi).id == "alto"


def test_ogni_livello_compare_in_una_vista_sola():
    p = progetto(cubo(0, 0, 0, 40, 30, 10) - cubo(25, -1, 4, 41, 31, 11))
    quote = [(q.asse, round(q.valore, 3)) for v in p.viste for q in v.quote if q.valore > 0]
    assert sorted(quote) == [(0, 25), (2, 4)]       # gli ingombri sono quote lineari
    assert sorted((q.asse, q.valore) for v in p.viste for q in v.ingombri) == [(0, 40), (1, 30), (2, 10)]


def test_una_tasca_nella_parete_interna_chiama_una_sezione():
    s = cubo(0, 0, 0, 40, 30, 20) - cubo(3, 3, 3, 37, 27, 21) - cubo(10, 26, 8, 20, 29, 14)
    p = progetto(s)
    assert p.scoperti == []
    con = [v for v in p.viste if any(e.elemento.profondita < 3 for e in v.elementi)]
    assert len(con) == 1 and con[0].piano is not None
    # Una sezione la guarda di fronte, l'altra la taglia e ne dice la profondità.
    assert len([v for v in p.viste if v.piano is not None]) == 2
    assert [f.testo for v in p.viste for f in v.fondi] == ["T2 prof. 2"]


def test_un_foro_sul_retro_chiama_la_vista_posteriore():
    s = cubo(0, 0, 0, 40, 30, 20) - cilindro(0, 0, 0, 5, 3).rotate((90, 0, 0)).translate((12, 31, 9))
    p = progetto(s)
    assert "retro" in [v.id for v in p.viste] and p.scoperti == []


def test_i_raccordi_si_quotano_una_volta_e_si_contano():
    import numpy as np
    r = 5.0
    def angolo(cx, cy, a):
        return [(cx + r * np.cos(t), cy + r * np.sin(t)) for t in np.radians(np.linspace(a, a + 90, 9))]
    f = angolo(35, 25, 0) + angolo(5, 25, 90) + angolo(5, 5, 180) + angolo(35, 5, 270)
    p = progetto(S.mesh(S.estruso(f, 0, 6)))
    curve = [c for v in p.viste for c in v.curve]
    assert [(c.testo, c.quante) for c in curve] == [("R5", 4)]
    assert p.scoperti == []


def test_un_cilindro_ha_il_suo_diametro():
    p = progetto(S.mesh(S.estruso(S.cerchio(10, 10, 10, 64), 0, 20)))
    assert [c.testo for v in p.viste for c in v.curve] == ["Ø20"]
    assert p.scoperti == []


def test_una_superficie_libera_si_dichiara_non_quotata():
    """Un toro: nessuna vista ne spiega la superficie con un raggio."""
    from manifold3d import CrossSection, Manifold
    toro = Manifold.revolve(CrossSection.circle(3, 32).translate((10, 0)), 48)
    p = progetto(cubo(-20, -20, -10, 20, 20, 0) + toro.translate((0, 0, 0)))
    assert any("superficie curva" in s for s in p.scoperti)


def test_il_profilo_di_una_cupola_tagliata_non_diventa_un_raggio():
    from manifold3d import Manifold
    s = cubo(0, 0, 0, 50, 50, 25) - cubo(3, 3, 3, 47, 47, 26)
    d = Manifold.sphere(1, 96).scale((20, 8, 9)).translate((25, 1, 12)) ^ cubo(0, -20, 0, 50, 1, 25)
    p = progetto(s + d)
    assert [c.testo for v in p.viste for c in v.curve] == []


def test_un_gradino_di_centesimi_su_una_parete_non_e_una_superficie_senza_quota():
    """Dentro 0,05 mm vale la quota della parete, come per gli spigoli riuniti."""
    f = [(0, 0), (30, 0), (30, 6), (29.99, 6.03), (29.97, 6.07), (29.951, 6.1), (29.951, 10), (0, 10)]
    assert progetto(S.mesh(S.estruso(f, 0, 10))).scoperti == []


def test_una_cavita_grande_ha_le_pareti_e_il_fondo_quotati():
    p = progetto(cubo(0, 0, 0, 40, 30, 20) - cubo(3, 4, 5, 36, 27, 21))
    alto = next(v for v in p.viste if v.id == "alto")
    sezione = next(v for v in p.viste if v.piano is not None)
    assert [q.valore for q in alto.centri_x] == [3, 36]
    assert [q.valore for q in alto.centri_y] == [4, 27]
    assert [q.valore for q in sezione.centri_y] == [5]


# --- le sezioni passano dalle tasche


def _coperchio():
    """Come i coperchi di Tinkercad: una tasca con una sede dentro e due sedi altrove."""
    return (cubo(0, 0, 0, 74, 46, 2.5) - cubo(10, 6, 2, 22, 19, 3) - cilindro(16, 12, 1, 3, 2.5)
            - cilindro(60, 23, 1, 3, 1.5) - cilindro(65, 23, 1, 3, 1.5))


def test_ogni_tasca_e_tagliata_da_una_sezione_che_ne_dice_la_profondita():
    p = progetto(_coperchio())
    tasche = {e.sigla: e.elemento for v in p.viste for e in v.elementi if not e.elemento.passante}
    assert len(tasche) == 4
    detti = {s: f.profondita for v in p.viste for f in v.fondi for s in f.sigle}
    assert detti == pytest.approx({s: e.profondita for s, e in tasche.items()})
    assert all(v.piano is not None for v in p.viste if v.fondi)


def test_il_richiamo_della_profondita_tocca_il_fondo_della_tasca():
    p = progetto(_coperchio())
    for v in p.viste:
        for f in v.fondi:
            assert f.punto[1] == pytest.approx(2.5 - f.profondita if f.elemento.centro[2] > 2.4
                                               else 2.0 - f.profondita, abs=1e-6)


def test_tasche_uguali_non_moltiplicano_le_sezioni():
    s = cubo(0, 0, 0, 80, 60, 8)
    for i in range(4):
        for j in range(3):
            s -= cilindro(10 + 20 * i, 10 + 18 * j, 5, 9, 3)
    p = progetto(s)
    assert sum(v.piano is not None for v in p.viste) == 1
    assert len([f for v in p.viste for f in v.fondi]) == 1


def test_un_pezzo_senza_tasche_non_guadagna_sezioni():
    p = progetto(cubo(0, 0, 0, 40, 30, 10) - cilindro(10, 12, -1, 11, 4))
    assert all(v.piano is None for v in p.viste)
