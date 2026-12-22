"""Le misure: ogni numero deve essere quello con cui il solido è stato costruito."""

import numpy as np
import pytest

from core.mesh.misure import rileva
from tests import solidi as S
from tests.solidi import cilindro, cubo, topo_da


def livelli(m, asse):
    return [round(l.valore, 3) for l in m.livelli if l.asse == asse]


def test_un_foro_passante_si_conta_una_volta_con_centro_e_diametro():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cilindro(10, 12, -1, 11, 4)))
    assert len(m.elementi) == 1
    e = m.elementi[0]
    assert (e.tipo, e.forma["t"], e.passante) == ("foro", "cerchio", True)
    assert e.forma["d"] == pytest.approx(8, abs=1e-6)
    assert e.centro[:2] == pytest.approx([10, 12], abs=1e-6)
    assert e.profondita == pytest.approx(10)
    assert len(e.bocche) == 2


def test_i_livelli_sono_quelli_del_corpo_senza_quelli_dei_fori():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cubo(5, 6, -1, 9, 20, 11)))
    assert (livelli(m, 0), livelli(m, 1), livelli(m, 2)) == ([0, 40], [0, 30], [0, 10])
    e = m.elementi[0]
    assert e.forma["t"] == "rettangolo"
    assert (e.forma["l"], e.forma["w"]) == pytest.approx((4, 14))
    assert e.centro[:2] == pytest.approx([7, 13])


def test_una_tasca_ha_la_profondita_e_il_foro_nel_fondo_e_un_altro_elemento():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cubo(10, 10, 7, 30, 20, 11)
                       - cilindro(20, 15, -1, 11, 2)))
    tipi = {e.tipo: e for e in m.elementi}
    assert set(tipi) == {"tasca", "foro"}
    assert tipi["tasca"].profondita == pytest.approx(3) and not tipi["tasca"].passante
    assert tipi["foro"].passante and tipi["foro"].profondita == pytest.approx(7)


def test_un_gradino_non_e_una_tasca_ma_due_livelli():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cubo(25, -1, 4, 41, 31, 11)))
    assert m.elementi == []
    assert livelli(m, 0) == [0, 25, 40] and livelli(m, 2) == [0, 4, 10]


def test_un_asola_e_un_asola():
    f = S.asola(20, 15, 12, 5)
    m = rileva(S.mesh(S.estruso(S.rettangolo(0, 0, 40, 30), 0, 4, [f])))
    e = m.elementi[0]
    assert e.forma["t"] == "asola"
    assert (e.forma["l"], e.forma["w"]) == pytest.approx((12, 5), abs=0.01)


def test_un_foro_ellittico_non_diventa_un_diametro():
    m = rileva(S.mesh(S.estruso(S.rettangolo(0, 0, 20, 20), 0, 5, [S.ellisse(10, 10, 3.5, 2.1)])))
    f = m.elementi[0].forma
    assert f["t"] == "ellisse" and (f["l"], f["w"]) == pytest.approx((7, 4.2), abs=1e-3)


def test_un_perno_e_un_rilievo_con_la_sua_altezza():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 5) + cilindro(12, 9, 4, 13, 3)))
    e = m.elementi[0]
    assert (e.tipo, e.forma["d"], e.profondita) == ("rilievo", pytest.approx(6), pytest.approx(8))


def test_un_foro_inclinato_ha_diametro_vero_e_angolo():
    foro = cilindro(0, 0, -30, 30, 2).rotate((0, 20, 0)).translate((20, 15, 5))
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - foro))
    assert len(m.elementi) == 1
    e = m.elementi[0]
    assert e.forma == {"t": "cerchio", "d": pytest.approx(4, abs=2e-3)}
    assert e.inclinazione == pytest.approx(20, abs=0.05)


def test_una_svasatura_porta_i_due_diametri():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cilindro(20, 15, -1, 11, 2)
                       - cilindro(20, 15, 8, 10, 2, 4)))
    e = m.elementi[0]
    assert e.passante and e.forma["d"] == pytest.approx(8, abs=1e-6)
    assert [(round(a, 3), round(b, 3), round(h, 3)) for a, b, h in e.gradini] == [(8, 4, 2), (4, 4, 8)]


def test_una_tasca_a_gradini_tiene_i_livelli_del_gradino():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cubo(10, 10, 7, 30, 20, 11)
                       - cubo(10, 10, 4, 18, 20, 11)))
    e = m.elementi[0]
    assert e.fondi == pytest.approx([3, 6])
    assert 18 in livelli(m, 0) and 10 not in livelli(m, 0)


