"""The page model every reader writes to and every output reads from.

Page coordinates are points (1/72 inch) from the top left corner, y down.
Matrices are (a, b, c, d, e, f): x' = a*x + c*y + e, y' = b*x + d*y + f.
"""
import math

IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m, n):
    """Apply m first, then n."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


def rot(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    if deg % 90 == 0:
        c, s = round(c), round(s)
    return (float(c), float(s), float(-s), float(c), 0.0, 0.0)


def apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def scale_of(m):
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 0.0


def map_segs(segs, m):
    a, b, c, d, e, f = m
    out = []
    for s in segs:
        k = s[0]
        if k == "z":
            out.append(s)
        elif k == "c":
            out.append(("c", a * s[1] + c * s[2] + e, b * s[1] + d * s[2] + f, a * s[3] + c * s[4] + e,
                        b * s[3] + d * s[4] + f, a * s[5] + c * s[6] + e, b * s[5] + d * s[6] + f))
        else:
            out.append((k, a * s[1] + c * s[2] + e, b * s[1] + d * s[2] + f))
    return out


def rect_segs(x0, y0, x1, y1):
    return [("m", x0, y0), ("l", x1, y0), ("l", x1, y1), ("l", x0, y1), ("z",)]


def poly_segs(pts, close=True):
    out = [("m",) + tuple(pts[0])] + [("l",) + tuple(p) for p in pts[1:]]
    if close:
        out.append(("z",))
    return out


def arc_segs(cx, cy, rx, ry, a0, sweep, move=True):
    """Ellipse arc in Bezier pieces; angles in degrees, positive sweep = increasing angle in the caller's axes."""
    n = max(1, int(math.ceil(abs(sweep) / 45.0 - 1e-9)))
    st = math.radians(sweep / n)
    k = 4.0 / 3.0 * math.tan(st / 4)
    t = math.radians(a0)
    out = []
    x, y = cx + rx * math.cos(t), cy + ry * math.sin(t)
    if move:
        out.append(("m", x, y))
    for _ in range(n):
        t2 = t + st
        out.append(("c", cx + rx * (math.cos(t) - k * math.sin(t)), cy + ry * (math.sin(t) + k * math.cos(t)),
                    cx + rx * (math.cos(t2) + k * math.sin(t2)), cy + ry * (math.sin(t2) - k * math.cos(t2)),
                    cx + rx * math.cos(t2), cy + ry * math.sin(t2)))
        t = t2
    return out


def flatten(segs, tol=0.1):
    """Path -> list of (points, closed)."""
    out = []
    cur = []
    start = None
    for s in segs:
        k = s[0]
        if k == "m":
            if cur:
                out.append((cur, False))
            start = (s[1], s[2])
            cur = [start]
            continue
        if k == "z":
            if cur:
                out.append((cur, True))
            cur = []
            continue
        if not cur:
            cur = [start or (s[1], s[2])]
        if k == "l":
            cur.append((s[1], s[2]))
        else:
            x0, y0 = cur[-1]
            _, x1, y1, x2, y2, x3, y3 = s
            d = abs(x0 - 2 * x1 + x2) + abs(y0 - 2 * y1 + y2) + abs(x1 - 2 * x2 + x3) + abs(y1 - 2 * y2 + y3)
            n = min(64, max(1, int(math.ceil(math.sqrt(d / max(tol, 1e-6)) * 0.7))))
            for i in range(1, n + 1):
                t = i / n
                u = 1 - t
                a, b, c, e = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
                cur.append((a * x0 + b * x1 + c * x2 + e * x3, a * y0 + b * y1 + c * y2 + e * y3))
    if cur:
        out.append((cur, False))
    return out


class Pattern:
    """A repeating tile. rows: list of bytes, 1 bit per pixel (1 = ink), or RGB bytes when rgb is True.
    m maps tile pixels to page points."""
    __slots__ = ("w", "h", "rows", "rgb", "m", "color")

    def __init__(self, w, h, rows, m, color=(0, 0, 0), rgb=False):
        self.w, self.h, self.rows, self.m, self.color, self.rgb = w, h, rows, m, color, rgb


class Path:
    __slots__ = ("segs", "fill", "evenodd", "stroke", "width", "cap", "join", "miter", "dash", "clip", "rop")

    def __init__(self, segs, fill=None, evenodd=False, stroke=None, width=0.0, cap=0, join=0, miter=10.0, dash=None,
                 clip=None, rop=None):
        self.segs, self.fill, self.evenodd, self.stroke = segs, fill, evenodd, stroke
        self.width, self.cap, self.join, self.miter, self.dash = width, cap, join, miter, dash
        self.clip, self.rop = clip, rop


class Text:
    """A run of glyphs from one font. m = 2x2 part mapping glyph units (y up) to page points; items = [(key, x, y)]."""
    __slots__ = ("font", "m", "items", "fill", "clip", "rop")

    def __init__(self, font, m, items, fill, clip=None, rop=None):
        self.font, self.m, self.items, self.fill, self.clip, self.rop = font, m, items, fill, clip, rop


