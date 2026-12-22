"""La proiezione della mesh vera: linee giuste, tutte, e nessuna di troppo."""

from __future__ import annotations

import math

import numpy as np
import pytest

from core.drafting.vista import DIREZIONI, proietta, seziona
from core.mesh.topologia import Topologia
from tests import solidi as S


def topo(*tri):
    return Topologia.da_mesh(S.mesh(*tri))


def linee(prims):
    return sorted(tuple(sorted((tuple(np.round(p["a"], 3) + 0.0), tuple(np.round(p["b"], 3) + 0.0))))
                  for p in prims if p["t"] == "l")


def test_una_piastra_forata_vista_dall_alto_ha_quattro_lati_e_un_cerchio():
    t = topo(S.estruso(S.rettangolo(0, 0, 40, 30), 0, 10, [S.cerchio(10, 12, 4)]))
    v = proietta(t, *DIREZIONI["alto"])
    assert linee(v["visibili"]) == [((0, 0), (0, 30)), ((0, 0), (40, 0)),
                                    ((0, 30), (40, 30)), ((40, 0), (40, 30))]
    cerchi = [p for p in v["visibili"] if p["t"] == "c"]
    assert len(cerchi) == 1 and len(v["visibili"]) == 5
    assert cerchi[0]["r"] == pytest.approx(4.0, abs=1e-6)
    assert cerchi[0]["c"] == pytest.approx([10.0, 12.0], abs=1e-6)
    assert v["nascosti"] == []        # il bordo sotto coincide con quello sopra


def test_il_foro_di_fronte_sono_due_linee_nascoste():
    t = topo(S.estruso(S.rettangolo(0, 0, 40, 30), 0, 10, [S.cerchio(10, 12, 4)]))
    v = proietta(t, *DIREZIONI["fronte"])
    assert linee(v["nascosti"]) == [((6, 0), (6, 10)), ((14, 0), (14, 10))]
    assert len(v["visibili"]) == 4


def test_un_cilindro_di_lato_e_un_rettangolo_senza_sfaccettature():
    t = topo(S.estruso(S.cerchio(0, 0, 10, 64), 0, 20))
    v = proietta(t, *DIREZIONI["fronte"])
    assert linee(v["visibili"]) == [((-10, 0), (-10, 20)), ((-10, 0), (10, 0)),
                                    ((-10, 20), (10, 20)), ((10, 0), (10, 20))]
    assert v["nascosti"] == []


def test_uno_spigolo_poco_marcato_fra_due_piani_si_disegna():
    """Un colmo a 10° non è tassellazione: è una linea del pezzo."""
    h = 20 * math.tan(math.radians(10))
    t = topo(S.estruso([(0, 0), (40, 0), (40, 10), (20, 10 + h), (0, 10)], 0, 30))
    # Osservatore in +Y, dalla parte del colmo.
    v = proietta(t, (1, 0, 0), (0, 0, -1))
    assert ((20.0, -30.0), (20.0, 0.0)) in linee(v["visibili"])


def test_due_corpi_a_filo_non_hanno_la_giunta_disegnata():
    a = S.estruso(S.rettangolo(0, 0, 20, 10), 0, 5)
    b = S.estruso(S.rettangolo(20, 0, 30, 10), 0, 5)
    v = proietta(topo(a, b), *DIREZIONI["alto"])
    assert linee(v["visibili"]) == [((0, 0), (0, 10)), ((0, 0), (30, 0)),
                                    ((0, 10), (30, 10)), ((30, 0), (30, 10))]


def test_una_linea_coperta_a_meta_si_spezza_dove_finisce_la_copertura():
    sotto = S.estruso(S.rettangolo(0, 0, 40, 10), 0, 5)
    sopra = S.estruso(S.rettangolo(10, -5, 25, 5), 8, 12)
    v = proietta(topo(sotto, sopra), *DIREZIONI["alto"])
    y0 = [s for s in linee(v["visibili"]) if s[0][1] == 0 and s[1][1] == 0]
    assert y0 == [((0, 0), (10, 0)), ((25, 0), (40, 0))]
    assert ((10, 0), (25, 0)) in linee(v["nascosti"])


