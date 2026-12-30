"""PNG writer (standard library only): draws a page at twice the size and averages it down for smooth edges."""
import math
import struct
import zlib
from operator import itemgetter

import jpegread
from page import Path, Pattern, Text, flatten, map_segs, mul

SS = 2
_BITS = [bytes(255 if b & (128 >> i) else 0 for i in range(8)) for b in range(256)]


def png_bytes(w, h, rgb, dpi=None):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += rgb[y * w * 3:(y + 1) * w * 3]
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    if dpi:
        ppm = int(round(dpi / 0.0254))
        out += chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
    return out + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")


def spans(polys, evenodd, y0lim, y1lim):
    """Scan-convert closed polygons (lists of points) -> {y: [(x0, x1)]} at pixel centers."""
    edges = []
    for p in polys:
        k = len(p)
        for i in range(k):
            xa, ya = p[i]
            xb, yb = p[i + 1] if i + 1 < k else p[0]
            if ya == yb:
                continue
            d = 1
            if ya > yb:
                xa, ya, xb, yb, d = xb, yb, xa, ya, -1
            if yb <= y0lim or ya >= y1lim:
                continue
            edges.append((ya, yb, xa, (xb - xa) / (yb - ya), d))
    if not edges:
        return {}
    edges.sort()
    out = {}
    active = []
    ei, ne = 0, len(edges)
    y = max(int(math.floor(edges[0][0])), y0lim)
    ylast = min(int(math.ceil(max(e[1] for e in edges))), y1lim)
    ceil = math.ceil
    while y < ylast:
        yc = y + 0.5
        while ei < ne and edges[ei][0] <= yc:
            active.append(edges[ei])
            ei += 1
        if active:
            active = [e for e in active if e[1] > yc]
        if not active:
            if ei >= ne:
                break
            y = max(y + 1, int(math.floor(edges[ei][0])))
            continue
        xs = sorted((e[2] + (yc - e[0]) * e[3], e[4]) for e in active)
        row = []
        wind = 0
        for x, d in xs:
            was = wind
            wind = wind ^ 1 if evenodd else wind + d
            if was == 0 and wind != 0:
                st = x
            elif wind == 0 and was != 0:
                a, b = int(ceil(st - 0.5)), int(ceil(x - 0.5))
                if b > a:
                    if row and a <= row[-1][1]:
                        row[-1] = (row[-1][0], max(b, row[-1][1]))
                    else:
                        row.append((a, b))
        if row:
            out[y] = row
        y += 1
    return out


def clip_rows(rows, clip):
    """Intersect spans with a clip given as spans."""
    out = {}
    for y, sp in rows.items():
        c = clip.get(y)
        if not c:
            continue
        r = []
        for a, b in sp:
            for ca, cb in c:
                x0, x1 = max(a, ca), min(b, cb)
                if x1 > x0:
                    r.append((x0, x1))
        if r:
            out[y] = r
    return out


def dashed(pts, closed, pattern, phase):
    pat = [max(v, 0.0) for v in pattern]
    total = sum(pat)
    if total <= 0:
        return [(pts, closed)]
    if len(pat) % 2:
        pat = pat * 2
        total *= 2
    if closed:
        pts = pts + [pts[0]]
    phase %= total
    i = 0
    while phase >= pat[i]:
        phase -= pat[i]
        i = (i + 1) % len(pat)
    left = pat[i] - phase
    on = i % 2 == 0
    out, cur = [], [pts[0]] if on else []
    count = 0
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        ln = math.hypot(xb - xa, yb - ya)
        pos = 0.0
        while ln - pos > left and count < 20000:
            pos += left
            t = pos / ln
            p = (xa + (xb - xa) * t, ya + (yb - ya) * t)
            if on:
                cur.append(p)
                out.append((cur, False))
                cur = []
            else:
                cur = [p]
            on = not on
            i = (i + 1) % len(pat)
            left = pat[i]
            count += 1
        left -= ln - pos
        if on:
            cur.append((xb, yb))
    if on and len(cur) > 1:
        out.append((cur, False))
    return out


