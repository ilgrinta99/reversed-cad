"""Il foglio: niente testi uno sull'altro, niente linee nei testi, tutto dentro la cornice."""

import numpy as np
import pytest

from core.drafting.progetto import progetta
from core.drafting.quotatura import (Tavola, collisioni, componi, distanzia, ingombro, scala_testo)
from core.drafting.sheet import Foglio
from core.mesh.misure import rileva
from core.mesh.pezzi import Pezzo
from tests import solidi as S
from tests.solidi import cilindro, cubo, topo_da


def tavola(*solidi, **cartiglio) -> Tavola:
    coppie = []
    for s in solidi:
        t = topo_da(s)
        coppie.append((Pezzo(topo=t, quantita=1, corpi=1, rotazione_z=0.0, gruppo=""), progetta(rileva(t))))
    return componi(coppie, {"titolo": "Prova", **cartiglio})


def scritte(t, foglio=None):
    fogli = t.fogli if foglio is None else [t.fogli[foglio]]
    return [p[3] for f in fogli for p in f.p if p[0] == "text"]


def test_le_etichette_troppo_vicine_si_allontanano_senza_incrociarsi():
    q = distanzia([10, 10.5, 11, 30], 3.6)
    assert (np.diff(q) >= 3.6 - 1e-9).all()
    assert q[3] == 30 and np.mean(q[:3]) == pytest.approx(10.5)


def test_un_testo_attraversato_da_una_linea_e_una_collisione():
    f = Foglio(100, 100)
    f.testo(10, 10, "123", 3)
    assert collisioni(f) == []
    f.linea(5, 11, 30, 11, "misura")
    assert len(collisioni(f)) == 1
    g = Foglio(100, 100)
    g.testo(10, 10, "123", 3)
    g.testo(12, 11, "456", 3)
    assert len(collisioni(g)) == 1


def test_la_scala_si_scrive_normalizzata():
    assert [scala_testo(s) for s in (5, 1, 0.5, 0.02)] == ["5:1", "1:1", "1:2", "1:50"]


CASI = {
    "piastra": cubo(0, 0, 0, 40, 30, 10) - cilindro(10, 12, -1, 11, 4),
    "piastra_fitta": cubo(0, 0, 0, 60, 40, 5) - sum(
        (cilindro(6 + 7 * i, 8 + 9 * j, -1, 6, 1.2) for i in range(7) for j in range(3)),
        start=cubo(58, 38, -1, 61, 41, 6)),
    "scatola": cubo(0, 0, 0, 40, 30, 20) - cubo(3, 3, 3, 37, 27, 21) - cubo(10, 26, 8, 20, 29, 14),
    "grande": cubo(0, 0, 0, 900, 300, 20) - cilindro(50, 50, -1, 21, 12),
    "minuscolo": cubo(0, 0, 0, 4, 3, 2) - cilindro(1, 1, -1, 3, 0.4),
}


@pytest.mark.parametrize("nome", CASI)
def test_nessun_testo_e_toccato_e_tutto_sta_nella_cornice(nome):
    t = tavola(CASI[nome])
    for f in t.fogli:
        assert collisioni(f) == []
        x0, y0, x1, y1 = ingombro(f)
        assert x0 >= 19.9 and y0 >= 9.9 and x1 <= f.w - 9.9 and y1 <= f.h - 9.9


def test_la_tabella_riporta_ogni_elemento_con_misura_e_posizione():
    s = scritte(tavola(CASI["piastra"]))
    for atteso in ("F1", "foro passante", "Ø8", "10", "12", "40", "30", "VISTA FRONTALE"):
        assert atteso in s, atteso


def test_la_sezione_ha_la_sua_traccia():
    s = scritte(tavola(CASI["scatola"]))
    assert "SEZIONE A-A" in s and s.count("A") >= 1


def test_le_viste_sono_alla_scala_dichiarata():
    t = tavola(CASI["piastra"])
    scala = next(v for v in t.viste if v.id == "alto").scala
    v = next(v for v in t.viste if v.id == "alto")
    cerchi = [p for p in t.fogli[v.foglio].p if p[0] == "circle" and p[-1] == "spigolo" and p[3] > 3]
    assert len(cerchi) == 1
    assert cerchi[0][3] == pytest.approx(4 * scala, abs=0.01 * scala)
    assert (cerchi[0][1] - v.x, cerchi[0][2] - v.y) == pytest.approx((10 * scala, 12 * scala), abs=0.02)


def test_due_pezzi_hanno_una_distinta_e_fogli_separati():
    t = tavola(CASI["piastra"], cubo(0, 0, 0, 20, 20, 5))
    assert "DISTINTA" in scritte(t, 0)
    assert {v.pezzo for v in t.viste} == {0, 1}
    assert f"1/{len(t.fogli)}" in scritte(t, 0)


