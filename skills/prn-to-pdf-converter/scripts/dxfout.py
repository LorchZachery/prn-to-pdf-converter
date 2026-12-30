"""DXF writer (R12, millimetres, standard library only) for plotter and laser-cutter files.

Lines and shape outlines become polylines, one layer per color; words become TEXT. Fills, shades and pictures have no
place in a cutting or CAD drawing and are left out (counted, so the caller can say so)."""
import math

from page import Path, Pattern, Text, flatten, map_segs

MM = 25.4 / 72
_ACI = [(1, (255, 0, 0)), (2, (255, 255, 0)), (3, (0, 255, 0)), (4, (0, 255, 255)), (5, (0, 0, 255)), (6, (255, 0, 255)), (7, (0, 0, 0)),
        (8, (128, 128, 128)), (9, (192, 192, 192)), (30, (255, 127, 0)), (34, (127, 63, 0)), (94, (0, 127, 0)), (174, (0, 0, 127)), (14, (127, 0, 0))]


def _f(v):
    s = "%.4f" % v
    return "0.0" if s in ("-0.0000", "0.0000") else s


def _esc(s):
    return "".join(c if 32 <= ord(c) < 127 else "\\U+%04X" % ord(c) for c in s if ord(c) >= 32 and ord(c) < 0x10000)


def _outside(op, page):
    """True when the clip hides all of a path."""
    pts = [(s[i], s[i + 1]) for s in op.segs for i in range(1, len(s), 2)]
    if not pts:
        return True
    a, b = min(p[0] for p in pts), max(p[0] for p in pts)
    c, d = min(p[1] for p in pts), max(p[1] for p in pts)
    for segs, _eo in op.clip or []:
        q = [(s[i], s[i + 1]) for s in segs for i in range(1, len(s), 2)]
        if not q or b < min(p[0] for p in q) or a > max(p[0] for p in q) or d < min(p[1] for p in q) or c > max(p[1] for p in q):
            return True
    return False


def page_dxf(page):
    """-> (bytes, {"lines": n, "words": n, "left_out": n})"""
    H = page.h
    layers, ents = {}, []
    count = {"lines": 0, "words": 0, "left_out": 0}

    def layer(c):
        if isinstance(c, Pattern):
            c = c.color
        c = tuple(int(v) for v in c)
        if c not in layers:
            aci = min(_ACI, key=lambda t: sum((u - v) ** 2 for u, v in zip(t[1], c)))[0]
            layers[c] = ("BLACK" if c == (0, 0, 0) else "COLOR_%02X%02X%02X" % c, aci)
        return layers[c][0]

    def poly(pts, closed, lay):
        out = [pts[0]]
        for p in pts[1:]:
            if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) > 1e-4:
                out.append(p)
        if len(out) > 2 and abs(out[0][0] - out[-1][0]) + abs(out[0][1] - out[-1][1]) < 1e-3:
            out.pop()
            closed = True
        if len(out) < 2:
            return
        count["lines"] += 1
        q = [(_f(x * MM), _f((H - y) * MM)) for x, y in out]
        if len(q) == 2:
            ents.append("0\nLINE\n8\n%s\n10\n%s\n20\n%s\n30\n0.0\n11\n%s\n21\n%s\n31\n0.0" % ((lay,) + q[0] + q[1]))
            return
        ents.append("0\nPOLYLINE\n8\n%s\n66\n1\n10\n0.0\n20\n0.0\n30\n0.0\n70\n%d" % (lay, 1 if closed else 0))
        ents.extend("0\nVERTEX\n8\n%s\n10\n%s\n20\n%s\n30\n0.0" % ((lay,) + p) for p in q)
        ents.append("0\nSEQEND\n8\n%s" % lay)

    for op in page.ops:
        if isinstance(op, Path):
            c = op.stroke if op.stroke is not None else op.fill
            if c is None or c == (255, 255, 255) or (op.clip and _outside(op, page)):
                continue
            lay = layer(c)
            for pts, closed in flatten(op.segs, 0.02):
                poly(pts, closed or op.stroke is None, lay)
        elif isinstance(op, Text):
            if op.fill == (255, 255, 255):
                continue
            a, b, c, d = op.m
            size = math.hypot(c, d)
            lay = layer(op.fill)
            word, start, end = "", None, None

            def flush():
                nonlocal word, start
                if word.strip():
                    count["words"] += 1
                    ents.append("0\nTEXT\n8\n%s\n10\n%s\n20\n%s\n30\n0.0\n40\n%s\n1\n%s\n50\n%s" % (
                        lay, _f(start[0] * MM), _f((H - start[1]) * MM), _f(cap * MM), _esc(word), _f(-math.degrees(math.atan2(b, a)) % 360)))
                word, start = "", None

            cap = size * 0.72 if op.font.kind == "outline" else size * op.font.dpi / 7.2 * 0.72
            for key, x, y in op.items:
                u = op.font.uni(key)
                if not u and op.font.kind == "outline":
                    flush()
                    for pts, closed in flatten(map_segs(op.font.glyph(key).segs, (a, b, c, d, x, y)), 0.02):
                        poly(pts, True, lay)
                    continue
                if not u:
                    count["left_out"] += 1
                    continue
                if end is not None and math.hypot(x - end[0], y - end[1]) > 0.17 * cap / 0.72:
                    flush()
                if u == " ":
                    flush()
                else:
                    if start is None:
                        start = (x, y)
                    word += u
                w = op.font.adv(key)
                end = (x + a * w, y + b * w)
            flush()
        else:
            count["left_out"] += 1
    lt = "".join("0\nLAYER\n2\n%s\n70\n0\n62\n%d\n6\nCONTINUOUS\n" % v for v in layers.values())
    out = ("0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n9\n$INSUNITS\n70\n4\n9\n$EXTMIN\n10\n0.0\n20\n0.0\n30\n0.0\n9\n$EXTMAX\n10\n%s\n20\n%s\n30\n0.0\n0\nENDSEC\n"
           "0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLTYPE\n70\n1\n0\nLTYPE\n2\nCONTINUOUS\n70\n0\n3\nSolid line\n72\n65\n73\n0\n40\n0.0\n0\nENDTAB\n"
           "0\nTABLE\n2\nLAYER\n70\n%d\n%s0\nENDTAB\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n%s0\nENDSEC\n0\nEOF\n") % (
               _f(page.w * MM), _f(page.h * MM), len(layers), lt, "".join(e + "\n" for e in ents))
    return out.encode("ascii", "replace"), count
