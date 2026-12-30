"""TrueType outlines: the bundled fonts, and fonts a printer driver put inside the print file (standard library only)."""
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))


class Glyph:
    """adv in em units; segs = [('m',x,y),('l',x,y),('c',x1,y1,x2,y2,x,y),('z',)] in em units, y up;
    or bitmap = (w, h, left, top, rows) in pixels, y up, with adv in pixels."""
    __slots__ = ("adv", "segs", "bitmap")

    def __init__(self, adv, segs=None, bitmap=None):
        self.adv = adv
        self.segs = segs or []
        self.bitmap = bitmap


def _s16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def parse_glyf(data, get, scale, depth=0):
    """Glyph description bytes -> list of contours [(x, y, on)] in font units."""
    if len(data) < 10 or depth > 6:
        return []
    n = _s16(data, 0)
    if n >= 0:
        if n == 0:
            return []
        ends = [_u16(data, 10 + 2 * i) for i in range(n)]
        np = ends[-1] + 1
        p = 10 + 2 * n
        p += 2 + _u16(data, p)
        flags = []
        while len(flags) < np:
            f = data[p]
            p += 1
            flags.append(f)
            if f & 8:
                r = data[p]
                p += 1
                flags.extend([f] * r)
        flags = flags[:np]
        xs, v = [], 0
        for f in flags:
            if f & 2:
                d = data[p]
                p += 1
                v += d if f & 16 else -d
            elif not f & 16:
                v += _s16(data, p)
                p += 2
            xs.append(v)
        ys, v = [], 0
        for f in flags:
            if f & 4:
                d = data[p]
                p += 1
                v += d if f & 32 else -d
            elif not f & 32:
                v += _s16(data, p)
                p += 2
            ys.append(v)
        out, s = [], 0
        for e in ends:
            out.append([(xs[i], ys[i], flags[i] & 1) for i in range(s, e + 1)])
            s = e + 1
        return out
    out = []
    p = 10
    while True:
        fl, gid = _u16(data, p), _u16(data, p + 2)
        p += 4
        if fl & 1:
            dx, dy = _s16(data, p), _s16(data, p + 2)
            p += 4
        else:
            dx, dy = struct.unpack_from(">bb", data, p)
            p += 2
        a, b, c, d = 1.0, 0.0, 0.0, 1.0
        if fl & 8:
            a = d = _s16(data, p) / 16384.0
            p += 2
        elif fl & 0x40:
            a, d = _s16(data, p) / 16384.0, _s16(data, p + 2) / 16384.0
            p += 4
        elif fl & 0x80:
            a, b, c, d = (_s16(data, p + 2 * i) / 16384.0 for i in range(4))
            p += 8
        sub = get(gid)
        if sub:
            cs = parse_glyf(sub, get, scale, depth + 1)
            if not fl & 2:  # matched points
                dx = dy = 0
            for ct in cs:
                out.append([(x * a + y * c + dx, x * b + y * d + dy, on) for x, y, on in ct])
        if not fl & 0x20:
            break
    return out


def contours_to_segs(contours, upm):
    k = 1.0 / upm
    segs = []
    for ct in contours:
        n = len(ct)
        if n < 2:
            continue
        # start on an on-curve point
        st = next((i for i in range(n) if ct[i][2]), None)
        if st is None:
            x0, y0 = (ct[0][0] + ct[-1][0]) / 2.0, (ct[0][1] + ct[-1][1]) / 2.0
            pts = list(ct)
        else:
            x0, y0 = ct[st][0], ct[st][1]
            pts = ct[st + 1:] + ct[:st]
        segs.append(("m", x0 * k, y0 * k))
        cx, cy = x0, y0
        ctrl = None

        def quad(qx, qy, x, y):
            segs.append(("c", (cx + 2 * qx) / 3.0 * k, (cy + 2 * qy) / 3.0 * k,
                         (x + 2 * qx) / 3.0 * k, (y + 2 * qy) / 3.0 * k, x * k, y * k))

        for x, y, on in pts:
            if on:
                if ctrl:
                    quad(ctrl[0], ctrl[1], x, y)
                    ctrl = None
                else:
                    segs.append(("l", x * k, y * k))
                cx, cy = x, y
            else:
                if ctrl:
                    mx, my = (ctrl[0] + x) / 2.0, (ctrl[1] + y) / 2.0
                    quad(ctrl[0], ctrl[1], mx, my)
                    cx, cy = mx, my
                ctrl = (x, y)
        if ctrl:
            quad(ctrl[0], ctrl[1], x0, y0)
        segs.append(("z",))
    return segs


class TTFont:
    """A complete .ttf file (the bundled fonts)."""

    def __init__(self, data):
        self.d = data
        self.t = {}
        for i in range(_u16(data, 4)):
            tag, _c, off, ln = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            self.t[tag.decode("latin-1")] = (off, ln)
        h = self.t["head"][0]
        self.upm = _u16(data, h + 18)
        self.long = _s16(data, h + 50)
        self.nhm = _u16(data, self.t["hhea"][0] + 34)
        self.cmap = self._cmap()
        self.cache = {}

    def _cmap(self):
        o = self.t["cmap"][0]
        off = struct.unpack_from(">I", self.d, o + 8)[0] + o
        sc = _u16(self.d, off + 6) // 2
        out = {}
        for i in range(sc):
            end = _u16(self.d, off + 14 + 2 * i)
            st = _u16(self.d, off + 16 + 2 * sc + 2 * i)
            dl = _u16(self.d, off + 16 + 4 * sc + 2 * i)
            ro = off + 16 + 6 * sc + 2 * i
            r = _u16(self.d, ro)
            for c in range(st, end + 1):
                if c == 0xFFFF:
                    continue
                g = (c + dl) & 0xFFFF if r == 0 else _u16(self.d, ro + r + 2 * (c - st))
                if r and g:
                    g = (g + dl) & 0xFFFF
                if g:
                    out[c] = g
        return out

    def _glyf(self, gid):
        lo = self.t["loca"][0]
        if self.long:
            a, b = struct.unpack_from(">II", self.d, lo + 4 * gid)
        else:
            a, b = (2 * v for v in struct.unpack_from(">HH", self.d, lo + 2 * gid))
        g = self.t["glyf"][0]
        return self.d[g + a:g + b]

    def adv(self, uni):
        gid = self.cmap.get(uni, 0)
        i = min(gid, self.nhm - 1)
        return _u16(self.d, self.t["hmtx"][0] + 4 * i) / self.upm

    def glyph(self, uni):
        g = self.cache.get(uni)
        if g is None:
            gid = self.cmap.get(uni, 0)
            g = Glyph(self.adv(uni), contours_to_segs(parse_glyf(self._glyf(gid), self._glyf, 1), self.upm))
            self.cache[uni] = g
        return g


