"""HP-GL and HP-GL/2 reader: plotter files (.plt, .hpgl) and the drawings inside PCL print jobs."""
import math
import re

import symbols
import ttf
from page import IDENT, Image, Page, Path, Pattern, Text, apply, arc_segs, flatten, map_segs, mul, rect_segs, rot, scale_of
from rasterops import BLACK, WHITE, paint_ops

PU = 72.0 / 1016.0  # one plotter unit in points
PENS = [WHITE, BLACK, (255, 0, 0), (0, 160, 0), (230, 200, 0), (0, 0, 255), (230, 0, 230), (0, 190, 200)]
_NUM = re.compile(rb"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
KNOWN = set("AA AC AD AF AH AP AR AS AT BL BP BR BZ CA CC CF CI CM CO CP CR CS CT CV DC DF DI DL DP DR DS DT DU DV EA EC EP ER ES EW FI FN FP "
            "FR FS FT GC GM GP IM IN IP IR IV IW KY LA LB LM LO LT MC MG MT NP NR OA OC OD OE OF OG OH OI OK OL OO OP OS OT OW PA PB PC PD PE "
            "PG PM PP PR PS PT PU PW QL RA RF RO RP RR RT SA SB SC SD SI SL SM SP SR SS ST SV TD TL TR UC UL VA VN VS WG WU XT YT".split())
FORCED = "PA PB PC PD PE PG PM PP PR PS PT PU PW".split()


class Gl:
    """State survives between %0B blocks of one PCL page."""

    def __init__(self, doc, standalone):
        self.doc = doc
        self.alone = standalone
        self.page = None
        self.pages = []
        self.size = None       # PS in plotter units
        self.base = (PU, 0.0, 0.0, -PU, 0.0, 0.0)
        self.frame = (0.0, 0.0, 10000.0, 7500.0)
        self.palette = list(PENS) if standalone else [WHITE, BLACK]
        self.warned = set()
        self.clip = None
        self.fonts_used = set()
        self.reset()

    def note(self, s):
        if s not in self.warned:
            self.warned.add(s)
            self.doc.note(s)

    def set_frame(self, w, h, base):
        """w, h in plotter units; base maps plotter units (origin bottom left, y up) to page points."""
        self.frame = (0.0, 0.0, w, h)
        self.base = base
        self.p1, self.p2 = (0.0, 0.0), (w, h)
        self.rel_ip = None

    def reset(self):
        self.p1, self.p2 = (self.frame[0], self.frame[1]), (self.frame[2], self.frame[3])
        self.rot = 0
        self.pos = (0.0, 0.0)  # plotter units after rotation (the coordinate system IP uses)
        self.down = False
        self.pen = 0 if self.alone else 1
        self.widths = {}
        self.wrel = False
        self.lost = False
        self.defaults()

    def defaults(self):
        self.sc = None
        self.absolute = True
        self.lt = None
        self.cap, self.join, self.miter = 0, 0, 5.0
        self.fill = ("solid",)
        self.anchor = None
        self.rf = {}
        self.ul = {}
        self.iw = None
        self.poly = None
        self.polys = []
        self.term = 3
        self.dt_mode = 1
        self.dirv = (1.0, 0.0)
        self.charsize = None      # (w, h) in plotter units
        self.slant = 0.0
        self.lo = 1
        self.es = (0.0, 0.0)
        self.dv = 0
        self.td = 0
        self.dvlf = 0
        self.sm = None
        self.tr = True
        self.rop = 252
        self.wadj = 0
        self.sfont = [dict(sym=(8, "U"), sp=0, pitch=9.0, ht=11.5, post=0, wt=0, face=48), None]
        self.sfont[1] = dict(self.sfont[0])
        self.alt = 0
        self.cf = (0, None)
        self.cr = None
        self.tick = (0.5, 0.5)
        self.cr_line = None
        self.pmpos = None

    # ---------------------------------------------------------------------------- coordinates
    def user(self):
        """User units -> plotter units."""
        if not self.sc:
            return IDENT
        kind, a = self.sc
        (x1, y1), (x2, y2) = self.p1, self.p2
        if kind == 2:
            xmin, xf, ymin, yf = a[:4]
            return (xf, 0, 0, yf, x1 - xmin * xf, y1 - ymin * yf)
        xmin, xmax, ymin, ymax = a[:4]
        sx = (x2 - x1) / ((xmax - xmin) or 1.0)
        sy = (y2 - y1) / ((ymax - ymin) or 1.0)
        ox, oy = x1, y1
        if kind == 1:
            left, bottom = (a[4:6] if len(a) >= 6 else (50.0, 50.0))
            s = min(abs(sx), abs(sy))
            ex, ey = abs(x2 - x1) - s * abs(xmax - xmin), abs(y2 - y1) - s * abs(ymax - ymin)
            ox += math.copysign(ex * left / 100.0, x2 - x1)
            oy += math.copysign(ey * bottom / 100.0, y2 - y1)
            sx, sy = math.copysign(s, sx), math.copysign(s, sy)
        return (sx, 0, 0, sy, ox - xmin * sx, oy - ymin * sy)

    def pt(self, x, y):
        """User point -> plotter units."""
        return apply(self.user(), x, y)

    def out(self):
        """Plotter units -> page points, including RO rotation."""
        w, h = self.frame[2], self.frame[3]
        r = {0: IDENT, 90: (0, 1, -1, 0, w, 0), 180: (-1, 0, 0, -1, w, h), 270: (0, -1, 1, 0, 0, h)}[self.rot]
        return mul(r, self.base)

    def need_page(self):
        if self.page is None:
            self.page = Page(0, 0)
            self.page.source = "HP-GL/2" if self.alone else ""

    # ---------------------------------------------------------------------------- drawing
    def color(self):
        n = self.pen
        if self.alone and n <= 0:
            return None if n < 0 else BLACK if self.nopen() else None
        if n < len(self.palette):
            c = self.palette[n]
        else:
            c = self.palette[(n - 1) % (len(self.palette) - 1) + 1]
        return c

    def nopen(self):
        """Files that never pick a pen still mean to draw."""
        return not self.doc_has_sp

    doc_has_sp = True

    def width(self):
        w = self.widths.get(self.pen, self.widths.get(None))
        if self.wrel:
            d = math.hypot(self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]) * PU
            return d * (w if w is not None else 0.1) / 100.0
        if w is None:
            w = 0.35
        return w * 72 / 25.4 * scale_of(self.base) / PU

    def cur_clip(self):
        c = list(self.clip or [])
        if self.iw:
            m = self.out() if self.iw[1] is None else self.iw[1]
            c.append((map_segs(rect_segs(*self.iw[0]), m), False))
        if not c:
            return None
        key = repr(c) if len(c) < 3 else None
        if key is not None and getattr(self, "_ck", None) == key:
            return self._cv
        self._ck, self._cv = key, c
        return c

    LT = {1: [0, 100], 2: [50, 50], 3: [70, 30], 4: [80, 10, 0, 10], 5: [70, 10, 10, 10], 6: [50, 10, 10, 10, 10, 10],
          7: [70, 10, 0, 10, 0, 10], 8: [50, 10, 0, 10, 10, 10, 0, 10]}

    def dash(self):
        if not self.lt:
            return None
        n, ln, mode = self.lt
        if n == 0:
            return None
        pat = self.ul.get(abs(n), self.LT.get(abs(n)))
        if not pat:
            return None
        diag = math.hypot(self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]) * PU
        total = ln * 72 / 25.4 if mode else diag * ln / 100.0
        s = float(sum(pat)) or 1.0
        return ([v * total / s for v in pat], 0.0)

    def stroke(self, segs_plot, solid=False):
        """segs in plotter units."""
        col = self.color()
        if col is None or not segs_plot:
            return
        self.need_page()
        segs = map_segs(segs_plot, self.out())
        d = None if solid else self.dash()
        for c, how in paint_ops(self.rop, 0, col):
            self.page.add(Path(segs, stroke=c, width=self.width(), cap={0: 0, 1: 0, 2: 2, 3: 1, 4: 1}.get(self.cap, 0),
                               join={0: 0, 1: 0, 2: 0, 3: 2, 4: 1, 5: 2, 6: 2}.get(self.join, 0), miter=max(1.0, self.miter),
                               dash=d, clip=self.cur_clip(), rop=how))

    def fill_segs(self, segs_plot, evenodd=True):
        col = self.color()
        if not segs_plot:
            return
        self.need_page()
        kind = self.fill[0]
        out = self.out()
        segs = map_segs(segs_plot, out)
        clip = self.cur_clip()
        if col is None:
            return
        if kind in ("hatch", "cross"):
            sp, ang = self.fill[1], self.fill[2]
            lines = []
            for a in ((ang,) if kind == "hatch" else (ang, ang + 90)):
                lines += hatch(segs_plot, sp or math.hypot(self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]) / 100.0, a,
                               self.anchor or self.p1, evenodd)
            if lines:
                self.stroke([s for a, b in lines for s in (("m",) + a, ("l",) + b)], False)
            return
        if kind == "shade":
            f = self.fill[1] / 100.0
            src = tuple(int(round(255 - (255 - c) * f)) for c in col)
        elif kind == "pat":
            src = self.fill[1](col)
        elif kind == "raster":
            r = self.rf.get(self.fill[1])
            src = self.rf_pattern(r, col) if r else col
        else:
            src = col
        for c, how in paint_ops(self.rop, 0, src):
            self.page.add(Path(segs, fill=c, evenodd=evenodd, clip=clip, rop=how))

    def rf_pattern(self, r, col):
        w, h, px = r
        k = 72.0 / 300 * scale_of(self.base) / PU
        ax, ay = apply(self.out(), *(self.anchor or self.p1))
        m = (k, 0, 0, k, ax, ay)
        if max(px) <= 1 and (not self.alone or max(px) == 1 and len(set(px)) <= 2):
            rows = []
            for y in range(h):
                b = bytearray((w + 7) // 8)
                for x in range(w):
                    if px[y * w + x]:
                        b[x >> 3] |= 128 >> (x & 7)
                rows.append(bytes(b))
            return Pattern(w, h, rows, m, col)
        rows = [b"".join(bytes(self.palette[p % len(self.palette)]) for p in px[y * w:(y + 1) * w]) for y in range(h)]
        return Pattern(w, h, rows, m, rgb=True)

    def moveto(self, x, y):
        """Plotter units."""
        p0, self.pos = self.pos, (x, y)
        if self.poly is not None:
            self.poly_add(("l", x, y))
            return
        if self.down:
            self.line_to(p0, (x, y))

    def line_to(self, a, b):
        self.cont(a, ("l", b[0], b[1]))

    # Consecutive pen-down moves are joined into one path so corners and dashes come out right.
    run = None

    def cont(self, start, seg):
        if self.run is None:
            self.run = [("m",) + tuple(start)]
        elif self.runpos != tuple(start):
            self.run.append(("m",) + tuple(start))
        self.run.append(seg)
        self.runpos = tuple(seg[-2:])
        if len(self.run) > 4000:
            self.flush()

    def flush(self):
        r, self.run = self.run, None
        if not r:
            return
        # close a loop that ends where it began, so the corner is joined
        starts = [s for s in r if s[0] == "m"]
        if len(starts) == 1 and len(r) > 3 and abs(r[0][1] - r[-1][-2]) < 1e-6 and abs(r[0][2] - r[-1][-1]) < 1e-6:
            r = r + [("z",)]
        self.stroke(r)

    def symbol_mark(self):
        if self.sm:
            keep = self.lo, self.down, self.pos
            self.lo, self.down = 5, False
            self.label(self.sm)
            self.lo, self.down, self.pos = keep

    # polygon buffer
    def poly_add(self, seg):
        cur = self.poly
        k = seg[0]
        x, y = seg[-2:]
        if not cur:
            cur.append(("m",) + tuple(self.pmpos))
        cur.append((k,) + tuple(seg[1:]) + (self.down,))
        self.pmlast = (x, y)

    def pm(self, n):
        if n == 0:
            self.polys = []
            self.poly = []
            self.pmpos = self.pos
            self.poly_first = self.pos
            self.poly_down0 = self.down
        elif self.poly is not None and n in (1, 2):
            if self.poly:
                self.polys.append(self.poly)
            if n == 1:
                self.poly = []
                self.pmpos = self.pos
                self.newsub = True
            else:
                self.poly = None
                self.pos = self.poly_first
                self.down = self.poly_down0

    def poly_paths(self, edges=False):
        segs = []
        for p in self.polys:
            if not p:
                continue
            segs.append(p[0])
            for s in p[1:]:
                if edges and not s[-1]:
                    segs.append(("m",) + tuple(s[-3:-1]))
                else:
                    segs.append(tuple(s[:-1]))
            if not edges or p[-1][-1]:
                segs.append(("z",))
        return segs

    # ---------------------------------------------------------------------------- labels
    def font(self):
        s = self.sfont[self.alt]
        fam, name = symbols.family_of(s["face"])
        if s["face"] in (48, 49, 50) or (s["face"] & 0xFFF) in (48, 49, 50):
            fam = "mono" if not s["sp"] else "sans"
        elif not s["sp"]:
            fam = "mono"
        self.fonts_used.add(name if s["face"] not in (48, 49, 50) else "plotter lettering")
        return ttf.resident(fam, s["wt"] >= 2 and s["wt"] < 9999, bool(s["post"] & 1)), s

    def cell(self):
        """(x scale, y scale in plotter units per em, space width, line height)."""
        f, s = self.font()
        cap = 0.66 if f.name.startswith("prnkit-mono") else 0.69
        if self.charsize:
            kind, w, h = self.charsize
            if kind == "rel":
                w, h = w * abs(self.p2[0] - self.p1[0]) / 100.0, h * abs(self.p2[1] - self.p1[1]) / 100.0
            else:
                w, h = w * 400.0, h * 400.0
            ys = h / cap
            if not s["sp"]:
                adv = w * 1.5
                xs = adv / 0.6
            else:
                xs = w / 0.55
                adv = xs * 0.5
            lf = h * 2.0
        else:
            hpt = 120.0 / s["pitch"] if not s["sp"] and s["face"] not in (48, 49, 50) else s["ht"]
            ys = hpt * 1016 / 72.0
            if s["face"] in (48, 49, 50):
                ys *= 0.94
            if not s["sp"]:
                adv = 1016.0 / (s["pitch"] or 9.0)
                xs = adv / 0.6
            else:
                xs = ys
                adv = 0.5 * xs
            lf = 1.33 * ys * (1 if s["sp"] else 0.9)
            if s["face"] in (48, 49, 50):
                lf = 2.0 * ys * cap
        return f, s, xs, ys, adv, lf

    def angle(self):
        dx, dy = self.dirv
        if self.dirrel:
            dx *= abs(self.p2[0] - self.p1[0])
            dy *= abs(self.p2[1] - self.p1[1])
        return math.degrees(math.atan2(dy, dx))

    dirrel = False

    def label(self, raw):
        f, s, xs, ys, adv, lf = self.cell()
        start, faces = self.alt, {}
        ang = self.angle()
        ex, ey = adv * self.es[0], lf * self.es[1]
        lines, cur = [], []
        for ch in raw:
            if ch in (14, 15) and not self.td:
                self.alt = 15 - ch
                continue
            k = self.alt
            if k not in faces:
                faces[k] = self.cell() if k != start else (f, s, xs, ys, adv, lf)
            f, s, xs, ys, adv, lf = faces[k]
            tab = symbols.table(s["sym"])
            if self.td and ch < 32:   # transparent data: control codes are letters, here blanks
                cur.append(((32, k), adv + ex))
                continue
            if ch == 13:
                lines.append(("cr", cur))
                cur = []
                continue
            if ch == 10:
                lines.append(("lf", cur))
                cur = []
                continue
            if ch == 8:
                cur.append(("bs", -adv))
                continue
            if ch < 32 and self.dt_mode != 0 and not (ch in (9,)):
                continue
            u = tab(ch)
            if not f.has(u):
                u2 = symbols.fallback(u, f)
                if u2 is None:
                    self.doc.missing(ch)
                    continue
                u = u2
            cur.append(((u, k), (f.adv(u) * xs if s["sp"] else adv) + ex))
        lines.append(("end", cur))
        faces.setdefault(start, (f, s, xs, ys, adv, lf))
        f, s, xs, ys, adv, lf = faces[start]
        # the label's own axes in plotter units
        R = rot(ang)
        R = (R[0], R[1], R[2], R[3], 0, 0)
        x = y = 0.0       # from the current point, along and across the text
        width = 0.0
        lo = self.lo if 1 <= self.lo <= 9 or 11 <= self.lo <= 19 else 1
        capk = 0.66 if f.name.startswith("prnkit-mono") else 0.69
        items = []
        cr = self.cr_x if self.cr_x is not None else None
        O = self.out()
        ox, oy = self.pos
        lm = 0.0 if cr is None else cr
        col = self.color()
        for how, ln in lines:
            width = sum(w for _u, w in ln)
            offx = offy = 0.0
            if ln:
                base = lo - 10 if lo > 10 else lo
                gap = (0.25 * lf / 1.0 * 0.5) if lo > 10 else 0.0
                tall = max(faces[u[1]][3] for u, _w in ln if u != "bs") if any(u != "bs" for u, _w in ln) else ys
                offx = {0: 0.0, 1: -width / 2.0, 2: -width}[(base - 1) // 3 if base <= 9 else 0]
                offy = {0: 0.0, 1: -capk * tall / 2, 2: -capk * tall}[(base - 1) % 3]
                if lo > 10:
                    offx += {0: gap, 1: 0, 2: -gap}[(base - 1) // 3]
                    offy += {0: gap, 1: 0, 2: -gap}[(base - 1) % 3]
            xx = x + offx
            for u, w in ln:
                if u == "bs":
                    xx += w
                    continue
                if self.dv in (1, 3):
                    items.append((u, xx, y + offy))
                    y += faces[u[1]][5] * 0.55 * (self.dv - 2)
                    continue
                if self.dv == 2:
                    xx -= w
                    items.append((u, xx, y + offy))
                    continue
                items.append((u, xx, y + offy))
                xx += w
            if how == "end":
                if base_left(lo):
                    x = xx - offx
                elif ln:
                    x = x + (width if base_left(lo) else 0)
            elif how == "cr":
                x = lm
            else:
                x = (x + width) if base_left(lo) else x
                y -= lf + ey
        if items and col is not None:
            self.need_page()
            pos = []
            for u, a, b in items:
                dx, dy = apply(R, a, b)
                pos.append((u,) + apply(O, ox + dx, oy + dy))
            for k in sorted(set(u[1] for u, _x, _y in pos)):
                self.letters(faces[k], R, O, [(u[0], px, py) for u, px, py in pos if u[1] == k], col)
        dx, dy = apply(R, x, y)
        self.pos = (ox + dx, oy + dy)
        if self.cr_x is None:
            self.cr_x = 0.0
        self.cr_x -= x

    def letters(self, face, R, O, pos, col):
        f, _s, xs, ys, _adv, _lf = face
        sl = self.slant
        G = (xs, 0.0, sl * ys, ys, 0.0, 0.0)
        m = mul(mul(G, R), O[:4] + (0.0, 0.0))[:4]
        mode = self.cf[0]
        segs = None
        if mode in (1, 2, 3):
            segs = []
            for u, px, py in pos:
                segs += map_segs(f.glyph(u).segs, tuple(m) + (px, py))
        save = self.page
        if mode in (0, 2) or (mode == 3 and self.fill[0] == "solid"):
            for c, how in paint_ops(self.rop, 0, col):
                save.add(Text(f, m, pos, c, self.cur_clip(), how))
        elif mode in (1, 3) or segs:
            # keep the words searchable and draw the filled or outlined letters
            if self.fill[0] == "shade":
                k = self.fill[1] / 100.0
                c = tuple(int(round(255 - (255 - v) * k)) for v in col)
            else:
                c = col if mode == 3 else WHITE
            save.add(Text(f, m, pos, c, self.cur_clip(), None))
        if segs and mode in (1, 3):
            save.add(Path(segs, stroke=col, width=min(self.width(), 0.5), clip=self.cur_clip()))

    cr_x = None

    def cp(self, a):
        _f, _s, _xs, _ys, adv, lf = self.cell()
        ang = self.angle()
        R = rot(ang)
        if len(a) >= 2:
            dx, dy = apply(R, a[0] * adv * (1 + self.es[0]), a[1] * lf * (1 + self.es[1]))
        else:
            dx, dy = apply(R, self.cr_x or 0.0, -lf * (1 + self.es[1]))
            self.cr_x = None
        x, y = self.pos[0] + dx, self.pos[1] + dy
        if self.down:
            self.moveto(x, y)
        else:
            self.pos = (x, y)

    # ---------------------------------------------------------------------------- commands
    def run_bytes(self, d, p=0, end=None):
        """Interpret d[p:end]. Stops at an escape sequence that belongs to PCL. -> position."""
        end = len(d) if end is None else end
        while p < end:
            c = d[p]
            if c == 27:
                n = d[p + 1:p + 2]
                if n == b".":  # plotter device control: ESC . letter [numbers] [:]
                    p = self.device_control(d, p + 2, end)
                    continue
                if n in (b"%", b"E", b"*", b"&", b"("):
                    break
                p += 1
                continue
            if not (65 <= c <= 90 or 97 <= c <= 122):
                p += 1
                continue
            if p + 1 >= end:
                break
            n = d[p + 1]
            if not (65 <= n <= 90 or 97 <= n <= 122):
                p += 1
                continue
            cmd = bytes((c, n)).decode("latin-1").upper()
            p = self.command(cmd, d, p + 2, end)
        self.flush()
        return p

    def device_control(self, d, p, end):
        c = d[p:p + 1]
        p += 1
        if c in (b"@", b"H", b"I", b"M", b"N", b"P", b"Q", b"S", b"T"):
            while p < end and (48 <= d[p] <= 59 or d[p] in b";:+- "):
                p += 1
                if d[p - 1] == 58:
                    break
        return p

    def args(self, d, p, end):
        q = p
        while q < end:
            c = d[q]
            if c == 59 or c == 27:
                break
            if 65 <= c <= 90 or 97 <= c <= 122:
                if c in (69, 101) and q > p and q + 1 < end and (48 <= d[q - 1] <= 57 or d[q - 1] == 46) and (
                        48 <= d[q + 1] <= 57 or d[q + 1] in b"+-") and self.wants_exp(d, q, end):
                    q += 2
                    continue
                break
            q += 1
        v = [float(x) for x in _NUM.findall(d, p, q)]
        if q < end and d[q] == 59:
            q += 1
        return v, q

    @staticmethod
    def wants_exp(d, q, end):
        return True

    def command(self, cmd, d, p, end):
        if cmd not in ("PU", "PD", "PA", "PR", "AA", "AR", "AT", "RT", "BZ", "BR", "PE", "CO"):
            self.flush()
        if cmd == "LB":
            t = self.term
            q = d.find(bytes([t]), p, end)
            if q < 0:
                q = end
            txt = d[p:q + (1 if self.dt_mode == 0 else 0)]
            nx = q + 1
            if d[nx:nx + 1] == b";":
                nx += 1
            self.label(txt)
            return nx
        if cmd == "PE":
            q = d.find(b";", p, end)
            q = end if q < 0 else q
            self.polyline_encoded(d[p:q])
            return q + 1
        if cmd == "DT":
            if p < end and d[p] not in b";\r\n":
                self.term = d[p]
                p += 1
                self.dt_mode = 1
                m = re.match(rb"\s*,\s*([01])", d[p:p + 12])
                if m:
                    self.dt_mode = int(m.group(1))
                    p += m.end()
            else:
                self.term, self.dt_mode = 3, 1
            return p + 1 if d[p:p + 1] == b";" else p
        if cmd == "SM":
            if p < end and d[p] not in b";\r\n" and 33 <= d[p] <= 254:
                self.sm = d[p:p + 1]
                p += 1
            else:
                self.sm = None
            return p + 1 if d[p:p + 1] == b";" else p
        if cmd == "CO":
            m = re.match(rb'\s*"[^"]*"', d[p:min(end, p + 4000)])
            if m:
                p += m.end()
                return p + 1 if d[p:p + 1] == b";" else p
            q = d.find(b";", p, end)
            return end if q < 0 else q + 1
        if cmd in ("WD", "BL"):  # writes to the plotter's display or label buffer
            q = d.find(bytes([self.term]), p, end)
            return end if q < 0 else q + 1
        if cmd in ("BP", "MG", "PS") and b'"' in d[p:p + 200].split(b";")[0]:
            m = re.match(rb'[^;"]*(?:"[^"]*"[^;"]*)*', d[p:end])
            a = [float(x) for x in _NUM.findall(re.sub(rb'"[^"]*"', b"", m.group(0)))]
            q = p + m.end()
            if d[q:q + 1] == b";":
                q += 1
        else:
            a, q = self.args(d, p, end)
        f = getattr(self, "c_" + cmd, None)
        if f:
            try:
                f(a)
            except (IndexError, ValueError, ZeroDivisionError, OverflowError):
                if a:
                    self.doc.damaged("some plotter commands have missing or bad numbers (%s)" % cmd)
        elif cmd not in KNOWN:
            self.unknown = getattr(self, "unknown", 0) + 1
        return q

    def pairs(self, a):
        return [(a[i], a[i + 1]) for i in range(0, len(a) - 1, 2)]

    def c_IN(self, a):
        self.reset()
        self.palette = list(PENS) if self.alone else [WHITE, BLACK]
        self.cr_x = None

    def c_DF(self, a):
        self.defaults()

    def c_BP(self, a):
        self.c_IN([])
        for k, v in self.pairs(a):
            if k == 2:
                self.doc.copies = max(self.doc.copies, int(v))

    def c_IP(self, a):
        if len(a) >= 4:
            self.p1, self.p2 = (a[0], a[1]), (a[2], a[3])
        elif len(a) >= 2:
            dx, dy = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
            self.p1 = (a[0], a[1])
            self.p2 = (a[0] + dx, a[1] + dy)
        else:
            self.p1, self.p2 = self.hard()

    def hard(self):
        w, h = self.frame[2], self.frame[3]
        return (0.0, 0.0), ((h, w) if self.rot in (90, 270) else (w, h))

    def c_IR(self, a):
        (x0, y0), (x1, y1) = self.hard()
        w, h = x1 - x0, y1 - y0
        if len(a) >= 4:
            self.p1, self.p2 = (w * a[0] / 100, h * a[1] / 100), (w * a[2] / 100, h * a[3] / 100)
        elif len(a) >= 2:
            dx, dy = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
            self.p1 = (w * a[0] / 100, h * a[1] / 100)
            self.p2 = (self.p1[0] + dx, self.p1[1] + dy)
        else:
            self.p1, self.p2 = self.hard()

    def c_SC(self, a):
        if len(a) >= 4:
            self.sc = (int(a[4]) if len(a) > 4 else 0, a[:4] + a[5:7])
            if self.sc[0] not in (0, 1, 2):
                self.sc = (0, a[:4])
        else:
            self.sc = None

    def c_IW(self, a):
        if len(a) >= 4:
            x0, y0 = self.pt(a[0], a[1])
            x1, y1 = self.pt(a[2], a[3])
            self.iw = ((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)), self.out())
        else:
            self.iw = None

    def c_RO(self, a):
        w0 = self.rot
        self.rot = int(a[0]) % 360 // 90 * 90 if a else 0
        if self.rot != w0 and (self.p1, self.p2) in (((0.0, 0.0), (self.frame[2], self.frame[3])), ((0.0, 0.0), (self.frame[3], self.frame[2]))):
            self.p1, self.p2 = self.hard()

    def c_PS(self, a):
        if a and self.alone:
            ln = a[0]
            wd = a[1] if len(a) > 1 else None
            if wd is None:
                wd = self.frame[3] if self.size else ln * 0.75
            self.size = (ln, wd)
            self.frame = (0.0, 0.0, max(ln, wd), min(ln, wd))   # X runs along the longer side
            if self.page is None or not self.page.ops:
                self.p1, self.p2 = self.hard()

    def sheet_matrix(self):
        """Pictures (RTL) are placed on the sheet as it feeds: rows across it, moving along its length."""
        if not self.size:
            return IDENT
        if self.size[0] > self.size[1]:
            return (0.0, -1.0, 1.0, 0.0, 0.0, 0.0)
        return (1.0, 0.0, 0.0, 1.0, 0.0, -self.size[0] * PU)

    def c_PG(self, a):
        if self.alone:
            self.eject()
        elif self.on_page:
            self.on_page()

    c_AF = c_AH = c_PG
    on_page = None

    def c_FR(self, a):
        pass

    def eject(self):
        if self.page is not None and self.page.ops:
            self.page.w, self.page.h = -1, -1
            self.page.label = self.size
            self.pages.append(self.page)
        self.page = None

    def c_NP(self, a):
        n = max(2, int(a[0])) if a else 8
        self.palette = [(PENS * 32)[i] if i < 8 else PENS[1 + (i - 1) % 7] for i in range(min(n, 256))]

    def c_CR(self, a):
        self.cr = a if len(a) >= 6 else None

    def c_PC(self, a):
        if not a:
            self.palette = list(PENS)
            return
        i = int(a[0])
        if not 0 <= i < 256:
            return
        while len(self.palette) <= i:
            self.palette.append(PENS[1 + (len(self.palette) - 1) % 7])
        if len(a) >= 4:
            r = self.cr or [0, 255, 0, 255, 0, 255]
            self.palette[i] = tuple(max(0, min(255, int(round(255.0 * (a[k + 1] - r[2 * k]) / ((r[2 * k + 1] - r[2 * k]) or 1)))))
                                    for k in range(3))
        else:
            self.palette[i] = PENS[i] if i < 8 else BLACK

    def c_SP(self, a):
        self.pen = int(a[0]) if a else 0

    def c_PW(self, a):
        w = a[0] if a else (0.1 if self.wrel else 0.35)
        if len(a) > 1:
            self.widths[int(a[1])] = w
        else:
            self.widths = {None: w}

    def c_WU(self, a):
        self.wrel = bool(a and a[0] == 1)
        self.widths = {}

    def c_PT(self, a):
        self.widths[self.pen] = a[0] if a else 0.3

    def c_LT(self, a):
        if not a:
            self.lt = None
        elif a[0] != 99:
            old = self.lt or (0, 4.0, 0)
            self.lt = (int(a[0]), a[1] if len(a) > 1 else old[1], int(a[2]) if len(a) > 2 else 0)

    def c_UL(self, a):
        if not a:
            self.ul = {}
        elif len(a) == 1:
            self.ul.pop(abs(int(a[0])), None)
        else:
            self.ul[abs(int(a[0]))] = a[1:]

    def c_LA(self, a):
        if not a:
            self.cap, self.join, self.miter = 0, 0, 5.0
        for k, v in self.pairs(a):
            if k == 1:
                self.cap = int(v)
            elif k == 2:
                self.join = int(v)
            elif k == 3:
                self.miter = v

    def go(self, a):
        for x, y in self.pairs(a):
            if self.absolute:
                self.moveto(*self.pt(x, y))
            else:
                u = self.user()
                self.moveto(self.pos[0] + u[0] * x, self.pos[1] + u[3] * y)
            if self.sm:
                self.symbol_mark()
        if a:
            self.cr_x = None

    def c_PU(self, a):
        self.down = False
        self.go(a)

    def c_PD(self, a):
        self.down = True
        self.go(a)

    def c_PA(self, a):
        self.absolute = True
        self.go(a)

    def c_PR(self, a):
        self.absolute = False
        self.go(a)

    def polyline_encoded(self, b):
        i, n = 0, len(b)
        up = ab = False
        frac = 0
        seven = False
        u = self.user()
        old = self.down

        def num():
            nonlocal i
            v = s = 0
            while i < n:
                c = b[i]
                i += 1
                if seven:
                    c &= 127
                    if 63 <= c <= 94:
                        v += (c - 63) << s
                        s += 5
                    elif 95 <= c <= 126:
                        v += (c - 95) << s
                        break
                else:
                    if 63 <= c <= 126:
                        v += (c - 63) << s
                        s += 6
                    elif 191 <= c <= 254:
                        v += (c - 191) << s
                        break
            return -(v >> 1) if v & 1 else v >> 1

        while i < n:
            c = b[i] & 127 if seven else b[i]
            if c == 60:
                up = True
                i += 1
            elif c == 61:
                ab = True
                i += 1
            elif c == 62:
                i += 1
                frac = num()
            elif c == 58:
                i += 1
                self.flush()
                self.pen = num()
            elif c == 55:
                seven = True
                i += 1
            elif c >= 63 and c != 127:
                f = 2.0 ** -frac
                x, y = num() * f, num() * f
                if ab:
                    x, y = self.pt(x, y)
                else:
                    x, y = self.pos[0] + u[0] * x, self.pos[1] + u[3] * y
                self.down = not up
                self.moveto(x, y)
                if self.sm:
                    self.symbol_mark()
                up = ab = False
            else:
                i += 1
        self.down = True if n else old
        self.cr_x = None

    # curves
    def curve(self, segs):
        """segs in plotter units, starting at the current position."""
        p0 = self.pos
        self.pos = tuple(segs[-1][-2:])
        if self.poly is not None:
            for s in segs:
                self.poly_add(s)
        elif self.down:
            for s in segs:
                self.cont(p0, s)
                p0 = tuple(s[-2:])

    def arc(self, cx, cy, sweep):
        """Center in plotter units; sweep positive = counterclockwise."""
        u = self.user()
        kx, ky = abs(u[0]) or 1.0, abs(u[3]) or 1.0
        x, y = self.pos
        dx, dy = (x - cx) / kx, (y - cy) / ky
        r = math.hypot(dx, dy)
        if r == 0:
            return
        if u[0] * u[3] < 0:
            sweep = -sweep
        self.curve(arc_segs(cx, cy, r * kx, r * ky, math.degrees(math.atan2(dy, dx)), sweep, False))
        self.cr_x = None

    def c_AA(self, a):
        cx, cy = self.pt(a[0], a[1])
        self.arc(cx, cy, a[2])

    def c_AR(self, a):
        u = self.user()
        self.arc(self.pos[0] + u[0] * a[0], self.pos[1] + u[3] * a[1], a[2])

    def arc3(self, p1, p2):
        (x0, y0), (x1, y1), (x2, y2) = self.pos, p1, p2
        d = 2 * (x0 * (y1 - y2) + x1 * (y2 - y0) + x2 * (y0 - y1))
        if abs(d) < 1e-6:
            if (x0, y0) == (x2, y2) and (x1, y1) != (x0, y0):
                self.arc((x0 + x1) / 2, (y0 + y1) / 2, 360)
            else:
                self.curve([("l", x1, y1), ("l", x2, y2)])
            return
        a0, a1, a2 = x0 * x0 + y0 * y0, x1 * x1 + y1 * y1, x2 * x2 + y2 * y2
        cx = (a0 * (y1 - y2) + a1 * (y2 - y0) + a2 * (y0 - y1)) / d
        cy = (a0 * (x2 - x1) + a1 * (x0 - x2) + a2 * (x1 - x0)) / d

        def ang(x, y):
            return math.degrees(math.atan2(y - cy, x - cx))
        s, m, e = ang(x0, y0), ang(x1, y1), ang(x2, y2)
        ccw = (e - s) % 360
        sweep = ccw if (m - s) % 360 <= ccw else ccw - 360
        r = math.hypot(x0 - cx, y0 - cy)
        self.curve(arc_segs(cx, cy, r, r, s, sweep, False))

    def c_AT(self, a):
        self.arc3(self.pt(a[0], a[1]), self.pt(a[2], a[3]))

    def c_RT(self, a):
        u = self.user()
        x, y = self.pos
        self.arc3((x + u[0] * a[0], y + u[3] * a[1]), (x + u[0] * a[2], y + u[3] * a[3]))

    def c_BZ(self, a):
        q = [self.pt(x, y) for x, y in self.pairs(a)]
        for i in range(0, len(q) - 2, 3):
            self.curve([("c",) + q[i] + q[i + 1] + q[i + 2]])

    def c_BR(self, a):
        u = self.user()
        v = self.pairs(a)
        for i in range(0, len(v) - 2, 3):
            x, y = self.pos
            q = [(x + u[0] * s, y + u[3] * t) for s, t in v[i:i + 3]]
            self.curve([("c",) + q[0] + q[1] + q[2]])

    def c_CI(self, a):
        u = self.user()
        rx, ry = abs(a[0] * u[0]), abs(a[0] * u[3])
        segs = arc_segs(self.pos[0], self.pos[1], rx, ry, 0, 360) + [("z",)]
        if self.poly is not None:
            old = self.poly
            if old:
                self.polys.append(old)
            self.polys.append([segs[0]] + [s + (True,) for s in segs[1:-1]])
            self.poly = []
            self.pmpos = self.pos
        else:
            self.stroke(segs)

    # rectangles and wedges
    def rect(self, x, y, fill):
        x0, y0 = self.pos
        segs = rect_segs(min(x0, x), min(y0, y), max(x0, x), max(y0, y))
        self.polys = [[segs[0]] + [s + (True,) for s in segs[1:-1]]]
        if fill:
            self.fill_segs(segs)
        else:
            self.stroke(segs)

    def rel(self, a):
        u = self.user()
        return self.pos[0] + u[0] * a[0], self.pos[1] + u[3] * a[1]

    def c_RA(self, a):
        self.rect(*self.pt(a[0], a[1]), True)

    def c_RR(self, a):
        self.rect(*self.rel(a), True)

    def c_EA(self, a):
        self.rect(*self.pt(a[0], a[1]), False)

    def c_ER(self, a):
        self.rect(*self.rel(a), False)

    def wedge(self, a, fill):
        u = self.user()
        r, st, sw = a[0], a[1], a[2]
        if r < 0:
            r, st = -r, st + 180
        sw = max(-360.0, min(360.0, sw))
        cx, cy = self.pos
        rx, ry = r * u[0], r * u[3]
        s = arc_segs(cx, cy, rx, ry, st, sw)
        if abs(sw) < 360:
            s = [("m", cx, cy), ("l",) + s[0][1:]] + s[1:]
        s.append(("z",))
        self.polys = [[s[0]] + [q + (True,) for q in s[1:-1]]]
        if fill:
            self.fill_segs(s)
        else:
            self.stroke(s)

    def c_WG(self, a):
        self.wedge(a, True)

    def c_EW(self, a):
        self.wedge(a, False)

    def c_PM(self, a):
        self.pm(int(a[0]) if a else 0)

    def c_FP(self, a):
        self.fill_segs(self.poly_paths(), not (a and a[0] == 1))

    def c_EP(self, a):
        self.stroke(self.poly_paths(True))

    def c_FT(self, a):
        n = int(a[0]) if a else 1
        if n in (3, 4):
            sp = a[1] * abs(self.user()[0]) if len(a) > 1 else 0
            self.fill = ("hatch" if n == 3 else "cross", sp, a[2] if len(a) > 2 else 0.0)
        elif n == 10:
            self.fill = ("shade", a[1] if len(a) > 1 else 50.0)
        elif n == 11:
            self.fill = ("raster", int(a[1]) if len(a) > 1 else 1)
        elif n in (21, 22) and self.pcl_pattern:
            i = int(a[1]) if len(a) > 1 else 1
            self.fill = ("pat", lambda col, kind=n, i=i: self.pcl_pattern(kind, i, col))
        else:
            self.fill = ("solid",)

    pcl_pattern = None

    def c_AC(self, a):
        self.anchor = self.pt(a[0], a[1]) if len(a) >= 2 else None

    def c_RF(self, a):
        if len(a) >= 4:
            i, w, h = int(a[0]), int(a[1]), int(a[2])
            px = [int(v) for v in a[3:3 + w * h]]
            if 0 < w <= 255 and 0 < h <= 255:
                self.rf[i] = (w, h, px + [0] * (w * h - len(px)))
        elif a:
            self.rf.pop(int(a[0]), None)
        else:
            self.rf = {}

    def c_TR(self, a):
        self.tr = not a or a[0] != 0

    def c_MC(self, a):
        self.rop = 252
        if a and a[0] == 1:
            self.rop = int(a[1]) & 255 if len(a) > 1 else 168

    # lettering
    def c_DI(self, a):
        self.dirrel = False
        self.dirv = (a[0], a[1]) if len(a) >= 2 and (a[0] or a[1]) else (1.0, 0.0)
        self.cr_x = None

    def c_DR(self, a):
        self.dirrel = True
        self.dirv = (a[0], a[1]) if len(a) >= 2 and (a[0] or a[1]) else (1.0, 0.0)
        self.cr_x = None

    def c_SI(self, a):
        self.charsize = ("abs", a[0], a[1]) if len(a) >= 2 else None

    def c_SR(self, a):
        self.charsize = ("rel", a[0], a[1]) if len(a) >= 2 else ("rel", 0.75, 1.5)

    def c_SL(self, a):
        self.slant = a[0] if a else 0.0

    def c_ES(self, a):
        self.es = (a[0], a[1] if len(a) > 1 else 0.0) if a else (0.0, 0.0)

    def c_LO(self, a):
        self.lo = int(a[0]) if a else 1
        self.cr_x = None

    def c_TD(self, a):
        self.td = int(a[0]) if a else 0

    def c_DV(self, a):
        self.dv = int(a[0]) if a else 0

    def c_CP(self, a):
        self.cp(a)

    def c_CF(self, a):
        self.cf = (int(a[0]) if a else 0, int(a[1]) if len(a) > 1 else None)

    def c_SD(self, a, which=0):
        f = dict(sym=(8, "U"), sp=0, pitch=9.0, ht=11.5, post=0, wt=0, face=48)
        for k, v in self.pairs(a):
            k = int(k)
            if k == 1:
                f["sym"] = symbols.split_id(int(v))
            elif k == 2:
                f["sp"] = int(v)
            elif k == 3:
                f["pitch"] = v or 9.0
            elif k == 4:
                f["ht"] = v or 11.5
            elif k == 5:
                f["post"] = int(v)
            elif k == 6:
                f["wt"] = int(v)
            elif k == 7:
                f["face"] = int(v)
        self.sfont[which] = f

    def c_AD(self, a):
        self.c_SD(a, 1)

    def c_SS(self, a):
        self.alt = 0

    def c_SA(self, a):
        self.alt = 1

    OLDCS = {0: (0, "U"), 1: (0, "U"), 2: (1, "F"), 3: (0, "S"), 4: (2, "S"), 5: (0, "U"), 6: (0, "K"), 7: (8, "U"), 30: (0, "S"), 33: (1, "G"),
             34: (1, "F"), 35: (1, "E"), 36: (0, "I"), 37: (2, "S")}

    def c_CS(self, a):
        self.sfont[0] = dict(self.sfont[0], sym=self.OLDCS.get(int(a[0]) if a else 0, (8, "U")))

    def c_CA(self, a):
        self.sfont[1] = dict(self.sfont[1], sym=self.OLDCS.get(int(a[0]) if a else 0, (8, "U")))

    def c_TL(self, a):
        if a:
            self.tick = (a[0], a[1] if len(a) > 1 else 0.0)

    def ticks(self, dx, dy):
        x, y = self.pos
        up, dn = self.tick
        k = (abs(self.p2[1] - self.p1[1]) if dy else abs(self.p2[0] - self.p1[0])) / 100.0
        self.stroke([("m", x - dx * dn * k, y - dy * dn * k), ("l", x + dx * up * k, y + dy * up * k)], True)

    def c_XT(self, a):
        self.ticks(0, 1)

    def c_YT(self, a):
        self.ticks(1, 0)


def base_left(lo):
    b = lo - 10 if lo > 10 else lo
    return b <= 3


def hatch(segs, spacing, angle, anchor, evenodd):
    """Hatch lines inside a path: [((x, y), (x, y))]."""
    r = rot(-angle)
    back = rot(angle)
    ax, ay = apply(r, *anchor)
    subs = [[apply(r, x, y) for x, y in p] for p, _c in flatten(segs, 2.0)]
    ys = [y for p in subs for _x, y in p]
    if not ys or spacing <= 0:
        return []
    lo, hi = min(ys), max(ys)
    if (hi - lo) / spacing > 5000:
        spacing = (hi - lo) / 5000.0
    n = int(math.ceil((lo - ay) / spacing))
    out = []
    while ay + n * spacing <= hi:
        y = ay + n * spacing
        n += 1
        xs = []
        for p in subs:
            for i in range(len(p)):
                (x0, y0), (x1, y1) = p[i - 1], p[i]
                if (y0 <= y) != (y1 <= y):
                    xs.append((x0 + (y - y0) * (x1 - x0) / (y1 - y0), 1 if y1 > y0 else -1))
        xs.sort()
        w = 0
        for i, (x, d) in enumerate(xs[:-1]):
            w = w ^ 1 if evenodd else w + d
            if w:
                out.append((apply(back, x, y), apply(back, xs[i + 1][0], y)))
    return out


def read_plot(data, doc, start=0, end=None):
    """A stand-alone plotter file -> finished pages."""
    g = Gl(doc, True)
    body = data[start:end]
    g.doc_has_sp = bool(re.search(rb"SP\s*[1-9]", body, re.I)) or bool(re.search(rb"PE[^;]*:", body))
    g.run_bytes(data, start, end)
    g.flush()
    g.eject()
    return finish(g, doc)


def finish(g, doc):
    """Give each plot its sheet: the size the file asks for, or the drawing itself plus a small margin, at real size."""
    out = []
    for p in g.pages:
        b = p.bbox()
        if b is None:
            continue
        x0, y0, x1, y1 = b
        size = p.label
        m = 14.17  # 5 mm
        p.label = ""
        if size and size[0] > 0 and size[1] > 0:
            w, h = max(size) * PU, min(size) * PU
            if y0 >= -1.03 * w - 1 and x1 <= 1.03 * h + 1 and not (x1 <= 1.03 * w + 1 and y0 >= -1.03 * h - 1):
                w, h = h, w
            # plots are drawn from the lower left corner; the sheet's top is at y = -h
            inside = x0 >= -0.03 * w - 1 and x1 <= 1.03 * w + 1 and y0 >= -1.03 * h - 1 and y1 <= 0.03 * h + 1
            if inside:
                p.transform((1, 0, 0, 1, 0, h), w, h)
                if size[0] > size[1] and w > h and any(isinstance(o, Image) for o in p.ops) and not any(isinstance(o, Text) for o in p.ops):
                    p.transform((0, 1, -1, 0, h, 0), h, w)   # turn the sheet so picture rows are level
                out.append(p)
                continue
            doc.note("the drawing is bigger than the sheet size the file names, so the page was sized to the drawing")
        w, h = x1 - x0 + 2 * m, y1 - y0 + 2 * m
        k = min(1.0, 144000.0 / max(w, h))
        if k < 1:
            doc.note("the drawing is longer than 50 m, so it was scaled to %.3g%% of its size" % (k * 100))
        if 14400 < max(w, h) * k:
            doc.note("the drawing is longer than 200 inches (5 m); a few PDF viewers show such pages smaller than they are")
        doc.note("the file names no usable sheet size, so the page was fitted around the drawing with a margin; the page size is not the drawing's size")
        p.transform((k, 0, 0, k, (m - x0) * k, (m - y0) * k), w * k, h * k)
        doc.fitted = True
        out.append(p)
    return out