def test_la_sezione_taglia_il_materiale_vero():
    t = topo(S.estruso(S.rettangolo(0, 0, 40, 30), 0, 10, [S.cerchio(10, 12, 4)]))
    v = seziona(t, *DIREZIONI["fronte"], -12.0)
    from core.mesh.sections import polygon_area
    assert sum(polygon_area(np.asarray(p)) for p in v["sezione"]) == pytest.approx(320, abs=0.05)
    # Il bordo del foro dietro il piano si vede, e la sezione non porta nascosti.
    assert v["nascosti"] == []
    assert ((6.0, 0.0), (6.0, 10.0)) in linee(v["visibili"])


def test_il_materiale_tagliato_copre_quello_che_ha_dietro():
    """Una tasca oltre il piano di taglio, dietro materiale pieno, non si vede."""
    tri = S.con_tasca(S.rettangolo(0, 0, 40, 30), 0, 10, S.rettangolo(10, 20, 30, 25), 4)
    v = seziona(topo(tri), *DIREZIONI["fronte"], -10.0)
    assert len(v["visibili"]) == 4


def test_un_ellisse_non_diventa_una_catena_di_archi():
    t = topo(S.estruso(S.rettangolo(0, 0, 20, 20), 0, 5, [S.ellisse(10, 10, 3.5, 2.1, 64)]))
    v = proietta(t, *DIREZIONI["alto"])
    assert not [p for p in v["visibili"] if p["t"] in "ca"]
    curve = [p for p in v["visibili"] if p["t"] == "e"]
    assert len(curve) == 1
    assert sorted(curve[0]["semi"]) == pytest.approx([2.1, 3.5], abs=1e-3)


def test_un_raccordo_in_pianta_e_un_arco_col_suo_raggio():
    angolo = [(35 + 5 * math.cos(t), 25 + 5 * math.sin(t))
              for t in np.linspace(0, math.pi / 2, 9)]
    t = topo(S.estruso([(0, 0), (40, 0)] + angolo + [(0, 30)], 0, 5))
    v = proietta(t, *DIREZIONI["alto"])
    archi = [p for p in v["visibili"] if p["t"] == "a"]
    assert len(archi) == 1 and archi[0]["r"] == pytest.approx(5.0, abs=1e-3)
    assert len([p for p in v["visibili"] if p["t"] == "l"]) == 4


def test_una_catena_con_pochi_punti_e_un_lato_lungo_non_e_un_arco():
    """Un piccolo smusso seguito da un lato lungo: per i punti passa un cerchio
    enorme, che fra un punto e l'altro si gonfierebbe di millimetri."""
    from core.mesh.curve2d import primitive
    r = 60.0
    th = np.radians([0, 1, 2, 3, 40, 41, 42])
    P = np.c_[r * np.cos(th), r * np.sin(th)]
    for p in primitive(P, False):
        assert p["t"] != "a" or abs(p["a2"] - p["a1"]) < 5


def test_il_contorno_di_una_cupola_piatta_e_continuo():
    """Vicino al colmo le facce sono quasi complanari: il profilo passa anche di lì."""
    n, giri, R, h = 48, 12, 20.0, 2.0
    def p(i, k):
        s = i / giri
        t = 2 * math.pi * k / n
        return (R * s * math.cos(t), R * s * math.sin(t), h * (1 - s * s))
    tri = []
    for k in range(n):
        tri.append([p(0, 0), p(1, k), p(1, k + 1)])
        for i in range(1, giri):
            tri += [[p(i, k), p(i + 1, k), p(i + 1, k + 1)], [p(i, k), p(i + 1, k + 1), p(i, k + 1)]]
        tri.append([(0, 0, 0), p(giri, k + 1), p(giri, k)])
    v = proietta(topo(tri), *DIREZIONI["fronte"])
    from core.drafting.vista import punti_primitiva
    lungo = sum(np.linalg.norm(np.diff(punti_primitiva(q), axis=0), axis=1).sum() for q in v["visibili"])
    assert lungo == pytest.approx(80.27, abs=0.05) and v["bbox"][3] == pytest.approx(2.0, abs=1e-3)


