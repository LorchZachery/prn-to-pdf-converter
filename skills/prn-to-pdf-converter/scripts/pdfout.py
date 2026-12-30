"""PDF writer (standard library only): vector paths, searchable text, images, patterns and clipping."""
import zlib

from page import Path, Pattern, Text

MIN_LINE = 0.12  # points; a zero-width printer line is one dot wide
BLEND = {"xor": "Difference", "and": "Darken", "or": "Lighten"}


def n(v):
    if -5e-5 < v < 5e-5:
        return "0"
    s = "%.4f" % v
    return s.rstrip("0").rstrip(".") if "." in s else s


def n2(v):
    s = "%.2f" % v
    s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def seg_ops(segs, fmt=n2):
    out = []
    for s in segs:
        k = s[0]
        if k == "z":
            out.append("h")
        else:
            out.append(" ".join(fmt(v) for v in s[1:]) + " " + k)
    return "\n".join(out)


def pdf_text(s):
    try:
        b = s.encode("latin-1")
    except UnicodeEncodeError:
        b = b"\xfe\xff" + s.encode("utf-16-be")
    return b"(" + b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"\\r") + b")"


def jpeg_components(b):
    p = 2
    while p + 9 < len(b):
        if b[p] != 0xFF:
            p += 1
            continue
        m = b[p + 1]
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return b[p + 9]
        p += 1 if m == 0xFF else 2 if m in (0, 1) or 0xD0 <= m <= 0xD9 else 2 + (b[p + 2] << 8 | b[p + 3])
    return 3


