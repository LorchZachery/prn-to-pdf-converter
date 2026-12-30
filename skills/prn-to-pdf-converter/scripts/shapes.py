"""Recognise letters by their shape (standard library only).

Windows drivers send their own fonts and number the letters any way they like, so the codes in the file don't say
which letter is which. The shapes do: each one is compared with the bundled fonts."""
import math

import ttf
from page import flatten, poly_segs

N = 24
_CHARS = [c for c in range(33, 127)]
_MORE = [c for c in range(161, 256) if c not in (173, 175, 184)] + [
    0x20AC, 0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2026, 0x2122, 0x152, 0x153, 0x160, 0x161, 0x17D, 0x17E, 0x141, 0x142, 0x104,
    0x105, 0x106, 0x107, 0x118, 0x119, 0x143, 0x144, 0x15A, 0x15B, 0x17B, 0x17C, 0x10C, 0x10D, 0x158, 0x159, 0x11E, 0x11F, 0x130, 0x131, 0x15E, 0x15F]
_FACES = [("sans", False, False), ("sans", True, False), ("serif", False, False), ("serif", True, False), ("serif", False, True),
          ("serif", True, True), ("mono", False, False), ("mono", True, False)]
# many sans fonts draw a 1 without a foot, unlike the bundled one
_ONE = {False: [(.37, 0), (.28, 0), (.28, .56), (.215, .51), (.11, .456), (.11, .54), (.24, .62), (.315, .72), (.37, .72)],
        True: [(.39, 0), (.255, 0), (.255, .517), (.17, .455), (.075, .413), (.075, .538), (.2, .61), (.28, .72), (.39, .72)]}
_refs = {}


def _popcount(v):
    return bin(v).count("1")


def of_outline(segs):
    """-> (mask, x0, y0, x1, y1) in em units, or None for an empty glyph."""
    polys = [p for p, _c in flatten(segs, 0.004) if len(p) > 2]
    if not polys:
        return None
    xs = [x for p in polys for x, _y in p]
    ys = [y for p in polys for _x, y in p]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
        return None
    kx, ky = N / (x1 - x0), N / (y1 - y0)
    cross = [[] for _ in range(N)]
    for p in polys:
        ax, ay = p[-1]
        for bx, by in p:
            if ay != by:
                lo, hi, d = (ay, by, 1) if ay < by else (by, ay, -1)
                a = max(0, int(math.ceil((lo - y0) * ky - 0.5)))
                b = min(N - 1, int(math.ceil((hi - y0) * ky - 0.5)) - 1)
                for r in range(a, b + 1):
                    y = y0 + (r + 0.5) / ky
                    cross[r].append((ax + (bx - ax) * (y - ay) / (by - ay), d))
            ax, ay = bx, by
    m = 0
    for r in range(N):
        w = 0
        c = sorted(cross[r])
        for i, (x, d) in enumerate(c[:-1]):
            w += d
            if w:
                a = max(0, int(math.ceil((x - x0) * kx - 0.5)))
                b = min(N, int(math.ceil((c[i + 1][0] - x0) * kx - 0.5)))
                if b > a:
                    m |= ((1 << (b - a)) - 1) << (r * N + a)
    return m, x0, y0, x1, y1


def of_bitmap(bm):
    """Same, for a dot-matrix glyph (w, h, left, top, rows); units are dots."""
    if not bm or not bm[0] or not bm[1]:
        return None
    w, h, left, top, rows = bm
    grid = [int.from_bytes(r, "big") >> (len(r) * 8 - w) if len(r) * 8 >= w else 0 for r in rows]
    used = [i for i, r in enumerate(grid) if r]
    if not used:
        return None
    r0, r1 = used[0], used[-1]
    allr = 0
    for r in grid:
        allr |= r
    c0 = w - allr.bit_length()
    c1 = w - 1 - (_popcount((allr & -allr) - 1))
    gw, gh = c1 - c0 + 1, r1 - r0 + 1
    m = 0
    cols = [w - 1 - (c0 + int((i + 0.5) * gw / N)) for i in range(N)]
    for r in range(N):
        g = grid[r1 - int((r + 0.5) * gh / N)]
        for i, c in enumerate(cols):
            if g >> c & 1:
                m |= 1 << (r * N + i)
    return m, float(left + c0), float(top - r1 - 1), float(left + c1 + 1), float(top - r0)


def _face(face, more=False):
    k = face + (more,)
    if k not in _refs:
        f = ttf.resident(*face)
        out = []
        for c in _MORE if more else _CHARS:
            if f.has(c):
                s = of_outline(f.glyph(c).segs)
                if s:
                    out.append((c, s))
        if face[0] == "sans" and not more:
            out.append((49, of_outline(poly_segs(_ONE[face[1]]))))
            # and an a without the little tail at the right
            a = f.glyph(97).segs
            lim = max(x for g in a for x in g[1::2]) - 0.05
            out.append((97, of_outline([(g[0],) + tuple(min(v, lim) if i % 2 == 0 else v for i, v in enumerate(g[1:])) for g in a])))
        _refs[k] = out
    return _refs[k]


