"""PCL XL (PCL 6) reader: the binary page language most Windows laser drivers write."""
import struct

import symbols
import ttf
from page import IDENT, Image, Page, Path, Pattern, Text, apply, arc_segs, map_segs, mul, rect_segs, rot, scale_of
from rasterops import BLACK, delta, expand, image_ops, invert, packbits, paint_ops, palette_rgb

MEASURE = {0: 72.0, 1: 72.0 / 25.4, 2: 72.0 / 254.0}
# media size code -> name, width, height in points
MEDIA = {0: ("Letter", 612, 792), 1: ("Legal", 612, 1008), 2: ("A4", 595.28, 841.89), 3: ("Executive", 522, 756),
         4: ("Ledger", 792, 1224), 5: ("A3", 841.89, 1190.55), 6: ("Com10 envelope", 297, 684), 7: ("Monarch envelope", 279, 540),
         8: ("C5 envelope", 459.21, 649.13), 9: ("DL envelope", 311.81, 623.62), 10: ("JIS B4", 728.5, 1031.8),
         11: ("JIS B5", 515.91, 728.5), 12: ("B5 envelope", 498.9, 708.66), 13: ("B5", 515.91, 728.5), 14: ("Postcard", 283.46, 419.53),
         15: ("Double postcard", 566.93, 419.53), 16: ("A5", 419.53, 595.28), 17: ("A6", 297.64, 419.53), 18: ("JIS B6", 362.83, 515.91),
         19: ("8K", 757, 1105.4), 20: ("16K", 552.7, 757), 201: ("JIS B6", 362.83, 515.91), 202: ("C6 envelope", 322.8, 458.9),
         203: ("8K", 757, 1105.9), 204: ("16K", 553, 757), 205: ("12x18", 864, 1296), 212: ("13x19.2", 936, 1382), 213: ("13x19", 936, 1368),
         216: ("13x18", 936, 1296), 217: ("SRA3", 907, 1276), 218: ("SRA4", 638, 907), 222: ("11x14", 792, 1008), 223: ("11x15", 792, 1080),
         224: ("10x14", 720, 1008)}
MEDIA_NAMES = {"letter": 0, "legal": 1, "a4": 2, "exec": 3, "executive": 3, "ledger": 4, "11x17": 4, "tabloid": 4, "a3": 5, "com10": 6,
               "monarch": 7, "c5": 8, "dl": 9, "jisb4": 10, "jis b4": 10, "jisb5": 11, "jis b5": 11, "b5": 12, "b5paper": 13, "a5": 16, "a6": 17,
               "jisb6": 18, "sra3": 217, "sra4": 218}
_T = {0: ("B", 1), 1: ("H", 2), 2: ("I", 4), 3: ("h", 2), 4: ("i", 4), 5: ("f", 4)}


class XLError(ValueError):
    pass


def segments(b, p, big=True):
    """Font header segments: {b'GT': data}."""
    out = {}
    while p + 6 <= len(b):
        tag = b[p:p + 2]
        n = struct.unpack_from(">I" if big else "<I", b, p + 2)[0]
        p += 6
        if tag == b"\xff\xff":
            break
        out[tag] = b[p:p + n]
        p += n
    return out


def gt_tables(gt):
    t = {}
    if len(gt) < 12:
        return t
    for i in range(struct.unpack_from(">H", gt, 4)[0]):
        if 28 + 16 * i > len(gt):
            break
        tag, _c, off, ln = struct.unpack_from(">4sIII", gt, 12 + 16 * i)
        t[tag.decode("latin-1").strip()] = gt[off:off + ln]
    return t


class GS:
    def __init__(self):
        self.ctm = IDENT
        self.brush = BLACK
        self.pen = BLACK
        self.width = 1.0
        self.cap = self.join = 0
        self.miter = 10.0
        self.dash = None
        self.evenodd = True
        self.clipeo = True
        self.rop = 252
        self.stx = False
        self.clip = None
        self.font = None
        self.csize = 10.0
        self.angle = 0.0
        self.cscale = (1.0, 1.0)
        self.cshear = (0.0, 0.0)
        self.space = 1
        self.palette = None
        self.path = []
        self.cur = None

    def copy(self):
        g = GS.__new__(GS)
        g.__dict__.update(self.__dict__)
        g.path = list(self.path)
        return g


