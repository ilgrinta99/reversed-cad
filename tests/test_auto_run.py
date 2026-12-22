"""Il percorso normale del prodotto: si carica un OBJ e basta.

Nessun pezzo da scegliere, nessuna quota nota prima dell'analisi, nessuna
ambiguità decisa in anticipo. Quello che il run contiene dopo l'upload e quello
che contiene dopo l'analisi sono due cose diverse, e questi test verificano
esattamente il passaggio fra le due.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import needs_freecad


def wait_job(client, job_id: str, timeout: float = 180.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] in ("succeeded", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} non terminato entro {timeout}s")


def create(client, mesh_path: Path) -> dict:
    with mesh_path.open("rb") as fh:
        response = client.post("/api/runs",
                               files={"mesh": (mesh_path.name, fh, "text/plain")})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope="module")
def run(client, box_obj: Path) -> dict:
    return create(client, box_obj)


def test_upload_senza_scegliere_il_pezzo(run):
    """Il caricamento non chiede altro che il file."""
    assert run["part_id"] == "auto"
    # Prima di misurare non esistono quote: dichiararne sarebbe presumere il pezzo.
    assert run["provenance"]["dimensions"] == []
    assert run["decisions"]["decisions"] == []


def test_le_quote_nascono_dall_analisi(client, run):
    job = wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/analyze").json()["id"])
    assert job["state"] == "succeeded", job["error"]
    assert job["result"]["metrics"]["corpi"] == 1
    assert job["result"]["metrics"]["quote"] > 0

    dims = {d["id"]: d for d in
            client.get(f"/api/runs/{run['id']}/dimensions").json()["dimensions"]}
    assert dims["c1_ingombro_x"]["measured"] == pytest.approx(40.0)
    assert dims["c1_ingombro_z"]["measured"] == pytest.approx(12.0)
    # Il valore misurato è già un'origine legittima: la mesh non è ambigua e la
    # build non ha niente da chiedere.
    assert dims["c1_ingombro_x"]["status"] == "measured_ok"
    assert "core/mesh/analysis.py" in dims["c1_ingombro_x"]["measured_by"]

    readiness = client.get(f"/api/runs/{run['id']}/readiness").json()
    assert readiness["buildable"] is True
    assert readiness["blocking"] == []


def test_nessuna_ambiguita_su_una_mesh_pulita(client, run):
    decisions = client.get(f"/api/runs/{run['id']}/decisions").json()
    assert decisions["decisions"] == []


def test_ambiguita_generate_dalla_mesh_caricata(client, tmp_path_factory):
    """Una mesh con quote quasi tonde solleva la scheda di arrotondamento."""
    from tests.test_mesh_analysis import prism_obj

    mesh = prism_obj(tmp_path_factory.mktemp("quasi") / "quasi.obj",
                     [(0, 0), (40.02, 0), (40.02, 12), (0, 12)], 25.0)
    run = create(client, mesh)
    wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/analyze").json()["id"])

    decisions = client.get(f"/api/runs/{run['id']}/decisions").json()
    assert "arrotondamento" in decisions["pending"]

    resolved = client.post(f"/api/runs/{run['id']}/decisions/arrotondamento",
                           json={"option_id": "passo_0_1",
                                 "rationale": "quote di progetto tonde al decimo"})
    assert resolved.status_code == 200, resolved.text
    dims = {d["id"]: d for d in resolved.json()["provenance"]["dimensions"]}
    assert dims["c1_ingombro_x"]["used"] == pytest.approx(40.0)
    assert dims["c1_ingombro_x"]["measured"] == pytest.approx(40.02)
    assert dims["c1_ingombro_x"]["status"] == "approved_override"
    assert dims["c1_ingombro_x"]["approval"]["rationale"].startswith("arrotondamento")

    # Rimisurare non cancella la decisione presa: è il punto del registro.
    wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/analyze").json()["id"])
    dims = {d["id"]: d for d in
            client.get(f"/api/runs/{run['id']}/dimensions").json()["dimensions"]}
    assert dims["c1_ingombro_x"]["used"] == pytest.approx(40.0)
    assert dims["c1_ingombro_x"]["status"] == "approved_override"


def test_analisi_senza_freecad(client, run):
    """Il report di analisi non passa da FreeCAD: è la mesh, misurata."""
    analysis = client.get(f"/api/runs/{run['id']}/artifacts/analysis.json").json()
    assert analysis["triangles"] == 12
    assert analysis["bodies"][0]["closed"] is True
    assert any(f["kind"] == "prisma" for f in analysis["features"])


def disegna(client, run) -> dict:
    job = wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/draw").json()["id"])
    assert job["state"] == "succeeded", job["error"]
    return job["result"]


def test_dal_file_alla_tavola_senza_altri_passaggi(client, box_obj):
    """Caricare e disegnare: niente analisi, niente domande, niente FreeCAD."""
    run = create(client, box_obj)
    esito = disegna(client, run)
    assert esito["metrics"]["fogli"] == 1 and esito["metrics"]["pronto"] is True

    artifacts = {a["path"] for a in client.get(f"/api/runs/{run['id']}/artifacts").json()}
    assert {"drawing.pdf", "drawing.dxf", "drawing_p1.svg", "controllo.json",
            "pezzo.stl"} <= artifacts
    svg = client.get(f"/api/runs/{run['id']}/artifacts/drawing_p1.svg").text
    for misura in ("40", "25", "12"):
        assert f">{misura}</text>" in svg

    riepilogo = client.get(f"/api/runs/{run['id']}/summary").json()
    assert riepilogo["stato"] == "pronto" and riepilogo["motivi"] == []


def test_il_cartiglio_si_compila_e_finisce_sul_foglio(client, box_obj):
    run = create(client, box_obj)
    vuoto = client.get(f"/api/runs/{run['id']}/cartiglio").json()
    assert vuoto["titolo"] == "box" and vuoto["materiale"] == ""
    scritto = client.put(f"/api/runs/{run['id']}/cartiglio",
                         json={"titolo": "Staffa <A>", "materiale": "PLA", "tolleranza": "±0,2",
                               "autore": "Officina"})
    assert scritto.status_code == 200, scritto.text
    disegna(client, run)
    svg = client.get(f"/api/runs/{run['id']}/artifacts/drawing_p1.svg").text
    for voce in ("Staffa &lt;A", "PLA", "±0,2", "Officina"):
        assert voce in svg


def test_i_nomi_dei_pezzi_arrivano_sul_foglio_e_nel_riepilogo(client, tmp_path):
    from tests.solidi import cubo, scrivi_obj
    from core.mesh.mesh import Mesh
    A, B = (c.to_mesh64() for c in (cubo(0, 0, 0, 40, 30, 10), cubo(60, 0, 0, 80, 20, 5)))
    V = np.vstack([A.vert_properties[:, :3], B.vert_properties[:, :3]])
    F = np.vstack([A.tri_verts, B.tri_verts + len(A.vert_properties)])
    run = create(client, scrivi_obj(Mesh(V, F), tmp_path / "due.obj"))
    url = f"/api/runs/{run['id']}"
    assert client.get(f"{url}/cartiglio").json()["pezzi"] == []
    r = client.put(f"{url}/cartiglio", json={"titolo": "Due", "pezzi": ["", "  Coper\nchio "]})
    assert r.status_code == 200 and r.json()["pezzi"] == ["", "Coper chio"]
    disegna(client, run)
    assert [(p["nome"], p["foglio"]) for p in client.get(f"{url}/summary").json()["pezzi"]] == [
        ("Pezzo 1", "2"), ("Coper chio", "3")]
    assert "Coper chio" in client.get(f"{url}/artifacts/drawing_p3.svg").text
    assert client.put(f"{url}/cartiglio", json={"pezzi": ["x" * 61]}).status_code == 422


def test_un_nome_che_il_pdf_non_sa_scrivere_si_rifiuta_con_una_frase(client, box_obj):
    run = create(client, box_obj)
    r = client.put(f"/api/runs/{run['id']}/cartiglio", json={"pezzi": ["盒子", "Coperchio"]})
    assert r.status_code == 422 and "盒" in r.json()["detail"] and "Coperchio" not in r.json()["detail"]
    assert client.put(f"/api/runs/{run['id']}/cartiglio", json={"pezzi": ["Città → àèìòù €"]}).status_code == 200


def test_il_titolo_che_viene_dal_file_si_puo_sempre_salvare(client, box_obj, tmp_path):
    lungo = tmp_path / ("盒" * 3 + "x" * 87 + ".obj")
    lungo.write_bytes(box_obj.read_bytes())
    run = create(client, lungo)
    url = f"/api/runs/{run['id']}/cartiglio"
    voci = client.get(url).json()
    assert client.put(url, json={**voci, "materiale": "PLA", "pezzi": [""] * 501}).status_code == 200


def test_il_pdf_si_scarica_con_il_nome_del_disegno(client, box_obj):
    run = create(client, box_obj)
    disegna(client, run)
    r = client.get(f"/api/runs/{run['id']}/artifacts/drawing.pdf", params={"nome": "Staffa/../x"})
    assert r.content.startswith(b"%PDF")
    assert 'filename="Staffa_.._x.pdf"' in r.headers["content-disposition"]


def test_i_fogli_vecchi_non_restano_dopo_un_ridisegno(client, box_obj):
    from webapp.backend.app.storage.runs import get_run
    run = create(client, box_obj)
    vecchio = get_run(run["id"]).dir / "drawing_p7.svg"
    vecchio.write_text("<svg/>")
    disegna(client, run)
    assert not vecchio.exists()


def test_una_mesh_bucata_si_disegna_ma_non_e_pronta(client, tmp_path, box_obj):
    bucata = tmp_path / "bucata.obj"
    bucata.write_text("\n".join(box_obj.read_text().splitlines()[:-1]) + "\n")
    run = create(client, bucata)
    disegna(client, run)
    r = client.get(f"/api/runs/{run['id']}/summary").json()
    assert r["stato"] == "da_verificare"
    assert any("buchi" in m for m in r["motivi"])
    svg = client.get(f"/api/runs/{run['id']}/artifacts/drawing_p1.svg").text
    assert "DA VERIFICARE" in svg


def test_un_file_che_non_e_un_modello_lo_dice_in_chiaro(client, tmp_path):
    vuoto = tmp_path / "vuoto.obj"
    vuoto.write_text("# niente\n")
    run = create(client, vuoto)
    job = wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/draw").json()["id"])
    assert job["state"] == "failed"
    assert "vuoto.obj" in job["error"] and "nessun vertice" in job["error"]
    assert "/input/" not in job["error"]          # il percorso del server non interessa a nessuno


def test_un_guasto_interno_non_arriva_in_inglese(client, box_obj, monkeypatch):
    from parts.auto import drawing
    monkeypatch.setattr(drawing, "rileva", lambda t: 1 / 0)
    drawing._misurate.cache_clear()
    run = create(client, box_obj)
    job = wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/draw").json()["id"])
    assert job["state"] == "failed"
    assert job["error"].startswith("Questo modello ha una forma che non riesco a misurare")


@needs_freecad
def test_lo_step_ricalca_la_mesh(client, box_obj):
    run = create(client, box_obj)
    job = wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/step").json()["id"])
    assert job["state"] == "succeeded", job["error"]
    m = job["result"]["metrics"]
    assert m["solidi"] == 1 and m["scarto_volume"] < 1e-6
    testo = client.get(f"/api/runs/{run['id']}/artifacts/pezzo.step").text
    assert testo.startswith("ISO-10303-21") and "MANIFOLD_SOLID_BREP" in testo


@needs_freecad
def test_lo_step_tiene_camere_interne_e_parti_accostate(client, tmp_path):
    """Una camera chiusa si toglie, due parti che si toccano restano tutte e due."""
    from tests.solidi import cubo, topo_da
    t = topo_da((cubo(0, 0, 0, 20, 20, 20) - cubo(5, 5, 5, 15, 15, 15)) + cubo(40, 0, 0, 50, 10, 10))
    f = tmp_path / "camera.obj"
    f.write_text("\n".join([*("v %r %r %r" % tuple(map(float, v)) for v in t.V),
                            *("f %d %d %d" % tuple(k + 1 for k in q) for q in t.F)]) + "\n")
    run = create(client, f)
    job = wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/step").json()["id"])
    assert job["state"] == "succeeded", job["error"]
    assert job["result"]["metrics"]["solidi"] == 2
    assert job["result"]["metrics"]["scarto_volume"] < 1e-6


def test_la_decisione_fermati_blocca_la_ricetta(client, tmp_path_factory):
    """«Fermati» non è decorativo: senza un ricostruttore adeguato non si costruisce."""
    mesh = Path("input/model.obj")
    if not mesh.is_file():
        pytest.skip("input/model.obj non disponibile")
    run = create(client, mesh)
    wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/analyze").json()["id"])

    decisions = client.get(f"/api/runs/{run['id']}/decisions").json()
    assert "superfici_libere" in decisions["pending"]
    client.post(f"/api/runs/{run['id']}/decisions/superfici_libere",
                json={"option_id": "fermati",
                      "rationale": "la cupola non è approssimabile con un prisma"})

    job = wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/build").json()["id"])
    assert job["state"] == "failed"
    assert "superfici_libere" in job["error"]


def test_il_riepilogo_racconta_il_run_in_italiano(client, box_obj: Path):
    """Prima della tavola non racconta niente: inventare uno stato sarebbe peggio."""
    run = create(client, box_obj)      # un run suo: la fixture di modulo è già analizzata
    prima = client.get(f"/api/runs/{run['id']}/summary").json()
    assert prima["stato"] == "da_disegnare"
    assert prima["frasi"] == []
    assert prima["modello"]["stato"] == "da_analizzare"

    wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/analyze").json()["id"])
    dopo = client.get(f"/api/runs/{run['id']}/summary").json()["modello"]
    assert dopo["stato"] == "analizzato"
    assert dopo["frasi"] and "pezzo" in dopo["frasi"][0]
    # Niente gergo: nessun identificatore di quota nelle frasi.
    assert not any("_" in frase for frase in dopo["frasi"])


def test_ogni_domanda_arriva_al_client_anche_in_chiaro(client, run):
    wait_job(client, client.post(f"/api/runs/{run['id']}/jobs/analyze").json()["id"])
    decisions = client.get(f"/api/runs/{run['id']}/decisions").json()["decisions"]
    for d in decisions:
        assert d["plain"], f"{d['id']} arriva senza formulazione in chiaro"