class Image:
    """kind: 'mask' (1 bit, 1 = paint with fill), 'gray' (8 bit), 'rgb' (24 bit). m maps the unit square
    (0,0 top left, 1,1 bottom right) to the page. key = True: white pixels are see-through."""
    __slots__ = ("m", "w", "h", "kind", "data", "fill", "key", "clip", "rop")

    def __init__(self, m, w, h, kind, data, fill=(0, 0, 0), key=False, clip=None, rop=None):
        self.m, self.w, self.h, self.kind, self.data = m, w, h, kind, data
        self.fill, self.key, self.clip, self.rop = fill, key, clip, rop


class Page:
    def __init__(self, w, h, label=""):
        self.w, self.h = float(w), float(h)
        self.ops = []
        self.label = label
        self.source = ""

    def add(self, op):
        self.ops.append(op)

    def transform(self, m, w, h):
        """Used to turn or resize a finished page."""
        clips = {}

        def tc(c):
            if c is None:
                return None
            if id(c) not in clips:
                clips[id(c)] = [(map_segs(s, m), eo) for s, eo in c]
            return clips[id(c)]

        def tf(f):
            return Pattern(f.w, f.h, f.rows, mul(f.m, m), f.color, f.rgb) if isinstance(f, Pattern) else f

        k = scale_of(m)
        for op in self.ops:
            op.clip = tc(op.clip)
            if isinstance(op, Path):
                op.segs = map_segs(op.segs, m)
                op.fill = tf(op.fill)
                op.stroke = tf(op.stroke)
                op.width *= k
                if op.dash:
                    op.dash = ([v * k for v in op.dash[0]], op.dash[1] * k)
            elif isinstance(op, Text):
                a = mul(tuple(op.m) + (0, 0), m[:4] + (0, 0))
                op.m = a[:4]
                op.items = [(key,) + apply(m, x, y) for key, x, y in op.items]
                op.fill = tf(op.fill)
            else:
                op.m = mul(op.m, m)
                op.fill = tf(op.fill)
        self.w, self.h = float(w), float(h)

    def bbox(self):
        """Rough box around everything drawn."""
        x0 = y0 = 1e18
        x1 = y1 = -1e18

        def pt(x, y, r=0.0):
            nonlocal x0, y0, x1, y1
            x0, y0 = min(x0, x - r), min(y0, y - r)
            x1, y1 = max(x1, x + r), max(y1, y + r)

        for op in self.ops:
            if isinstance(op, Path):
                if op.fill == (255, 255, 255) and not op.stroke:
                    continue
                r = op.width / 2 if op.stroke else 0
                for s in op.segs:
                    for i in range(1, len(s), 2):
                        pt(s[i], s[i + 1], r)
            elif isinstance(op, Text):
                size = math.hypot(op.m[2], op.m[3]) * (1 if op.font.kind == "outline" else 20)
                for _k, x, y in op.items:
                    pt(x, y, size * 0.8)
            else:
                for u, v in ((0, 0), (1, 0), (0, 1), (1, 1)):
                    pt(*apply(op.m, u, v))
        return None if x1 < x0 else (x0, y0, x1, y1)


def page_text(page):
    """Reading-order text of a page: glyphs grouped by direction and baseline, gaps turned into spaces."""
    lines = {}
    for op in page.ops:
        if not isinstance(op, Text) or (isinstance(op.fill, tuple) and min(op.fill) > 250):
            continue
        ax, ay = op.m[0], op.m[1]
        ln = math.hypot(ax, ay)
        if not ln:
            continue
        ux, uy = ax / ln, ay / ln
        ang = int(round(math.degrees(math.atan2(uy, ux)))) % 360
        size = math.hypot(op.m[2], op.m[3]) * (1.0 if op.font.kind == "outline" else op.font.dpi / 7.2)
        for key, x, y in op.items:
            u = op.font.uni(key)
            if not u:
                continue
            along = x * ux + y * uy
            across = -x * uy + y * ux
            lines.setdefault(ang, []).append((across, along, op.font.adv(key) * ln, max(size, 1.0), u))
    out = []
    for ang in sorted(lines, key=lambda a: (a != 0, a)):
        gl = sorted(lines[ang], key=lambda g: g[0])
        rows, cur, base = [], [], None
        for g in gl:
            if base is None or g[0] - base > max(1.2, 0.25 * min(g[3], cur[-1][3] if cur else g[3])):
                if cur:
                    rows.append((base, cur))
                cur, base = [], g[0]
            cur.append(g)
        if cur:
            rows.append((base, cur))
        prev = None
        for base, r in rows:
            r.sort(key=lambda g: g[1])
            s, end, last = "", None, None
            for g in r:
                if last and g[4] == last[4] and abs(g[1] - last[1]) < 0.15 * g[3]:
                    continue  # the same letter struck twice for bold
                if end is not None and g[4] != " " and not s.endswith(" "):
                    gap = g[1] - end
                    if gap > 1.6 * g[3]:
                        s += "   "
                    elif gap > 0.17 * g[3]:
                        s += " "
                s += g[4]
                end = g[1] + g[2]
                last = g
            if prev is not None and base - prev > 2.2 * r[0][3] and out and out[-1]:
                out.append("")
            prev = base
            s = s.rstrip()
            if s.strip():
                out.append(s)
    return "\n".join(out)
