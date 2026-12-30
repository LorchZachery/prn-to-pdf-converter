"""PCL 5 reader (also PCL 3 raster jobs and HP RTL plotter files): text, downloaded fonts, pictures, boxes and HP-GL/2."""
import math
import re
import struct

import hpgl
import symbols
import ttf
from page import IDENT, Image, Page, Path, Pattern, Text, apply, map_segs, mul, rect_segs
from pclxl import draw_source, gt_tables, segments
from rasterops import BLACK, WHITE, expand, invert, paint_ops, palette_rgb, unpack_row

PAPER = {1: ("Executive", 522, 756), 2: ("Letter", 612, 792), 3: ("Legal", 612, 1008), 6: ("Ledger", 792, 1224), 7: ("Tabloid extra", 864, 1296),
         15: ("Statement", 396, 612), 17: ("16K", 552.7, 757), 19: ("16K", 552.7, 757), 24: ("A6", 297.64, 419.53), 25: ("A5", 419.53, 595.28),
         26: ("A4", 595.28, 841.89), 27: ("A3", 841.89, 1190.55), 45: ("JIS B5", 515.91, 728.5), 46: ("JIS B4", 728.5, 1031.8),
         71: ("Postcard", 283.46, 419.53), 72: ("Double postcard", 419.53, 566.93), 80: ("Monarch", 279, 540), 81: ("Com10", 297, 684),
         90: ("DL", 311.81, 623.62), 91: ("C5", 459.21, 649.13), 92: ("C6", 322.8, 458.9), 99: ("B5 envelope", 498.9, 708.66),
         100: ("B5", 498.9, 708.66)}
PAPER_NAMES = {"letter": 2, "legal": 3, "a4": 26, "a3": 27, "a5": 25, "a6": 24, "executive": 1, "ledger": 6, "11x17": 6, "tabloid": 6,
               "com10": 81, "dl": 90, "c5": 91, "monarch": 80, "jisb5": 45, "jisb4": 46}
_CMD = re.compile(rb"[\x20\r\n]*([-+]?\d*\.?\d*)[\x20\r\n]*([\x40-\x5e\x60-\x7e])")
_MORE = re.compile(rb"\d*[vwVWym]")  # some inkjet drivers go on after a closing capital letter
_SHADE = ((2, .02), (10, .1), (20, .18), (35, .3), (55, .5), (80, .7), (99, .92), (1e9, 1.0))
DEFAULT_FONT = dict(sym=(8, "U"), sp=0, pitch=10.0, ht=12.0, style=0, wt=0, face=3, soft=None, symset=False)


def shade(p):
    for lim, v in _SHADE:
        if p <= lim:
            return v
    return 1.0


def _hatch_rows(n):
    rows = []
    for y in range(16):
        v = 0
        for x in range(16):
            on = {1: y in (7, 8), 2: x in (7, 8), 3: (x + y) % 16 in (0, 1), 4: (x - y) % 16 in (0, 1),
                  5: y in (7, 8) or x in (7, 8), 6: (x + y) % 16 in (0, 1) or (x - y) % 16 in (0, 1)}[n]
            v = v << 1 | (1 if on else 0)
        rows.append(struct.pack(">H", v))
    return rows


def resolve(f):
    """Font request -> (kind, font, code table, width scale, height in points, HMI in points or None)."""
    if f["soft"] is not None:
        s = f["soft"]
        if s.kind == "bitmap":
            hmi = None if s.sp else s.pitch
            return "soft", s, None, 1.0, s.ht, hmi
        ht = f["ht"]
        hmi = None
        if not s.sp:
            hmi = 72.0 / (f["pitch"] or 10.0)
            ht = hmi / (s.adv(32) or s.adv(65) or 0.6)
        return "soft", s, None, 1.0, ht, hmi
    fam, _n = symbols.family_of(f["face"])
    if not f["sp"]:
        fam = "mono"
    if f["sym"] in ((19, "M"), (579, "L"), (5, "M")):
        fam = "serif" if f["sp"] else "mono"
    font = ttf.resident(fam, f["wt"] >= 2, bool(f["style"] & 1))
    tab = symbols.table(f["sym"])
    sx = 1.0
    hmi = None
    ht = f["ht"]
    if fam == "mono" and (not f["sp"] or (f["face"] & 0xFFF) in (3, 6)):
        if f["face"] & 0xFFF in (0,) or f["face"] == 0:
            hmi = 72.0 / (f["pitch"] or 10.0)
            sx = hmi / (0.6 * ht) if ht else 1.0
        elif not f["sp"]:
            hmi = 72.0 / (f["pitch"] or 10.0)
            ht = hmi / 0.6
    elif (f["style"] >> 2) & 7 in (1, 2):
        sx = 0.8
    return "res", font, tab, sx, ht, hmi


def parse_select(b, f=None):
    """Apply '\\x1b(8U\\x1b(s1p12v0s0b4148T' to a font request."""
    f = dict(f or DEFAULT_FONT)
    for m in re.finditer(rb"\x1b?([()])(s?)((?:[-+]?\d*\.?\d*[A-Za-z@])+)", b):
        for v, c in re.findall(rb"([-+]?\d*\.?\d*)([A-Za-z@])", m.group(3)):
            x = float(v) if v not in (b"", b"+", b"-", b".") else 0.0
            c = c.decode().upper()
            if m.group(2):
                k = {"P": "sp", "H": "pitch", "V": "ht", "S": "style", "B": "wt", "T": "face"}.get(c)
                if k:
                    f[k] = x if k in ("pitch", "ht") else int(x)
            elif c not in "X@":
                f["sym"] = (int(x), c)
    return f


def select_from_string(b):
    """PCL font choice inside PCL XL -> (kind, font, table)."""
    r = resolve(parse_select(b))
    return r[0], r[1], r[2]


