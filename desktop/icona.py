"""Disegna l'icona dell'app: un pezzo quotato. Si rilancia solo per cambiarla."""
from pathlib import Path
from PIL import Image, ImageDraw

L = 1024
im = Image.new("RGBA", (L, L), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
BLU, CARTA = (32, 78, 160, 255), (255, 255, 255, 255)
d.rounded_rectangle((100, 100, 924, 924), 185, fill=BLU)
d.rectangle((300, 300, 780, 610), outline=CARTA, width=26)
d.ellipse((465, 380, 615, 530), outline=CARTA, width=22)
y = 730
for x in (313, 767):
    d.line((x, 650, x, 775), fill=CARTA, width=14)
d.line((330, y, 750, y), fill=CARTA, width=14)
d.polygon([(320, y), (385, y - 26), (385, y + 26)], fill=CARTA)
d.polygon([(760, y), (695, y - 26), (695, y + 26)], fill=CARTA)
qui = Path(__file__).parent
im.save(qui / "icona.icns")
im.save(qui / "icona.ico", sizes=[(n, n) for n in (16, 32, 48, 64, 128, 256)])
im.resize((256, 256)).save(qui / "icona.png")
