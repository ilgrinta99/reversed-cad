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


def test_la_larghezza_di_un_testo_e_quella_di_helvetica():
    from core.drafting.sheet import larghezza_testo
    assert round(larghezza_testo("40,25", 10.0), 6) == 25.02
    assert round(larghezza_testo("Ø3", 2.0), 6) == 2.668


def test_nel_pdf_il_testo_sta_sulla_sua_linea_di_base(tmp_path: Path):
    """Abbassato di un terzo dell'altezza finiva sulla linea di quota."""
    import re
    import zlib
    from core.drafting.sheet import scrivi_pdf
    f = Foglio(100.0, 100.0)
    f.testo(10.0, 20.0, "12 × 5 ±", 2.5)
    scrivi_pdf([f], str(tmp_path / "f.pdf"))
    grezzo = (tmp_path / "f.pdf").read_bytes()
    pagina = zlib.decompress(re.search(rb"stream\n(.*?)\nendstream", grezzo, re.S).group(1))
    x, y = map(float, re.search(rb"([\d.]+) ([\d.]+) Tm", pagina).groups())
    assert abs(x - 10 * 72 / 25.4) < 0.01 and abs(y - 20 * 72 / 25.4) < 0.01
    assert "12 × 5 ±".encode("cp1252") in pagina
