"""L'app da installare: dove salva, e il giro completo senza finestra e senza FreeCAD."""

import json
import os
import subprocess
import sys
from pathlib import Path

from desktop.avvio import cartella_dati

RADICE = Path(__file__).resolve().parents[1]


def test_i_disegni_stanno_nella_cartella_dell_utente():
    assert cartella_dati("darwin", {"HOME": "/u"}) == Path("/u/Library/Application Support/Disegno quotato")
    assert cartella_dati("win32", {"HOME": "/u", "LOCALAPPDATA": "/l"}) == Path("/l/Disegno quotato")
    assert cartella_dati("darwin", {"HOME": "/u", "DISEGNO_DATI": "/x"}) == Path("/x")


def test_il_giro_completo_senza_finestra(tmp_path, box_obj):
    env = {**os.environ, "DISEGNO_DATI": str(tmp_path / "dati"), "PYTHONUTF8": "1"}
    pdf = tmp_path / "fuori.pdf"
    r = subprocess.run([sys.executable, str(RADICE / "desktop/avvio.py"), "--prova", str(box_obj), str(pdf)],
                       capture_output=True, text=True, env=env, timeout=120)
    esito = json.loads((tmp_path / "dati" / "prova.json").read_text())
    assert esito["stato"] == "pronto" and pdf.read_bytes().startswith(b"%PDF"), r.stderr[-800:]
    assert r.returncode == (0 if esito["pagina"] else 1)      # la pagina c'è solo se è costruita
    assert (tmp_path / "dati" / "disegni.db").is_file()
