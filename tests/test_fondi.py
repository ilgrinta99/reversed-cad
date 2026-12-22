"""Le profondità in sezione e le tracce: i casi trovati provando a romperle."""

import numpy as np
import pytest

from core.drafting.controllo import controlla
from core.drafting.progetto import progetta
from core.drafting.quotatura import CARTIGLIO_H, COLONNA, CORNICE, componi, nomi_dei_pezzi
from core.mesh.misure import rileva
from core.mesh.pezzi import Pezzo
from tests.solidi import cilindro, cubo, topo_da


def disegna(*solidi, **dati):
    coppie = [(Pezzo(t, 1, 1, 0.0, ""), progetta(rileva(t))) for t in map(topo_da, solidi)]
    t = componi(coppie, dati)
    return coppie[0][1], t, controlla(coppie, t)


def detti(g):
    return sorted(f.testo for v in g.viste for f in v.fondi)


def test_una_profondita_non_sparisce_per_un_numero_uguale_su_un_altro_asse():
    g, _, esito = disegna(cubo(0, 0, 0, 60, 40, 30) - cubo(15, 5, 10, 55, 35, 31) - cubo(-1, 15, 14, 10, 25, 20))
    assert any(t.endswith("prof. 10") for t in detti(g)) and esito["pronto"]


def test_due_fondi_alla_stessa_quota_con_bocche_diverse_si_dicono_tutti_e_due():
    g, _, _ = disegna(cubo(0, 0, 0, 100, 40, 30) - cubo(60, -1, 20, 101, 41, 31)
                      - cubo(5, 5, 10, 58, 35, 31) - cubo(75, 15, 10, 85, 25, 21))
    assert any(t.endswith("prof. 10") for t in detti(g))


@pytest.mark.parametrize("dentro", [
    cubo(42, 9, 12, 48, 31, 16), cilindro(0, 0, -11, 11, 2).rotate((90, 0, 0)).translate((45, 20, 14))])
def test_una_barra_sopra_la_tasca_non_fa_bocciare_una_profondita_giusta(dentro):
    _, _, esito = disegna(cubo(0, 0, 0, 100, 40, 20) - (cubo(30, 10, 8, 60, 30, 21) - dentro))
    assert esito["motivi"] == []


def test_un_perno_tangente_al_taglio_non_riceve_la_freccia_del_fondo():
    g, _, esito = disegna(cubo(0, 0, 0, 120, 40, 20) - (cubo(10, 10, 8, 50, 30, 21) - cilindro(30, 25, 0, 20, 5)))
    assert esito["motivi"] == []
    f = next(f for v in g.viste for f in v.fondi)
    assert abs(abs(f.punto[0]) - 30) > 1


def test_una_tasca_col_fondo_inclinato_si_taglia_lo_stesso():
    s = cubo(0, 0, 0, 60, 60, 20) - (cubo(20, 40, 6, 40, 55, 21)
                                     - cubo(-50, -50, -50, 50, 50, 0).rotate((0, 10, 0)).translate((30, 47.5, 8)))
    g, _, _ = disegna(s)
    v = next(v for v in g.viste if v.piano is not None)
    assert (40 < abs(v.piano) < 55) if abs(np.cross(v.u, v.w)[1]) else (20 < abs(v.piano) < 40)
    assert g.solo_in_tabella == ["T1"]


@pytest.mark.parametrize("solido, da, a, fondo", [
    (cubo(0, 0, 0, 60, 60, 20) - cubo(5, 5, 12, 55, 55, 21) - cubo(5, 5, 4, 12, 12, 21), 5, 12, 4),
    (cubo(0, 0, 0, 200, 60, 20) - cubo(10, 10, 14, 50, 50, 21) - cubo(10, 10, 6, 18, 18, 21), 10, 18, 6)])
def test_un_pozzo_in_un_angolo_della_tasca_si_taglia(solido, da, a, fondo):
    """La sezione passa dal fondo più basso, e lo dice: con la quota o con la profondità."""
    g, _, esito = disegna(solido)
    assert esito["pronto"] and g.solo_in_tabella == []
    v = next(v for v in g.viste if v.piano is not None)
    assert da < abs(v.piano) < a
    assert detti(g) == [f"T1 prof. {20 - fondo}"] or fondo in [q.valore for q in v.centri_y]


