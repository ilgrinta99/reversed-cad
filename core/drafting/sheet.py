# -*- coding: utf-8 -*-
"""Motore di disegno 2D minimale: una lista di primitive, tre backend (SVG, PDF, DXF).

Coordinate del foglio in millimetri, origine in basso a sinistra, Y verso l'alto
(convenzione CAD). Il backend SVG ribalta Y internamente.

Nessuna dipendenza esterna: il PDF e il DXF sono scritti a mano. Nemmeno FreeCAD:
questo modulo gira sotto qualunque interprete, ed e' il motivo per cui la tavola
si puo' comporre fuori dal processo FreeCAD che ha proiettato la geometria.

Sta in `core/` perche' non contiene un solo numero di un pezzo: quello che si
disegna lo decide chi chiama (`core/drafting/quotatura.py` e i plugin di `parts/`).
Era `cad/draft2d.py`, che ora e' un guscio che reimporta da qui.
"""
import math, re, zlib

# ------------------------------------------------------------------ stili
# (colore RGB, spessore mm, pattern tratteggio in mm, layer DXF, colore DXF)
STILI = {
    'contorno':  ((0, 0, 0),       0.50, None,          'CONTORNO',  7),
    'nascosto':  ((0.40,) * 3,     0.25, (2.0, 1.0),    'NASCOSTO',  8),
    'asse':      ((0.65, 0, 0),    0.25, (6, 1.2, 1, 1.2), 'ASSI',    1),
    'quota':     ((0, 0.30, 0.60), 0.25, None,          'QUOTE',     5),
    'tratteggio':((0.55,) * 3,     0.18, None,          'SEZIONE',   9),
    'cornice':   ((0, 0, 0),       0.70, None,          'CORNICE',   7),
    'sottile':   ((0, 0, 0),       0.25, None,          'CORNICE',   7),
    # Geometria di confronto, non del modello: il profilo vero della mesh.
    # Su layer proprio, cosi' in CAD si spegne con un clic.
    'riferimento':((0.80, 0.25, 0.15), 0.18, (1.2, 0.8), 'RIFERIMENTO', 30),
    # Stili della tavola quotata dalla mesh: gruppo di linee 0,35 / 0,18 (ISO 128),
    # tutto nero. Un disegno di officina si stampa in bianco e nero.
    'spigolo':   ((0, 0, 0),       0.35, None,          'CONTORNO',  7),
    'coperto':   ((0.35,) * 3,     0.18, (1.6, 0.8),    'NASCOSTO',  8),
    'mezzeria':  ((0, 0, 0),       0.13, (4.0, 0.8, 0.6, 0.8), 'ASSI', 1),
    'traccia':   ((0, 0, 0),       0.35, (6.0, 1.2, 1.0, 1.2), 'ASSI', 1),
    'misura':    ((0, 0, 0),       0.13, None,          'QUOTE',     5),
    'campitura': ((0.45,) * 3,     0.13, None,          'SEZIONE',   9),
    # Impronta di una superficie che la mesh ha e il modello no. Non e' geometria
    # del modello ne' profilo della mesh: e' la dichiarazione di un'assenza, e ha
    # un colore e un layer che non si confondono con nessuna delle due.
    'omesso':    ((0.45, 0.10, 0.65), 0.25, (3.0, 1.0, 0.6, 1.0), 'OMESSO', 6),
}
ALTEZZA_TESTO = 2.5          # mm
FRECCIA_L, FRECCIA_W = 3.0, 1.0