def test_una_cupola_e_un_rilievo_curvo():
    from manifold3d import Manifold
    sfera = Manifold.sphere(20, 64).translate((25, 25, -10))
    m = rileva(topo_da(cubo(0, 0, 0, 50, 50, 5) + sfera - cubo(-50, -50, -50, 100, 100, 0)))
    e = m.elementi[0]
    assert e.tipo == "cupola" and e.profondita == pytest.approx(5, abs=0.02)


def test_un_cilindro_non_ha_elementi_ma_una_superficie_curva():
    m = rileva(S.mesh(S.estruso(S.cerchio(0, 0, 10, 64), 0, 20)))
    assert m.elementi == [] and livelli(m, 2) == [0, 20]
    assert len(m.curve) == 1


def test_un_foro_ellittico_inclinato_ha_i_semiassi_veri():
    """Tinkercad scala i cilindri: la sezione è un'ellisse anche quando è storta."""
    foro = cilindro(0, 0, -30, 30, 1).scale((2.0, 1.5, 1)).rotate((0, 20, 0)).translate((20, 15, 5))
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - foro))
    e = m.elementi[0]
    assert len(m.elementi) == 1 and e.inclinazione == pytest.approx(20, abs=0.05)
    assert (e.forma["l"], e.forma["w"]) == pytest.approx((4, 3), abs=2e-3)
    assert e.passante and e.profondita == pytest.approx(10, abs=1e-3)


def test_una_tasca_nel_fondo_di_una_tasca_e_un_elemento_suo():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cubo(10, 10, 7, 30, 20, 11)
                       - cilindro(20, 15, 5, 11, 2)))
    grande = next(e for e in m.elementi if e.forma["t"] == "rettangolo")
    piccola = next(e for e in m.elementi if e.forma["t"] == "cerchio")
    assert grande.profondita == pytest.approx(3) and grande.fondi == []
    assert piccola.profondita == pytest.approx(2)


def test_dove_una_faccia_e_tangente_a_un_raccordo_non_c_e_uno_spigolo():
    angolo = [(35 + 5 * np.cos(t), 25 + 5 * np.sin(t)) for t in np.linspace(0, np.pi / 2, 9)]
    m = rileva(S.mesh(S.estruso([(0, 0), (40, 0)] + angolo + [(0, 30)], 0, 5)))
    assert livelli(m, 0) == [0, 40] and livelli(m, 1) == [0, 30]


def test_un_foro_che_riprende_dentro_una_colonnina_e_lo_stesso_foro():
    """La parete finisce, il foro continua a mordere la colonna accanto."""
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 5) + cubo(5, 18, 5.02, 35, 28, 15) + cubo(6, 25, 4, 34, 27, 6)
                       - cilindro(20, 15, -1, 20, 6)))
    assert len([e for e in m.elementi if e.forma["t"] == "cerchio"]) == 1
    assert m.curve == []


def test_una_sagoma_tiene_i_suoi_livelli_perche_l_ingombro_non_la_definisce():
    elle = cubo(10, 10, -1, 25, 14, 11) + cubo(10, 10, -1, 14, 22, 11)
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - elle))
    assert m.elementi[0].forma["t"] == "sagoma"
    assert livelli(m, 0) == [0, 10, 14, 25, 40] and livelli(m, 1) == [0, 10, 14, 22, 30]


def test_spigoli_a_pochi_centesimi_si_quotano_una_volta_sul_piu_lungo():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) + cubo(0, 0, 0, 20, 30, 14)
                       + cubo(0, 0, 0, 20.03, 3, 14)))
    x = [l for l in m.livelli if l.asse == 0]
    assert [round(l.valore, 3) for l in x] == [0, 20, 40]
    assert x[1].scarto == pytest.approx(0.03, abs=1e-6)


def test_l_ingombro_e_sempre_un_livello_ed_e_quello_esatto():
    """Anche quando l'estremo non è una faccia ma il colmo di una curva."""
    m = rileva(S.mesh(S.estruso(S.cerchio(10, 10, 10, 64), 0, 20)))
    assert livelli(m, 0) == [0, 20] and livelli(m, 1) == [0, 20]


def test_una_cupola_piu_larga_poco_sopra_la_base_e_tutta_sua():
    """Una sfera tagliata appena sotto l'equatore sporge dalla propria impronta."""
    from manifold3d import Manifold
    sfera = Manifold.sphere(8, 64).translate((25, 25, 6))
    m = rileva(topo_da(cubo(0, 0, 0, 50, 50, 5) + sfera - cubo(0, 0, -20, 50, 50, 0)))
    e = m.elementi[0]
    assert e.tipo == "cupola" and m.curve == []
    assert max(e.forma.get("d", 0), e.forma.get("l", 0)) == pytest.approx(16, abs=0.05)
    assert e.profilo == "sferica SR8,00"