class Reader:
    def __init__(self, doc):
        self.doc = doc
        self.pages = []
        self.page = None
        self.fonts = {}
        self.streams = {}
        self.patterns = {}
        self.upm = (300.0, 300.0)
        self.measure = 72.0
        self.media = (612.0, 792.0)
        self.orient = 0
        self.gs = GS()
        self.stack = []
        self.depth = 0
        self.warned = set()
        self.version = ""
        self.fontnames = set()

    def note(self, s):
        if s not in self.warned:
            self.warned.add(s)
            self.doc.note(s)

    # -------------------------------------------------------------------------------- tag stream
    def run(self, data, p=0, end=None, e="<"):
        end = len(data) if end is None else end
        attrs, val = {}, None
        pend = None   # operator waiting for its data
        while p < end:
            t = data[p]
            p += 1
            try:
                if t in (0, 9, 10, 11, 12, 13, 32):
                    continue
                if t == 0x1B:
                    p -= 1
                    break
                k = t & 7
                if 0xC0 <= t <= 0xC5:
                    f, s = _T[k]
                    val = struct.unpack_from(e + f, data, p)[0]
                    p += s
                elif 0xC8 <= t <= 0xCD:
                    lt = data[p]
                    if lt & 7 > 4:   # not a whole-number type
                        raise XLError("bad array length")
                    f, s = _T[lt & 7]
                    n = struct.unpack_from(e + f, data, p + 1)[0]
                    p += 1 + s
                    f, s = _T[k]
                    if n < 0 or p + n * s > end:
                        raise XLError("array runs past the end")
                    val = bytes(data[p:p + n]) if k == 0 else list(struct.unpack_from(e + f * n, data, p))
                    p += n * s
                elif 0xD0 <= t <= 0xD5 or 0xE0 <= t <= 0xE5:
                    f, s = _T[k]
                    n = 2 if t < 0xE0 else 4
                    val = struct.unpack_from(e + f * n, data, p)
                    p += n * s
                elif t in (0xF8, 0xF9):
                    a = data[p] if t == 0xF8 else struct.unpack_from(e + "H", data, p)[0]
                    p += 1 if t == 0xF8 else 2
                    attrs[a] = val
                elif t in (0xFA, 0xFB):
                    n = struct.unpack_from(e + "I", data, p)[0] if t == 0xFA else data[p]
                    p += 4 if t == 0xFA else 1
                    blob = data[p:p + n]
                    short = len(blob) < n
                    p += n
                    if pend:
                        op, at = pend
                        pend = None
                        self.op(op, at, blob, e)
                    if short:
                        raise XLError("data block cut short")
                elif 0x41 <= t <= 0xBF:
                    if pend:
                        op, at = pend
                        pend = None
                        self.op(op, at, b"", e)
                    if t in (0x50, 0x53, 0x5C, 0xB1, 0xB4, 0xB9, 0xBF) or (t in (0x9B, 0x9D, 0x93, 0x95) and 77 in attrs):
                        pend = (t, attrs)
                    else:
                        self.op(t, attrs, b"", e)
                    attrs = {}
                    if t == 0x42 and self.depth == 0:
                        break
                else:
                    raise XLError("unknown tag 0x%02x" % t)
            except (struct.error, IndexError):
                self.doc.damaged("the PCL XL data ends early")
                break
            except XLError as x:
                self.doc.damaged("the PCL XL data is damaged near byte %d (%s)" % (p, x))
                break
        if pend:
            self.op(pend[0], pend[1], b"", e)
        return p

    # -------------------------------------------------------------------------------- helpers
    def unit(self):
        """User units to page points, for the whole page."""
        return (self.measure / self.upm[0], self.measure / self.upm[1])

    def m(self):
        return self.gs.ctm

    def color(self, a, old, key_null, what):
        if key_null in a:
            return None
        if 9 in a:
            v = self.chan(a[9])
            return (v, v, v)
        if 11 in a:
            v = a[11]
            if len(v) >= 3:
                return tuple(self.chan(c) for c in v[:3])
        if 8 in a:
            p = self.patterns.get(a[8])
            if p is None:
                self.note("a fill pattern the file refers to is missing")
                return (128, 128, 128)
            return self.pattern(p, a.get(13), a.get(12))
        if 14 in a:
            v = a[14]
            if self.gs.space == 1 or len(v) == 1:
                g = self.chan(v[0])
                return (g, g, g)
            return tuple(self.chan(c) for c in v[:3])
        return old

    @staticmethod
    def chan(v):
        if isinstance(v, float):
            v = v * 255.0 if v <= 1.0 else v
        return max(0, min(255, int(round(v if v <= 255 else v / 257.0))))

    def pattern(self, p, size, origin):
        w, h, rows, dest, mono = p
        dw, dh = size or dest or (w, h)
        ox, oy = origin or (0, 0)
        u = self.unit()
        m = mul((dw / float(w), 0, 0, dh / float(h), ox, oy), (u[0], 0, 0, u[1], 0, 0))
        if mono:
            return Pattern(w, h, rows, m, BLACK)
        return Pattern(w, h, rows, m, rgb=True)

    def paint(self, segs, fill=True, stroke=True, raw=False):
        g = self.gs
        if not segs or self.page is None:
            return
        if not raw:
            segs = map_segs(segs, g.ctm)
        if fill and g.brush is not None:
            for c, how in paint_ops(g.rop, 0, g.brush):
                self.page.add(Path(segs, fill=c, evenodd=g.evenodd, clip=g.clip, rop=how))
        if stroke and g.pen is not None:
            k = scale_of(g.ctm)
            dash = ([v * k for v in g.dash[0]], g.dash[1] * k) if g.dash else None
            for c, how in paint_ops(g.rop, 0, g.pen):
                self.page.add(Path(segs, stroke=c, width=g.width * k, cap=min(g.cap, 2), join=min(g.join, 2),
                                   miter=g.miter, dash=dash, clip=g.clip, rop=how))

    # -------------------------------------------------------------------------------- operators
    def op(self, t, a, blob, e):
        f = _OPS.get(t)
        if f is None:
            self.note("PCL XL command 0x%02x was skipped" % t)
            return
        if self.page is None and t in _DRAW:
            return
        try:
            f(self, a, blob, e)
        except (KeyError, TypeError, struct.error, IndexError, ZeroDivisionError, ValueError, AttributeError, OverflowError) as x:
            self.doc.damaged("one drawing command could not be read (0x%02x, %s)" % (t, type(x).__name__))

    def begin_session(self, a, b, e):
        v = a.get(137, (300, 300))
        self.upm = (float(v[0]) or 300.0, float(v[1]) or 300.0)
        self.measure = MEASURE.get(a.get(134, 0), 72.0)

    def begin_page(self, a, b, e):
        if self.page is not None:
            self.end_page({}, b"", e)
        s = a.get(37)
        if 47 in a:
            k = MEASURE.get(a.get(48, 0), 72.0)
            self.media = (a[47][0] * k, a[47][1] * k)
        elif isinstance(s, bytes) and s:
            s = MEDIA_NAMES.get(s.decode("latin-1").strip("\0 ").lower())
            if s is not None:
                self.media = MEDIA[s][1:]
            else:
                self.note("an unknown paper size name was read as the previous size")
        elif s in MEDIA:
            self.media = MEDIA[s][1:]
        elif s is not None and s != 96:
            self.note("paper size code %s is unknown; Letter was used" % s)
        o = a.get(40, self.orient)
        self.orient = o if o in (0, 1, 2, 3) else 0
        w, h = self.media
        if self.orient in (1, 3):
            w, h = h, w
        self.page = Page(w, h)
        self.reset_gs()
        self.stack = []

    def reset_gs(self):
        self.gs = GS()
        u = self.unit()
        self.gs.ctm = (u[0], 0.0, 0.0, u[1], 0.0, 0.0)

    def end_page(self, a, b, e):
        if self.page is not None:
            self.pages.append(self.page)
            c = a.get(49, 1)
            if isinstance(c, int) and c > 1:
                self.doc.copies = max(self.doc.copies, c)
            self.page = None

    def end_session(self, a, b, e):
        if self.page is not None:
            self.end_page({}, b"", e)

    def push(self, a, b, e):
        self.stack.append(self.gs.copy())

    def pop(self, a, b, e):
        if self.stack:
            self.gs = self.stack.pop()

    # fonts
    def begin_font(self, a, b, e):
        self.fname = bytes(a[168]) if isinstance(a[168], (bytes, bytearray)) else struct.pack("<%dH" % len(a[168]), *a[168])
        self.fbuf = bytearray()

    def read_font(self, a, b, e):
        self.fbuf += b

    def end_font(self, a, b, e):
        h = bytes(self.fbuf)
        seg = segments(h, 8)
        tech = h[4] if len(h) > 4 else 1
        name = self.fname.decode("latin-1").strip()
        if tech == 254 or b"BR" in seg:
            dpi = struct.unpack(">H", seg[b"BR"][:2])[0] if len(seg.get(b"BR", b"")) >= 2 else 600
            f = ttf.SoftBitmapFont(name, dpi)
        else:
            f = ttf.SoftOutlineFont(name, gt_tables(seg.get(b"GT", b"")))
        f.symset = struct.unpack_from(">H", h, 2)[0] if len(h) >= 4 else 0
        self.fonts[self.fname] = f
        self.doc.softfonts.append(f)

    def begin_char(self, a, b, e):
        n = a[168]
        self.cfont = self.fonts.get(bytes(n) if isinstance(n, (bytes, bytearray)) else struct.pack("<%dH" % len(n), *n))
        self.cbuf = bytearray()
        self.ccode = 0

    def read_char(self, a, b, e):
        if 162 in a:
            self.ccode = a[162]
        self.cbuf += b
        if len(self.cbuf) >= a.get(163, 0):
            self.finish_char()

    def finish_char(self):
        d, f = bytes(self.cbuf), self.cfont
        self.cbuf = bytearray()
        if f is None or len(d) < 4:
            return
        if d[0] == 0 and f.kind == "bitmap":
            left, top, w, h = struct.unpack_from(">hhHH", d, 2)
            st = (w + 7) // 8
            rows = [d[10 + i * st:10 + (i + 1) * st].ljust(st, b"\0") for i in range(h)]
            f.add(self.ccode, w, h, left, top, w + max(left, 0), rows)
        elif d[0] == 1 and f.kind == "outline":
            c = d[1]
            if c == 0:
                gid = struct.unpack_from(">H", d, 4)[0]
                f.add(self.ccode, gid, d[6:])
            elif c == 1:
                lsb, adv, gid = struct.unpack_from(">hHH", d, 4)
                f.add(self.ccode, gid, d[10:], (lsb, adv))
            else:
                lsb, adv, _tsb, gid = struct.unpack_from(">hHhH", d, 4)
                f.add(self.ccode, gid, d[12:], (lsb, adv))

    def end_char(self, a, b, e):
        if getattr(self, "cbuf", None):
            self.finish_char()

    def set_font(self, a, b, e):
        if 141 in a:  # PCL font selection string inside XL
            import pcl5
            self.gs.font = pcl5.select_from_string(bytes(a[141]))
            self.gs.csize = float(a.get(166, self.gs.csize))
            return
        n = a[168]
        raw = bytes(n) if isinstance(n, (bytes, bytearray)) else struct.pack("<%dH" % len(n), *n)
        f = self.fonts.get(raw)
        s = a.get(166, self.gs.csize)
        self.gs.csize = float(s)
        if f is not None:
            self.gs.font = ("soft", f, None)
            return
        name = raw.decode("utf-16-le", "replace") if isinstance(n, list) else raw.decode("latin-1")
        fam, bold, ital = symbols.face_of(name)
        self.fontnames.add(name.strip())
        self.gs.font = ("res", ttf.resident(fam, bold, ital), symbols.table(a.get(170, 629)))

    def text(self, a, b, e):
        g = self.gs
        if g.cur is None or g.font is None:
            return
        data = a[171]
        xs, ys = a.get(175), a.get(176)
        kind, f, tab = g.font
        cx, cy = g.cur
        size = g.csize
        ch = (size * g.cscale[0], 0.0, 0.0, size * g.cscale[1], 0.0, 0.0)
        if f.kind == "bitmap":
            q = self.upm[0] / f.dpi
            ch = (q, 0.0, 0.0, q, 0.0, 0.0)
        if g.cshear != (0.0, 0.0):
            ch = mul(ch, (1.0, g.cshear[1], g.cshear[0], 1.0, 0.0, 0.0))
        if g.angle:
            ch = mul(ch, rot(g.angle))
        lin = mul(ch, (1.0, 0.0, 0.0, -1.0, 0.0, 0.0))
        items = []
        for i, code in enumerate(data):
            if kind == "res":
                key = tab(code) if tab else code
                if not f.has(key):
                    key = symbols.fallback(key, f)
                    if key is None:
                        self.doc.missing(code)
                        key = 32
            else:
                key = code
            if kind != "soft" or f.has(key):
                items.append((key,) + apply(g.ctm, cx, cy))
            if xs is not None and i < len(xs):
                cx += xs[i]
            elif xs is None and ys is None:
                dx, dy = apply(ch, f.adv(key), 0)
                cx, cy = cx + dx, cy - dy
            if ys is not None and i < len(ys):
                cy += ys[i]
        g.cur = (cx, cy)
        if items and g.brush is not None:
            m = mul(lin, g.ctm[:4] + (0.0, 0.0))[:4]
            for c, how in paint_ops(g.rop, 0, g.brush):
                self.page.add(Text(f, m, items, c, g.clip, how))
        if kind == "soft":
            for it in items:
                f.used[it[0]] = f.used.get(it[0], 0) + 1

    def text_path(self, a, b, e):
        g = self.gs
        n = len(self.page.ops)
        old, g.brush = g.brush, BLACK
        rop, g.rop = g.rop, 252
        self.text(a, b, e)
        g.brush, g.rop = old, rop
        ops = self.page.ops[n:]
        del self.page.ops[n:]
        inv = self.inverse()
        for t in ops:
            if t.font.kind == "outline":
                for key, x, y in t.items:
                    g.path += map_segs(t.font.glyph(key).segs, mul(tuple(t.m) + (x, y), inv))

    def inverse(self):
        a, b, c, d, e, f = self.gs.ctm
        k = a * d - b * c
        return (d / k, -b / k, -c / k, a / k, (c * f - d * e) / k, (b * e - a * f) / k)

    # path building
    def move(self, x, y):
        g = self.gs
        g.cur = (float(x), float(y))
        g.fresh = True

    def start(self):
        g = self.gs
        if g.cur is None:
            g.cur = (0.0, 0.0)
        if getattr(g, "fresh", True) or not g.path or g.path[-1][0] == "z":
            g.path.append(("m",) + g.cur)
            g.fresh = False

    def points(self, a, b, e):
        n = a[77]
        f, s = {0: ("B", 1), 1: ("b", 1), 2: ("H", 2), 3: ("h", 2)}[a.get(80, 3)]
        n = min(n, len(b) // (2 * s))
        v = struct.unpack_from("%s%d%s" % (e, 2 * n, f), b)
        return list(zip(v[::2], v[1::2]))

    def line(self, a, b, e, rel=False):
        g = self.gs
        pts = self.points(a, b, e) if 77 in a else [a[69]]
        self.start()
        for x, y in pts:
            g.cur = (g.cur[0] + x, g.cur[1] + y) if rel else (float(x), float(y))
            g.path.append(("l",) + g.cur)

    def bezier(self, a, b, e, rel=False):
        g = self.gs
        pts = self.points(a, b, e) if 77 in a else [a[81], a[82], a[69]]
        self.start()
        for i in range(0, len(pts) - 2, 3):
            q = pts[i:i + 3]
            if rel:
                q = [(g.cur[0] + x, g.cur[1] + y) for x, y in q]
            g.path.append(("c",) + tuple(float(v) for p in q for v in p))
            g.cur = (float(q[2][0]), float(q[2][1]))

    def _arc(self, a, kind):
        import math
        x0, y0, x1, y1 = a[66]
        cx, cy, rx, ry = (x0 + x1) / 2.0, (y0 + y1) / 2.0, abs(x1 - x0) / 2.0, abs(y1 - y0) / 2.0
        s, t = a[79], a[69]

        def ang(p):
            return math.degrees(math.atan2((p[1] - cy) / (ry or 1), (p[0] - cx) / (rx or 1)))
        a0, a1 = ang(s), ang(t)
        cw = a.get(65, 1) == 0
        sweep = (a1 - a0) % 360 if cw else -((a0 - a1) % 360)
        if abs(sweep) < 1e-9:
            sweep = 360.0 if cw else -360.0
        segs = arc_segs(cx, cy, rx, ry, a0, sweep)
        if kind == "pie":
            segs = [("m", cx, cy), ("l",) + segs[0][1:]] + segs[1:]
        if kind != "arc":
            segs.append(("z",))
        return segs

    def shape(self, segs, path):
        g = self.gs
        if path:
            g.path += segs
        else:
            g.path = segs
            self.paint(segs)
        g.fresh = True

    def ellipse(self, a):
        x0, y0, x1, y1 = a[66]
        return arc_segs((x0 + x1) / 2.0, (y0 + y1) / 2.0, abs(x1 - x0) / 2.0, abs(y1 - y0) / 2.0, 180, -360) + [("z",)]

    def round_rect(self, a):
        x0, y0, x1, y1 = a[66]
        w, h = a[68]
        rx, ry = min(w / 2.0, abs(x1 - x0) / 2.0), min(h / 2.0, abs(y1 - y0) / 2.0)
        s = [("m", x0 + rx, y0), ("l", x1 - rx, y0)] + arc_segs(x1 - rx, y0 + ry, rx, ry, -90, 90, False)
        s += [("l", x1, y1 - ry)] + arc_segs(x1 - rx, y1 - ry, rx, ry, 0, 90, False)
        s += [("l", x0 + rx, y1)] + arc_segs(x0 + rx, y1 - ry, rx, ry, 90, 90, False)
        s += [("l", x0, y0 + ry)] + arc_segs(x0 + rx, y0 + ry, rx, ry, 180, 90, False) + [("z",)]
        return s

    def close(self, a, b, e):
        g = self.gs
        if g.path and g.path[-1][0] != "z":
            g.path.append(("z",))
            for s in reversed(g.path):
                if s[0] == "m":
                    g.cur = (s[1], s[2])
                    break

    def new_path(self, a, b, e):
        self.gs.path = []
        self.gs.fresh = True

    def clip_to(self, segs, a, intersect):
        g = self.gs
        eo = g.clipeo
        if a.get(83, 0) == 1:  # outside of the path
            segs = map_segs(segs, g.ctm) + rect_segs(-10, -10, self.page.w + 10, self.page.h + 10)
            eo = True
        else:
            segs = map_segs(segs, g.ctm)
        new = (segs, eo)
        g.clip = (g.clip or []) + [new] if intersect else [new]

    # images
    def begin_image(self, a, b, e, pat=False):
        self.im = dict(depth={0: 1, 1: 4, 2: 8}.get(a.get(98, 0), 1), mapping=a.get(100, 0), w=a[108], h=a[107],
                       dest=a.get(103), rows=[], pat=pat, pid=a.get(105), jpeg=[])

    def read_image(self, a, b, e):
        im = self.im
        w, h, d = im["w"], a.get(99, 0), im["depth"]
        comps = 3 if im["mapping"] == 0 and self.gs.space in (2, 6) else 1
        raw = (w * comps * d + 7) // 8
        pad = a.get(110, 4) or 1
        st = (raw + pad - 1) // pad * pad
        c = a.get(101, 0)
        im["comps"] = comps
        if c == 2:
            if b[:2] != b"\xff\xd8":
                self.doc.damaged("a JPEG picture is damaged and can't be shown")
            im["jpeg"].append((a.get(109, 0), h, bytes(b)))
            return
        rows = []
        if c == 3:
            p, seed = 0, bytes(raw)
            for _ in range(h):
                if p + 2 > len(b):
                    break
                n = struct.unpack_from(e + "H", b, p)[0]
                seed = delta(b[p + 2:p + 2 + n], seed)[:raw]
                rows.append(seed)
                p += 2 + n
        else:
            buf = packbits(b, st * h) if c == 1 else b
            rows = [buf[i * st:i * st + raw] for i in range(h)]
        if len(rows) < h or (rows and len(rows[-1]) < raw):
            self.doc.damaged("a picture is cut short")
        im["rows"] += [r.ljust(raw, b"\xff" if comps == 3 or d == 8 else b"\0") for r in rows]

    def decoded(self):
        """-> (kind, data, w, h): 'bits' (1 = white), 'gray' or 'rgb'."""
        im, g = self.im, self.gs
        w, rows, d = im["w"], im["rows"], im["depth"]
        h = len(rows)
        pal = g.palette
        if im["mapping"] == 1 and pal:
            if d == 1 and len(pal) >= 2 and pal[0] == (0, 0, 0) and pal[1] == (255, 255, 255):
                return "bits", b"".join(rows), w, h
            if d == 1 and len(pal) >= 2 and pal[1] == (0, 0, 0) and pal[0] == (255, 255, 255):
                return "bits", invert(b"".join(rows)), w, h
            return "rgb", palette_rgb(b"".join(expand(r, d, w) for r in rows), pal), w, h
        if im.get("comps") == 3:
            if d == 8:
                return "rgb", b"".join(r[:3 * w] for r in rows), w, h
            k = 255 // ((1 << d) - 1)
            t = bytes(min(255, v * k) for v in range(256))
            return "rgb", b"".join(expand(r, d, 3 * w).translate(t) for r in rows), w, h
        if d == 1:
            return "bits", b"".join(rows), w, h
        k = 255 // ((1 << d) - 1)
        t = bytes(min(255, v * k) for v in range(256))
        return "gray", b"".join(expand(r, d, w).translate(t) for r in rows), w, h

    def end_image(self, a, b, e):
        im, g = self.im, self.gs
        cur = g.cur or (0.0, 0.0)
        dw, dh = im["dest"] or (im["w"], im["h"])
        for start, h, blob in im["jpeg"]:
            m = mul((dw, 0, 0, dh * h / float(im["h"]), cur[0], cur[1] + dh * start / float(im["h"])), g.ctm)
            self.page.add(Image(m, im["w"], h, "jpeg", blob, clip=g.clip))
        if not im["rows"]:
            return
        kind, data, w, h = self.decoded()
        m = mul((dw, 0, 0, dh * h / float(im["h"]), cur[0], cur[1]), g.ctm)
        draw_source(self.page, m, w, h, kind, data, g.rop, g.brush if g.brush is not None else BLACK, g.stx, g.clip)

    def end_pattern(self, a, b, e):
        im = self.im
        if not im["rows"]:
            return
        kind, data, w, h = self.decoded()
        dest = im["dest"]
        if kind == "bits":
            st = (w + 7) // 8
            data = invert(data)
            rows = [data[i * st:(i + 1) * st] for i in range(h)]
            self.patterns[im["pid"]] = (w, h, rows, dest, True)
        else:
            if kind == "gray":
                data = palette_rgb(data, [(v, v, v) for v in range(256)])
            self.patterns[im["pid"]] = (w, h, [data[i * 3 * w:(i + 1) * 3 * w] for i in range(h)], dest, False)

    def color_space(self, a, b, e):
        g = self.gs
        if 3 in a:
            g.space = a[3]
        elif 17 in a or 18 in a:
            g.space = 2
        g.palette = None
        if 6 in a:
            d = a[6] if isinstance(a[6], bytes) else bytes(self.chan(v) for v in a[6])
            if g.space == 1:
                g.palette = [(v, v, v) for v in d]
            else:
                g.palette = [tuple(d[i:i + 3]) for i in range(0, len(d) - 2, 3)]

    def dash(self, a, b, e):
        g = self.gs
        if 78 in a or 74 not in a:
            g.dash = None
        else:
            v = [float(x) for x in a[74]]
            g.dash = (v, float(a.get(67, 0))) if sum(v) > 0 else None

    # streams
    def begin_stream(self, a, b, e):
        self.sname, self.sbuf = bytes(a[139]) if isinstance(a[139], bytes) else repr(a[139]), bytearray()

    def read_stream(self, a, b, e):
        self.sbuf += b

    def end_stream(self, a, b, e):
        self.streams[self.sname] = bytes(self.sbuf)

    def exec_stream(self, a, b, e):
        n = bytes(a[139]) if isinstance(a[139], bytes) else repr(a[139])
        s = self.streams.get(n)
        if s is None or self.depth > 8:
            self.note("a stored form the file refers to is missing" if s is None else "stored forms call each other too deeply")
            return
        self.depth += 1
        i, en = header(s)
        self.run(s, i or 0, None, en or e)
        self.depth -= 1

    def passthrough(self, a, b, e):
        import pcl5
        r = getattr(self, "p5", None)
        if r is None:
            r = self.p5 = pcl5.Reader(self.doc)
        r.embed(self.page, b)

    def set_ctm(self, m):
        self.gs.ctm = mul(m, self.gs.ctm)


def draw_source(page, m, w, h, kind, data, rop, t, transparent, clip):
    """Put a raster on the page following the printer's raster operation."""
    if kind == "bits":  # 1 = white, 0 = ink
        ink = invert(data)
        if w % 8:  # clear the padding bits
            st = (w + 7) // 8
            last = 0xFF << (8 - w % 8) & 0xFF
            fix = bytes(v & last for v in range(256))
            ink = bytearray(ink)
            ink[st - 1::st] = bytes(ink[st - 1::st]).translate(fix)
            ink = bytes(ink)
            data = bytearray(data)
            data[st - 1::st] = bytes(data[st - 1::st]).translate(fix)
            data = bytes(data)
        if not transparent:
            for c, how in paint_ops(rop, 1, t):
                if c == (255, 255, 255) and how is None:
                    page.add(Image(m, w, h, "mask", data, c, clip=clip, rop=how))
                elif how != "and" or c != (255, 255, 255):
                    page.add(Image(m, w, h, "mask", data, c, clip=clip, rop=how))
        for c, how in paint_ops(rop, 0, t):
            page.add(Image(m, w, h, "mask", ink, c, clip=clip, rop=how))
        return
    how = image_ops(rop, t)
    if how == "skip":
        return
    page.add(Image(m, w, h, kind, data, key=transparent, clip=clip, rop=how))


def header(data, p=0):
    """Find ') HP-PCL XL;...' -> (offset after the header line, byte order)."""
    i = data.find(b" HP-PCL XL;", p)
    if i < 1:
        return None, None
    e = {40: ">", 41: "<"}.get(data[i - 1])
    j = data.find(b"\n", i)
    return (len(data) if j < 0 else j + 1), e


def _set(name, attr, conv=lambda v: v):
    def f(self, a, b, e):
        setattr(self.gs, name, conv(a[attr]))
    return f


def _nop(self, a, b, e):
    pass


def _cursor(self, a, b, e):
    self.move(*a[76])


def _cursor_rel(self, a, b, e):
    c = self.gs.cur or (0.0, 0.0)
    self.move(c[0] + a[76][0], c[1] + a[76][1])


_OPS = {
    0x41: Reader.begin_session, 0x42: Reader.end_session, 0x43: Reader.begin_page, 0x44: Reader.end_page,
    0x47: _nop, 0x48: _nop, 0x49: _nop, 0x46: _nop, 0x4A: _nop, 0x4B: _nop,
    0x4F: Reader.begin_font, 0x50: Reader.read_font, 0x51: Reader.end_font,
    0x52: Reader.begin_char, 0x53: Reader.read_char, 0x54: Reader.end_char, 0x55: _nop, 0x56: _nop,
    0x57: _nop, 0x58: _nop, 0x59: _nop, 0x5A: _nop,
    0x5B: Reader.begin_stream, 0x5C: Reader.read_stream, 0x5D: Reader.end_stream, 0x5E: Reader.exec_stream, 0x5F: _nop,
    0x60: Reader.pop, 0x61: Reader.push,
    0x62: lambda s, a, b, e: s.clip_to(s.gs.path, a, False),
    0x63: lambda s, a, b, e: setattr(s.gs, "brush", s.color(a, s.gs.brush, 4, "brush")),
    0x64: _set("angle", 161, float), 0x65: _set("cscale", 164, tuple), 0x66: _set("cshear", 165, tuple),
    0x67: lambda s, a, b, e: s.clip_to(s.gs.path, a, True),
    0x68: lambda s, a, b, e: s.clip_to(rect_segs(*a[66]), a, False),
    0x69: lambda s, a, b, e: setattr(s.gs, "clip", None),
    0x6A: Reader.color_space, 0x6B: _cursor, 0x6C: _cursor_rel, 0x6D: _nop,
    0x6E: _set("evenodd", 70, lambda v: v == 1), 0x6F: Reader.set_font, 0x70: Reader.dash,
    0x71: _set("cap", 71), 0x72: _set("join", 72), 0x73: _set("miter", 73, float),
    0x74: lambda s, a, b, e: setattr(s.gs, "ctm", (s.unit()[0], 0.0, 0.0, s.unit()[1], 0.0, 0.0)),
    0x75: lambda s, a, b, e: s.set_ctm((1, 0, 0, 1, a[42][0], a[42][1])),
    0x76: lambda s, a, b, e: s.set_ctm(rot(-a[41])),
    0x77: lambda s, a, b, e: s.page_scale(a),
    0x78: _nop, 0x79: lambda s, a, b, e: setattr(s.gs, "pen", s.color(a, s.gs.pen, 5, "pen")),
    0x7A: _set("width", 75, float), 0x7B: _set("rop", 44), 0x7C: _set("stx", 45, lambda v: v == 1),
    0x7D: _nop, 0x7E: _nop, 0x7F: _set("clipeo", 84, lambda v: v == 1),
    0x80: lambda s, a, b, e: s.path_to_clip(), 0x81: _nop, 0x92: _nop,
    0x84: Reader.close, 0x85: Reader.new_path, 0x86: lambda s, a, b, e: s.paint(s.gs.path),
    0x91: lambda s, a, b, e: s.shape(s._arc(a, "arc"), True),
    0x93: Reader.bezier, 0x95: lambda s, a, b, e: s.bezier(a, b, e, True),
    0x96: lambda s, a, b, e: s.shape(s._arc(a, "chord"), False), 0x97: lambda s, a, b, e: s.shape(s._arc(a, "chord"), True),
    0x98: lambda s, a, b, e: s.shape(s.ellipse(a), False), 0x99: lambda s, a, b, e: s.shape(s.ellipse(a), True),
    0x9B: Reader.line, 0x9D: lambda s, a, b, e: s.line(a, b, e, True),
    0x9E: lambda s, a, b, e: s.shape(s._arc(a, "pie"), False), 0x9F: lambda s, a, b, e: s.shape(s._arc(a, "pie"), True),
    0xA0: lambda s, a, b, e: s.shape(rect_segs(*[float(v) for v in a[66]]), False),
    0xA1: lambda s, a, b, e: s.shape(rect_segs(*[float(v) for v in a[66]]), True),
    0xA2: lambda s, a, b, e: s.shape(s.round_rect(a), False), 0xA3: lambda s, a, b, e: s.shape(s.round_rect(a), True),
    0xA8: Reader.text, 0xA9: Reader.text_path,
    0xB0: Reader.begin_image, 0xB1: Reader.read_image, 0xB2: Reader.end_image,
    0xB3: lambda s, a, b, e: s.begin_image(a, b, e, True), 0xB4: Reader.read_image, 0xB5: Reader.end_pattern,
    0xB6: _nop, 0xB8: _nop, 0xB9: lambda s, a, b, e: s.scanline(a, b, e), 0xBF: Reader.passthrough,
}
_DRAW = {t for t in _OPS if 0x60 <= t <= 0xB2 and t not in (0x6A,)} | {0xB6, 0xB8, 0xB9, 0xBF}


def _page_scale(self, a):
    if 43 in a:
        self.set_ctm((float(a[43][0]), 0, 0, float(a[43][1]), 0, 0))
    if 137 in a:
        k = MEASURE.get(a.get(134, 0), 72.0)
        u = self.unit()
        self.set_ctm((k / a[137][0] / u[0], 0, 0, k / a[137][1] / u[1], 0, 0))


def _path_to_clip(self):
    """The clip outline becomes the current path."""
    if self.gs.clip:
        self.gs.path = map_segs(self.gs.clip[-1][0], self.inverse())


def _scanline(self, a, b, e):
    """ScanLineRel: rows of horizontal runs, painted with the brush."""
    f, s = {0: ("B", 1), 1: ("b", 1), 2: ("H", 2), 3: ("h", 2)}.get(b[0] if b else 3, ("h", 2))
    g = self.gs
    x, y = g.cur or (0.0, 0.0)
    segs, p = [], 1
    # xstart is relative to the last run start; each line begins with its number of pairs
    for _ in range(a.get(115, 1)):
        n = struct.unpack_from(e + "H", b, p)[0]
        p += 2
        for _q in range(n):
            dx, w = struct.unpack_from(e + f * 2, b, p)
            p += 2 * s
            x += dx
            segs += rect_segs(x, y, x + w, y + 1)
            x += w
        y += 1
    g.cur = (x, y)
    old, g.evenodd = g.evenodd, False
    self.paint(segs, stroke=False)
    g.evenodd = old


Reader.page_scale = _page_scale
Reader.path_to_clip = _path_to_clip
Reader.scanline = _scanline


def read(data, doc, start=0):
    """start is at (or a little before) the stream header. -> (Reader, position after the session)"""
    r = Reader(doc)
    p, e = header(data, start)
    if p is None:
        raise XLError("no PCL XL header")
    if e is None:
        doc.damaged("text-form PCL XL isn't supported")
        return r, len(data)
    line = data[max(start, data.rfind(b"\n", start, p - 1) + 1):p]
    parts = line.split(b";")
    if len(parts) >= 3:
        r.version = b".".join(x.strip() for x in parts[1:3]).decode("latin-1", "replace")
    p = r.run(data, p, None, e)
    r.end_session({}, b"", e)
    return r, p