# Larghezze di Helvetica (AFM Adobe), in millesimi del corpo. Il PDF usa il font
# base senza incorporarlo: la larghezza di un testo non si puo' indovinare con una
# media, o le quote centrate non sono centrate e i testi si toccano.
_AFM = {' ': 278, '!': 278, '"': 355, '#': 556, '%': 889, '&': 667, "'": 191, '(': 333, ')': 333,
        '*': 389, '+': 584, ',': 278, '-': 333, '.': 278, '/': 278, ':': 278, ';': 278, '<': 584,
        '=': 584, '>': 584, '@': 1015, 'I': 278, 'J': 500, 'M': 833, 'W': 944, 'f': 278, 'i': 222,
        'j': 222, 'l': 222, 'm': 833, 'r': 333, 't': 278, 'w': 722, u'Ø': 778, u'×': 584, u'°': 400,
        u'±': 584, u'²': 333, u'³': 333, u'·': 278, u'’': 222, u'—': 1000, u'ì': 278, u'•': 350}
_AFM.update({c: 667 for c in 'ABEKPSVXY'})
_AFM.update({c: 722 for c in 'CDHNRU'})
_AFM.update({c: 778 for c in 'GOQ'})
_AFM.update({c: 611 for c in 'FTZ'})
_AFM.update({c: 500 for c in 'ckssvxyz'})


def larghezza_testo(s, h, grassetto=False):
    """Larghezza in mm di una riga di Helvetica alta `h`."""
    for k, v in TRANSLITTERA.items():
        s = s.replace(k, v)
    return h * sum(_AFM.get(c, 556) for c in s) / 1000.0 * (1.07 if grassetto else 1.0)


