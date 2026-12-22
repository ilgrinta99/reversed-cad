"""Il runner non deve portare segreti dentro FreeCAD, né rumore dentro il log.

Il launcher macOS di FreeCAD stampa all'avvio tutto l'ambiente che riceve. Il log
di un job finisce nel database e nella pagina: un token presente nell'ambiente del
server ci finiva scritto in chiaro.
"""

from __future__ import annotations

import pytest

from pathlib import Path

from core.freecad.runner import run_script
from tests.conftest import needs_freecad

SCRIPT = """import os, sys
sys.path.insert(0, os.environ["TEISER_REPO_ROOT"])
from core.freecad.script import done
print("RIGA UTILE", os.environ.get("SEGRETO_DI_PROVA"))
done()
"""


@needs_freecad
def test_l_ambiente_del_server_non_arriva_ne_a_freecad_ne_al_log(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SEGRETO_DI_PROVA", "valore-segreto-123")
    script = tmp_path / "s.py"
    script.write_text(SCRIPT)
    righe: list[str] = []
    esito = run_script(script, on_line=righe.append)
    assert "valore-segreto-123" not in esito.output
    assert righe[0] == "RIGA UTILE None", "prima dello script il log deve essere vuoto"


@pytest.mark.parametrize("riga, rumore", [
    ("\t\t\t\t(37 %)\t", True), ("   ", True), ("create mesh structure......", True),
    ("solido 1: 12 facce (37 %)", False), ("corpo 1", False)])
def test_l_avanzamento_non_copre_l_errore(riga, rumore):
    from core.freecad.runner import _del_launcher
    assert _del_launcher(riga) is rumore