def test_un_dettaglio_piu_corto_di_un_millimetro_si_conta_ma_non_si_quota():
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cubo(20, -1, 9.3, 20.7, 0.6, 11)))
    assert livelli(m, 0) == [0, 40] and livelli(m, 2) == [0, 10]
    assert m.minuti > 0


def test_una_cupola_non_sferica_si_quota_per_punti():
    """Il profilo si dà alle varie altezze, tagliando la mesh: nessuna formula presunta."""
    from manifold3d import Manifold
    s = Manifold.sphere(1, 96).scale((20, 10, 8)).translate((25, 25, 5))
    m = rileva(topo_da(cubo(0, 0, 0, 50, 50, 5) + s.trim_by_plane((0, 0, 1), 4)))
    e = m.elementi[0]
    assert e.tipo == "cupola" and e.profilo == "profilo per punti"
    h, l, w = e.punti[3]
    k = (1 - (h / 8) ** 2) ** 0.5
    assert (l, w) == pytest.approx((40 * k, 20 * k), abs=0.06)
    assert e.punti[0][0] == 0 and e.punti[-1] == (pytest.approx(8, abs=1e-6), 0, 0)


def test_il_bordo_arrotondato_di_un_perno_non_passa_sotto_silenzio():
    from manifold3d import CrossSection, Manifold
    giro = [(0, 0), (4, 0), (4, 5)] + [(3 + np.cos(a), 5 + np.sin(a))
                                      for a in np.linspace(0.2, np.pi / 2, 8)] + [(0, 6)]
    perno = Manifold.revolve(CrossSection([giro]), 48)
    m = rileva(topo_da(cubo(-10, -10, -5, 10, 10, 0) + perno))
    e = m.elementi[0]
    assert e.tipo == "rilievo" and e.profondita == pytest.approx(6) and e.libera > 1


def test_la_bocca_sagomata_nel_fondo_di_una_tasca_non_ripete_la_profondita():
    elle = cubo(12, 12, -1, 25, 14, 11) + cubo(12, 12, -1, 14, 18, 11)
    m = rileva(topo_da(cubo(0, 0, 0, 40, 30, 10) - cubo(10, 10, 7, 30, 20, 11) - elle))
    assert livelli(m, 2) == [0, 10]


def test_i_fori_in_una_cupola_non_ne_sporcano_il_profilo():
    from manifold3d import Manifold
    s = Manifold.sphere(1, 96).scale((20, 10, 8)).translate((25, 25, 5)).trim_by_plane((0, 0, 1), 4)
    m = rileva(topo_da(cubo(0, 0, 0, 50, 50, 5) + s - cilindro(33, 25, -1, 20, 1.5)))
    c = next(e for e in m.elementi if e.tipo == "cupola")
    assert c.profilo == "profilo per punti"
    assert len(m.elementi) == 2


def test_un_foro_appena_storto_ha_una_profondita_sola():
    """Un grado di inclinazione sposta l'uscita di centesimi: le pareti restano del foro."""
    from manifold3d import CrossSection, Manifold
    sagoma = CrossSection([[(0, 0), (6, 0), (6, 3), (3, 4), (0, 3)]]).translate((-3, -1.5))
    storto = [[1, 0, 0.018, 0], [0, 1, 0.01, 0], [0, 0, 1, 0]]
    s = cubo(-10, -10, 0, 10, 10, 2) - Manifold.extrude(sagoma, 4).translate((0, 0, -1)).transform(storto)
    fori = [e for e in rileva(topo_da(s)).elementi if e.passante]
    assert len(fori) == 1
    assert fori[0].sbocco is None and fori[0].profondita == pytest.approx(2)


def test_un_triangolo_mancante_non_e_un_foro():
    """Dove manca la superficie non c'è una parete da misurare: si va avanti."""
    from core.mesh.topologia import Topologia
    pieno = topo_da(cubo(0, 0, 0, 30, 20, 10) - cilindro(10, 10, -1, 11, 3))
    sopra = [k for k in range(len(pieno.F)) if pieno.N[k, 2] > 0.99]
    P = pieno.V[pieno.F[sopra[0]]]
    V = np.vstack([pieno.V, P.mean(0) + (P - P.mean(0)) * 0.3])
    a, b, c = pieno.F[sopra[0]]
    d, e, f = range(len(pieno.V), len(V))
    F = np.vstack([np.delete(pieno.F, sopra[0], 0),
                   [[a, b, d], [b, e, d], [b, c, e], [c, f, e], [c, a, f], [a, d, f]]])
    m = rileva(Topologia.da_triangoli(V, F))
    assert not m.topo.chiusa
    assert [e.forma["t"] for e in m.elementi] == ["cerchio"]