class Foglio(object):
    """Un foglio di disegno. Accumula primitive in coordinate carta (mm)."""

    def __init__(self, larghezza=420.0, altezza=297.0, titolo=''):
        self.w, self.h, self.titolo = larghezza, altezza, titolo
        self.p = []                                    # primitive

    # -- primitive di base ------------------------------------------------
    def linea(self, x1, y1, x2, y2, st='contorno'):
        if abs(x1 - x2) > 1e-9 or abs(y1 - y2) > 1e-9:
            self.p.append(('line', x1, y1, x2, y2, st))

    def polilinea(self, pts, st='contorno', chiusa=False):
        q = list(pts) + ([pts[0]] if chiusa and len(pts) > 2 else [])
        for a, b in zip(q, q[1:]):
            self.linea(a[0], a[1], b[0], b[1], st)

    def arco(self, cx, cy, r, a1, a2, st='contorno'):
        """Angoli in gradi, senso antiorario da a1 ad a2."""
        if r > 1e-9:
            self.p.append(('arc', cx, cy, r, a1, a2, st))

    def cerchio(self, cx, cy, r, st='contorno'):
        if r > 1e-9:
            self.p.append(('circle', cx, cy, r, st))

    def testo(self, x, y, s, h=ALTEZZA_TESTO, anc='start', rot=0.0, st='quota', grassetto=False):
        if s:
            self.p.append(('text', x, y, s, h, anc, rot, st, grassetto))

    def incolla(self, altro, dx, dy):
        """Copia qui le primitive di un altro foglio, spostate."""
        for pr in altro.p:
            t = pr[0]
            if t == 'line':
                q = (t, pr[1] + dx, pr[2] + dy, pr[3] + dx, pr[4] + dy, pr[5])
            elif t == 'fill':
                q = (t, [(x + dx, y + dy) for x, y in pr[1]], pr[2])
            else:
                q = (t, pr[1] + dx, pr[2] + dy) + tuple(pr[3:])
            self.p.append(q)

    def tratteggio(self, poligoni, passo=2.0, ang=45.0, st='tratteggio'):
        """Campitura di sezione: rette parallele ritagliate sui poligoni."""
        pts = [q for poly in poligoni for q in poly]
        if not pts: return
        xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
        cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
        diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys)) / 2.0 + passo
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        k = int(diag / passo) + 1
        for i in range(-k, k + 1):
            # retta passante per (cx,cy) + i*passo*normale, direzione (ca,sa)
            px, py = cx - sa * i * passo, cy + ca * i * passo
            a = (px - ca * diag, py - sa * diag)
            b = (px + ca * diag, py + sa * diag)
            for s0, s1 in _clip_segmento(a, b, poligoni):
                self.linea(s0[0], s0[1], s1[0], s1[1], st)

    # -- quotatura ---------------------------------------------------------
    def quota_lineare(self, p1, p2, offset, testo=None, orizzontale=True, fuori=None):
        """Quota fra due punti, con linee di riferimento, frecce e testo.

        offset = distanza (con segno) della linea di quota dai punti quotati.
        """
        st = 'quota'
        if orizzontale:
            yq = max(p1[1], p2[1]) + offset if offset >= 0 else min(p1[1], p2[1]) + offset
            for p in (p1, p2):
                sgn = 1.0 if yq > p[1] else -1.0
                self.linea(p[0], p[1] + sgn * 1.0, p[0], yq + sgn * 1.5, st)
            a, b = (min(p1[0], p2[0]), yq), (max(p1[0], p2[0]), yq)
            val = abs(p2[0] - p1[0])
        else:
            xq = max(p1[0], p2[0]) + offset if offset >= 0 else min(p1[0], p2[0]) + offset
            for p in (p1, p2):
                sgn = 1.0 if xq > p[0] else -1.0
                self.linea(p[0] + sgn * 1.0, p[1], xq + sgn * 1.5, p[1], st)
            a, b = (xq, min(p1[1], p2[1])), (xq, max(p1[1], p2[1]))
            val = abs(p2[1] - p1[1])

        lungh = math.hypot(b[0] - a[0], b[1] - a[1])
        esterno = fuori if fuori is not None else lungh < 3.2 * FRECCIA_L
        self.linea(a[0], a[1], b[0], b[1], st)
        ux, uy = ((b[0] - a[0]) / lungh, (b[1] - a[1]) / lungh) if lungh > 1e-9 else (1.0, 0.0)
        if esterno:
            self.linea(a[0] - ux * FRECCIA_L * 2, a[1] - uy * FRECCIA_L * 2, a[0], a[1], st)
            self.linea(b[0], b[1], b[0] + ux * FRECCIA_L * 2, b[1] + uy * FRECCIA_L * 2, st)
            self._freccia(a, (-ux, -uy)); self._freccia(b, (ux, uy))
        else:
            self._freccia(a, (ux, uy)); self._freccia(b, (-ux, -uy))

        txt = testo if testo is not None else '%.2f' % val
        mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
        if orizzontale:
            self.testo(mx, my + 0.9, txt, anc='middle')
        else:
            self.testo(mx - 0.9, my, txt, anc='middle', rot=90.0)

    def _freccia(self, p, u):
        """Punta di freccia piena in p, che punta in direzione -u."""
        bx, by = p[0] + u[0] * FRECCIA_L, p[1] + u[1] * FRECCIA_L
        nx, ny = -u[1] * FRECCIA_W / 2.0, u[0] * FRECCIA_W / 2.0
        self.p.append(('fill', [(p[0], p[1]), (bx + nx, by + ny), (bx - nx, by - ny)], 'quota'))

    def quota_diametro(self, c, r, testo=None, ang=45.0, sbalzo=7.0):
        """Quota di diametro con linea di richiamo obliqua."""
        st = 'quota'
        a = math.radians(ang)
        p0 = (c[0] + r * math.cos(a), c[1] + r * math.sin(a))
        p1 = (c[0] + (r + sbalzo) * math.cos(a), c[1] + (r + sbalzo) * math.sin(a))
        p2 = (p1[0] + (2.0 if math.cos(a) >= 0 else -2.0), p1[1])
        self.linea(p0[0], p0[1], p1[0], p1[1], st)
        self.linea(p1[0], p1[1], p2[0], p2[1], st)
        self._freccia(p0, (math.cos(a), math.sin(a)))
        self.testo(p2[0] + (0.8 if math.cos(a) >= 0 else -0.8), p2[1] + 0.6,
                   testo if testo is not None else u'Ø%.2f' % (2 * r),
                   anc='start' if math.cos(a) >= 0 else 'end')

    def croce_asse(self, cx, cy, r):
        self.linea(cx - r, cy, cx + r, cy, 'asse')
        self.linea(cx, cy - r, cx, cy + r, 'asse')

    def richiamo(self, punto, testo_xy, righe, h=2.4, st='quota'):
        """Linea di richiamo da `punto` a `testo_xy`, con una o piu' righe di testo.

        Il tratto orizzontale sotto il testo e' la convenzione ISO 129: la freccia
        tocca la feature, il testo sta all'estremita' del ripiano.
        """
        px, py = punto
        tx, ty = testo_xy
        verso = 1.0 if tx >= px else -1.0
        ripiano = 3.0 * verso
        self.linea(px, py, tx - ripiano, ty, st)
        self.linea(tx - ripiano, ty, tx, ty, st)
        d = math.hypot(tx - ripiano - px, ty - py)
        if d > 1e-9:
            self._freccia((px, py), ((tx - ripiano - px) / d, (ty - py) / d))
        anc = 'start' if verso > 0 else 'end'
        for i, riga in enumerate(righe):
            self.testo(tx + 0.8 * verso, ty + 1.0 - (h + 0.9) * i, riga, h, anc=anc, st=st)

    def riquadro(self, x, y, w, h, titolo=None, st='sottile'):
        """Cornice rettangolare con titolo in grassetto, per note e tabelle."""
        self.polilinea([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], st, chiusa=True)
        if titolo:
            self.testo(x + 3.0, y + h - 6.0, titolo, 3.0, st='contorno', grassetto=True)

    def tabella(self, x, y, w, titolo, intestazioni, righe, h_riga=5.0, h_testo=2.3):
        """Tabella a colonne allineate. `intestazioni` = [(etichetta, x_rel, anc)].

        Restituisce l'altezza occupata: chi impagina decide dove mettere il resto.
        """
        h = 13.0 + h_riga * (len(righe) + 1)
        self.riquadro(x, y, w, h, titolo)
        yy = y + h - 13.0
        for etichetta, xr, anc in intestazioni:
            self.testo(x + xr, yy, etichetta, 2.2, st='contorno', anc=anc)
        self.linea(x + 2.0, yy - 2.0, x + w - 2.0, yy - 2.0, 'sottile')
        for i, riga in enumerate(righe):
            yr = yy - h_riga * (i + 1)
            for (_, xr, anc), (testo, stile) in zip(intestazioni, riga):
                self.testo(x + xr, yr, testo, h_testo, st=stile, anc=anc)
        return h