def test_i_lati_lunghi_non_si_fondono_col_raccordo_ellittico():
    """Tre corde e un lato di 30 mm sono un raccordo e un lato, non una curva sola."""
    arco = [(40 - 2 + 2 * math.cos(t), 30 - 3 + 3 * math.sin(t)) for t in np.linspace(0, math.pi / 2, 9)]
    t = topo(S.estruso([(0, 0), (40, 0)] + arco + [(0, 30)], 0, 5))
    v = proietta(t, *DIREZIONI["alto"])
    assert len([p for p in v["visibili"] if p["t"] == "l"]) == 4
    curve = [p for p in v["visibili"] if p["t"] == "p"]
    assert len(curve) == 1
    assert np.ptp(np.array(curve[0]["pts"]), axis=0) == pytest.approx([2, 3], abs=1e-3)


def test_da_una_sezione_si_vede_la_tasca_della_parete_interna_e_da_fuori_no():
    from core.drafting.vista import Ripresa
    from core.mesh.misure import rileva
    from tests.solidi import cubo, topo_da
    t = topo_da(cubo(0, 0, 0, 40, 30, 20) - cubo(3, 3, 3, 37, 27, 21) - cubo(10, 26, 8, 20, 29, 14))
    e = next(e for e in rileva(t).elementi if e.profondita < 3)
    assert not Ripresa(t, *DIREZIONI["fronte"]).vede(e.bocche[0])
    assert Ripresa(t, *DIREZIONI["fronte"], -15.0).vede(e.bocche[0])
    assert not Ripresa(t, *DIREZIONI["retro"], 15.0).vede(e.bocche[0])


def test_un_raccordo_spezzato_in_archi_diversi_resta_un_raccordo():
    """Mezzi passi agli estremi: due archi e una corda sono pur sempre un quarto di ellisse."""
    from core.mesh.curve2d import primitive
    a, b = 1.45, 1.8
    th = np.radians([0, 4, 12, 22.5, 33, 45, 57, 67.5, 78, 86, 90])
    arco = np.c_[40 - a + a * np.cos(th), 30 - b + b * np.sin(th)]
    P = np.vstack([[0, 0], [40, 0], arco, [0, 30]])
    curve = [p for p in primitive(P, True) if p["t"] != "l"]
    assert len(curve) == 1 and curve[0]["t"] == "p"
    assert curve[0]["raccordo"] == pytest.approx((a, b), abs=1e-6)


def test_un_arco_di_ellisse_tronco_porta_i_suoi_semiassi():
    """Un bordo arrotondato tagliato prima di diventare verticale, con passi irregolari."""
    from core.mesh.curve2d import primitive
    rng = np.random.default_rng(1)
    th = np.radians(np.sort(np.r_[8, rng.uniform(8, 80, 60), 80]))
    a, b = 2.0, 1.6
    arco = np.round(np.c_[40 - a + a * np.cos(th), 30 - b + b * np.sin(th)], 3)
    P = np.vstack([[0, 0], [arco[0, 0], 0], arco, [0, arco[-1, 1]]])
    curve = [p for p in primitive(P, True) if p["t"] != "l"]
    assert len(curve) == 1
    assert curve[0]["arco_ellisse"] == pytest.approx((a, b), abs=0.02)


def test_una_briciola_isolata_non_si_disegna_un_dettaglio_chiuso_si():
    from core.drafting.vista import _senza_briciole
    quadro = [{"t": "l", "a": a, "b": b} for a, b in (
        ([5, 5], [5.1, 5]), ([5.1, 5], [5.1, 5.1]), ([5.1, 5.1], [5, 5.1]), ([5, 5.1], [5, 5]))]
    lungo = [{"t": "l", "a": [0, 0], "b": [10, 0]}]
    sola = [{"t": "l", "a": [2, 2], "b": [2.05, 2.01]}]
    attaccato = [{"t": "l", "a": [3, 0], "b": [3, 0.1]}]
    assert _senza_briciole(quadro + lungo + sola + attaccato) == quadro + lungo + attaccato


def test_un_arco_fatto_di_pezzetti_non_si_consuma_da_un_capo():
    from core.drafting.vista import _senza_briciole
    P = np.c_[np.linspace(0, 1, 11), np.zeros(11)]
    catena = [{"t": "l", "a": a.tolist(), "b": b.tolist()} for a, b in zip(P, P[1:])]
    assert _senza_briciole(catena) == catena
