"""Il controllo deve accorgersi degli errori: qui se ne mettono apposta."""

import pytest

from core.drafting.controllo import controlla
from core.drafting.progetto import progetta
from core.drafting.quotatura import componi
from core.mesh.misure import rileva
from core.mesh.pezzi import Pezzo
from tests.solidi import cilindro, cubo, topo_da


def lavoro(solido=None):
    s = solido if solido is not None else (
        cubo(0, 0, 0, 40, 30, 20) - cubo(3, 3, 3, 37, 27, 21) - cilindro(8, 8, -1, 5, 2)
        - cubo(30, -1, 15, 41, 31, 21))
    t = topo_da(s)
    coppie = [(Pezzo(topo=t, quantita=1, corpi=1, rotazione_z=0.0, gruppo=""), progetta(rileva(t)))]
    return coppie, componi(coppie, {"titolo": "Prova"})


def falliti(coppie, tavola):
    return [p["nome"] for p in controlla(coppie, tavola)["prove"] if not p["ok"]]


def test_una_tavola_giusta_e_pronta():
    esito = controlla(*lavoro())
    assert esito["pronto"] is True and esito["motivi"] == []
    assert all(p["ok"] for p in esito["prove"]) and len(esito["prove"]) >= 6


def test_una_quota_scritta_sbagliata_si_vede():
    coppie, t = lavoro()
    v = next(v for v in t.viste if any(q.valore for q in v.vista.quote))
    q = next(q for q in v.vista.quote if q.valore)
    q.valore += 0.05
    assert "Quote" in falliti(coppie, t)


def test_un_testo_diverso_dalla_misura_si_vede():
    coppie, t = lavoro()
    f = t.fogli[0]
    k = next(i for i, p in enumerate(f.p) if p[0] == "text" and p[3] == "40")
    f.p[k] = (*f.p[k][:3], "41", *f.p[k][4:])
    assert "Testi" in falliti(coppie, t)


def test_una_linea_fuori_posto_si_vede():
    coppie, t = lavoro()
    f = t.fogli[t.viste[0].foglio]
    k = next(i for i, p in enumerate(f.p) if p[0] == "line" and p[-1] == "spigolo")
    p = f.p[k]
    f.p[k] = (p[0], p[1] + 0.4, p[2] + 0.4, p[3] + 0.4, p[4] + 0.4, p[5])
    assert "Viste" in falliti(coppie, t)


def test_un_diametro_sbagliato_si_vede():
    coppie, t = lavoro()
    e = next(e for e in coppie[0][1].misure.elementi if e.forma["t"] == "cerchio")
    e.forma["d"] += 0.03
    assert "Elementi" in falliti(coppie, t)


def test_una_sezione_sbagliata_si_vede():
    coppie, t = lavoro()
    v = next(v for v in t.viste if v.vista.piano is not None)
    anello = v.vista.disegno["sezione_corpi"][0][0]
    anello[0] = [anello[0][0] + 1.0, anello[0][1] + 1.0]
    assert "Sezioni" in falliti(coppie, t)


def test_quel_che_non_e_quotato_non_e_pronto():
    coppie, t = lavoro()
    coppie[0][1].scoperti.append("superficie curva senza quota")
    esito = controlla(coppie, t)
    assert esito["pronto"] is False
    assert any("superficie curva" in m for m in esito["motivi"])


def test_una_mesh_aperta_non_e_pronta():
    import numpy as np
    from core.mesh.topologia import Topologia
    pieno = topo_da(cubo(0, 0, 0, 10, 10, 10))
    t = Topologia.da_triangoli(pieno.V, pieno.F[1:])
    coppie = [(Pezzo(topo=t, quantita=1, corpi=1, rotazione_z=0.0, gruppo=""), progetta(rileva(t)))]
    esito = controlla(coppie, componi(coppie, {}))
    assert not esito["pronto"] and any("buchi" in m for m in esito["motivi"])


def test_due_pezzi_si_controllano_ognuno_con_i_suoi_vertici():
    from core.mesh.pezzi import pezzi
    from core.mesh.mesh import costruisci
    t = topo_da(cubo(0, 0, 0, 20, 20, 5) + cubo(60, 0, 0, 70, 40, 8))
    m = costruisci(t.V, t.F)
    coppie = [(p, progetta(rileva(p.topo))) for p in pezzi(m)]
    assert len(coppie) == 2
    assert controlla(coppie, componi(coppie, {}))["motivi"] == []
