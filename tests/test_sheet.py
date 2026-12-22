"""I tre backend del foglio: il file che esce deve essere valido, non solo aprirsi."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from core.drafting.sheet import Foglio, scrivi_svg


def test_lo_sfondo_dell_svg_copre_il_foglio(tmp_path: Path):
    """`100%%` non è una lunghezza: il browser scartava lo sfondo con un errore."""
    scrivi_svg([Foglio(420.0, 297.0)], str(tmp_path / "f.svg"))
    rect = ET.parse(tmp_path / "f.svg").getroot().find("{http://www.w3.org/2000/svg}rect")
    assert rect.get("width") == "100%" and rect.get("height") == "100%"
