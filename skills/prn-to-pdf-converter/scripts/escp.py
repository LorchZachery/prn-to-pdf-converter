"""Epson ESC/P reader: the text and dot graphics that dot matrix and older inkjet printers take."""
import struct

import symbols
import ttf
from page import Image, Page, Path, Text, rect_segs
from rasterops import BLACK

COLORS = {0: BLACK, 1: (230, 0, 230), 2: (0, 190, 200), 3: (120, 0, 200), 4: (230, 200, 0), 5: (230, 0, 0), 6: (0, 160, 0)}
# ESC * modes: dots per inch across, dots down, dots per inch down
MODES = {0: (60, 8, 72), 1: (120, 8, 72), 2: (120, 8, 72), 3: (240, 8, 72), 4: (80, 8, 72), 5: (72, 8, 72), 6: (90, 8, 72), 7: (144, 8, 72),
         32: (60, 24, 180), 33: (120, 24, 180), 38: (90, 24, 180), 39: (180, 24, 180), 40: (360, 24, 180), 64: (60, 48, 360), 65: (120, 48, 360),
         70: (90, 48, 360), 71: (180, 48, 360), 72: (360, 48, 360), 73: (360, 48, 360)}
# commands with a fixed number of argument bytes that don't change the picture
SKIP = {"8": 0, "9": 0, "U": 1, "s": 1, "<": 0, "x": 1, "k": 1, "a": 1, "%": 1, ":": 3, "#": 0, "=": 0, ">": 0, "I": 1, "m": 1, "q": 1, "i": 1,
        "O": 0, "N": 1, "c": 2, "f": 2, "e": 2, "T": 0, "/": 1, "b": 0, "6": 0, "7": 0, "~": 1}
CODEPAGE = {0: (0, "U"), 1: (10, "U"), 2: (12, "U"), 3: (12, "U"), 7: (11, "U"), 8: (11, "U"), 4: (12, "U"), 10: (17, "U"), 16: (9, "R"), 14: (3, "R")}
INTL = {0: (0, "U"), 1: (1, "F"), 2: (1, "G"), 3: (1, "E"), 5: (0, "S"), 6: (0, "I"), 7: (2, "S"), 8: (0, "K")}