_ALL = (1 << (N * N)) - 1
_COL0 = sum(1 << (r * N) for r in range(N))
_dil = {}


def _grow(m):
    """The mask, one step thicker on every side."""
    g = _dil.get(m)
    if g is None:
        if len(_dil) > 20000:
            _dil.clear()
        g = m | (m & ~(_COL0 << (N - 1))) << 1 | (m & ~_COL0) >> 1
        g = _dil[m] = (g | g << N | g >> N) & _ALL
    return g


def _shape_cost(a, b):
    ra = (a[3] - a[1]) / (a[4] - a[2])
    rb = (b[3] - b[1]) / (b[4] - b[2])
    far = _popcount(a[0] & ~_grow(b[0])) + _popcount(b[0] & ~_grow(a[0]))
    return (0.4 * _popcount(a[0] ^ b[0]) + 1.2 * far) / float(N * N) + 0.12 * min(2.0, abs(math.log(ra / rb)))


def _median(v):
    v = sorted(v)
    return v[len(v) // 2]


def recognise(glyphs, em=None):
    """glyphs: {code: shape} -> ({code: {char: cost}}, mean of the best costs)."""
    best = None
    codes = sorted(glyphs)
    probe = codes[:60]
    for face in _FACES:
        refs = _face(face)
        tot = 0.0
        for c in probe:
            tot += min(_shape_cost(glyphs[c], r) for _ch, r in refs)
        if best is None or tot < best[0]:
            best = (tot, face)
    refs = _face(best[1])
    if em is None:
        # size of the font from the letters that match well by shape alone
        r = []
        for c in codes:
            g = glyphs[c]
            k, _i, ref = min((_shape_cost(g, ref), i, ref) for i, (_ch, ref) in enumerate(refs))
            if k < 0.15 and ref[4] - ref[2] > 0.3:
                r.append((g[4] - g[2]) / (ref[4] - ref[2]))
        em = _median(r) if r else max(g[4] - g[2] for g in glyphs.values()) / 0.72
    refs = refs + _face(best[1], True)
    out, total = {}, 0.0
    for c in codes:
        g = glyphs[c]
        cost = {}
        for ch, ref in refs:
            k = _shape_cost(g, ref)
            if k > 0.6:
                continue
            k += 0.7 * (abs(g[4] / em - ref[4]) + abs(g[2] / em - ref[2])) + 0.3 * abs((g[3] - g[1]) / em - (ref[3] - ref[1]))
            cost[ch] = min(cost.get(ch, 9.0), k + (0.02 if ch > 126 else 0.0))
        out[c] = cost
        total += min(cost.values()) if cost else 1.0
    return out, total / max(1, len(codes))


def _bars(costs, win, runs):
    """A capital I and a small l look alike in many fonts; the letters around them tell which it is."""
    for c, k in costs.items():
        a, b = k.get(73, 9.0), k.get(108, 9.0)
        if win.get(c) not in (73, 108) or abs(a - b) > 0.06:
            continue
        small = start = 0
        for run in runs:
            for i, x in enumerate(run):
                if x == c:
                    p = win.get(run[i - 1], 32) if i else 32
                    if 97 <= p <= 122:
                        small += 1
                    elif i + 1 < len(run) and not 97 <= p <= 122:
                        start += 1
        win[c] = 108 if small else 73 if start else win[c]
        k[win[c]] = min(a, b)


def letters(font, maps, runs=()):
    """Which letter each used code of a downloaded font stands for -> ({code: text}, sure?).
    maps: guesses (functions code -> text) to prefer when the shapes agree with them."""
    glyphs, blank = {}, []
    for code in font.used:
        g = font.glyph(code)
        s = of_outline(g.segs) if font.kind == "outline" else of_bitmap(g.bitmap)
        if s is None:
            blank.append(code)
        else:
            glyphs[code] = s
    if not glyphs:
        return {c: " " for c in blank}, True
    costs, mean = recognise(glyphs, 1.0 if font.kind == "outline" else None)
    win = {c: min(k, key=k.get) for c, k in costs.items() if k}
    if mean > 0.2 or not win:
        return {}, False
    _bars(costs, win, runs)
    shifts = {}
    for c, ch in win.items():
        shifts[ch - c] = shifts.get(ch - c, 0) + 1
    top = max(shifts, key=shifts.get)
    if shifts[top] > 2:
        maps = maps + [lambda c, k=top: chr(c + k) if 32 <= c + k < 0x3000 else ""]

    def agree(m):
        ok = 0
        for c, k in costs.items():
            s = m(c)
            if len(s) == 1 and k and k.get(ord(s), 9.0) <= min(k.values()) + 0.05:
                ok += 1
        return ok / float(len(costs))

    scored = [(agree(m), -i, m) for i, m in enumerate(maps)]
    a, _i, m = max(scored, key=lambda t: t[:2])
    out = {c: " " for c in blank}
    if a >= 0.8 and len(costs) >= 3:
        for c in costs:
            out[c] = m(c) or chr(win.get(c, 0xFFFD))
    else:
        for c, k in costs.items():
            if k and min(k.values()) < 0.3:
                out[c] = chr(win[c])
    return out, True