def _clip_segmento(a, b, poligoni):
    """Interseca il segmento a-b con i poligoni e restituisce i tratti interni."""
    ts = [0.0, 1.0]
    dx, dy = b[0] - a[0], b[1] - a[1]
    for poly in poligoni:
        n = len(poly)
        for i in range(n):
            c, d = poly[i], poly[(i + 1) % n]
            ex, ey = d[0] - c[0], d[1] - c[1]
            den = dx * ey - dy * ex
            if abs(den) < 1e-12: continue
            t = ((c[0] - a[0]) * ey - (c[1] - a[1]) * ex) / den
            u = ((c[0] - a[0]) * dy - (c[1] - a[1]) * dx) / den
            if 0.0 <= u <= 1.0 and 0.0 < t < 1.0:
                ts.append(t)
    ts = sorted(set(ts))
    out = []
    for t0, t1 in zip(ts, ts[1:]):
        tm = (t0 + t1) / 2.0
        pm = (a[0] + dx * tm, a[1] + dy * tm)
        if sum(1 for poly in poligoni if _dentro(pm, poly)) % 2 == 1:
            out.append(((a[0] + dx * t0, a[1] + dy * t0), (a[0] + dx * t1, a[1] + dy * t1)))
    return out


def _dentro(p, poly):
    x, y = p; c = False; n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-300) + x1:
            c = not c
    return c