def test_quel_che_manca_si_scrive_e_non_si_tace():
    s = " ".join(scritte(tavola(CASI["piastra"])))
    assert "non indicato" in s                    # il materiale nessuno l'ha detto
    assert "Acciaio" in " ".join(scritte(tavola(CASI["piastra"], materiale="Acciaio")))


def test_il_centro_dei_fori_e_quotato_sulla_vista():
    """Chi fora legge la posizione sul disegno, non la va a cercare in tabella."""
    t = tavola(CASI["piastra"])
    v = next(v for v in t.viste if v.id == "alto")
    linee = [p for p in t.fogli[v.foglio].p if p[0] == "text" and p[7] == "misura" and p[4] == 2.5]
    x = [p for p in linee if p[3] == "10" and p[6] == 90.0]
    y = [p for p in linee if p[3] == "12" and p[6] == 0.0]
    assert x and y


def test_un_pezzo_semplice_sta_in_un_foglio_solo():
    assert len(tavola(CASI["piastra"]).fogli) == 1


def test_una_sezione_sola_non_occupa_un_foglio_se_sta_nel_primo():
    s = cubo(0, 0, 0, 60, 120, 12) - cubo(10, 10, 3, 50, 110, 13)
    t = tavola(s)
    assert [v.foglio for v in t.viste if v.vista.piano is not None] == [0]


def test_due_file_lunghe_non_si_toccano_nell_angolo():
    """Un ingranaggio ha più spigoli di quanti ne stiano di fianco alla vista."""
    import math
    import manifold3d as md
    from tests.solidi import cilindro
    P = [((14 if k % 4 < 2 else 11) * math.cos(k * math.pi / 32),
          (14 if k % 4 < 2 else 11) * math.sin(k * math.pi / 32)) for k in range(64)]
    t = topo_da(md.Manifold.extrude(md.CrossSection([P]), 6) - cilindro(0, 0, -1, 7, 3))
    t = t.trasformata(np.eye(3), -t.basso)
    tavola = componi([(Pezzo(t, 1, 1, 0.0, ""), progetta(rileva(t)))], {})
    assert [collisioni(f) for f in tavola.fogli] == [[]] * len(tavola.fogli)


# --- il foglio del coperchio


def _coperchio():
    from tests.test_progetto import _coperchio as c
    return c()


def _assonometrie(f):
    """Le linee «sottile» in obliquo: sul foglio le ha solo la vista 3D."""
    return [p for p in f.p if p[0] == "line" and p[-1] == "sottile"
            and abs(p[1] - p[3]) > 0.5 and abs(p[2] - p[4]) > 0.5]


def test_il_coperchio_sta_in_un_foglio_solo_con_vista_3d_e_scala_grande():
    t = tavola(_coperchio())
    assert len(t.fogli) == 1
    assert {v.scala for v in t.viste} == {2}
    assert _assonometrie(t.fogli[0])
    assert collisioni(t.fogli[0]) == []


@pytest.mark.parametrize("nome", CASI)
def test_ogni_pezzo_ha_la_sua_vista_3d(nome):
    assert any(_assonometrie(f) for f in tavola(CASI[nome]).fogli)


def test_la_profondita_e_scritta_in_sezione():
    s = scritte(tavola(_coperchio()))
    assert any(x.endswith("prof. 0,5") for x in s) and any(x.endswith("prof. 1,5") for x in s)


def test_la_distinta_dice_in_che_foglio_sta_ogni_pezzo():
    t = tavola(CASI["scatola"], _coperchio())
    dove = [sorted({v.foglio + 1 for v in t.viste if v.pezzo == k}) for k in (0, 1)]
    s = scritte(t, 0)
    assert "Foglio" in s
    for fogli in dove:
        assert (str(fogli[0]) if len(fogli) == 1 else f"{fogli[0]}–{fogli[-1]}") in s


def test_i_nomi_dei_pezzi_vanno_in_distinta_e_nel_cartiglio():
    t = tavola(CASI["piastra"], _coperchio(), pezzi=["Scatola", ""])
    assert scritte(t, 0).count("Scatola") == 2 and "Pezzo 2" in scritte(t, 0)
    for v in t.viste:
        assert ("Scatola", "Pezzo 2")[v.pezzo] in scritte(t, v.foglio)
    assert t.nomi == ["Scatola", "Pezzo 2"]


def test_un_nome_lungo_non_tocca_niente():
    t = tavola(CASI["piastra"], _coperchio(), pezzi=["W" * 60, "Coperchio " * 6])
    assert [collisioni(f) for f in t.fogli] == [[]] * len(t.fogli)
