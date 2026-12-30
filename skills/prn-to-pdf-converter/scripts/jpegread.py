"""JPEG reader (standard library only), baseline and progressive. Big pictures are decoded at 1/2, 1/4 or 1/8 size."""
import math
import re
import struct


class ImageError(Exception):
    """The picture can't be read."""


class Image:
    def __init__(self, width, height, rgb, alpha=None):
        self.width, self.height, self.rgb, self.alpha = width, height, rgb, alpha
        self.notes = []


def _check_size(w, h, limit=60_000_000):
    if w * h > limit:
        raise ImageError("the picture is %d x %d pixels, too big" % (w, h))


ZIGZAG = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6,
          7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31,
          39, 46, 53, 60, 61, 54, 47, 55, 62, 63]


def _extend(v, s):
    return v - (1 << s) + 1 if s and v < (1 << (s - 1)) else v


class _Huff:
    """A Huffman table as 65536-entry lookups on the next 16 bits.
    raw[i] = (code length, symbol); dc[i] / ac[i] also fold in the value bits when they fit."""

    def __init__(self, counts, symbols):
        raw = [None] * 65536
        code, k = 0, 0
        self.codes = []
        for length in range(1, 17):
            for _ in range(counts[length - 1]):
                if k >= len(symbols):
                    raise ImageError("the JPEG has a damaged Huffman table")
                sym = symbols[k]
                k += 1
                if code >= (1 << length):
                    raise ImageError("the JPEG has a damaged Huffman table")
                self.codes.append((code, length, sym))
                base = code << (16 - length)
                entry = (length, sym)
                raw[base:base + (1 << (16 - length))] = [entry] * (1 << (16 - length))
                code += 1
            code <<= 1
        self.raw = raw
        self._dc = self._ac = None

    @property
    def dc(self):
        if self._dc is None:
            t = [None] * 65536
            for code, length, s in self.codes:
                base = code << (16 - length)
                n = 1 << (16 - length)
                if s == 0:
                    t[base:base + n] = [(length, 0, 0)] * n
                elif length + s <= 16:
                    sh = 16 - length - s
                    m = (1 << s) - 1
                    t[base:base + n] = [(length + s, _extend((j >> sh) & m, s), 0) for j in range(n)]
                else:
                    t[base:base + n] = [(length, 0, s)] * n
            self._dc = t
        return self._dc

    @property
    def ac(self):
        if self._ac is None:
            t = [None] * 65536
            for code, length, sym in self.codes:
                base = code << (16 - length)
                n = 1 << (16 - length)
                r, s = sym >> 4, sym & 15
                if s == 0:
                    t[base:base + n] = [(length, 64 if r != 15 else 15, 0, 0)] * n  # EOB / ZRL
                elif length + s <= 16:
                    sh = 16 - length - s
                    m = (1 << s) - 1
                    t[base:base + n] = [(length + s, r, _extend((j >> sh) & m, s), 0) for j in range(n)]
                else:
                    t[base:base + n] = [(length, r, 0, s)] * n
            self._ac = t
        return self._ac


def _scan_end(data, pos):
    """Index of the marker that ends the entropy-coded data starting at pos."""
    n = len(data)
    while True:
        i = data.find(b"\xff", pos)
        if i < 0 or i + 1 >= n:
            return n
        nb = data[i + 1]
        if nb == 0 or 0xD0 <= nb <= 0xD7 or nb == 0xFF:
            pos = i + 1 if nb == 0xFF else i + 2
            continue
        return i


_RST = re.compile(rb"\xff[\xd0-\xd7]")


def _chunks(seg):
    out = []
    for c in _RST.split(seg):
        c = c.replace(b"\xff\x00", b"\xff")
        out.append((c + b"\x00" * 8, len(c) * 8))
    return out