def stroke_polys(sub, w, cap, join, miter):
    """Outline of a stroked path as same-direction polygons (fill with nonzero winding)."""
    r = w / 2.0
    out = []

    def add(p):
        a = 0.0
        for i in range(len(p)):
            x0, y0 = p[i - 1]
            x1, y1 = p[i]
            a += x0 * y1 - x1 * y0
        out.append(p if a >= 0 else p[::-1])

    def disk(x, y):
        k = 8 if r < 3 else 16
        add([(x + r * math.cos(2 * math.pi * i / k), y + r * math.sin(2 * math.pi * i / k)) for i in range(k)])

    for pts, closed in sub:
        p = [pts[0]]
        for q in pts[1:]:
            if abs(q[0] - p[-1][0]) > 1e-6 or abs(q[1] - p[-1][1]) > 1e-6:
                p.append(q)
        if closed and len(p) > 1 and abs(p[0][0] - p[-1][0]) < 1e-6 and abs(p[0][1] - p[-1][1]) < 1e-6:
            p.pop()
        if len(p) == 1:
            x, y = p[0]
            if cap == 1 and r > 1:
                disk(x, y)
            else:
                q = max(r, 0.6)
                add([(x - q, y - q), (x + q, y - q), (x + q, y + q), (x - q, y + q)])
            continue
        if closed and len(p) > 2:
            p.append(p[0])
        dirs = []
        for i in range(len(p) - 1):
            dx, dy = p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]
            ln = math.hypot(dx, dy)
            dirs.append((dx / ln, dy / ln))
        for i, (ux, uy) in enumerate(dirs):
            (xa, ya), (xb, yb) = p[i], p[i + 1]
            if cap == 2 and not closed:
                if i == 0:
                    xa, ya = xa - ux * r, ya - uy * r
                if i == len(dirs) - 1:
                    xb, yb = xb + ux * r, yb + uy * r
            nx, ny = -uy * r, ux * r
            add([(xa + nx, ya + ny), (xb + nx, yb + ny), (xb - nx, yb - ny), (xa - nx, ya - ny)])
        if r > 0.8:
            js = range(len(dirs)) if closed and len(p) > 3 else range(1, len(dirs))
            for i in js:
                u, v = dirs[i - 1], dirs[i]
                x, y = p[i]
                cr = u[0] * v[1] - u[1] * v[0]
                dot = u[0] * v[0] + u[1] * v[1]
                if abs(cr) < 0.01 and dot > 0:
                    continue
                if join == 1:
                    if abs(cr) > 0.15 or dot < 0:
                        disk(x, y)
                    continue
                s = -1 if cr > 0 else 1
                a = (x - u[1] * r * s, y + u[0] * r * s)
                b = (x - v[1] * r * s, y + v[0] * r * s)
                half = math.sqrt(max((1 - dot) / 2, 0))  # sin of half the turning angle
                cosh = math.sqrt(max((1 + dot) / 2, 0))
                if join == 0 and cosh > 1e-3 and 1 / cosh <= miter:
                    mx, my = a[0] - x + b[0] - x, a[1] - y + b[1] - y
                    ml = math.hypot(mx, my)
                    if ml > 1e-9:
                        k = r / cosh / ml
                        add([(x, y), a, (x + mx * k, y + my * k), b])
                        continue
                if half > 0.02:
                    add([(x, y), a, b])
            if cap == 1 and not closed:
                disk(*p[0])
                disk(*p[-1])
    return out


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.buf = bytearray(b"\xff") * (w * h * 3)
        self.patcache = {}

    def paint_rows(self, rows, fill, rop):
        buf, w = self.buf, self.w
        if isinstance(fill, Pattern):
            return self._paint_pattern(rows, fill, rop)
        col = bytes(fill)
        for y, sp in rows.items():
            if not 0 <= y < self.h:
                continue
            base = y * w
            for a, b in sp:
                a, b = max(a, 0), min(b, w)
                if b <= a:
                    continue
                i, j = (base + a) * 3, (base + b) * 3
                if rop is None:
                    buf[i:j] = col * (b - a)
                else:
                    buf[i:j] = _rop(rop, buf[i:j], col * (b - a))

    def _paint_pattern(self, rows, p, rop):
        a, b, c, d, e, f = p.m
        det = a * d - b * c
        if not det:
            return
        ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
        w = self.w
        for y, sp in rows.items():
            if not 0 <= y < self.h:
                continue
            for x0, x1 in sp:
                x0, x1 = max(x0, 0), min(x1, w)
                if x1 <= x0:
                    continue
                i = (y * w + x0) * 3
                if ib == 0:
                    ty = int(math.floor((y + 0.5 - f) * id_ + (0.5 - e) * ib)) % p.h
                    k = (id(p.rows), p.m, ty, p.color)
                    row = self.patcache.get(k)
                    if row is None:
                        src = p.rows[ty]
                        idx = [int(math.floor((x + 0.5 - e) * ia)) % p.w for x in range(w)]
                        if p.rgb:
                            row = (b"".join(src[3 * q:3 * q + 3] for q in idx), None)
                        else:
                            m = b"".join(b"\xff\xff\xff" if src[q >> 3] & (128 >> (q & 7)) else b"\0\0\0" for q in idx)
                            row = (bytes(p.color) * w, m)
                        self.patcache[k] = row
                    src, mask = row[0][x0 * 3:x1 * 3], row[1][x0 * 3:x1 * 3] if row[1] else None
                else:
                    s, m = bytearray(), bytearray()
                    for x in range(x0, x1):
                        px = int(math.floor((x + 0.5 - e) * ia + (y + 0.5 - f) * ic)) % p.w
                        py = int(math.floor((x + 0.5 - e) * ib + (y + 0.5 - f) * id_)) % p.h
                        r = p.rows[py]
                        if p.rgb:
                            s += r[3 * px:3 * px + 3]
                            m += b"\xff\xff\xff"
                        else:
                            s += bytes(p.color)
                            m += b"\xff\xff\xff" if r[px >> 3] & (128 >> (px & 7)) else b"\0\0\0"
                    src, mask = bytes(s), bytes(m)
                self._blend(i, src, mask, rop)

    def _blend(self, i, src, mask, rop):
        j = i + len(src)
        if rop is None and mask is None:
            self.buf[i:j] = src
            return
        dst = self.buf[i:j]
        if rop is not None:
            src = _rop(rop, dst, src)
        if mask is not None:
            nb = len(src)
            m = int.from_bytes(mask, "big")
            full = (1 << (8 * nb)) - 1
            src = ((int.from_bytes(dst, "big") & (full ^ m)) | (int.from_bytes(src, "big") & m)).to_bytes(nb, "big")
        self.buf[i:j] = src