def _arco_bezier(cx, cy, r, a1, a2):
    """Spezza un arco in segmenti di Bezier cubiche da <=90 gradi."""
    a1, a2 = math.radians(a1), math.radians(a2)
    if a2 < a1: a2 += 2 * math.pi
    n = max(1, int(math.ceil((a2 - a1) / (math.pi / 2)) ))
    step = (a2 - a1) / n
    k = 4.0 / 3.0 * math.tan(step / 4.0)
    out = []
    for i in range(n):
        t0 = a1 + i * step; t1 = t0 + step
        p0 = (cx + r * math.cos(t0), cy + r * math.sin(t0))
        p3 = (cx + r * math.cos(t1), cy + r * math.sin(t1))
        c0 = (p0[0] - k * r * math.sin(t0), p0[1] + k * r * math.cos(t0))
        c1 = (p3[0] + k * r * math.sin(t1), p3[1] - k * r * math.cos(t1))
        out.append((p0, c0, c1, p3))
    return out


# ------------------------------------------------------------- testo nel PDF
# I font base del PDF sono a un byte e qui sono dichiarati /WinAnsiEncoding, che
# e' cp1252: quello, e non latin-1, e' il gioco di caratteri da usare per scrivere.
# Cambia poco per l'italiano e molto per la punteggiatura tipografica — trattino
# lungo, virgolette, apici — che in latin-1 diventerebbe '?'.
# Quel che non c'e' nemmeno in cp1252 si translittera invece di sparire.
TRANSLITTERA = {
    u'↔': '<->', u'→': '->', u'←': '<-',
    u'≤': '<=', u'≥': '>=', u'≠': '!=',
    u'≈': '~',
}


def non_scrivibili(s):
    """I caratteri che nel PDF diventerebbero un punto interrogativo, una volta ciascuno."""
    for k, v in TRANSLITTERA.items():
        s = s.replace(k, v)
    return ''.join(dict.fromkeys(c for c in s if not c.encode('cp1252', 'ignore')))


def _cp1252(s):
    for k, v in TRANSLITTERA.items():
        if k in s:
            s = s.replace(k, v)
    return s.encode('cp1252', 'replace')


# ------------------------------------------------------------------ SVG
def scrivi_svg(fogli, path):
    f = fogli[0]
    o = ['<svg xmlns="http://www.w3.org/2000/svg" width="%gmm" height="%gmm" '
         'viewBox="0 0 %g %g">' % (f.w, f.h, f.w, f.h),
         '<rect width="100%" height="100%" fill="white"/>']
    Y = lambda y: f.h - y
    for pr in f.p:
        st = STILI[pr[-1] if pr[0] != 'text' else pr[7]]
        col = 'rgb(%d,%d,%d)' % tuple(int(255 * c) for c in st[0])
        dash = ' stroke-dasharray="%s"' % ','.join('%g' % v for v in st[2]) if st[2] else ''
        com = 'stroke="%s" stroke-width="%g" fill="none"%s' % (col, st[1], dash)
        if pr[0] == 'line':
            o.append('<line x1="%g" y1="%g" x2="%g" y2="%g" %s/>'
                     % (pr[1], Y(pr[2]), pr[3], Y(pr[4]), com))
        elif pr[0] == 'circle':
            o.append('<circle cx="%g" cy="%g" r="%g" %s/>' % (pr[1], Y(pr[2]), pr[3], com))
        elif pr[0] == 'arc':
            cx, cy, r, a1, a2 = pr[1:6]
            if a2 < a1: a2 += 360.0
            x1, y1 = cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))
            x2, y2 = cx + r * math.cos(math.radians(a2)), cy + r * math.sin(math.radians(a2))
            o.append('<path d="M %g %g A %g %g 0 %d 0 %g %g" %s/>'
                     % (x1, Y(y1), r, r, 1 if (a2 - a1) > 180 else 0, x2, Y(y2), com))
        elif pr[0] == 'fill':
            pts = ' '.join('%g,%g' % (q[0], Y(q[1])) for q in pr[1])
            o.append('<polygon points="%s" fill="%s" stroke="none"/>' % (pts, col))
        elif pr[0] == 'text':
            _, x, y, s, hh, anc, rot, _, bold = pr
            tr = ' transform="rotate(%g %g %g)"' % (-rot, x, Y(y)) if rot else ''
            o.append('<text x="%g" y="%g" font-family="Helvetica,Arial" font-size="%g" '
                     'text-anchor="%s" fill="%s"%s%s>%s</text>'
                     % (x, Y(y), hh, anc, col, ' font-weight="bold"' if bold else '', tr,
                        s.replace('&', '&amp;').replace('<', '&lt;')))
    o.append('</svg>')
    open(path, 'w', encoding='utf-8').write('\n'.join(o))