_LOADED = {}
_FACES = {
    "sans": ("prnkit-sans-regular", "prnkit-sans-bold", None, None),
    "serif": ("prnkit-serif-regular", "prnkit-serif-bold", "prnkit-serif-italic", "prnkit-serif-bolditalic"),
    "mono": ("prnkit-mono-regular", "prnkit-mono-bold", None, None),
}


class ResidentFont:
    """One of the bundled faces, keyed by Unicode code point. slant is applied by the caller's matrix."""
    kind = "outline"
    upright = 0.0

    def __init__(self, family, bold, italic):
        f = _FACES[family]
        name = f[(2 if italic and f[2] else 0) + (1 if bold else 0)]
        self.slant = 0.21 if italic and not f[2] else 0.0
        self.name = name + ("-oblique" if self.slant else "")
        if name not in _LOADED:
            with open(os.path.join(HERE, "fonts", name + ".ttf"), "rb") as fh:
                _LOADED[name] = TTFont(fh.read())
        self.tt = _LOADED[name]

    def has(self, uni):
        return uni in self.tt.cmap

    def adv(self, uni):
        return self.tt.adv(uni)

    def glyph(self, uni):
        return self.tt.glyph(uni)

    def uni(self, key):
        return chr(key)


_RES = {}


def resident(family, bold=False, italic=False):
    k = (family, bool(bold), bool(italic))
    if k not in _RES:
        _RES[k] = ResidentFont(*k)
    return _RES[k]


class SoftOutlineFont:
    """TrueType pieces downloaded by a driver: tables in 'segments' plus one glyph description per character."""
    kind = "outline"

    def __init__(self, name, tables):
        self.name = name
        self.slant = 0.0
        self.upm = 2048
        self.tables = tables
        if "head" in tables and len(tables["head"]) >= 20:
            self.upm = _u16(tables["head"], 18) or 2048
        self.nhm = _u16(tables["hhea"], 34) if len(tables.get("hhea", b"")) >= 36 else 0
        self.raw = {}      # code -> (gid, glyf bytes)
        self.bygid = {}
        self.metrics = {}  # code -> (lsb, adv) from the character record
        self.cache = {}
        self.unicode = {}  # code -> str, filled in when the text can be worked out
        self.used = {}

    def add(self, code, gid, glyf, metrics=None):
        self.raw[code] = (gid, glyf)
        self.bygid[gid] = glyf
        if metrics:
            self.metrics[code] = metrics
        self.cache.pop(code, None)

    def has(self, code):
        return code in self.raw

    def _loca(self, gid):
        """Some files carry the whole glyf table in the font header instead of per-character records."""
        t = self.tables
        if "loca" not in t or "glyf" not in t:
            return None
        lng = _s16(t["head"], 50)
        try:
            if lng:
                a, b = struct.unpack_from(">II", t["loca"], 4 * gid)
            else:
                a, b = (2 * v for v in struct.unpack_from(">HH", t["loca"], 2 * gid))
        except struct.error:
            return None
        return t["glyf"][a:b]

    def _bytes(self, gid):
        g = self.bygid.get(gid)
        return g if g is not None else self._loca(gid)

    def adv(self, code):
        if code in self.metrics:
            return self.metrics[code][1] / self.upm
        gid = self.raw.get(code, (0,))[0]
        hm = self.tables.get("hmtx", b"")
        if self.nhm and len(hm) >= 4:
            i = min(gid, self.nhm - 1)
            if 4 * i + 2 <= len(hm):
                return _u16(hm, 4 * i) / self.upm
        return 0.5

    def glyph(self, code):
        g = self.cache.get(code)
        if g is None:
            segs = []
            if code in self.raw:
                try:
                    segs = contours_to_segs(parse_glyf(self.raw[code][1], self._bytes, 1), self.upm)
                except (IndexError, struct.error):
                    segs = []
            g = self.cache[code] = Glyph(self.adv(code), segs)
        return g

    def uni(self, code):
        return self.unicode.get(code, "")


class SoftBitmapFont:
    """A bitmap font downloaded by a driver. Glyph sizes are in dots of the font's own resolution."""
    kind = "bitmap"

    def __init__(self, name, dpi):
        self.name = name
        self.dpi = dpi or 300
        self.slant = 0.0
        self.g = {}
        self.unicode = {}
        self.used = {}

    def add(self, code, w, h, left, top, adv, rows):
        self.g[code] = Glyph(adv, bitmap=(w, h, left, top, rows))

    def has(self, code):
        return code in self.g

    def adv(self, code):
        g = self.g.get(code)
        return g.adv if g else 0

    def glyph(self, code):
        return self.g.get(code) or Glyph(0)

    def uni(self, code):
        return self.unicode.get(code, "")
