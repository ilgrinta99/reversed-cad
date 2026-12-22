"""Motore di disegno: dalle misure della mesh ai file di tavola.

- `vista.py` — viste, sezioni e linee nascoste proiettate dalla mesh.
- `progetto.py` — quale misura va in quale vista.
- `quotatura.py` — impaginazione: quote, sigle, tabelle, cartiglio.
- `controllo.py` — la tavola finita riportata sulla mesh: è lui a dire «pronta».
- `sheet.py` — le primitive e i tre backend (SVG, PDF, DXF). Nessuna dipendenza.
- `layout.py`, `hlr.py` — usati dalla tavola cablata del TAISER (`cad/make_drawing.py`);
  `hlr` importa FreeCAD, quindi non si importa da qui.
"""