class PdfWriter:
    def __init__(self, title=""):
        self.title = title
        self.objs = [None, None]  # 1 catalog, 2 page tree
        self.kids = []
        self.fonts = {}   # id(font) -> dict(font, codes{key: (part, byte)}, parts[[key...]], ids[])
        self.pats = {}
        self.images = {}
        self.res_id = self._new(None)
        self.xobj = {}
        self.patres = {}

    def _new(self, b):
        self.objs.append(b)
        return len(self.objs)

    def _stream(self, dic, data, compress=True):
        if compress:
            data = zlib.compress(data, 6)
            dic += " /Filter /FlateDecode"
        return self._new(("<< %s /Length %d >>\nstream\n" % (dic, len(data))).encode("latin-1") + data + b"\nendstream")

    # ------------------------------------------------------------------ resources
    def _code(self, font, key):
        f = self.fonts.get(id(font))
        if f is None:
            f = self.fonts[id(font)] = {"font": font, "codes": {}, "parts": [], "nr": len(self.fonts) + 1}
        c = f["codes"].get(key)
        if c is None:
            if not f["parts"] or len(f["parts"][-1]) >= 224:
                f["parts"].append([])
            p = f["parts"][-1]
            c = f["codes"][key] = (len(f["parts"]) - 1, 32 + len(p))
            p.append(key)
        return "F%d_%d" % (f["nr"], c[0]), c[1]

    def _pattern(self, p, H, unit=1):
        k = (id(p.rows), p.m, p.color, H, unit)
        if k in self.pats:
            return self.pats[k][0]
        a, b, c, d, e, f = p.m
        m = tuple(v / unit for v in (a, -b, c, -d, e, H - f))
        if p.rgb:
            im = "/W %d /H %d /CS /RGB /BPC 8" % (p.w, p.h)
            pre = ""
        else:
            im = "/W %d /H %d /IM true /BPC 1 /D [1 0]" % (p.w, p.h)
            pre = "%s %s %s rg " % tuple(n(v / 255.0) for v in p.color)
        body = ("%s%d 0 0 %d 0 %d cm BI %s /F /AHx ID %s> EI" % (
            pre, p.w, -p.h, p.h, im, b"".join(p.rows).hex())).encode()
        oid = self._stream("/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 %d %d] /XStep %d "
                           "/YStep %d /Matrix [%s] /Resources << >>" % (p.w, p.h, p.w, p.h,
                                                                        " ".join("%.6f" % v for v in m)), body)
        name = "P%d" % (len(self.pats) + 1)
        self.pats[k] = (name, p.rows)  # keep rows alive so ids stay unique
        self.patres[name] = oid
        return name

    def _image(self, im):
        k = id(im.data)
        got = self.images.get(k)
        if got and got[1] is im.data and got[2] == (im.kind, im.key):
            return got[0]
        if im.kind == "jpeg":
            comps = jpeg_components(im.data)
            oid = self._stream("/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /%s /BitsPerComponent 8 /Filter /DCTDecode%s" % (
                im.w, im.h, {1: "DeviceGray", 4: "DeviceCMYK"}.get(comps, "DeviceRGB"), " /Decode [1 0 1 0 1 0 1 0]" if comps == 4 else ""), bytes(im.data), False)
            name = "I%d" % (len(self.xobj) + 1)
            self.xobj[name] = oid
            self.images[k] = (name, im.data, (im.kind, im.key))
            return name
        if im.kind == "mask":
            d = "/ImageMask true /BitsPerComponent 1 /Decode [1 0]"
        elif im.kind == "gray":
            d = "/ColorSpace /DeviceGray /BitsPerComponent 8" + (" /Mask [255 255]" if im.key else "")
        else:
            d = "/ColorSpace /DeviceRGB /BitsPerComponent 8" + (" /Mask [255 255 255 255 255 255]" if im.key else "")
        if im.kind != "mask" and im.w * im.h > 4:
            d += " /Interpolate false"
        oid = self._stream("/Type /XObject /Subtype /Image /Width %d /Height %d %s" % (im.w, im.h, d), bytes(im.data))
        name = "I%d" % (len(self.xobj) + 1)
        self.xobj[name] = oid
        self.images[k] = (name, im.data, (im.kind, im.key))
        return name

    # ------------------------------------------------------------------ pages
    def add(self, page):
        H = page.h
        unit = max(1, int(-(-max(page.w, page.h) // 14400)))  # PDF pages stop at 200 inches unless the unit is larger
        out = ["%s 0 0 %s 0 %s cm" % (n(1.0 / unit), n(-1.0 / unit), n2(H / unit))]
        st = {"clip": None, "fill": None, "stroke": None, "lw": None, "cap": None, "join": None, "miter": None,
              "dash": None, "rop": None}
        base = dict(st)

        def setclip(c):
            if c is st["clip"]:
                return
            if st["clip"] is not None:
                out.append("Q")
                st.update(base)
            if c is not None:
                base.update({k: v for k, v in st.items() if k != "clip"})
                out.append("q")
                for segs, eo in c:
                    out.append((seg_ops(segs) if segs else "0 0 m") + (" W* n" if eo else " W n"))
                st["clip"] = c

        def color(v, stroke):
            slot = "stroke" if stroke else "fill"
            if isinstance(v, Pattern):
                name = self._pattern(v, H, unit)
                if st[slot] != name:
                    out.append(("/Pattern CS /%s SCN" if stroke else "/Pattern cs /%s scn") % name)
                    st[slot] = name
            elif st[slot] != v:
                if v[0] == v[1] == v[2]:
                    out.append("%s %s" % (n(v[0] / 255.0), "G" if stroke else "g"))
                else:
                    out.append("%s %s %s %s" % (tuple(n(c / 255.0) for c in v) + ("RG" if stroke else "rg",)))
                st[slot] = v

        def rop(r):
            if st["rop"] != r:
                out.append("/%s gs" % (BLEND[r] if r else "Normal"))
                st["rop"] = r

        for op in page.ops:
            setclip(op.clip)
            rop(op.rop)
            if isinstance(op, Path):
                if op.fill is not None:
                    color(op.fill, False)
                if op.stroke is not None:
                    color(op.stroke, True)
                    w = n2(max(op.width, MIN_LINE))
                    if st["lw"] != w:
                        out.append(w + " w")
                        st["lw"] = w
                    for key, val, o in (("cap", op.cap, "J"), ("join", op.join, "j"), ("miter", n2(max(op.miter, 1)), "M")):
                        if st[key] != val:
                            out.append("%s %s" % (val, o))
                            st[key] = val
                    dash = [n2(max(v, 0)) for v in op.dash[0]] if op.dash else []
                    # a pattern of only zeros is an error in PDF
                    ds = "[%s] %s d" % (" ".join(dash), n2(op.dash[1])) if any(v != "0" for v in dash) else "[] 0 d"
                    if st["dash"] != ds:
                        out.append(ds)
                        st["dash"] = ds
                out.append(seg_ops(op.segs))
                if op.fill is not None and op.stroke is not None:
                    out.append("B*" if op.evenodd else "B")
                elif op.fill is not None:
                    out.append("f*" if op.evenodd else "f")
                else:
                    out.append("S")
            elif isinstance(op, Text):
                color(op.fill, False)
                a, b, c, d = op.m
                out.append("BT")
                last = None
                lin = "%s %s %s %s" % (n(a), n(b), n(c), n(d))
                for key, x, y in op.items:
                    name, code = self._code(op.font, key)
                    if name != last:
                        out.append("/%s 1 Tf" % name)
                        last = name
                    out.append("%s %s %s Tm <%02x> Tj" % (lin, n2(x), n2(y), code))
                out.append("ET")
            else:
                if op.kind == "mask":
                    color(op.fill, False)
                name = self._image(op)
                a, b, c, d, e, f = op.m
                # PDF images have their first row at y = 1
                out.append("q %s %s %s %s %s %s cm /%s Do Q" % (n(a), n(b), n(-c), n(-d), n(e + c), n(f + d), name))
        setclip(None)
        cid = self._stream("", "\n".join(out).encode("latin-1"))
        self.kids.append(self._new(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %s %s]%s /Resources %d 0 R /Contents %d 0 R >>" % (
            n2(page.w / unit), n2(page.h / unit), " /UserUnit %d" % unit if unit > 1 else "", self.res_id, cid)).encode()))

    def _fonts(self):
        res = []
        for f in self.fonts.values():
            font = f["font"]
            for i, keys in enumerate(f["parts"]):
                procs, widths, diffs, maps = [], [], [], []
                for j, key in enumerate(keys):
                    g = font.glyph(key)
                    if font.kind == "bitmap":
                        adv = g.adv * 1000.0
                        if g.bitmap and g.bitmap[0] and g.bitmap[1]:
                            w, h, left, top, rows = g.bitmap
                            box = (left, top - h, left + w, top)
                            body = "%s 0 %s d1 %d 0 0 %d %d %d cm BI /W %d /H %d /IM true /BPC 1 /D [1 0] /F /AHx ID %s> EI" % (
                                n2(adv), " ".join(n2(v * 1000) for v in box), w * 1000, h * 1000, left * 1000,
                                (top - h) * 1000, w, h, b"".join(rows).hex())
                        else:
                            body = "%s 0 0 0 0 0 d1" % n2(adv)
                    else:
                        adv = g.adv * 1000.0
                        xs = [s[q] for s in g.segs for q in range(1, len(s), 2)]
                        ys = [s[q] for s in g.segs for q in range(2, len(s), 2)]
                        box = (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)
                        sl = getattr(font, "slant", 0.0)
                        if sl:
                            box = (box[0] + sl * min(box[1], 0), box[1], box[2] + sl * max(box[3], 0), box[3])
                        body = "%s 0 %s d1" % (n2(adv), " ".join(n2(v * 1000) for v in box))
                        if g.segs:
                            scaled = [(s[0],) + tuple(v * 1000 for v in s[1:]) for s in g.segs]
                            if sl:
                                body += " 1 0 %s 1 0 0 cm" % n(sl)
                            body += "\n" + seg_ops(scaled, lambda v: "%d" % round(v)) + "\nf"
                    procs.append("/g%d %d 0 R" % (j, self._stream("", body.encode("latin-1"))))
                    widths.append(n2(adv))
                    diffs.append("/g%d" % j)
                    u = font.uni(key) or "\ufffd"
                    maps.append("<%02x> <%s>" % (32 + j, u.encode("utf-16-be", "replace").hex()))
                cm = ["/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /U def /CMapType 2 def",
                      "1 begincodespacerange <00> <ff> endcodespacerange"]
                for q in range(0, len(maps), 100):
                    cm.append("%d beginbfchar\n%s\nendbfchar" % (len(maps[q:q + 100]), "\n".join(maps[q:q + 100])))
                cm.append("endcmap CMapName currentdict /CMap defineresource pop end end")
                tu = self._stream("", "\n".join(cm).encode())
                oid = self._new(("<< /Type /Font /Subtype /Type3 /Name /F%d_%d /FontBBox [0 0 0 0] /FontMatrix [0.001 0 0 0.001 0 0]"
                                 " /FirstChar 32 /LastChar %d /Widths [%s] /Encoding << /Type /Encoding /Differences [32 %s] >>"
                                 " /CharProcs << %s >> /ToUnicode %d 0 R /Resources << >> >>" % (
                                     f["nr"], i, 31 + len(keys), " ".join(widths), " ".join(diffs), " ".join(procs), tu)).encode())
                res.append("/F%d_%d %d 0 R" % (f["nr"], i, oid))
        return res

    def bytes(self):
        fonts = self._fonts()
        gs = ["/Normal << /BM /Normal >>"] + ["/%s << /BM /%s >>" % (b, b) for b in sorted(set(BLEND.values()))]
        self.objs[self.res_id - 1] = ("<< /Font << %s >> /XObject << %s >> /Pattern << %s >> /ExtGState << %s >> >>" % (
            " ".join(fonts), " ".join("/%s %d 0 R" % kv for kv in self.xobj.items()),
            " ".join("/%s %d 0 R" % kv for kv in self.patres.items()), " ".join(gs))).encode()
        self.objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        self.objs[1] = ("<< /Type /Pages /Count %d /Kids [%s] >>" % (
            len(self.kids), " ".join("%d 0 R" % k for k in self.kids))).encode()
        info = self._new(b"<< /Producer (prn-to-pdf-converter by Lorch Labs) /Title " + pdf_text(self.title) + b" >>")
        out = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
        off = []
        for i, o in enumerate(self.objs):
            off.append(len(out))
            out += b"%d 0 obj\n" % (i + 1) + o + b"\nendobj\n"
        x = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(off) + 1)
        for o in off:
            out += b"%010d 00000 n \n" % o
        out += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(off) + 1, info, x)
        return bytes(out)


def write(pages, title=""):
    w = PdfWriter(title)
    for p in pages:
        w.add(p)
    return w.bytes()