class Reader:
    def __init__(self, doc):
        self.doc = doc
        self.pages = []
        self.page = None
        self.kinds = set()
        self.fontnames = {"dot matrix lettering"}
        self.warned = set()
        self.paper = (595.28, 841.89) if doc.default_paper == 26 else (612.0, 792.0)
        self.reset()

    def reset(self):
        self.x, self.y = 0.0, 0.0       # points from the left and top of the printable area
        self.cpi = 10.0
        self.cond = self.wide = self.wideline = self.high = False
        self.bold = self.dbl = self.ital = self.under = False
        self.super = 0
        self.ls = 12.0
        self.length = self.paper[1]
        self.lm = 0.0
        self.rm = None
        self.extra = 0.0
        self.unit = 72.0 / 60
        self.vunit = 72.0 / 360
        self.tabs = None
        self.vtabs = []
        self.pitch_pt = None
        self.color = BLACK
        self.set8 = (10, "U")
        self.alt = {"K": 0, "L": 1, "Y": 2, "Z": 3}
        self.gmode = False
        self.top = 0.0
        self.tables = {}
        self.prop = False
        self.serif = False

    def need(self):
        if self.page is None:
            self.page = Page(self.paper[0], self.length)
            self.page.source = "ESC/P"
        return self.page

    OX, OY = 18.0, 11.0

    def eject(self, force=False):
        if self.page is not None or force:
            self.need()
            self.pages.append(self.page)
        self.page = None
        self.y = self.top

    def feed(self, d):
        self.y += d
        if self.y >= self.length - 0.5:
            keep = self.y - self.length
            self.eject()
            self.y = max(0.0, min(keep, self.length - 12)) if keep > 0.5 else self.top

    def adv(self):
        c = self.cpi
        if self.cond:
            c = {10.0: 17.14, 12.0: 20.0}.get(c, c)
        w = 72.0 / c + self.extra
        return w * 2 if self.wide or self.wideline else w

    def text(self, b):
        tab = symbols.table(self.set8)
        fam = "serif" if self.prop else "mono"
        f = ttf.resident(fam, self.bold or self.dbl, self.ital)
        x0, y = self.x, self.y
        items = []
        ht = 7.2 / 0.6 * (2 if self.high else 1)
        if self.super:
            ht *= 0.66
        sx = None
        for c in b:
            u = tab(c)
            if not f.has(u):
                v = symbols.fallback(u, f)
                if v is None:
                    self.doc.missing(c)
                    v = 32
                u = v
            if self.prop:
                w = f.adv(u) * 10.5 * (2 if self.wide or self.wideline else 1) + self.extra
                sx = 10.5 * (2 if self.wide or self.wideline else 1)
            else:
                w = self.adv()
                sx = (w - self.extra) / 0.6
            lim = self.rm if self.rm is not None else self.paper[0] - 2 * self.OX + 40
            if self.x + w > lim + 0.1:
                self.put(f, sx, ht, items)
                items = []
                self.x = self.lm
                self.feed(self.ls)
                y = self.y
            items.append((u, self.x, y))
            self.x += w
        self.put(f, sx, ht, items)
        if self.under and self.x > x0:
            self.need().add(Path(rect_segs(self.OX + x0, self.OY + y + 1.4, self.OX + self.x, self.OY + y + 2.1), fill=self.color))

    def put(self, f, sx, ht, items):
        while items and items[-1][0] == 32:
            items.pop()
        if not items:
            return
        dy = -4 if self.super == 1 else 1.5 if self.super == 2 else 0
        self.need().add(Text(f, (sx, 0.0, 0.0, -ht), [(u, self.OX + x, self.OY + y + dy) for u, x, y in items], self.color))

    def columns(self, d, mode):
        dpi, rows, vdpi = MODES.get(mode, (120, 8, 72))
        nb = rows // 8
        n = len(d) // nb
        if n:
            st = (n + 7) // 8
            pad = st * 8 - n
            out = []
            cols = [d[k::nb] for k in range(nb)]
            for k in range(nb):
                c = cols[k][:n]
                for bit in range(8):
                    m = 128 >> bit
                    t = bytes(49 if v & m else 48 for v in range(256))
                    out.append((int(c.translate(t), 2) << pad).to_bytes(st, "big"))
            if any(any(r) for r in out):
                h = rows * 72.0 / vdpi
                w = n * 72.0 / dpi
                self.kinds.add("picture")
                # the top dot sits about 8/72 inch above the text baseline
                self.need().add(Image((w, 0, 0, h, self.OX + self.x, self.OY + self.y - 7.0), n, rows, "mask", b"".join(out), self.color))
        self.x += n * 72.0 / dpi

    def raster(self, c, v, h, m, w, d):
        st = (w + 7) // 8
        rows = [d[i * st:(i + 1) * st].ljust(st, b"\0") for i in range(m)]
        dh, dv = 3600.0 / (h or 10), 3600.0 / (v or 10)
        if any(any(r) for r in rows):
            self.kinds.add("picture")
            self.need().add(Image((w * 72.0 / dh, 0, 0, m * 72.0 / dv, self.OX + self.x, self.OY + self.y - 7.0), w, m, "mask", b"".join(rows), self.color))
        self.x += w * 72.0 / dh

    def run(self, d, p=0, end=None):
        end = len(d) if end is None else end
        while p < end:
            c = d[p]
            if c >= 32:
                q = p
                while q < end and d[q] >= 32:
                    q += 1
                self.text(d[p:q])
                p = q
                continue
            p += 1
            if c == 13:
                self.x = self.lm
            elif c == 10:
                self.x = self.lm
                self.wideline = False
                self.feed(self.ls)
            elif c == 12:
                self.x = self.lm
                self.wideline = False
                self.eject(True)
            elif c == 11:
                nxt = [v for v in self.vtabs if v > self.y + 0.1]
                self.x = self.lm
                self.feed(nxt[0] - self.y if nxt else self.ls)
            elif c == 9:
                w = 72.0 / self.cpi
                if self.tabs:
                    nxt = [t * w for t in self.tabs if t * w > self.x + 0.1]
                    if nxt:
                        self.x = nxt[0]
                else:
                    self.x = (int(self.x / (8 * w) + 1e-6) + 1) * 8 * w
            elif c == 8:
                self.x = max(self.lm, self.x - self.adv())
            elif c == 14:
                self.wideline = True
            elif c == 20:
                self.wideline = False
            elif c == 15:
                self.cond = True
            elif c == 18:
                self.cond = False
            elif c == 27:
                p = self.escape(d, p, end)
            elif c == 28:
                if d[p:p + 1] == b"3" and p + 1 < end:   # NEC: line spacing in 1/360 inch
                    self.ls = d[p + 1] * 72.0 / 360
                p += 2
        return p

    def escape(self, d, p, end):
        if p >= end:
            return end
        c = chr(d[p])
        p += 1

        def a(i=0):
            return d[p + i] if p + i < end else 0
        if c == "@":
            page, y = self.page, self.y
            self.reset()
            self.page, self.y = page, y
            return p
        if c == "(":
            t = chr(a())
            n = a(1) | a(2) << 8
            b = d[p + 3:p + 3 + n]
            self.paren(t, b)
            return p + 3 + n
        if c == ".":
            m = a()
            v, h, rows, w = a(1), a(2), a(3), a(4) | a(5) << 8
            p += 6
            st = (w + 7) // 8
            need = st * rows
            if m == 0:
                self.raster(m, v, h, rows, w, d[p:p + need])
                return p + need
            if m == 1:
                out = bytearray()
                while len(out) < need and p < end:
                    k = d[p]
                    p += 1
                    if k < 128:
                        out += d[p:p + k + 1]
                        p += k + 1
                    elif k > 128:
                        out += d[p:p + 1] * (257 - k)
                        p += 1
                self.raster(m, v, h, rows, w, bytes(out))
                return p
            self.warn("a picture in an inkjet-only mode was skipped")
            return p
        if c in "KLYZ":
            n = a() | a(1) << 8
            self.columns(d[p + 2:p + 2 + n], self.alt[c])
            return p + 2 + n
        if c == "*":
            m, n = a(), a(1) | a(2) << 8
            k = n * (MODES.get(m, (0, 8, 0))[1] // 8)
            self.columns(d[p + 3:p + 3 + k], m)
            return p + 3 + k
        if c == "^":
            n = a(1) | a(2) << 8
            return p + 3 + 2 * n
        if c == "?":
            if chr(a()) in self.alt:
                self.alt[chr(a())] = a(1)
            return p + 2
        if c in "DB":
            q = d.find(b"\0", p, end)
            q = min(p + 32, end) if q < 0 else q
            if c == "D":
                self.tabs = list(d[p:q])
            else:
                self.vtabs = [v * self.ls for v in d[p:q]]
            return q + 1
        if c == "&":  # letters the file designs itself
            n1, n2 = a(1), a(2)
            q = p + 3
            for _ in range(max(0, n2 - n1 + 1)):
                if q + 3 > end:
                    break
                q += 3 + 3 * d[q + 1]
            self.warn("letter shapes made by the file itself are shown in a normal font")
            return q
        n = a()
        on = n in (1, 49)
        if c == "0":
            self.ls = 9.0
            return p
        if c == "1":
            self.ls = 7.0
            return p
        if c == "2":
            self.ls = 12.0
            return p
        if c == "M":
            self.cpi = 12.0
            return p
        if c == "P":
            self.cpi = 10.0
            return p
        if c == "g":
            self.cpi = 15.0
            return p
        if c == "E" or c == "G":
            setattr(self, "bold" if c == "E" else "dbl", True)
            return p
        if c == "F" or c == "H":
            setattr(self, "bold" if c == "F" else "dbl", False)
            return p
        if c in "45":
            self.ital = c == "4"
            return p
        if c == "\x0e":
            self.wideline = True
            return p
        if c == "\x0f":
            self.cond = True
            return p
        if c == "\n":
            self.feed(-self.ls)
            return p
        if c == "T":
            self.super = 0
            return p
        if c == "S":
            self.super = 1 if n in (0, 48) else 2
        elif c == "A":
            self.ls = n * 72.0 / 60 if self.is24() else float(n)
        elif c == "3":
            self.ls = n * 72.0 / 180 if self.is24() else n * 72.0 / 216
        elif c == "+":
            self.ls = n * 72.0 / 360
        elif c == "J":
            self.feed(n * 72.0 / 180 if self.is24() else n * 72.0 / 216)
        elif c == "j":
            self.y = max(0.0, self.y - n * 72.0 / 216)
        elif c == "C":
            if n == 0:
                self.set_length(a(1) * 72.0)
                return p + 2
            self.set_length(n * self.ls)
        elif c == "W":
            self.wide = on
        elif c == "w":
            self.high = on
        elif c == "-":
            self.under = on
        elif c == "p":
            self.prop = on
        elif c == "l":
            self.lm = n * 72.0 / self.cpi
            self.x = max(self.x, self.lm)
        elif c == "Q":
            self.rm = n * 72.0 / self.cpi if n else None
        elif c == " ":
            self.extra = n * 72.0 / (180 if self.is24() else 120)
        elif c == "R":
            if n in INTL and n and self.set8[0] == 10:
                self.warn("the file asks for a national character set; a few symbols such as # and [ may differ")
        elif c == "t":
            self.set8 = self.tables.get(n % 48, (10, "U"))
        elif c == "r":
            self.color = COLORS.get(n % 48, BLACK)
        elif c == "!":
            self.cpi = 12.0 if n & 1 else 10.0
            self.prop = bool(n & 2)
            self.cond, self.bold, self.dbl, self.wide = bool(n & 4), bool(n & 8), bool(n & 16), bool(n & 32)
            self.ital, self.under = bool(n & 64), bool(n & 128)
        elif c == "$":
            self.x = self.lm + (n | a(1) << 8) * self.unit
            return p + 2
        elif c == "\\":
            v = n | a(1) << 8
            v = v - 65536 if v > 32767 else v
            self.x += v * 72.0 / (180 if self.is24() else 120)
            return p + 2
        elif c == "X":
            v = (a(1) | a(2) << 8) / 2.0
            if n > 1:
                self.cpi = 360.0 / n
            if v:
                self.warn("scaled lettering is shown at normal size")
            return p + 3
        elif c in SKIP:
            return p + SKIP[c]
        else:
            return p
        return p + 1

    def is24(self):
        return self.doc.escp24

    def set_length(self, v):
        if v >= 36:
            self.length = v
            if self.page is not None and not self.page.ops:
                self.page.h = v

    def paren(self, t, b):
        if t == "U" and b:
            self.unit = self.vunit = b[0] * 72.0 / 3600
        elif t in "Vv" and len(b) >= 2:
            v = struct.unpack_from("<h" if t == "v" else "<H", b)[0] * self.vunit
            if t == "v":
                self.feed(v)
            else:
                self.y = self.top + v
        elif t == "C" and len(b) >= 2:
            self.set_length(struct.unpack_from("<H", b)[0] * self.vunit)
        elif t == "c" and len(b) >= 4:
            self.top = struct.unpack_from("<H", b)[0] * self.vunit
            self.y = max(self.y, self.top)
        elif t == "t" and len(b) >= 3:
            self.tables[b[0] % 48] = CODEPAGE.get(b[1], (10, "U"))
        elif t == "-" and len(b) >= 3:
            self.under = bool(b[2])
        elif t == "^":
            self.text(b)

    def warn(self, s):
        if s not in self.warned:
            self.warned.add(s)
            self.doc.note(s)


def read(data, doc, start=0, end=None):
    r = Reader(doc)
    r.run(data, start, end)
    r.eject()
    r.pages = [p for i, p in enumerate(r.pages) if p.ops or i < len(r.pages) - 1]
    return r

