"""Printer raster operations and raster data: ROP3 codes, row compression, bit planes."""
from page import Pattern

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

_TWO = {  # result bits for (T,D) = 00 01 10 11 -> list of (which colour, how)
    (0, 0, 1, 1): [("T", None)], (0, 1, 0, 1): [], (0, 1, 1, 0): [("T", "xor")], (0, 0, 0, 1): [("T", "and")],
    (0, 1, 1, 1): [("T", "or")], (1, 1, 0, 0): [("N", None)], (0, 0, 0, 0): [("0", None)], (1, 1, 1, 1): [("1", None)],
    (1, 0, 1, 0): [("1", "xor")], (1, 0, 0, 1): [("N", "xor")], (0, 1, 0, 0): [("N", "and")], (1, 1, 0, 1): [("N", "or")],
    (0, 0, 1, 0): [("1", "xor"), ("T", "and")], (1, 0, 1, 1): [("1", "xor"), ("T", "or")],
    (1, 0, 0, 0): [("1", "xor"), ("N", "and")], (1, 1, 1, 0): [("1", "xor"), ("N", "or")],
}


def opaque(p):
    """A pattern as a full colour tile: ink on white."""
    if p.rgb:
        return p
    ink, w = bytes(p.color), p.w
    rows = [b"".join(ink if r[x >> 3] & (128 >> (x & 7)) else b"\xff\xff\xff" for x in range(w)) for r in p.rows]
    return Pattern(p.w, p.h, rows, p.m, rgb=True)


def paint_ops(rop, s, t):
    """What to paint where the source is s (0 = ink, 1 = white) and the colour is t: a list of (fill, blend)."""
    key = tuple((rop >> (tt * 4 + s * 2 + d)) & 1 for tt, d in ((0, 0), (0, 1), (1, 0), (1, 1)))
    out = []
    for which, how in _TWO[key]:
        if which == "0":
            c = BLACK
        elif which == "1":
            c = WHITE
        elif isinstance(t, Pattern):
            c = opaque(t) if how or which == "N" else t
            if which == "N":
                c = Pattern(c.w, c.h, [bytes(255 - v for v in r) for r in c.rows], c.m, rgb=True)
        else:
            c = t if which == "T" else tuple(255 - v for v in t)
        out.append((c, how))
    return out


def image_ops(rop, t):
    """For colour images: how the picture combines with the page, taking t as black or white. -> blend or 'skip'."""
    tt = 1 if isinstance(t, tuple) and min(t) > 127 else 0
    key = tuple((rop >> (tt * 4 + s * 2 + d)) & 1 for s, d in ((0, 0), (0, 1), (1, 0), (1, 1)))
    ops = _TWO[key]
    if not ops:
        return "skip"
    if len(ops) == 1 and ops[0][0] == "T":
        return ops[0][1]
    return None


_INV = bytes(255 - v for v in range(256))


def invert(data):
    return bytes(data).translate(_INV)


# ------------------------------------------------------------------------------------------ compression
def rle(b):
    out = bytearray()
    for i in range(0, len(b) - 1, 2):
        out += b[i + 1:i + 2] * (b[i] + 1)
    return bytes(out)


def packbits(b, limit=1 << 30):
    out = bytearray()
    i, n = 0, len(b)
    while i < n and len(out) < limit:
        c = b[i]
        i += 1
        if c < 128:
            out += b[i:i + c + 1]
            i += c + 1
        elif c > 128:
            out += b[i:i + 1] * (257 - c)
            i += 1
    return bytes(out)


def delta(b, seed):
    row = bytearray(seed)
    i, n, pos = 0, len(b), 0
    while i < n:
        c = b[i]
        i += 1
        cnt, off = (c >> 5) + 1, c & 31
        if off == 31:
            while i < n:
                v = b[i]
                i += 1
                off += v
                if v != 255:
                    break
        pos += off
        d = b[i:i + cnt]
        i += cnt
        if pos + len(d) > len(row):
            row += bytes(pos + len(d) - len(row))
        row[pos:pos + len(d)] = d
        pos += cnt
    return bytes(row)


def delta9(b, seed):
    """Compressed replacement delta row (used by DeskJets and DesignJets)."""
    row = bytearray(seed)
    i, n, pos = 0, len(b), 0

    def more(v, full):
        nonlocal i
        if v == full:
            while i < n:
                w = b[i]
                i += 1
                v += w
                if w != 255:
                    break
        return v

    while i < n:
        c = b[i]
        i += 1
        if c & 128:
            off = more((c >> 5) & 3, 3)
            cnt = more(c & 31, 31) + 2
            d = b[i:i + 1] * cnt
            i += 1
        else:
            off = more(c >> 3, 15)
            cnt = more(c & 7, 7) + 1
            d = b[i:i + cnt]
            i += cnt
        pos += off
        if pos + len(d) > len(row):
            row += bytes(pos + len(d) - len(row))
        row[pos:pos + len(d)] = d
        pos += len(d)
    return bytes(row)


def unpack_row(mode, b, seed):
    if mode == 0:
        return bytes(b)
    if mode == 1:
        return rle(b)
    if mode == 2:
        return packbits(b)
    if mode == 3:
        return delta(b, seed)
    if mode == 9:
        return delta9(b, seed)
    raise ValueError("raster compression method %s" % mode)


_EX1 = [bytes((b >> (7 - i)) & 1 for i in range(8)) for b in range(256)]
_EX4 = [bytes((b >> 4, b & 15)) for b in range(256)]


def expand(row, depth, w):
    """Packed 1 or 4 bit samples -> one byte per sample."""
    if depth == 8:
        r = bytes(row[:w])
    elif depth == 1:
        r = b"".join([_EX1[b] for b in row[:(w + 7) // 8]])[:w]
    elif depth == 4:
        r = b"".join([_EX4[b] for b in row[:(w + 1) // 2]])[:w]
    else:
        per = 8 // depth
        r = bytes((row[i // per] >> (8 - depth * (i % per + 1))) & ((1 << depth) - 1) for i in range(min(w, len(row) * per)))
    return r if len(r) == w else r + bytes(w - len(r))


def palette_rgb(idx, pal):
    """Index bytes -> RGB bytes."""
    out = bytearray(3 * len(idx))
    for c in range(3):
        tab = bytes(pal[i][c] if i < len(pal) else 0 for i in range(256))
        out[c::3] = idx.translate(tab)
    return bytes(out)