def decode_jpeg(data, need=0):
    pos = 2
    n = len(data)
    qt = {}
    hts = {}
    frame = None
    comps = []
    ri = 0
    adobe = None
    progressive = False
    scale = 1
    eob_state = {}
    cut_rows = 1 << 30
    detail_cut = False
    notes = []
    while pos < n:
        if data[pos] != 0xFF:
            nxt = data.find(b"\xff", pos)
            if nxt < 0:
                break
            pos = nxt
            continue
        marker = data[pos + 1] if pos + 1 < n else 0xD9
        pos += 2
        if marker == 0xFF:
            pos -= 1
            continue
        if marker == 0xD9:
            break
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if pos + 2 > n:
            break
        seglen = struct.unpack(">H", data[pos:pos + 2])[0]
        seg = data[pos + 2:pos + seglen]
        pos += seglen
        if marker == 0xEE and seg[:5] == b"Adobe" and len(seg) >= 12:
            adobe = seg[11]
        elif marker == 0xDB:
            i = 0
            while i < len(seg):
                pq, tq = seg[i] >> 4, seg[i] & 15
                i += 1
                if pq:
                    vals = struct.unpack(">64H", seg[i:i + 128])
                    i += 128
                else:
                    vals = tuple(seg[i:i + 64])
                    i += 64
                q = [0] * 64
                for k in range(64):
                    q[ZIGZAG[k]] = vals[k]
                qt[tq] = q
        elif marker == 0xC4:
            i = 0
            while i + 17 <= len(seg):
                tc, th = seg[i] >> 4, seg[i] & 15
                counts = list(seg[i + 1:i + 17])
                total = sum(counts)
                syms = list(seg[i + 17:i + 17 + total])
                hts[(tc, th)] = _Huff(counts, syms)
                i += 17 + total
        elif marker == 0xDD:
            ri = struct.unpack(">H", seg[:2])[0]
        elif marker in (0xC0, 0xC1, 0xC2):
            progressive = marker == 0xC2
            prec, H, W, nc = struct.unpack(">BHHB", seg[:6])
            if prec != 8:
                raise ImageError(f"this is a {prec}-bit JPEG (medical or scientific); save it as a normal JPG or PNG")
            if H == 0:
                raise ImageError("the JPEG doesn't say its height (DNL files aren't supported)")
            _check_size(W, H, 250_000_000)  # 200 MP phone photos are fine: they're read at reduced size
            comps = []
            for c in range(nc):
                cid, hv, tq = seg[6 + 3 * c:9 + 3 * c]
                comps.append({"id": cid, "h": max(1, hv >> 4), "v": max(1, hv & 15), "tq": tq, "pred": 0})
            hmax = max(c["h"] for c in comps)
            vmax = max(c["v"] for c in comps)
            mcux = -(-W // (8 * hmax))
            mcuy = -(-H // (8 * vmax))
            for c in comps:
                c["bw"] = mcux * c["h"]
                c["bh"] = mcuy * c["v"]
                c["bwn"] = -(-(-(-W * c["h"] // hmax)) // 8)
                c["bhn"] = -(-(-(-H * c["v"] // vmax)) // 8)
            frame = (W, H, hmax, vmax, mcux, mcuy)
            long_side = max(W, H)
            for s in (8, 4, 2):
                if need and long_side // s >= need:
                    scale = s
                    break
            for c in comps:
                c["coef"] = [0 if scale == 8 else None] * (c["bw"] * c["bh"])
        elif marker in (0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            kind = "arithmetic-coded" if marker >= 0xC9 else "lossless or hierarchical"
            raise ImageError(f"this is a rare {kind} JPEG; open it in any photo app and save it as a normal JPG")
        elif marker == 0xDA:
            if frame is None:
                raise ImageError("the JPEG is damaged (picture data before the header)")
            ns = seg[0]
            scomps = []
            for i in range(ns):
                cid, t = seg[1 + 2 * i], seg[2 + 2 * i]
                c = next((c for c in comps if c["id"] == cid), None)
                if c is None:
                    raise ImageError("the JPEG is damaged (unknown color channel)")
                scomps.append((c, t >> 4, t & 15))
            Ss, Se, Ah, Al = seg[1 + 2 * ns], seg[2 + 2 * ns], seg[3 + 2 * ns] >> 4, seg[3 + 2 * ns] & 15
            end = _scan_end(data, pos)
            body = data[pos:end]
            pos = end
            if progressive and scale == 8 and Ss > 0:
                continue  # 1/8 scale needs only the DC values
            if progressive and scale != 8 and Ss > 0 and Ss >= _needed_k(scale):
                continue  # only fine detail we don't need at this scale
            eob_state["ui"] = 0
            eob_state["cut"] = False
            try:
                _decode_scan(body, frame, scomps, hts, ri, progressive, Ss, Se, Ah, Al, scale, eob_state)
            except (IndexError, TypeError):
                eob_state["cut"] = True
            if eob_state["cut"] and (not progressive or (Ss == 0 and Ah == 0)):
                ui = eob_state["ui"]
                if len(scomps) == 1:
                    c = scomps[0][0]
                    rows = (ui // max(1, c["bwn"])) * 8 * vmax // c["v"]
                else:
                    rows = (ui // mcux) * 8 * vmax
                cut_rows = min(cut_rows, rows)
            elif eob_state["cut"]:
                detail_cut = True
    if frame is None:
        raise ImageError("the JPEG is damaged or incomplete (no picture header)")
    W, H, hmax, vmax, mcux, mcuy = frame
    for c in comps:
        if c["tq"] not in qt:
            raise ImageError("the JPEG is missing a quantization table")
    img = _jpeg_pixels(frame, comps, qt, scale, adobe)
    if cut_rows < H:
        keep = -(-cut_rows // scale)
        if img.alpha is None:
            img.alpha = bytearray(b"\xff" * (img.width * img.height))
        img.alpha[keep * img.width:] = bytes(len(img.alpha) - keep * img.width)
        notes.append("a JPEG picture in the file is cut off")
    elif detail_cut:
        notes.append("the end of the JPEG file is missing, so part of the picture has less detail")
    img.notes = notes + img.notes
    img.source_size = (W, H)
    img.scale = scale
    img.format = "JPEG (progressive)" if progressive else "JPEG"
    return img


def _needed_k(scale):
    """Smallest zigzag index we can ignore at this scale (all coefs with u,v < 8/scale come before it)."""
    nn = 8 // scale
    need = [k for k in range(64) if ZIGZAG[k] % 8 < nn and ZIGZAG[k] // 8 < nn]
    return max(need) + 1


def _decode_scan(body, frame, scomps, hts, ri, progressive, Ss, Se, Ah, Al, scale, st):
    W, H, hmax, vmax, mcux, mcuy = frame
    chunks = _chunks(body)
    single = len(scomps) == 1
    if single:
        c0 = scomps[0][0]
        units = [(bx, by) for by in range(c0["bhn"]) for bx in range(c0["bwn"])]
    else:
        units = [(mx, my) for my in range(mcuy) for mx in range(mcux)]
    total = len(units)
    interval = ri if ri else total
    for c, _, _ in scomps:
        c["pred"] = 0
    dc_only = scale == 8
    kneed = _needed_k(scale) if scale != 1 else 64
    p1 = 1 << Al
    m1 = -1 << Al
    ui = 0
    check_end = not progressive or Ss == 0  # AC scans can code many blocks in zero bits (EOB runs)
    for d, lim in chunks:
        if ui >= total:
            break
        p = 0
        for c, _, _ in scomps:
            c["pred"] = 0
        eobrun = 0
        stop = min(total, ui + interval)
        while ui < stop:
            if check_end and p >= lim:  # ran out of data: the file is cut off
                st["ui"] = ui
                st["cut"] = True
                return
            st["ui"] = ui
            ux, uy = units[ui]
            ui += 1
            if single:
                blocks = ((c0, scomps[0][1], scomps[0][2], uy * c0["bw"] + ux),)
            else:
                blocks = []
                for c, td, ta in scomps:
                    for v in range(c["v"]):
                        row = (uy * c["v"] + v) * c["bw"] + ux * c["h"]
                        for h in range(c["h"]):
                            blocks.append((c, td, ta, row + h))
            for c, td, ta, bi in blocks:
                coef = c["coef"]
                if not progressive:
                    dct = hts[(0, td)].dc
                    b = p >> 3
                    ln, diff, pend = dct[((d[b] << 16 | d[b + 1] << 8 | d[b + 2]) >> (8 - (p & 7))) & 0xFFFF]
                    p += ln
                    if pend:
                        b = p >> 3
                        v = ((d[b] << 24 | d[b + 1] << 16 | d[b + 2] << 8 | d[b + 3]) >> (32 - (p & 7) - pend)) \
                            & ((1 << pend) - 1)
                        p += pend
                        diff = _extend(v, pend)
                    c["pred"] += diff
                    act = hts[(1, ta)].ac
                    if dc_only:
                        coef[bi] = c["pred"]
                        k = 1
                        while k < 64:
                            b = p >> 3
                            ln, run, val, pend = act[((d[b] << 16 | d[b + 1] << 8 | d[b + 2]) >> (8 - (p & 7)))
                                                     & 0xFFFF]
                            p += ln + pend
                            k += run + 1
                    else:
                        blk = [0] * kneed
                        blk[0] = c["pred"]
                        k = 1
                        while k < 64:
                            b = p >> 3
                            ln, run, val, pend = act[((d[b] << 16 | d[b + 1] << 8 | d[b + 2]) >> (8 - (p & 7)))
                                                     & 0xFFFF]
                            p += ln
                            if run == 64:
                                break
                            k += run
                            if pend:
                                b = p >> 3
                                v = ((d[b] << 24 | d[b + 1] << 16 | d[b + 2] << 8 | d[b + 3])
                                     >> (32 - (p & 7) - pend)) & ((1 << pend) - 1)
                                p += pend
                                val = _extend(v, pend)
                            if k < kneed:
                                blk[k] = val
                            k += 1
                        if kneed == 64:  # full size: natural order like progressive blocks
                            nat = [0] * 64
                            for kk, x in enumerate(blk):
                                if x:
                                    nat[ZIGZAG[kk]] = x
                            blk = nat
                        coef[bi] = blk
                    continue
                # ---- progressive
                if Ss == 0:
                    if Ah == 0:
                        dct = hts[(0, td)].dc
                        b = p >> 3
                        ln, diff, pend = dct[((d[b] << 16 | d[b + 1] << 8 | d[b + 2]) >> (8 - (p & 7))) & 0xFFFF]
                        p += ln
                        if pend:
                            b = p >> 3
                            v = ((d[b] << 24 | d[b + 1] << 16 | d[b + 2] << 8 | d[b + 3]) >> (32 - (p & 7) - pend)) \
                                & ((1 << pend) - 1)
                            p += pend
                            diff = _extend(v, pend)
                        c["pred"] += diff
                        val = c["pred"] << Al
                        if dc_only:
                            coef[bi] = val
                        else:
                            blk = coef[bi]
                            if blk is None:
                                blk = coef[bi] = [0] * 64
                            blk[0] = val
                    else:
                        b = p >> 3
                        bit = (d[b] >> (7 - (p & 7))) & 1
                        p += 1
                        if bit:
                            if dc_only:
                                coef[bi] |= p1
                            else:
                                blk = coef[bi]
                                if blk is None:
                                    blk = coef[bi] = [0] * 64
                                blk[0] |= p1
                    continue
                blk = coef[bi]
                if blk is None:
                    blk = coef[bi] = [0] * 64
                raw = hts[(1, ta)].raw
                if Ah == 0:
                    if eobrun > 0:
                        eobrun -= 1
                        continue
                    k = Ss
                    while k <= Se:
                        b = p >> 3
                        ln, sym = raw[((d[b] << 16 | d[b + 1] << 8 | d[b + 2]) >> (8 - (p & 7))) & 0xFFFF]
                        p += ln
                        r, s = sym >> 4, sym & 15
                        if s == 0:
                            if r < 15:
                                eobrun = (1 << r) - 1
                                if r:
                                    b = p >> 3
                                    eobrun += ((d[b] << 24 | d[b + 1] << 16 | d[b + 2] << 8 | d[b + 3])
                                               >> (32 - (p & 7) - r)) & ((1 << r) - 1)
                                    p += r
                                break
                            k += 16
                            continue
                        k += r
                        b = p >> 3
                        v = ((d[b] << 24 | d[b + 1] << 16 | d[b + 2] << 8 | d[b + 3]) >> (32 - (p & 7) - s)) \
                            & ((1 << s) - 1)
                        p += s
                        if k < 64:
                            blk[ZIGZAG[k]] = _extend(v, s) * p1
                        k += 1
                else:
                    k = Ss
                    if eobrun <= 0:
                        while k <= Se:
                            b = p >> 3
                            ln, sym = raw[((d[b] << 16 | d[b + 1] << 8 | d[b + 2]) >> (8 - (p & 7))) & 0xFFFF]
                            p += ln
                            r, s = sym >> 4, sym & 15
                            if s:
                                b = p >> 3
                                bit = (d[b] >> (7 - (p & 7))) & 1
                                p += 1
                                s = p1 if bit else m1
                            elif r != 15:
                                eobrun = 1 << r
                                if r:
                                    b = p >> 3
                                    eobrun += ((d[b] << 24 | d[b + 1] << 16 | d[b + 2] << 8 | d[b + 3])
                                               >> (32 - (p & 7) - r)) & ((1 << r) - 1)
                                    p += r
                                break
                            while k <= Se:
                                z = ZIGZAG[k]
                                cv = blk[z]
                                if cv != 0:
                                    b = p >> 3
                                    bit = (d[b] >> (7 - (p & 7))) & 1
                                    p += 1
                                    if bit and (cv & p1) == 0:
                                        blk[z] = cv + p1 if cv >= 0 else cv + m1
                                else:
                                    r -= 1
                                    if r < 0:
                                        break
                                k += 1
                            if s and k <= Se:
                                blk[ZIGZAG[k]] = s
                            k += 1
                    if eobrun > 0:
                        while k <= Se:
                            z = ZIGZAG[k]
                            cv = blk[z]
                            if cv != 0:
                                b = p >> 3
                                bit = (d[b] >> (7 - (p & 7))) & 1
                                p += 1
                                if bit and (cv & p1) == 0:
                                    blk[z] = cv + p1 if cv >= 0 else cv + m1
                            k += 1
                        eobrun -= 1
    if ui < total:  # cut off exactly at a restart marker: whole intervals are missing
        st["ui"] = ui
        st["cut"] = True


def _jpeg_pixels(frame, comps, qt, scale, adobe):
    W, H, hmax, vmax, mcux, mcuy = frame
    nn = 8 // scale
    ow, oh = -(-W // scale), -(-H // scale)
    planes = []
    if nn > 1:
        # libjpeg's scaled IDCT: the 8-point normalisation evaluated at nn points (DC -> F0/8)
        basis = [[((1 / math.sqrt(2)) if u == 0 else 1.0) / 2 * math.cos((2 * x + 1) * u * math.pi / (2 * nn))
                  for u in range(nn)] for x in range(nn)]
    for c in comps:
        q = qt[c["tq"]]
        bw, bh = c["bw"], c["bh"]
        pw = bw * nn
        plane = bytearray(pw * bh * nn)
        coef = c["coef"]
        if nn == 1:
            q0 = q[0]
            for i, dc in enumerate(coef):
                v = int(dc * q0 / 8 + 128.5) if dc is not None else 128
                plane[i] = 0 if v < 0 else 255 if v > 255 else v
        else:
            for bi, blk in enumerate(coef):
                by, bx = divmod(bi, bw)
                if blk is None:
                    vals = [128] * (nn * nn)
                else:
                    F = [[0.0] * nn for _ in range(nn)]
                    if len(blk) == 64:  # natural order (progressive)
                        for v in range(nn):
                            row = v * 8
                            for u in range(nn):
                                x = blk[row + u]
                                if x:
                                    F[v][u] = x * q[row + u]
                    else:  # zigzag order, truncated (baseline)
                        for k, x in enumerate(blk):
                            if x:
                                z = ZIGZAG[k]
                                v, u = divmod(z, 8)
                                if u < nn and v < nn:
                                    F[v][u] = x * q[z]
                    # rows: for each v, out over x
                    tmp = []
                    for v in range(nn):
                        Fv = F[v]
                        if not any(Fv):
                            tmp.append(None)
                            continue
                        tmp.append([sum(basis[x][u] * Fv[u] for u in range(nn) if Fv[u]) for x in range(nn)])
                    vals = []
                    for y in range(nn):
                        by_ = basis[y]
                        for x in range(nn):
                            s = 0.0
                            for v in range(nn):
                                t = tmp[v]
                                if t is not None:
                                    s += by_[v] * t[x]
                            vals.append(s)
                    vals = [int(s + 128.5) if s > -128.5 else 0 for s in vals]
                base = by * nn * pw + bx * nn
                for y in range(nn):
                    rowv = vals[y * nn:(y + 1) * nn]
                    plane[base + y * pw:base + y * pw + nn] = bytes(0 if v < 0 else 255 if v > 255 else v
                                                                     for v in rowv)
        planes.append((plane, pw, c["h"], c["v"]))
    # sample each plane at output pixels
    nc = len(comps)
    out = bytearray(ow * oh * 3)
    samp = []
    for plane, pw, h, v in planes:
        xs = [x * h // hmax for x in range(ow)]
        samp.append((plane, pw, xs, v))
    if nc == 1:
        plane, pw, xs, v = samp[0]
        for y in range(oh):
            row = plane[(y * v // vmax) * pw:]
            line = bytes(row[x] for x in xs) if xs != list(range(ow)) else bytes(row[:ow])
            o = y * ow * 3
            out[o:o + ow * 3:3] = line
            out[o + 1:o + ow * 3:3] = line
            out[o + 2:o + ow * 3:3] = line
        return Image(ow, oh, out)
    if nc not in (3, 4):
        raise ImageError(f"the JPEG has {nc} color channels, which isn't a normal photo")
    transform = adobe if adobe is not None else (1 if nc == 3 else 2)
    if nc == 3 and adobe is None and [c["id"] for c in comps] == [82, 71, 66]:
        transform = 0  # 'R','G','B' ids
    crr = [int(1.402 * (i - 128) * 65536) for i in range(256)]
    cbg = [int(-0.344136 * (i - 128) * 65536) for i in range(256)]
    crg = [int(-0.714136 * (i - 128) * 65536) for i in range(256)]
    cbb = [int(1.772 * (i - 128) * 65536) for i in range(256)]
    for y in range(oh):
        rows = []
        for plane, pw, xs, v in samp:
            r0 = (y * v // vmax) * pw
            rows.append([plane[r0 + x] for x in xs])
        o = y * ow * 3
        if nc == 3:
            A, B, C = rows
            if transform == 0:
                out[o:o + ow * 3:3] = bytes(A)
                out[o + 1:o + ow * 3:3] = bytes(B)
                out[o + 2:o + ow * 3:3] = bytes(C)
                continue
            line = bytearray(ow * 3)
            for x in range(ow):
                Yv = A[x] << 16
                cb, cr = B[x], C[x]
                r = (Yv + crr[cr] + 32768) >> 16
                g = (Yv + cbg[cb] + crg[cr] + 32768) >> 16
                b = (Yv + cbb[cb] + 32768) >> 16
                line[3 * x] = 0 if r < 0 else 255 if r > 255 else r
                line[3 * x + 1] = 0 if g < 0 else 255 if g > 255 else g
                line[3 * x + 2] = 0 if b < 0 else 255 if b > 255 else b
            out[o:o + ow * 3] = line
        else:
            A, B, C, K = rows
            line = bytearray(ow * 3)
            for x in range(ow):
                if transform == 2:  # YCCK
                    Yv = A[x] << 16
                    cb, cr = B[x], C[x]
                    r = 255 - ((Yv + crr[cr] + 32768) >> 16)
                    g = 255 - ((Yv + cbg[cb] + crg[cr] + 32768) >> 16)
                    b = 255 - ((Yv + cbb[cb] + 32768) >> 16)
                    cc = 0 if r < 0 else 255 if r > 255 else r
                    mm = 0 if g < 0 else 255 if g > 255 else g
                    yy = 0 if b < 0 else 255 if b > 255 else b
                else:
                    cc, mm, yy = A[x], B[x], C[x]
                k = K[x]
                # Adobe CMYK JPEGs store inverted values: 255 = no ink
                line[3 * x] = cc * k // 255
                line[3 * x + 1] = mm * k // 255
                line[3 * x + 2] = yy * k // 255
            out[o:o + ow * 3] = line
    img = Image(ow, oh, out)
    if nc == 4:
        img.notes.append("CMYK print JPEG: colors were converted to screen colors and may look a little off")
    return img