# ------------------------------------------------------------------ PDF
def scrivi_pdf(fogli, path, titolo='Disegno'):
    MM = 72.0 / 25.4
    pagine = []
    for f in fogli:
        c = ['1 J 1 j']
        cur = None
        for pr in f.p:
            st = STILI[pr[-1] if pr[0] != 'text' else pr[7]]
            key = (st[0], st[1], st[2])
            if pr[0] == 'text':
                _, x, y, s, hh, anc, rot, _, bold = pr
                wtxt = larghezza_testo(s, hh, bold)
                ox = {'start': 0.0, 'middle': -wtxt / 2.0, 'end': -wtxt}[anc]
                a = math.radians(rot); ca, sa = math.cos(a), math.sin(a)
                px, py = x + ox * ca, y + ox * sa
                c.append('BT /%s %g Tf %.3f %.3f %.3f rg %.4f %.4f %.4f %.4f %.3f %.3f Tm (%s) Tj ET'
                         % ('F2' if bold else 'F1', hh * MM, st[0][0], st[0][1], st[0][2],
                            ca, sa, -sa, ca, px * MM, py * MM,
                            s.replace('\\', r'\\').replace('(', r'\(').replace(')', r'\)')))
                cur = None
                continue
            if key != cur:
                c.append('%.3f %.3f %.3f RG %g w' % (st[0][0], st[0][1], st[0][2], st[1] * MM))
                c.append('[%s] 0 d' % ' '.join('%g' % (v * MM) for v in st[2]) if st[2] else '[] 0 d')
                cur = key
            if pr[0] == 'line':
                c.append('%.3f %.3f m %.3f %.3f l S'
                         % (pr[1] * MM, pr[2] * MM, pr[3] * MM, pr[4] * MM))
            elif pr[0] in ('arc', 'circle'):
                if pr[0] == 'circle': cx, cy, r, a1, a2 = pr[1], pr[2], pr[3], 0.0, 360.0
                else: cx, cy, r, a1, a2 = pr[1:6]
                segs = _arco_bezier(cx, cy, r, a1, a2)
                c.append('%.3f %.3f m' % (segs[0][0][0] * MM, segs[0][0][1] * MM))
                for p0, c0, c1, p3 in segs:
                    c.append('%.3f %.3f %.3f %.3f %.3f %.3f c'
                             % (c0[0]*MM, c0[1]*MM, c1[0]*MM, c1[1]*MM, p3[0]*MM, p3[1]*MM))
                c.append('S')
            elif pr[0] == 'fill':
                pts = pr[1]
                c.append('%.3f %.3f %.3f rg' % st[0])
                c.append('%.3f %.3f m' % (pts[0][0] * MM, pts[0][1] * MM))
                for q in pts[1:]: c.append('%.3f %.3f l' % (q[0] * MM, q[1] * MM))
                c.append('h f')
                cur = None
        pagine.append((f, zlib.compress(_cp1252('\n'.join(c)))))

    objs = []
    def add(body): objs.append(body); return len(objs)
    font1 = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>')
    font2 = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>')
    n_pag = len(pagine)
    kids, pageobjs = [], []
    for f, data in pagine:
        cid = add(b'<< /Length %d /Filter /FlateDecode >>\nstream\n' % len(data) + data + b'\nendstream')
        pid = add(None)                                          # placeholder
        pageobjs.append((pid, cid, f)); kids.append(pid)
    pages_id = add(None)
    for pid, cid, f in pageobjs:
        objs[pid - 1] = (b'<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] '
                         b'/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>'
                         % (pages_id, f.w * MM, f.h * MM, font1, font2, cid))
    objs[pages_id - 1] = (b'<< /Type /Pages /Count %d /Kids [%s] >>'
                          % (n_pag, b' '.join(b'%d 0 R' % k for k in kids)))
    cat = add(b'<< /Type /Catalog /Pages %d 0 R >>' % pages_id)
    info = add(_cp1252('<< /Title (%s) /Producer (core.drafting) >>' % re.sub(r'([\\()])', r'\\\1', titolo)))

    buf = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offs = []
    for i, body in enumerate(objs):
        offs.append(len(buf))
        buf += b'%d 0 obj\n' % (i + 1) + body + b'\nendobj\n'
    xref = len(buf)
    buf += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1)
    for o in offs: buf += b'%010d 00000 n \n' % o
    buf += (b'trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n'
            % (len(objs) + 1, cat, info, xref))
    open(path, 'wb').write(bytes(buf))