@pytest.mark.parametrize("solido", [
    cubo(0, 0, 0, 60, 40, 12) - cilindro(15, 20, 8, 13, 1.5) - cilindro(40, 22, 5, 13, 1.5),
    cubo(0, 0, 0, 200, 120, 20) - cilindro(50, 50, 10, 21, 6) - cilindro(140, 54, 5, 21, 8),
    cubo(0, 0, 0, 300, 20, 10) - cilindro(40, 8, 7, 11, 2) - cilindro(150, 10, 5, 11, 2.5) - cilindro(250, 12, 3, 11, 3),
    cubo(0, 0, 0, 382.4, 8.8, 7.3) - cilindro(85.1, 2.3, 2, 8.3, .4) - cilindro(279.3, 7.6, -1, 8.3, .4)
    - cubo(131.2, 5.4, 4.1, 190, 6.8, 8.3) - cubo(223.4, 2.7, 4.2, 300.9, 4.4, 8.3)])
def test_le_lettere_di_sezioni_vicine_ci_sono_tutte_e_non_si_toccano(solido):
    g, t, esito = disegna(solido)
    assert esito["motivi"] == []
    for v in t.viste:
        scritti = [p[3] for p in t.fogli[v.foglio].p if p[0] == "text"]
        for lettera, *_ in v.vista.tracce:
            assert scritti.count(lettera) == 2


def test_una_sezione_senza_lettera_in_pianta_si_scopre():
    from core.drafting.controllo import _testi
    t = topo_da(cubo(0, 0, 0, 40, 30, 20) - cilindro(20, 15, 8, 21, 4))
    coppie = [(Pezzo(t, 1, 1, 0.0, ""), progetta(rileva(t)))]
    tav = componi(coppie, {})
    for f in tav.fogli:
        f.p = [p for p in f.p if not (p[0] == "text" and p[3] == "A")]
    assert any("A-A" in m for m in _testi(coppie, tav)["motivi"])


def test_la_nota_dice_quali_tasche_non_hanno_una_sezione():
    s = cubo(0, 0, 0, 240, 130, 20)
    for i in range(6):
        for j in range(2):
            s -= cubo(5 + 20 * i + 110 * j, 5 + 20 * i, 19 - 2 * i, 15 + 20 * i + 110 * j, 15 + 20 * i, 21)
    g, t, _ = disegna(s)
    con = {x for v in g.viste for f in v.fondi for x in f.sigle}
    tutte = {e.sigla for v in g.viste for e in v.elementi}
    assert set(g.solo_in_tabella) == tutte - con and len(g.solo_in_tabella) == 2
    scritte = " ".join(p[3] for f in t.fogli for p in f.p if p[0] == "text")
    assert "La profondità di " + ", ".join(g.solo_in_tabella) in scritte


def test_le_sezioni_su_un_altro_foglio_non_coprono_il_cartiglio():
    """Le file si allargano in verticale, ma non fin dentro il cartiglio."""
    from core.drafting.quotatura import _impila

    class B:
        def __init__(self, w, h):
            self.estensione = (0.0, 0.0, w, h)
    x, y = CORNICE[2] - COLONNA, CORNICE[1] + CARTIGLIO_H
    for h in np.arange(30.0, 75.0, 2.5):
        for quante in (2, 3, 4, 5):
            for pagina in _impila([B(360.0, float(h)) for _ in range(quante)] + [B(100.0, 20.0)]):
                for b, bx, by in pagina:
                    assert bx + b.estensione[2] <= x or by >= y - 1e-6


def test_nomi_uguali_si_distinguono():
    coppie = [(Pezzo(topo_da(cubo(0, 0, 0, 10 + i, 10, 5)), 1, 1, 0.0, ""), None) for i in range(3)]
    assert nomi_dei_pezzi(coppie, ["Coperchio", "Coperchio", ""]) == ["Coperchio", "Coperchio (2)", "Pezzo 3"]
    assert len(set(nomi_dei_pezzi(coppie, ["Pezzo 2", "", "Pezzo 2 (2)"]))) == 3


def test_la_distinta_su_due_colonne_non_inventa_dubbi():
    _, t, esito = disegna(*[cubo(0, 0, 0, 20, 10 + 0.1 * i, 5) for i in range(85)])
    assert esito["motivi"] == []
