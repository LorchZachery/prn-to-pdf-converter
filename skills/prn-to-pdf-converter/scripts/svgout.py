"""SVG writer (standard library only). One file per page, sized in points; letters are drawn as shapes."""
import base64
import struct
import zlib
from xml.sax.saxutils import escape

from page import Path, Pattern, Text, page_text
from pdfout import MIN_LINE
from pngout import png_bytes

BLEND = {"xor": "difference", "and": "darken", "or": "lighten"}


def _n(v):
    s = "%.3f" % v
    s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _rgb(c):
    return "#%02x%02x%02x" % tuple(int(v) for v in c)


def _d(segs):
    return "".join("Z" if s[0] == "z" else s[0].upper() + " ".join(_n(v) for v in s[1:]) for s in segs)


def _chunk(t, d):
    return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)


def _mask_png(w, h, data, color):
    """1-bit picture: 1 = color, 0 = see-through."""
    st = (w + 7) // 8
    raw = b"".join(b"\0" + data[y * st:(y + 1) * st].ljust(st, b"\0") for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 1, 3, 0, 0, 0)) + _chunk(b"PLTE", b"\xff\xff\xff" + bytes(color))
            + _chunk(b"tRNS", b"\0\xff") + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b""))


def _gray_png(w, h, data):
    raw = b"".join(b"\0" + data[y * w:(y + 1) * w] for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b"")


def _key_png(w, h, rgb):
    raw = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + _chunk(b"tRNS", b"\0\xff" * 3)
            + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b""))


def _uri(b, kind="png"):
    return "data:image/%s;base64,%s" % (kind, base64.b64encode(b).decode("ascii"))


def page_svg(page, title=""):
    defs, body = [], []
    clips, pats, glyphs = {}, {}, {}

    def clip_id(c):
        if id(c) not in clips:
            prev = ""
            for i, (segs, eo) in enumerate(c):
                name = "c%d_%d" % (len(clips) + 1, i)
                defs.append('<clipPath id="%s"%s><path d="%s"%s/></clipPath>' % (
                    name, prev, _d(segs) or "M0 0", ' clip-rule="evenodd"' if eo else ""))
                prev = ' clip-path="url(#%s)"' % name
            clips[id(c)] = (name, c)
        return clips[id(c)][0]

    def paint(v):
        if v is None:
            return "none"
        if not isinstance(v, Pattern):
            return _rgb(v)
        k = (id(v.rows), v.m, v.color)
        if k not in pats:
            name = "p%d" % (len(pats) + 1)
            data = b"".join(v.rows)
            png = png_bytes(v.w, v.h, data) if v.rgb else _mask_png(v.w, v.h, data, v.color)
            defs.append('<pattern id="%s" width="%d" height="%d" patternUnits="userSpaceOnUse" patternTransform="matrix(%s)">'
                        '<image width="%d" height="%d" style="image-rendering:pixelated" href="%s"/></pattern>' % (
                            name, v.w, v.h, " ".join("%.6g" % q for q in v.m), v.w, v.h, _uri(png)))
            pats[k] = (name, v.rows)
        return "url(#%s)" % pats[k][0]

    for op in page.ops:
        ex = ""
        if op.clip:
            ex += ' clip-path="url(#%s)"' % clip_id(op.clip)
        if op.rop:
            ex += ' style="mix-blend-mode:%s"' % BLEND.get(op.rop, "normal")
        if isinstance(op, Path):
            a = 'fill="%s"' % paint(op.fill)
            if op.fill is not None and op.evenodd:
                a += ' fill-rule="evenodd"'
            if op.stroke is not None:
                a += ' stroke="%s" stroke-width="%s"' % (paint(op.stroke), _n(max(op.width, MIN_LINE)))
                if op.cap:
                    a += ' stroke-linecap="%s"' % ("butt", "round", "square")[op.cap]
                a += ' stroke-linejoin="%s"' % ("miter", "round", "bevel")[op.join] if op.join else ' stroke-miterlimit="%s"' % _n(max(1, op.miter))
                if op.dash:
                    a += ' stroke-dasharray="%s" stroke-dashoffset="%s"' % (" ".join(_n(max(v, 0)) for v in op.dash[0]), _n(op.dash[1]))
            body.append('<path d="%s" %s%s/>' % (_d(op.segs), a, ex))
        elif isinstance(op, Text):
            a, b, c, d = op.m
            sl = getattr(op.font, "slant", 0.0)
            if sl:
                c, d = c + sl * a, d + sl * b
            fill = paint(op.fill)
            uses = []
            for key, x, y in op.items:
                k = (id(op.font), key) if op.font.kind == "outline" else (id(op.font), key, fill)
                if k not in glyphs:
                    g = op.font.glyph(key)
                    name = None
                    if op.font.kind == "outline" and g.segs:
                        name = "g%d" % (len(glyphs) + 1)
                        defs.append('<path id="%s" d="%s"/>' % (name, "".join(
                            "Z" if s[0] == "z" else s[0].upper() + " ".join("%.4g" % v for v in s[1:]) for s in g.segs)))
                    elif op.font.kind == "bitmap" and g.bitmap and g.bitmap[0] and g.bitmap[1]:
                        gw, gh, left, top, rows = g.bitmap
                        col = op.fill.color if isinstance(op.fill, Pattern) else op.fill
                        name = "g%d" % (len(glyphs) + 1)
                        defs.append('<image id="%s" x="%s" y="%s" width="%d" height="%d" transform="scale(1 -1)" href="%s"/>' % (
                            name, _n(left), _n(-top), gw, gh, _uri(_mask_png(gw, gh, b"".join(rows), col))))
                    glyphs[k] = (name, op.font)
                name = glyphs[k][0]
                if name:
                    uses.append('<use href="#%s" transform="matrix(%.5g %.5g %.5g %.5g %s %s)"/>' % (name, a, b, c, d, _n(x), _n(y)))
            if uses:
                body.append('<g fill="%s"%s>%s</g>' % (fill, ex, "".join(uses)))
        else:
            if op.kind == "mask":
                uri = _uri(_mask_png(op.w, op.h, bytes(op.data), op.fill.color if isinstance(op.fill, Pattern) else op.fill))
            elif op.kind == "jpeg":
                uri = _uri(op.data, "jpeg")
            elif op.kind == "gray":
                uri = _uri(_key_png(op.w, op.h, bytes(v for v in op.data for _ in range(3))) if op.key else _gray_png(op.w, op.h, bytes(op.data)))
            else:
                uri = _uri(_key_png(op.w, op.h, bytes(op.data)) if op.key else png_bytes(op.w, op.h, bytes(op.data)))
            tag = '<image width="1" height="1" preserveAspectRatio="none" transform="matrix(%s)" href="%s"/>' % (" ".join("%.6g" % v for v in op.m), uri)
            body.append("<g%s>%s</g>" % (ex, tag) if ex else tag)
    words = "".join(ch for ch in page_text(page)[:20000] if ch in "\n\t" or ord(ch) >= 32)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" width="%spt" height="%spt" viewBox="0 0 %s %s">' % ((_n(page.w), _n(page.h)) * 2)]
    if title:
        out.append("<title>%s</title>" % escape("".join(ch for ch in title if ord(ch) >= 32)))
    if words.strip():
        out.append("<desc>%s</desc>" % escape(words))
    out += ["<defs>%s</defs>" % "\n".join(defs), '<rect width="100%" height="100%" fill="#ffffff"/>'] + body + ["</svg>", ""]
    return "\n".join(out).encode("utf-8", "replace")