# ------------------------------------------------------------------ DXF
def scrivi_dxf(fogli, path, gap=20.0):
    """Scrive i fogli in un unico modelspace, affiancati lungo X con un margine.

    Senza l'affiancamento i fogli finirebbero sovrapposti, avendo tutti
    coordinate 0..larghezza.
    """
    o = []
    w = lambda c, v: o.extend(('%d' % c, v if isinstance(v, str) else '%.6f' % v))
    layers = sorted({(s[3], s[4]) for s in STILI.values()})
    o += ['0', 'SECTION', '2', 'TABLES', '0', 'TABLE', '2', 'LAYER', '70', '%d' % len(layers)]
    for name, col in layers:
        o += ['0', 'LAYER', '2', name, '70', '0', '62', '%d' % col, '6', 'CONTINUOUS']
    o += ['0', 'ENDTAB', '0', 'ENDSEC', '0', 'SECTION', '2', 'ENTITIES']
    ox = 0.0
    for f in fogli:
        for pr in f.p:
            st = STILI[pr[-1] if pr[0] != 'text' else pr[7]]
            lay = st[3]
            if pr[0] == 'line':
                o += ['0', 'LINE', '8', lay]
                w(10, pr[1] + ox); w(20, pr[2]); w(11, pr[3] + ox); w(21, pr[4])
            elif pr[0] == 'circle':
                o += ['0', 'CIRCLE', '8', lay]; w(10, pr[1] + ox); w(20, pr[2]); w(40, pr[3])
            elif pr[0] == 'arc':
                o += ['0', 'ARC', '8', lay]
                w(10, pr[1] + ox); w(20, pr[2]); w(40, pr[3]); w(50, pr[4]); w(51, pr[5])
            elif pr[0] == 'fill':
                pts = pr[1]
                for a, b in zip(pts, pts[1:] + [pts[0]]):
                    o += ['0', 'LINE', '8', lay]
                    w(10, a[0] + ox); w(20, a[1]); w(11, b[0] + ox); w(21, b[1])
            elif pr[0] == 'text':
                _, x, y, s, hh, anc, rot, stn, bold = pr
                o += ['0', 'TEXT', '8', lay]
                w(10, x + ox); w(20, y); w(40, hh); o += ['1', s]
                w(50, rot); w(72, {'start': 0, 'middle': 1, 'end': 2}[anc])
                w(11, x + ox); w(21, y)
        ox += f.w + gap
    o += ['0', 'ENDSEC', '0', 'EOF']
    # in DXF il diametro si scrive col codice di controllo AutoCAD %%c
    o = [t.replace(u'\u00d8', '%%c').replace(u'\u00b0', '%%d') for t in o]
    open(path, 'w', encoding='utf-8').write('\n'.join(o) + '\n')