def _rop(rop, dst, src):
    a, b = int.from_bytes(dst, "big"), int.from_bytes(src, "big")
    r = a ^ b if rop == "xor" else a & b if rop == "and" else a | b
    return r.to_bytes(len(src), "big")


# ---------------------------------------------------------------------------------------------- images
def _shrink(plane, w, h, kx, ky):
    """Average kx by ky blocks of an 8-bit plane using whole-row integer arithmetic."""
    if kx <= 1 and ky <= 1:
        return plane, w, h
    q = 11
    if kx > q or ky > q:
        return _shrink(*_shrink(plane, w, h, min(kx, q), min(ky, q)), max(1, kx // q), max(1, ky // q))
    total = kx * ky
    nw, nh = max(1, w // kx), max(1, h // ky)
    # sums live in 16-bit lanes; one multiplication brings each average into the lane's high byte
    k = 256 // total
    post = bytes(min(255, int(round(v * 256.0 / (k * total)))) for v in range(256))
    out = []
    for y in range(nh):
        acc = 0
        for r in range(ky):
            o = (y * ky + r) * w
            row = plane[o:o + nw * kx]
            if len(row) < nw * kx:
                row = row + bytes(nw * kx - len(row))
            for c in range(kx):
                lane = bytearray(2 * nw)
                lane[1::2] = row[c::kx]
                acc += int.from_bytes(lane, "big")
        out.append((acc * k).to_bytes(2 * nw, "big")[0::2].translate(post))
    return b"".join(out), nw, nh


def _pick(row, idx):
    return bytes(idx(row)) if callable(idx) else row


def _jpeg(data, need):
    got = _JPEGS.get(id(data))
    if not got or got[0] is not data or got[1] < need:
        if len(_JPEGS) > 8:
            _JPEGS.clear()
        got = _JPEGS[id(data)] = (data, need, jpegread.decode_jpeg(data, need))
    return got[2]


_JPEGS = {}


def draw_image(cv, op, m, clip):
    """m maps the unit square to canvas pixels."""
    w, h = op.w, op.h
    if w < 1 or h < 1:
        return
    data = op.data
    if op.kind == "jpeg":
        try:
            im = _jpeg(data, int(max(math.hypot(m[0], m[1]), math.hypot(m[2], m[3]))))
        except (jpegread.ImageError, IndexError, KeyError, ValueError, TypeError, struct.error, ZeroDivisionError):
            return  # a damaged picture: the rest of the page still shows
        w, h, data = im.width, im.height, bytes(im.rgb)
    if op.kind == "mask":
        stride = (w + 7) // 8
        bits = _BITS
        if w > 20000 and m[0] > 0 and not m[1] and m[4] + m[0] > cv.w * 1.5:  # a damaged width: skip what is far off the page
            keep = min(w, max(8, int((cv.w - m[4]) / m[0] * w) + 8))
            data = b"".join(data[y * stride:y * stride + (keep + 7) // 8] for y in range(h))
            m = (m[0] * keep / float(w),) + tuple(m[1:])
            w, stride = keep, (keep + 7) // 8
        planes = [b"".join(b"".join([bits[b] for b in data[y * stride:(y + 1) * stride]])[:w].ljust(w, b"\0") for y in range(h))]
    elif op.kind == "gray":
        planes = [bytes(data)]
    else:
        planes = [bytes(data[c::3]) for c in range(3)]
    a, b, c, d, e, f = m
    if abs(a) + abs(d) < 1e-6 * (abs(b) + abs(c)):  # quarter turn: swap rows and columns
        planes = [b"".join(p[x::w] for x in range(w)) for p in planes]
        w, h = h, w
        a, b, c, d = c, d, a, b
    if abs(b) + abs(c) > 1e-3 * (abs(a) + abs(d)):
        return _draw_turned(cv, op, planes, w, h, (a, b, c, d, e, f), clip)
    if a < 0:
        planes = [b"".join(p[y * w:(y + 1) * w][::-1] for y in range(h)) for p in planes]
        e, a = e + a, -a
    if d < 0:
        planes = [b"".join(p[y * w:(y + 1) * w] for y in range(h - 1, -1, -1)) for p in planes]
        f, d = f + d, -d
    x0, x1 = int(math.floor(e + 0.5)), int(math.floor(e + a + 0.5))
    y0, y1 = int(math.floor(f + 0.5)), int(math.floor(f + d + 0.5))
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
    kx, ky = max(1, int(w / (x1 - x0) + 0.01)), max(1, int(h / (y1 - y0) + 0.01))
    if kx > 1 or ky > 1:
        sh = [_shrink(p, w, h, kx, ky) for p in planes]
        planes, w, h = [s[0] for s in sh], sh[0][1], sh[0][2]
    cx0, cx1, cy0, cy1 = max(x0, 0), min(x1, cv.w), max(y0, 0), min(y1, cv.h)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    nx = cx1 - cx0
    ix = [min(w - 1, int((x - x0 + 0.5) * w / (x1 - x0))) for x in range(cx0, cx1)]
    get = None
    if not (nx == w and ix[0] == 0 and ix[-1] == w - 1):
        get = itemgetter(*ix) if nx > 1 else (lambda r, i=ix[0]: (r[i],))
    thr = bytes(255 if v >= 90 else 0 for v in range(256))
    fill = op.fill
    lastkey, last = None, None
    for y in range(cy0, cy1):
        if clip is not None and y not in clip:
            continue
        sy = min(h - 1, int((y - y0 + 0.5) * h / (y1 - y0)))
        if sy != lastkey:
            rows = [_pick(p[sy * w:(sy + 1) * w], get) for p in planes]
            if op.kind == "mask":
                r = rows[0].translate(thr)
                last = None if not any(r) else (None, _three(r))
            else:
                if len(rows) == 1:
                    rows = rows * 3
                px = bytearray(3 * nx)
                px[0::3], px[1::3], px[2::3] = rows
                mask = None
                if op.key:
                    nw = bytes(0 if v == 255 else 255 for v in range(256))
                    v = 0
                    for r in rows:
                        v |= int.from_bytes(r.translate(nw), "big")
                    mask = _three(v.to_bytes(nx, "big"))
                last = (bytes(px), mask)
            lastkey = sy
        if last is None:
            continue
        src, mask = last
        for a0, b0 in (clip[y] if clip is not None else ((cx0, cx1),)):
            a0, b0 = max(a0, cx0), min(b0, cx1)
            if b0 <= a0:
                continue
            i, j = (a0 - cx0) * 3, (b0 - cx0) * 3
            if src is None and isinstance(fill, Pattern):
                bits = mask[i:j:3]
                sp, q = [], 0
                while True:
                    q = bits.find(b"\xff", q)
                    if q < 0:
                        break
                    z = bits.find(b"\0", q)
                    z = len(bits) if z < 0 else z
                    sp.append((a0 + q, a0 + z))
                    q = z
                cv.paint_rows({y: sp}, fill, op.rop)
                continue
            s = src[i:j] if src is not None else bytes(fill) * (b0 - a0)
            cv._blend((y * cv.w + a0) * 3, s, mask[i:j] if mask is not None else None, op.rop)


def _three(r):
    t = bytearray(3 * len(r))
    t[0::3] = t[1::3] = t[2::3] = r
    return bytes(t)


def _draw_turned(cv, op, planes, w, h, m, clip):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if not det:
        return
    rows = spans([[(e, f), (e + a, f + b), (e + a + c, f + b + d), (e + c, f + d)]], False, 0, cv.h)
    if clip is not None:
        rows = clip_rows(rows, clip)
    fill = op.fill if isinstance(op.fill, tuple) else op.fill.color
    for y, sp in rows.items():
        for x0, x1 in sp:
            for x in range(max(x0, 0), min(x1, cv.w)):
                dx, dy = x + 0.5 - e, y + 0.5 - f
                u, v = (dx * d - dy * c) / det, (dy * a - dx * b) / det
                i = min(h - 1, max(0, int(v * h))) * w + min(w - 1, max(0, int(u * w)))
                if op.kind == "mask":
                    if planes[0][i] < 128:
                        continue
                    px = fill
                else:
                    px = tuple(p[i] for p in planes) if len(planes) == 3 else (planes[0][i],) * 3
                    if op.key and px == (255, 255, 255):
                        continue
                cv._blend((y * cv.w + x) * 3, bytes(px), None, op.rop)


# ---------------------------------------------------------------------------------------------- pages
def render(page, dpi=150, max_pixels=40e6):
    """-> (png bytes, dpi used). The size is lowered when the page is huge."""
    k = dpi / 72.0
    px = page.w * k * page.h * k
    if px > max_pixels / (SS * SS):
        k *= math.sqrt(max_pixels / (SS * SS) / px)
    w, h = max(1, int(round(page.w * k))), max(1, int(round(page.h * k)))
    cv = Canvas(w * SS, h * SS)
    K = k * SS
    M = (K, 0.0, 0.0, K, 0.0, 0.0)
    H = cv.h
    clips, glyphs = {}, {}

    def clip_of(c):
        if c is None:
            return None
        got = clips.get(id(c))
        if got is None:
            r = None
            for segs, eo in c:
                rows = spans([p for p, _ in flatten(map_segs(segs, M), 0.3)], eo, 0, H) if segs else {}
                r = rows if r is None else clip_rows(r, rows)
            got = clips[id(c)] = (r or {}, c)
        return got[0]

    def fl(v):
        return Pattern(v.w, v.h, v.rows, mul(v.m, M), v.color, v.rgb) if isinstance(v, Pattern) else v

    for op in page.ops:
        clip = clip_of(op.clip)
        if clip is not None and not clip:
            continue
        if isinstance(op, Path):
            sub = flatten(map_segs(op.segs, M), 0.3)
            if op.fill is not None:
                rows = spans([p for p, _ in sub if len(p) > 1], op.evenodd, 0, H)
                cv.paint_rows(clip_rows(rows, clip) if clip is not None else rows, fl(op.fill), op.rop)
            if op.stroke is not None:
                if op.dash:
                    sub = [q for p, z in sub for q in dashed(p, z, [v * K for v in op.dash[0]], op.dash[1] * K)]
                rows = spans(stroke_polys(sub, max(op.width * K, 1.3), op.cap, op.join, op.miter), False, 0, H)
                cv.paint_rows(clip_rows(rows, clip) if clip is not None else rows, fl(op.stroke), op.rop)
        elif isinstance(op, Text):
            a, b, c, d = (v * K for v in op.m)
            fill = fl(op.fill)
            sl = getattr(op.font, "slant", 0.0)
            if sl:
                c, d = c + sl * a, d + sl * b
            for key, x, y in op.items:
                x, y = x * K, y * K
                g = op.font.glyph(key)
                if op.font.kind == "bitmap":
                    if not g.bitmap or not g.bitmap[0] or not g.bitmap[1]:
                        continue
                    gw, gh, left, top, rows = g.bitmap
                    from page import Image
                    m = (a * gw, b * gw, -c * gh, -d * gh, x + a * left + c * top, y + b * left + d * top)
                    draw_image(cv, Image(m, gw, gh, "mask", b"".join(rows), fill, rop=op.rop), m, clip)
                    continue
                if not g.segs:
                    continue
                ix, iy = math.floor(x), math.floor(y)
                qx = int((x - ix) * 4) / 4.0
                qy = int((y - iy) * 4) / 4.0
                huge = abs(b) + abs(d) > H   # taller than the page: draw only the rows that show, which differ for each place
                gk = (id(op.font), key, a, b, c, d, qx, qy, iy if huge else None)
                rows = glyphs.get(gk)
                if rows is None:
                    s = map_segs(g.segs, (a, b, c, d, qx, qy))
                    rows = glyphs[gk] = spans([p for p, _ in flatten(s, 0.3)], False, *((-iy, H - iy) if huge else (-10 ** 6, 10 ** 6)))
                rr = {yy + iy: [(p + ix, q + ix) for p, q in sp] for yy, sp in rows.items()}
                cv.paint_rows(clip_rows(rr, clip) if clip is not None else rr, fill, op.rop)
        else:
            op2 = op
            if isinstance(op.fill, Pattern):
                from page import Image
                op2 = Image(op.m, op.w, op.h, op.kind, op.data, fl(op.fill), op.key, None, op.rop)
            draw_image(cv, op2, mul(op.m, M), clip)
    return png_bytes(w, h, _down(cv, w, h), k * 72.0), k * 72.0


def _down(cv, w, h):
    """2 x 2 average with whole-row integer arithmetic."""
    q = bytes(v >> 2 for v in range(256))
    up = bytes(min(255, int(round(v * 255 / 252.0))) for v in range(256))
    W = cv.w
    out = bytearray(w * h * 3)
    buf = bytes(cv.buf).translate(q)
    for y in range(h):
        r0 = buf[2 * y * W * 3:(2 * y + 1) * W * 3]
        r1 = buf[(2 * y + 1) * W * 3:(2 * y + 2) * W * 3]
        row = bytearray(3 * w)
        for c in range(3):
            s = (int.from_bytes(r0[c::6], "big") + int.from_bytes(r0[c + 3::6], "big") +
                 int.from_bytes(r1[c::6], "big") + int.from_bytes(r1[c + 3::6], "big"))
            row[c::3] = s.to_bytes(w, "big").translate(up)
        out[y * w * 3:(y + 1) * w * 3] = row
    return bytes(out)