class Reader:
    def __init__(self, doc, plot=False, box=False):
        self.doc = doc
        self.pages = []
        self.page = None
        self.warned = set()
        self.skipped = {}
        self.soft = {}
        self.macros = {}
        self.userpat = {}
        self.plot = hpgl.Gl(doc, True) if plot else None
        self.gl = self.plot or hpgl.Gl(doc, False)
        if not plot:
            self.gl.on_page = self.formfeed
            self.gl.pcl_pattern = self.gl_pattern
        self.embedded = False
        self.box = box         # the text has box-drawing bytes but no character set: read it as PC-8
        self.fontnames = set()
        self.depth = 0
        self.overlay = None
        self.paper = doc.default_paper or 2
        self.kinds = set()
        self.reset(True)

    def note(self, s):
        if s not in self.warned:
            self.warned.add(s)
            self.doc.note(s)

    # ---------------------------------------------------------------------------- state
    def reset(self, first=False):
        self.flush_raster()
        if not first:
            self.eject()
            self.paper = self.doc.default_paper or 2
        self.custom = None
        self.orient = self.doc.default_orient
        self.unit = 72.0 / 300
        self.vmi = 12.0
        self.top = 36.0
        self.textlen = None
        self.lm = 0.0
        self.rm = None
        self.x, self.y = 0.0, 0.0
        self.dir = 0
        self.off = (0.0, 0.0)
        d = dict(DEFAULT_FONT)
        if self.box:
            d["sym"] = (10, "U")
        self.fonts = [d, dict(d)]
        self.cur = 0
        self.hmi_set = None
        self.cache = [None, None]
        self.lineterm = 0
        self.wrap = False
        self.skip = True
        self.pat = self.pgid = 0
        self.gid = 0
        self.area = [0.0, 0.0]
        self.stx = self.ptx = True
        self.rop = 252
        self.fid = 0
        self.ccode = 0
        self.mid = 0
        self.stack = []
        self.under = None
        self.res = 75.0
        self.pres = 3
        self.ras = None
        self.mode = 0
        self.rw = self.rh = None
        self.dest = [None, None]
        self.planes = 1
        self.pal = [WHITE, BLACK]
        self.cid = None
        self.crd = None
        self.prim = [0, 0, 0]
        self.fg = BLACK
        self.palstack = []
        self.pals = {}
        self.palid = self.palctl = 0
        self.temp_ids = set()
        self.tabbed = False
        self.autorot = None
        self.pf = [None, None]
        self.pfa = None
        self.ps = [None, None]
        self.gl_fresh = True
        self.utf8 = 0
        self.patref = (0.0, 0.0)
        self.home()

    def size(self):
        """Page size in points, turned the way it is read."""
        w, h = self.custom or PAPER.get(self.paper, PAPER[2])[1:]
        return (h, w) if self.orient in (1, 3) else (w, h)

    def logical(self):
        """Logical page: left edge, width, height in points."""
        w, h = self.size()
        land = self.orient in (1, 3)
        a4 = self.paper in (26, 27, 25, 24)
        o = (14.16 if a4 else 14.4) if land else (17.04 if a4 else 18.0)
        return o, w - 2 * o, h

    def dims(self):
        """Width and height as seen in the current print direction."""
        _o, w, h = self.logical()
        return (h, w) if self.dir in (90, 270) else (w, h)

    def matrix(self):
        """Cursor coordinates (points, current print direction) -> page points."""
        if self.plot:
            return self.plot.sheet_matrix()
        o, w, h = self.logical()
        d = {0: IDENT, 90: (0, -1, 1, 0, 0, h), 180: (-1, 0, 0, -1, w, h), 270: (0, 1, -1, 0, w, 0)}[self.dir]
        return mul(d, (1, 0, 0, 1, o + self.off[0], self.off[1]))

    def home(self):
        self.x = self.lm
        self.y = self.top + 0.75 * self.vmi

    def bottom(self):
        if self.textlen is not None:
            return self.top + self.textlen
        return self.dims()[1] - 36.0

    def need(self):
        if self.page is None:
            if self.plot:
                self.plot.need_page()
                return self.plot.page
            w, h = self.size()
            self.page = Page(w, h)
            self.page.source = "PCL 5"
            if self.overlay is not None and self.depth == 0 and self.overlay in self.macros:
                self.run_macro(self.overlay, True)
        return self.page

    def eject(self, force=False):
        self.flush_raster()
        if self.embedded:
            return
        if self.plot:
            self.plot.eject()
            return
        self.gl.flush()
        if self.page is None and not force:
            return
        self.need()
        self.gl.page = None
        self.pages.append(self.page)
        self.page = None

    def formfeed(self):
        self.eject(True)
        self.y = self.top + 0.75 * self.vmi

    # ---------------------------------------------------------------------------- text
    def font(self):
        c = self.cache[self.cur]
        if c is None:
            f = self.fonts[self.cur]
            if f["soft"] is None:
                m = self.match_soft(f)
                if m:
                    f = dict(f, soft=m)
            c = self.cache[self.cur] = resolve(f)
            if c[0] == "res":
                self.fontnames.add(symbols.family_of(f["face"])[1])
                if not getattr(c[2], "known", True):
                    self.note("the character set %d%s isn't known, so accented letters and symbols may be wrong" % f["sym"])
        return c

    def match_soft(self, f):
        """A downloaded font chosen by its description instead of its number."""
        best = None
        for s in self.soft.values():
            if s.face != f["face"] or s.sp != f["sp"] or s.sym != f["sym"]:
                continue
            if s.kind == "bitmap" and f["sp"] and abs(s.ht - f["ht"]) > 0.6:
                continue
            score = (s.style == f["style"]) + (s.wt == f["wt"])
            if best is None or score > best[0]:
                best = (score, s)
        return best[1] if best else None

    def hmi(self):
        if self.hmi_set is not None:
            return self.hmi_set
        _k, f, _t, sx, ht, hmi = self.font()
        if hmi is not None:
            return hmi
        if f.kind == "bitmap":
            return f.pitch or f.adv(32) * 72.0 / f.dpi or 7.2
        return f.adv(32) * ht * sx or 0.28 * ht

    def text(self, b):
        if b[:4] == b"@PJL":   # job commands left inside the page data
            i = b.find(b"\n")
            b = b"" if i < 0 else b[i + 1:]
        if not b:
            return
        if self.utf8 and max(b) > 127:
            codes = [ord(c) for c in bytes(b).decode("utf-8", "replace")] if self.utf8 in (1008, 83) else self.two_byte(b)
        else:
            codes = b
        self.show(codes)

    def two_byte(self, b):
        out, i = [], 0
        while i < len(b):
            if b[i] > 0x80 and i + 1 < len(b):
                out.append(b[i] << 8 | b[i + 1])
                i += 2
            else:
                out.append(b[i])
                i += 1
        return out

    def color(self):
        """What text, boxes and one-color pictures are painted with."""
        if self.pat == 1:
            return WHITE
        if self.pat == 0:
            return self.fg
        return self.pattern(self.pat, self.pgid)

    def set_pattern(self, n):
        self.pat, self.pgid = n, self.gid   # the id counts at the moment the pattern is chosen

    def see_through(self, c):
        """Shading is dots on a clear sheet: what lies under it still shows."""
        return "and" if self.ptx and isinstance(c, tuple) and c not in (WHITE, BLACK) and c != self.fg else None

    def pattern(self, kind, gid, col=None):
        col = self.fg if col is None else col
        if kind == 2:
            v = shade(gid) if gid else 1.0
            return tuple(int(round(255 - (255 - c) * v)) for c in col)
        m = self.matrix()
        k = 72.0 / 300
        if kind == 3 and 1 <= gid <= 6:
            return Pattern(16, 16, _hatch_rows(int(gid)), mul((k, 0, 0, k) + self.patref, m), col)
        if kind == 4 and gid in self.userpat:
            w, h, rows, dpi, rgb = self.userpat[gid]
            q = 72.0 / dpi
            return Pattern(w, h, rows, mul((q, 0, 0, q) + self.patref, m), col, rgb)
        return col

    def gl_pattern(self, ft, i, col):
        return self.pattern(3 if ft == 21 else 4, i, col)

    def show(self, codes, raw=False):
        if self.ras:
            self.flush_raster()
        kind, f, tab, sx, ht, fixed = self.font()
        space = self.hmi()
        if f.kind == "bitmap":
            q = 72.0 / f.dpi
            G = (q, 0.0, 0.0, -q)
        else:
            G = (ht * sx, 0.0, 0.0, -ht)
        items, x0 = [], self.x
        m = self.matrix()
        n = len(codes)
        i = 0
        while i < n:
            c = codes[i]
            i += 1
            if c < 33 and not raw and not (c == 32 and kind == "soft" and f.has(32)):
                if c == 32:
                    w = space
                    if self.under is None and kind == "res":
                        items.append((32, self.x, self.y))
                    self.x += w
                    continue
                if c in (8, 9, 10, 12, 13, 14, 15):
                    self.emit(f, G, items, m, x0)
                    items = []
                    if self.control(c):
                        self.show(codes[i:])
                        return
                    m = self.matrix()
                    x0 = self.x
                    continue
                if c == 0 or (kind == "res" and not (tab and tab.graphics)) or (kind == "soft" and not f.has(c)):
                    continue
            if kind == "res":
                u = tab(c)
                if not f.has(u):
                    v = symbols.fallback(u, f)
                    if v is None:
                        if c not in (0, 0x1A):
                            self.doc.missing(c)
                        u = 32
                    else:
                        u = v
                w = fixed if fixed is not None else f.adv(u) * ht * sx
                if self.hmi_set is not None and fixed is not None:
                    w = self.hmi_set
                key = u
            else:
                key = c
                if not f.has(c):
                    self.x += space
                    continue
                w = fixed if fixed is not None else f.adv(c) * G[0]
                if self.hmi_set is not None and fixed is not None:
                    w = self.hmi_set
                f.used[c] = f.used.get(c, 0) + 1
            if self.wrap and self.x + w > self.right() + 0.01:
                self.emit(f, G, items, m, x0)
                items = []
                self.x = x0 = self.lm
                self.linefeed()
                m = self.matrix()
            items.append((key, self.x, self.y))
            self.lastw = w
            self.x += w
        self.emit(f, G, items, m, x0)

    def right(self):
        return self.rm if self.rm is not None else self.dims()[0]

    def emit(self, f, G, items, m, x0):
        while items and f.kind == "outline" and not hasattr(f, "unicode") and items[-1][0] == 32:
            items.pop()
        if not items:
            return
        self.need()
        M = mul(tuple(G) + (0.0, 0.0), m[:4] + (0.0, 0.0))[:4]
        pos = [(k,) + apply(m, x, y) for k, x, y in items]
        for c, how in paint_ops(self.rop, 0, self.color()):
            self.need().add(Text(f, M, pos, c, None, how or self.see_through(c)))

    def underline(self, keep=True):
        """Draw the underline from where it was switched on (or last drawn) to the cursor."""
        if self.under is None:
            return
        n, x0 = self.under
        if self.x > x0 + 0.01:
            for i in range(2 if n & 1 else 1):
                y = self.y + 1.2 + i * 1.7
                self.box_fill(x0, y, self.x, y + 0.72, self.color())
        self.under = (n, self.x) if keep else None

    def linefeed(self, k=1.0):
        self.underline()
        self.y += self.vmi * k
        if self.skip and not self.plot and self.y > self.bottom() + 0.01 and self.vmi > 0:
            self.eject(True)
            self.y = self.top + 0.75 * self.vmi

    def control(self, c):
        """Returns True when the font may have changed."""
        lt = self.lineterm
        if c in (10, 12, 13):
            self.underline()
        if c == 13:
            self.x = self.lm
            if lt in (1, 3):
                self.linefeed()
        elif c == 10:
            if lt in (2, 3):
                self.x = self.lm
            self.linefeed()
        elif c == 12:
            if lt in (2, 3):
                self.x = self.lm
            self.formfeed()
        elif c == 8:
            self.x = max(self.lm, self.x - getattr(self, "lastw", self.hmi()))
        elif c == 9:
            t = 8 * self.hmi()
            if t > 0:
                self.x = self.lm + (math.floor((self.x - self.lm) / t + 1e-6) + 1) * t
        elif c == 14:
            self.cur = 1
            self.hmi_set = None
            return True
        elif c == 15:
            self.cur = 0
            self.hmi_set = None
            return True
        if self.under is not None:
            self.under = (self.under[0], min(self.under[1], self.x))
        return False

    # ---------------------------------------------------------------------------- boxes
    def box_fill(self, x0, y0, x1, y1, col):
        segs = map_segs(rect_segs(x0, y0, x1, y1), self.matrix())
        for c, how in paint_ops(self.rop, 0, col):
            self.need().add(Path(segs, fill=c, rop=how or self.see_through(col)))

    def rectangle(self, p):
        w, h = self.area
        if w <= 0 or h <= 0:
            return
        if p == 0:
            col = self.fg
        elif p == 1:
            col = WHITE
        elif p in (2, 3, 4):
            col = self.pattern(p, self.gid)
        else:
            col = self.color()
        if not self.ptx and isinstance(col, Pattern) and not col.rgb:
            from rasterops import opaque
            col = opaque(col)
        self.box_fill(self.x, self.y, self.x + w, self.y + h, col)

    # ---------------------------------------------------------------------------- raster
    def raster_row(self, b, last=True):
        """One plane or row of picture data."""
        r = self.ras
        if r is None:
            self.start_raster(self.implicit)
            r = self.ras
        k = r["plane"]
        while len(r["seed"]) <= k:
            r["seed"].append(b"")
        m = self.mode
        try:
            if m == 5:
                self.adaptive(b)
                return
            row = unpack_row(m, b, r["seed"][k])
        except ValueError:
            self.note("a picture uses a compression method this reader doesn't know (%d)" % m)
            row = b""
        w = r["bytes"]
        if w is not None:
            row = row[:w].ljust(w, b"\0")
        r["seed"][k] = row
        if len(r["cur"]) <= k:
            r["cur"].append(row)
        if last:
            r["rows"].append(r["cur"])
            r["cur"] = []
            r["plane"] = 0
        else:
            r["plane"] += 1

    implicit = 0

    def adaptive(self, b):
        r, p = self.ras, 0
        w = r["bytes"]
        seed = r["seed"][0]
        while p + 3 <= len(b):
            c = b[p]
            n = b[p + 1] << 8 | b[p + 2]
            p += 3
            if c in (4, 5):
                for _ in range(min(n, 20000)):
                    if c == 4:
                        seed = bytes(w or len(seed))
                    r["rows"].append([seed])
            elif c in (0, 1, 2, 3):
                seed = unpack_row(c, b[p:p + n], seed)
                if w is not None:
                    seed = seed[:w].ljust(w, b"\0")
                r["rows"].append([seed])
                p += n
            else:
                break
        r["seed"][0] = seed

    def start_raster(self, at):
        self.flush_raster()
        pix = self.cid[1] in (1, 3) if self.cid else False
        by = None
        if self.rw:
            if pix:
                bits = self.cid[2] if self.cid[1] == 1 else sum(self.cid[3:6])
                by = (self.rw * bits + 7) // 8
            else:
                by = (self.rw + 7) // 8
        self.ras = dict(x=self.x if at & 1 else self.lm, y=self.y, rows=[], cur=[], seed=[b""], plane=0, bytes=by, scaled=bool(at & 2), pix=pix)
        if self.crd:
            self.ras["bytes"] = None

    def flush_raster(self):
        r = getattr(self, "ras", None)
        self.ras = None
        if not r or not r["rows"]:
            return
        rows = r["rows"]
        while rows and not any(any(p) for p in rows[-1]) and len(rows) > 1 and not self.rh:
            rows.pop()   # trailing blank rows only add size
            r["blank"] = r.get("blank", 0) + 1
        h = len(rows)
        if self.rh and h > self.rh:
            rows = rows[:self.rh]
            h = len(rows)
        kind, data, w = self.raster_data(rows, r)
        if not w:
            self.advance(h + r.get("blank", 0), r)
            return
        k = 72.0 / self.res
        dw, dh = w * k, h * k
        if self.crd:
            dw, dh = w * 72.0 / self.crd["x"], h * 72.0 / self.crd["y"]
        if r["scaled"] and (self.dest[0] or self.dest[1]):
            sw = self.dest[0] / float(self.rw or w) if self.dest[0] else None
            sh = self.dest[1] / float(self.rh or h) if self.dest[1] else None
            dw, dh = w * (sw or sh), h * (sh or sw)
        m = self.matrix()
        land = self.orient in (1, 3) and self.pres == 3 and not self.plot
        if land:  # rows run across the sheet of paper, which is turned here
            unit = (0.0, dw, -dh, 0.0, r["x"], r["y"])
        else:
            unit = (dw, 0.0, 0.0, dh, r["x"], r["y"])
        page = self.need()
        M = mul(unit, m)
        lines = h * self.crd["lines"] if self.crd else h
        self.kinds.add("picture")
        if kind == "bits":
            t = self.color()
            draw_source(page, M, w, lines, "bits", data, self.rop, t, self.stx, None)
        else:
            draw_source(page, M, w, lines, kind, data, self.rop, self.color(), self.stx, None)
        self.advance(h + r.get("blank", 0), r, dh / h)

    def advance(self, n, r, per=None):
        per = per if per is not None else (72.0 / self.crd["y"] if self.crd else 72.0 / self.res)
        if self.orient in (1, 3) and self.pres == 3 and not self.plot:
            self.x = r["x"] - n * per
        else:
            self.y = r["y"] + n * per

    def raster_data(self, rows, r):
        """-> (kind, bytes, width). 'bits' has 1 = white."""
        if self.crd:
            return self.crd_data(rows)
        n = max(len(p) for row in rows for p in row) if rows else 0
        if r["pix"]:
            cs, pem, bpi = self.cid[:3]
            if pem == 1:
                w = self.rw or n * 8 // bpi
                pal = self.pal
                return "rgb", b"".join(palette_rgb(expand(row[0].ljust(n, b"\0"), bpi, w), pal) for row in rows), w
            b1 = self.cid[3] or 8
            w = self.rw or n * 8 // (3 * b1)
            k = 255 // ((1 << b1) - 1) if b1 < 8 else 1
            tab = bytes(min(255, v * k) for v in range(256))
            out = b"".join(expand(row[0].ljust((3 * w * b1 + 7) // 8, b"\0"), b1, 3 * w) for row in rows).translate(tab)
            if cs == 1:
                out = invert(out)
            elif cs == 3:
                out = ycc(out)
            elif cs not in (0, 2):
                self.note("a picture uses a Lab color space; its colors are approximate")
            return "rgb", out, w
        np = max(len(row) for row in rows)
        w = self.rw or n * 8
        if not w:
            return "bits", b"", 0
        if np == 1 and self.planes == 1 and (self.cid is None or len(self.pal) <= 2):
            st = (w + 7) // 8
            data = b"".join(row[0][:st].ljust(st, b"\0") for row in rows)
            if self.pal[:2] in ([WHITE, BLACK], [BLACK, WHITE]):
                if self.pal[0] == BLACK:
                    return "bits", data, w
                return "bits", invert(data), w
        st = (w + 7) // 8
        out = []
        for row in rows:
            idx = 0
            for i, p in enumerate(row):
                e = expand(p[:st].ljust(st, b"\0"), 1, w)
                idx |= int.from_bytes(e, "big") << i
            out.append(palette_rgb((idx).to_bytes(w + 1, "big")[1:], self.pal))
        return "rgb", b"".join(out), w

    def crd_data(self, rows):
        """Inkjet planes set up by Configure Raster Data: K, CMY, KCMY or CMYK light inks, one or more bits deep."""
        c = self.crd
        flat = [xr for xr, sub, bits in c["comps"] for _ in range(sub * bits)]
        w = max((len(p) * 8 * c["x"] // max(1, xr) for row in rows for p, xr in zip(row, flat)), default=0)
        if self.rw:
            w = min(w, self.rw) if w else self.rw
        if not w:
            return "bits", b"", 0
        if len(c["comps"]) == 1 and c["comps"][0][1:] == (1, 1):
            st = (w + 7) // 8
            return "bits", invert(b"".join((row[0] if row else b"")[:st].ljust(st, b"\0") for row in rows)), w
        out = []
        names = {1: "K", 3: "CMY", 4: "KCMY"}.get(len(c["comps"]), "KCMYcm")
        for row in rows:
            ink = {}
            i = 0
            for comp, (xr, sub, bits) in zip(names, c["comps"]):
                x = max(1, c["x"] // max(1, xr))
                ww = -(-w // x)
                nb = (ww + 7) // 8
                top = (1 << bits) - 1
                tab = bytes(min(255, q * 255 // top) for q in range(256))
                ink[comp] = []
                for _s in range(sub):
                    v = 0
                    for b in range(bits):
                        p = row[i] if i < len(row) else b""
                        i += 1
                        v |= int.from_bytes(expand(p[:nb].ljust(nb, b"\0"), 1, ww), "big") << b
                    e = v.to_bytes(ww + 1, "big")[1:].translate(tab)
                    if x > 1:
                        wide = bytearray(ww * x)
                        for q in range(x):
                            wide[q::x] = e
                        e = bytes(wide[:w])
                    ink[comp].append(e.ljust(w, b"\0"))
            for line in range(c["lines"]):
                px = bytearray(3 * w)
                k = ink.get("K")
                k = k[line * len(k) // c["lines"]] if k else None
                for j, comp in enumerate("CMY"):
                    e = ink.get(comp)
                    e = e[line * len(e) // c["lines"]] if e else bytes(w)
                    if k is not None and any(k):
                        e = bytes(map(max, e, k))
                    px[j::3] = invert(e)
                out.append(bytes(px))
        return "rgb", b"".join(out), w

    def set_simple(self, n):
        self.cid = None
        self.crd = None
        self.planes = abs(n) if n else 1
        if n in (0, 1):
            self.pal = [WHITE, BLACK]
        elif n == 3:
            self.pal = [tuple(255 if i >> b & 1 else 0 for b in range(3)) for i in range(8)]
        elif n == -3:
            self.pal = [tuple(0 if i >> b & 1 else 255 for b in range(3)) for i in range(8)]
        elif n == -4:
            self.pal = [BLACK if i & 1 else tuple(0 if i >> (b + 1) & 1 else 255 for b in range(3)) for i in range(16)]
        self.fg = BLACK

    def set_cid(self, b):
        if len(b) < 6:
            return
        self.crd = None
        self.cid = tuple(b[:6])
        cs, pem, bpi = self.cid[:3]
        n = 1 << min(bpi or 1, 8)
        self.planes = bpi if pem == 0 else 3 if pem == 2 else 1
        if pem == 2:
            n = 8
        if n == 2:
            self.pal = [WHITE, BLACK]
        else:
            base = [tuple((255 if i >> k & 1 else 0) if cs != 1 else (0 if i >> k & 1 else 255) for k in range(3)) for i in range(8)]
            self.pal = (base + [BLACK] * 256)[:max(n, 8)]

    # ---------------------------------------------------------------------------- downloads
    def load_font(self, b):
        if len(b) < 27:
            return
        fmt = b[2]
        dsz = struct.unpack_from(">H", b, 0)[0]
        sp = b[13]
        sym = struct.unpack_from(">H", b, 14)[0]
        pitch, ht = struct.unpack_from(">HH", b, 16)
        if fmt in (15, 16):
            segs = segments(b, dsz if dsz >= 72 else 72) if fmt == 16 else segments15(b, dsz)
            f = ttf.SoftOutlineFont("font %d" % self.fid, gt_tables(segs.get(b"GT", b"")))
            f.pitch, f.ht = 7.2, 12.0
        elif fmt in (10, 11):
            self.note("the file brings its own Intellifont outlines, which can't be drawn; a similar font is used")
            self.soft.pop(self.fid, None)
            return
        else:
            dpi = struct.unpack_from(">H", b, 64)[0] if fmt == 20 and len(b) >= 68 else 300
            f = ttf.SoftBitmapFont("font %d" % self.fid, dpi)
            ext_p, ext_h = (b[40], b[41]) if len(b) > 41 and dsz >= 42 else (0, 0)
            f.pitch = (pitch / 4.0 + ext_p / 1024.0) * 72.0 / f.dpi
            f.ht = (ht / 4.0 + ext_h / 1024.0) * 72.0 / f.dpi
            f.baseline = struct.unpack_from(">H", b, 6)[0]
        f.sp = 1 if sp else 0
        f.sym = symbols.split_id(sym)
        f.symset = sym
        f.style = b[23] | (b[4] << 8)
        f.wt = struct.unpack_from(">b", b, 24)[0]
        f.face = b[25] | (b[26] << 8)
        f.orient = b[12]
        self.soft[self.fid] = f
        self.doc.softfonts.append(f)
        self.cache = [None, None]

    def load_char(self, b):
        f = self.soft.get(self.fid)
        if f is None or len(b) < 4:
            return
        if b[1]:  # continuation of the previous block
            part = getattr(self, "cpart", None)
            if part:
                self.cpart = part + b[2:]
                self.finish_char(f, self.cpart)
            return
        self.cpart = b
        self.finish_char(f, b)

    def finish_char(self, f, b):
        try:
            if b[0] == 4 and f.kind == "bitmap":
                cls = b[3]
                left, top, w, h, dx = struct.unpack_from(">hhHHh", b, 6)
                st = (w + 7) // 8
                d = b[16:]
                if w > 20000 or h > 20000:
                    return
                if cls == 2:
                    rows, p = [], 0
                    while len(rows) < h and p < len(d):
                        rep = d[p]
                        p += 1
                        v = 0
                        n = 0
                        on = 0
                        while n < w and p < len(d):
                            run = d[p]
                            p += 1
                            v = v << run | ((1 << run) - 1 if on else 0)
                            n += run
                            on ^= 1
                        v = v << (st * 8 - n) if n <= st * 8 else v >> (n - st * 8)
                        rows += [v.to_bytes(st, "big")] * (rep + 1)
                    rows = rows[:h]
                else:
                    rows = [d[i * st:(i + 1) * st] for i in range(h)]
                rows = [r.ljust(st, b"\0") for r in rows] + [bytes(st)] * (h - len(rows))
                f.add(self.ccode, w, h, left, top, dx / 4.0, rows)
            elif b[0] == 15 and f.kind == "outline":
                p = 2 + b[2]
                n, gid = struct.unpack_from(">HH", b, p)
                f.add(self.ccode, gid, b[p + 4:p + max(4, n)])
            elif b[0] == 10:
                pass
        except struct.error:
            self.doc.damaged("a downloaded letter shape is cut short")

    def load_pattern(self, b):
        if len(b) < 8:
            return
        fmt = b[0]
        h, w = struct.unpack_from(">HH", b, 4)
        p, dpi = 8, 300
        if fmt == 20 and len(b) >= 12:
            dpi, p = struct.unpack_from(">H", b, 8)[0] or 300, 12
        if not w or not h or w * h > 4000000:
            return
        if fmt == 1:
            bpp = b[2] or 1
            st = (w * bpp + 7) // 8
            rows = [palette_rgb(expand(b[p + i * st:p + (i + 1) * st].ljust(st, b"\0"), bpp, w), self.pal) for i in range(h)]
            self.userpat[self.gid] = (w, h, rows, dpi, True)
            return
        st = (w + 7) // 8
        rows = [b[p + i * st:p + (i + 1) * st].ljust(st, b"\0") for i in range(h)]
        self.userpat[self.gid] = (w, h, rows, dpi, False)

    # ---------------------------------------------------------------------------- HP-GL/2
    def enter_gl(self, how, d, p, end):
        self.flush_raster()
        g = self.gl
        self.kinds.add("drawing")
        if not self.plot:
            o, w, h = self.logical()
            if self.dir in (90, 270):
                w, h = h, w
            fw = self.pf[0] or w
            fh = self.pf[1] or (self.bottom() - self.top)
            ax, ay = self.pfa or (0.0, self.top)
            pw, ph = self.ps[0] or fw, self.ps[1] or fh
            sx, sy = fw / pw, fh / ph
            W, H = pw / hpgl.PU, ph / hpgl.PU
            base = mul((hpgl.PU * sx, 0, 0, -hpgl.PU * sy, ax, ay + fh), self.matrix())
            if self.gl_fresh or g.frame[2:] != (W, H):
                g.set_frame(W, H, base)
                self.gl_fresh = False
            g.base = base
            g.clip = [(map_segs(rect_segs(ax, ay, ax + fw, ay + fh), self.matrix()), False)]
            g.page = self.need() if g.page is None else g.page
            g.fg = self.fg
            if self.cid or self.planes > 1:
                g.palette = list(self.pal)
            if how == 1:
                m = invmat(g.base)
                g.pos = apply(m, *apply(self.matrix(), self.x, self.y))
        else:
            if how == 1:
                g.pos = apply(invmat(g.out()), *apply(self.matrix(), self.x, self.y))
        before = len(g.page.ops) if g.page else 0
        q = g.run_bytes(d, p, end)
        g.flush()
        if not self.plot:
            if g.page is not None and len(g.page.ops) == before and before == 0 and not self.embedded:
                self.page = None   # setup commands alone don't make a page
            if self.page is None:
                g.page = None
        return q

    def leave_gl(self, how):
        if how == 1:
            g = self.gl
            pos = apply(g.out(), *g.pos)
            self.x, self.y = apply(invmat(self.matrix()), *pos)

    # ---------------------------------------------------------------------------- macros
    def run_macro(self, mid, call):
        b = self.macros.get(mid)
        if b is None or self.depth > 3:
            return
        keep = ("fonts", "cur", "hmi_set", "vmi", "lm", "rm", "top", "textlen", "x", "y", "dir", "pat", "pgid", "gid", "area", "stx", "ptx", "rop",
                "unit", "lineterm", "wrap", "fid", "res", "pres", "cid", "pal", "planes", "fg", "mode", "under")
        save = {k: (list(getattr(self, k)) if isinstance(getattr(self, k), list) else getattr(self, k)) for k in keep}
        save["fonts"] = [dict(f) for f in self.fonts]
        self.depth += 1
        self.run(b, 0, len(b))
        self.depth -= 1
        if call:
            self.flush_raster()
            for k, v in save.items():
                setattr(self, k, v)
            self.cache = [None, None]

    # ---------------------------------------------------------------------------- the stream
    def embed(self, page, b):
        """PCL 5 inside a PCL XL page."""
        self.embedded = True
        self.page = page
        self.run(b, 0, len(b))
        self.flush_raster()
        self.gl.flush()
        self.page = None
        self.gl.page = None

    def run(self, d, p=0, end=None):
        """-> position after the job (at a Universal Exit or the end)."""
        end = len(d) if end is None else end
        rec = None
        while p < end:
            if d[p] != 27:
                q = d.find(b"\x1b", p, end)
                q = end if q < 0 else q
                if rec is None:
                    self.text(d[p:q])
                p = q
                continue
            p += 1
            if p >= end:
                break
            c = d[p]
            if 0x30 <= c <= 0x7E:  # two-character command
                p += 1
                if rec is None:
                    self.short(chr(c), d, p)
                    if c == 0x59:  # display functions: show control codes until ESC Z
                        q = d.find(b"\x1bZ", p, end)
                        q = end if q < 0 else q
                        self.show([v for v in d[p:q] if v != 13] if q > p else [], False)
                        p = min(end, q + 2)
                continue
            if not 0x21 <= c <= 0x2F:
                continue
            pre = chr(c)
            p += 1
            if d[p - 1:p + 7] == b"%-12345X":
                self.flush_raster()
                return p - 2
            grp = ""
            if p < end and 0x60 <= d[p] <= 0x7E:
                grp = chr(d[p])
                p += 1
            start = p - 2 - len(grp)
            while p < end:
                m = _CMD.match(d, p, min(end, p + 80))
                if not m:
                    self.odd = getattr(self, "odd", 0) + 1
                    break
                p = m.end()
                v, ch = m.group(1), chr(m.group(2)[0])
                final = ch <= "^"
                up = ch.upper()
                data = None
                if (up == "W" and pre + grp != "&k") or (pre + grp == "*b" and up == "V") or (pre + grp == "&p" and up == "X"):
                    try:
                        n = int(float(v or 0))
                    except ValueError:
                        n = 0
                    data = d[p:p + n] if n > 0 else b""
                    if n > 0 and p + n > end:
                        self.doc.damaged("the file ends in the middle of a data block")
                    p = min(end, p + max(n, 0))
                if rec is not None:
                    if pre + grp == "&f" and up == "X" and v in (b"1", b"+1", b"1.0"):
                        self.macros[self.mid] = bytes(d[rec:start])
                        rec = None
                    if final:
                        break
                    continue
                if pre + grp == "&f" and up == "X" and v in (b"0", b"", b"+0"):
                    rec = p
                    if final:
                        break
                    continue
                if pre == "%" and not grp and up in "AB":
                    k = int(float(v or 0))
                    if up == "B":
                        p = self.enter_gl(k, d, p, end)
                        break
                    self.leave_gl(k)
                    break
                self.do(pre + grp, v, up, data)
                if final and not (pre + grp == "*b" and up in "YVWM" and _MORE.match(d, p, min(end, p + 8))):
                    break
        self.flush_raster()
        return p

    def short(self, c, d, p):
        if c == "E":
            if self.depth == 0:
                self.reset()
                self.gl_fresh = True
        elif c == "9":
            self.lm, self.rm = 0.0, None
        elif c == "=":
            self.linefeed(0.5)
        elif c not in "YZ":
            self.skipped["ESC " + c] = self.skipped.get("ESC " + c, 0) + 1

    def do(self, g, v, c, data):
        s = v.decode("latin-1")
        try:
            n = float(s) if s not in ("", "+", "-", ".") else 0.0
        except ValueError:
            n = 0.0
        rel = s[:1] in ("+", "-")
        k = g + c
        if self.ras and k not in ("*bW", "*bV", "*bM", "*bY", "*rB", "*rC", "*vA", "*vB", "*vC", "*vI"):
            self.flush_raster()
        f = _DO.get(k)
        if f:
            f(self, n, rel, data)
        elif g in ("(", ")"):
            if c in "X@":
                self.pick(0 if g == "(" else 1, c, int(n))
            else:
                self.setf(0 if g == "(" else 1, "sym", (int(n), c))
        elif g in ("(s", ")s"):
            if c == "W":
                (self.load_char if g == "(s" else self.load_font)(data)
            else:
                key = {"P": "sp", "H": "pitch", "V": "ht", "S": "style", "B": "wt", "T": "face"}.get(c)
                if key:
                    self.setf(0 if g == "(s" else 1, key, n if key in ("pitch", "ht") else int(n))
        else:
            self.skipped[k] = self.skipped.get(k, 0) + 1

    def setf(self, which, key, v):
        f = self.fonts[which]
        f[key] = v
        f["soft"] = None
        if key == "sym":
            f["symset"] = True
        self.cache[which] = None
        if which == self.cur:
            self.hmi_set = None

    def pick(self, which, c, n):
        f = self.fonts[which]
        if c == "@":
            if n == 3 or n == 2:
                self.fonts[which] = dict(DEFAULT_FONT)
            self.cache[which] = None
            return
        s = self.soft.get(n)
        if s is not None:
            f["soft"] = s
            f.update(sp=s.sp, style=s.style, wt=s.wt, face=s.face, sym=s.sym)
            if s.kind == "bitmap":
                f["ht"] = s.ht
        self.cache[which] = None
        if which == self.cur:
            self.hmi_set = None

    # ---- single commands
    def move_x(self, v, rel):
        if self.under is not None and (v < 0 if rel else v < self.x):
            self.underline()
        self.x = max(0.0, self.x + v if rel else v) if not self.plot else (self.x + v if rel else v)
        if self.under is not None:
            self.under = (self.under[0], min(self.under[1], self.x))

    def move_y(self, v, rel):
        self.underline()
        self.y = self.y + v if rel else v + self.top
        if self.plot and not rel:
            self.y = v

    def paper_size(self, n):
        n = int(n)
        if n == 101:
            return
        if n not in PAPER:
            self.note("paper size code %d is unknown; the size stayed as it was" % n)
            return
        self.eject()
        self.paper = n
        self.custom = None
        self.page_changed()

    def orientation(self, n):
        if int(n) in (0, 1, 2, 3) and int(n) != self.orient:
            self.eject()
            self.orient = int(n)
            self.page_changed()

    def page_changed(self):
        self.top, self.lm, self.rm, self.textlen, self.dir = 36.0, 0.0, None, None, 0
        self.gl_fresh = True
        self.pf, self.pfa, self.ps = [None, None], None, [None, None]
        self.home()

    def page_length(self, n):
        if n <= 0 or self.vmi <= 0:
            return
        h = n * self.vmi
        best = min(PAPER.items(), key=lambda kv: abs((kv[1][1] if self.orient in (1, 3) else kv[1][2]) - h))
        if abs((best[1][1] if self.orient in (1, 3) else best[1][2]) - h) < 1:
            self.paper_size(best[0])

    def print_dir(self, n):
        n = int(n) % 360
        if n not in (0, 90, 180, 270):
            return
        p = apply(self.matrix(), self.x, self.y)
        self.dir = n
        self.x, self.y = apply(invmat(self.matrix()), *p)

    def macro(self, n):
        n = int(n)
        if n in (2, 3):
            self.run_macro(self.mid, n == 3)
        elif n == 4:
            self.overlay = self.mid
        elif n == 5:
            self.overlay = None
        elif n == 6:
            self.macros = {}
        elif n == 8:
            self.macros.pop(self.mid, None)

    def raster_offset(self, n):
        if self.ras is None:
            self.start_raster(self.implicit)
        r = self.ras
        k = max(0, min(int(n), 30000))
        w = r["bytes"] or max([len(p) for row in r["rows"][-1:] for p in row] + [0])
        if not r["rows"]:
            per = 72.0 / (self.crd["y"] if self.crd else self.res)
            if self.orient in (1, 3) and self.pres == 3 and not self.plot:
                r["x"] -= k * per
            else:
                r["y"] += k * per
        else:
            if k > 200:   # start a new picture instead of storing a tall blank
                at = r["x"]
                self.flush_raster()
                self.x, keep = at, self.x
                self.start_raster(1)
                self.x = keep
                self.ras["scaled"], self.ras["bytes"] = r["scaled"], r["bytes"]
                self.raster_offset(k)
                return
            for _ in range(k):
                r["rows"].append([bytes(w)])
        r["seed"] = [b""] * max(1, len(r["seed"]))
        if r["bytes"]:
            r["seed"] = [bytes(r["bytes"])] * len(r["seed"])

    def config_raster(self, b):
        if len(b) < 2:
            return
        fmt, n = b[0], b[1]
        if fmt != 2 or len(b) < 2 + 6 * n:
            self.note("this inkjet picture layout (format %d) isn't supported" % fmt)
            return
        comp = [struct.unpack_from(">HHH", b, 2 + 6 * i) for i in range(n)]
        low = min([y for _x, y, _l in comp if y] or [300])
        # a row covers one line at the lowest resolution; finer inks send several lines in it
        comps = [(x, max(1, y // low), max(1, (lv - 1).bit_length())) for x, y, lv in comp]
        self.crd = dict(comps=comps, x=max(c[0] for c in comps) or 300, y=low, lines=max(c[1] for c in comps))
        self.planes = sum(sub * bits for _x, sub, bits in comps)


def ycc(b):
    out = bytearray(len(b))
    for i in range(0, len(b) - 2, 3):
        y, cb, cr = b[i], b[i + 1] - 128, b[i + 2] - 128
        out[i] = max(0, min(255, int(y + 1.402 * cr)))
        out[i + 1] = max(0, min(255, int(y - 0.344 * cb - 0.714 * cr)))
        out[i + 2] = max(0, min(255, int(y + 1.772 * cb)))
    return bytes(out)


def segments15(b, dsz):
    """Format 15 fonts store 2-byte segment sizes."""
    out = {}
    p = max(dsz, 72)
    while p + 4 <= len(b):
        tag, n = b[p:p + 2], struct.unpack_from(">H", b, p + 2)[0]
        p += 4
        if tag == b"\xff\xff":
            break
        out[tag] = b[p:p + n]
        p += n
    return out


def invmat(m):
    a, b, c, d, e, f = m
    k = a * d - b * c or 1e-9
    return (d / k, -b / k, -c / k, a / k, (c * f - d * e) / k, (b * e - a * f) / k)


def _a(name, conv=lambda v: v):
    def f(s, n, rel, data):
        setattr(s, name, conv(n))
    return f


def _vmi(s, n):
    if n >= 0:
        s.vmi = n


def _set_vmi(s, v):
    fresh = abs(s.y - (s.top + 0.75 * s.vmi)) < 1e-6 and s.x == s.lm and s.page is None
    s.vmi = v
    if fresh:
        s.y = s.top + 0.75 * v


def _top(s, n):
    fresh = s.page is None and s.x == s.lm
    s.top = n * s.vmi
    s.textlen = None
    if fresh:
        s.y = s.top + 0.75 * s.vmi


def _hmi(s, v):
    s.hmi_set = v


def _pitch(s, n):
    p = {0: 10.0, 2: 16.67, 4: 12.0}.get(int(n))
    if p:
        s.setf(0, "pitch", p)
        s.setf(1, "pitch", p)


def _pushpop(s, n):
    if int(n) == 0:
        if len(s.stack) < 20:
            s.stack.append(apply(s.matrix(), s.x, s.y))
    elif s.stack:
        s.x, s.y = apply(invmat(s.matrix()), *s.stack.pop())


def _transparent(s, data):
    s.show(data, True)


def _fontctl(s, n):
    n = int(n)
    if n == 0:
        s.soft = {}
    elif n == 2:
        s.soft.pop(s.fid, None)
    s.cache = [None, None]


def _endraster(s, n, rel, data):
    s.flush_raster()
    s.implicit = 0


def _set_index(s, n):
    i = int(n)
    if s.cid and 0 <= i < 256:
        while len(s.pal) <= i:
            s.pal.append(BLACK)
        bits = [b or 8 for b in s.cid[3:6]]
        v = [max(0.0, min(255.0, 255.0 * p / ((1 << b) - 1))) for p, b in zip(s.prim, bits)]
        if s.cid[0] == 1:
            v = [255 - x for x in v]
        s.pal[i] = tuple(int(round(x)) for x in v)
        if s.cid[0] == 3:
            s.pal[i] = tuple(ycc(bytes(s.pal[i])))
    s.prim = [0, 0, 0]


def _foreground(s, n):
    s.fg = s.pal[int(n) % len(s.pal)] if s.pal else BLACK


def _prim(i):
    def f(s, n, rel, data):
        s.prim[i] = n
    return f


def _palette_pick(s, n):
    s.pals[s.palid] = (list(s.pal), s.cid, s.planes)
    if n in s.pals:
        s.palid = n
        s.pal, s.cid, s.planes = s.pals[n]
        s.pal = list(s.pal)


def _palette_ctl(s, n):
    if n == 6:
        s.pals[s.palctl] = (list(s.pal), s.cid, s.planes)
    elif n == 2 and s.palctl != s.palid:
        s.pals.pop(s.palctl, None)
    elif n in (0, 1):
        s.pals = {}


def _palette(s, n):
    if int(n) == 0:
        s.palstack.append((list(s.pal), s.cid, s.planes, s.fg))
    elif s.palstack:
        s.pal, s.cid, s.planes, s.fg = s.palstack.pop()


def _unit(s, n):
    if 96 <= n <= 7200:
        s.unit = 72.0 / n


def _under(s, n, rel, data):
    s.under = (int(n), s.x)


def _under_off(s, n, rel, data):
    s.underline(False)


def _patctl(s, n):
    if int(n) == 0:
        s.userpat = {}
    elif int(n) == 2:
        s.userpat.pop(s.gid, None)


def _parse(s, n):
    s.utf8 = int(n) if int(n) in (21, 31, 38, 83, 1008) else 0


def _res(s, n):
    if n > 0:
        s.res = n


def _area(i, k):
    def f(s, n, rel, data):
        s.area[i] = n * (s.unit if k is None else k)
    return f


def _nop(s, n, rel, data):
    pass


def _col(s, n, rel):
    s.move_x(n * s.hmi(), rel)


def _row(s, n, rel):
    if rel:
        s.y += n * s.vmi
    else:
        s.y = s.top + n * s.vmi + 0.75 * s.vmi


def _margin_l(s, n):
    s.lm = n * s.hmi()
    if s.x < s.lm:
        s.x = s.lm


def _margin_r(s, n):
    s.rm = (n + 1) * s.hmi()


def _pfa(s, n):
    s.pfa = (s.x, s.y)
    s.gl_fresh = True


def _pf(i):
    def f(s, n, rel, data):
        s.pf[i] = n / 10.0 if n > 0 else None
        s.gl_fresh = True
        s.ps = [None, None]
    return f


def _ps(i):
    def f(s, n, rel, data):
        s.ps[i] = n * 72.0 if n > 0 else None
        s.gl_fresh = True
    return f


def _textlen(s, n):
    s.textlen = n * s.vmi if n > 0 else None


def _off(i):
    def f(s, n, rel, data):
        o = list(s.off)
        o[i] = n / 10.0
        s.off = tuple(o)
    return f


def _start(s, n):
    s.implicit = int(n)   # data that follows a cursor move goes on the same way
    s.start_raster(int(n))


def _bw(s, data):
    s.raster_row(data, True)


_DO = {
    "&lA": lambda s, n, r, d: s.paper_size(n), "&lO": lambda s, n, r, d: s.orientation(n), "&lP": lambda s, n, r, d: s.page_length(n),
    "&lE": lambda s, n, r, d: _top(s, n), "&lF": lambda s, n, r, d: _textlen(s, n), "&lL": lambda s, n, r, d: setattr(s, "skip", n != 0),
    "&lD": lambda s, n, r, d: _set_vmi(s, 72.0 / n if n else 12.0), "&lC": lambda s, n, r, d: _set_vmi(s, n * 1.5),
    "&lU": _off(0), "&lZ": _off(1), "&lH": lambda s, n, r, d: s.eject(), "&lX": lambda s, n, r, d: setattr(s.doc, "copies", max(1, int(n))),
    "&lS": _nop, "&lT": _nop, "&lG": _nop, "&lM": _nop, "&lJ": _nop, "&lW": _nop, "&lV": _nop,
    "&aL": lambda s, n, r, d: _margin_l(s, n), "&aM": lambda s, n, r, d: _margin_r(s, n),
    "&aC": lambda s, n, r, d: _col(s, n, r), "&aR": lambda s, n, r, d: _row(s, n, r), "&aH": lambda s, n, r, d: s.move_x(n / 10.0, r),
    "&aV": lambda s, n, r, d: s.move_y(n / 10.0, r), "&aP": lambda s, n, r, d: s.print_dir(n), "&aG": lambda s, n, r, d: s.eject(),
    "&aW": _nop, "&aN": _nop,
    "&kH": lambda s, n, r, d: _hmi(s, n * 0.6), "&kS": lambda s, n, r, d: _pitch(s, n), "&kG": _a("lineterm", int), "&kE": _nop, "&kF": _nop,
    "&kW": _nop, "&sC": lambda s, n, r, d: setattr(s, "wrap", n == 0), "&dD": _under, "&d@": _under_off,
    "&pX": lambda s, n, r, d: _transparent(s, d), "&pC": lambda s, n, r, d: _palette_ctl(s, int(n)), "&pI": _a("palctl", int),
    "&pS": lambda s, n, r, d: _palette_pick(s, int(n)), "&tP": lambda s, n, r, d: _parse(s, n), "&tJ": _nop,
    "&uD": lambda s, n, r, d: _unit(s, n), "&fY": _a("mid", int), "&fX": lambda s, n, r, d: s.macro(n), "&fS": lambda s, n, r, d: _pushpop(s, n),
    "&bM": _nop, "&bW": _nop, "&nW": _nop, "&cW": _nop, "&cT": _nop, "&rF": _nop, "&iW": _nop, "&uW": _nop,
    "&yA": _nop, "&yC": _nop, "&yZ": _nop, "&yP": _nop, "&yO": _nop, "&zS": _nop, "&zA": _nop,
    "*pX": lambda s, n, r, d: s.move_x(n * s.unit, r), "*pY": lambda s, n, r, d: s.move_y(n * s.unit, r),
    "*pR": lambda s, n, r, d: setattr(s, "patref", (s.x, s.y)), "*pP": lambda s, n, r, d: _palette(s, n),
    "*cA": _area(0, None), "*cB": _area(1, None), "*cH": _area(0, 0.1), "*cV": _area(1, 0.1), "*cG": _a("gid", int),
    "*cP": lambda s, n, r, d: s.rectangle(int(n)), "*cD": _a("fid", int), "*cE": _a("ccode", int), "*cF": lambda s, n, r, d: _fontctl(s, n),
    "*cK": _ps(0), "*cL": _ps(1), "*cX": _pf(0), "*cY": _pf(1), "*cT": lambda s, n, r, d: _pfa(s, n), "*cQ": lambda s, n, r, d: _patctl(s, n),
    "*cW": lambda s, n, r, d: s.load_pattern(d), "*cR": _nop, "*cS": _nop, "*cI": _nop,
    "*vN": lambda s, n, r, d: setattr(s, "stx", n == 0), "*vO": lambda s, n, r, d: setattr(s, "ptx", n == 0), "*vT": lambda s, n, r, d: s.set_pattern(int(n)),
    "*vA": _prim(0), "*vB": _prim(1), "*vC": _prim(2), "*vI": lambda s, n, r, d: _set_index(s, n), "*vS": lambda s, n, r, d: _foreground(s, n),
    "*vW": lambda s, n, r, d: s.set_cid(d),
    "*rF": _a("pres", int), "*rA": lambda s, n, r, d: _start(s, n), "*rB": _endraster, "*rC": _endraster, "*rT": _a("rh", int),
    "*rS": _a("rw", int), "*rU": lambda s, n, r, d: s.set_simple(int(n)), "*rQ": _nop, "*rL": _nop, "*rO": _nop,
    "*tR": lambda s, n, r, d: _res(s, n), "*tH": lambda s, n, r, d: s.dest.__setitem__(0, n / 10.0 or None),
    "*tV": lambda s, n, r, d: s.dest.__setitem__(1, n / 10.0 or None), "*tJ": _nop, "*tI": _nop, "*tK": _nop,
    "*bW": lambda s, n, r, d: _bw(s, d), "*bV": lambda s, n, r, d: s.raster_row(d, False), "*bM": _a("mode", int),
    "*bY": lambda s, n, r, d: s.raster_offset(n), "*bB": _nop, "*bX": _nop, "*bL": _nop, "*bS": _nop, "*bC": _nop,
    "*lO": _a("rop", lambda v: int(v) & 255), "*lR": _nop, "*gW": lambda s, n, r, d: s.config_raster(d), "*mW": _nop, "*iW": _nop, "*dW": _nop,
    "*oM": _nop, "*oQ": _nop, "*oD": _nop, "*oW": _nop, "*sI": _nop, "*sT": _nop, "*sU": _nop, "*sM": _nop, "*sX": _nop,
    "(fW": _nop, "(nW": _nop,
}


def read(data, doc, start=0, end=None, plot=False, box=False):
    r = Reader(doc, plot, box)
    p = r.run(data, start, end)
    r.eject()
    r.gl.flush()
    if plot:
        r.pages = hpgl.finish(r.plot, doc)
    return r, p


__all__ = ["read", "Reader", "Image"]
