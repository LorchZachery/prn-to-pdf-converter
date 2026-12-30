"""Print files that are just text: DOS programs, mainframe listings, Excel's 'Formatted Text' .prn."""
import re

import ttf
from page import Page, Text
from rasterops import BLACK


def decode(b):
    """-> (text, name of the encoding)."""
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace").lstrip("\ufeff"), "UTF-16"
    if b[:3] == b"\xef\xbb\xbf":
        return b[3:].decode("utf-8", "replace"), "UTF-8"
    try:
        return b.decode("ascii"), "plain ASCII"
    except UnicodeDecodeError:
        pass
    try:
        return b.decode("utf-8"), "UTF-8"
    except UnicodeDecodeError:
        pass
    if boxy(b):
        return b.decode("cp437"), "DOS (code page 437)"
    hi = sum(1 for v in b if v > 127)
    dos = sum(b.count(bytes([v])) for v in (0x81, 0x82, 0x84, 0x85, 0x87, 0x8A, 0x94, 0x8E, 0x99, 0x9A, 0xE1))
    if dos > hi * 0.6:
        return b.decode("cp437"), "DOS (code page 437)"
    return b.decode("cp1252", "replace"), "Windows (Latin)"


def boxy(b):
    """Does the text draw boxes with DOS line characters?"""
    return bool(re.search(rb"[\xc4\xcd]{4}|\xb3[^\r\n]{2,}\xb3|\xba[^\r\n]{2,}\xba", b))


def lines_of(text, asa):
    """-> pages of lines; a line is a list of overprinted strings."""
    pages, page = [], []
    text = text.replace("\r\n", "\n")
    cur = [""]

    for ch in re.split(r"([\n\r\f\v])", text):
        if ch == "\n":
            page.append(cur)
            cur = [""]
        elif ch == "\r":
            cur = cur + [""]
        elif ch in ("\f", "\v"):
            if any(cur) or ch == "\v":
                page.append(cur)
            cur = [""]
            if ch == "\f":
                pages.append(page)
                page = []
        elif ch:
            cur = cur[:-1] + [cur[-1] + ch]
    if any(cur):
        page.append(cur)
    if page or not pages:
        pages.append(page)
    if asa:
        out, page = [], []
        for ln in [x for p in pages for x in p]:
            for s in ln:
                c, s = s[:1], s[1:]
                if c == "1":
                    if page:
                        out.append(page)
                    page = [[s]]
                elif c == "+" and page:
                    page[-1].append(s)
                else:
                    page += [[""]] * {"0": 1, "-": 2}.get(c, 0) + [[s]]
        out.append(page)
        pages = out
    return pages


def looks_asa(text):
    """FORTRAN and mainframe listings start every line with a paper control character."""
    ls = [x for x in text.split("\n") if x.strip()][:400]
    if len(ls) < 5:
        return False
    first = [x[0] for x in ls]
    return sum(c in " 01+-" for c in first) == len(first) and first.count("1") >= 1 and first[0] == "1" and first.count(" ") > len(first) * 0.4


def read(data, doc, asa=None):
    text, enc = decode(data.rstrip(b"\x1a\0"))
    text = "".join(c for c in text if c >= " " or c in "\n\r\f\v\t\b")
    if asa is None:
        asa = looks_asa(text)
        if asa:
            doc.note("the first column holds printer paper-control characters; they were used to break the pages and are not shown")
    pages = lines_of(text, asa)
    pages = [[[expand(s) for s in ln] for ln in p] for p in pages]
    wide = max([len(s) for p in pages for ln in p for s in ln] + [1])
    tall = max([len(p) for p in pages] + [1])
    pw, ph = (595.28, 841.89) if doc.default_paper == 26 else (612.0, 792.0)
    margin = 36.0
    explicit = len(pages) > 1
    land = wide > 100
    if land:
        pw, ph = ph, pw
    size = min(10.0, (pw - 2 * margin) / (0.6 * wide))
    if size < 4.5:
        doc.note("the longest line has %d characters, so the text was set very small" % wide)
        size = max(size, 2.0)
    lead = size * 1.2
    per = int((ph - 2 * margin) / lead)
    if explicit and per < tall <= 100:   # keep the file's own pages whole
        lead = (ph - 2 * margin) / tall
        size = min(size, lead / 1.12)
        per = tall
    out = []
    reg, bold = ttf.resident("mono"), ttf.resident("mono", True)
    for p in pages:
        while p and not any(p[-1]):
            p.pop()
        for i in range(0, max(len(p), 1), per):
            pg = Page(pw, ph)
            pg.source = "text"
            for j, ln in enumerate(p[i:i + per]):
                y = margin + size * 0.85 + j * lead
                seen = set()
                same = len([s for s in ln if s.strip()]) > 1 and len({s.rstrip() for s in ln if s.strip()}) == 1
                f = bold if same else reg
                items = []
                for s in ln:
                    for k, ch in enumerate(s):
                        if ch == " " or (k, ch) in seen:
                            continue
                        seen.add((k, ch))
                        if not f.has(ord(ch)):
                            doc.missing(ch)
                            continue
                        items.append((ord(ch), margin + k * size * 0.6, y))
                if items:
                    pg.add(Text(f, (size, 0.0, 0.0, -size), items, BLACK))
            out.append(pg)
    doc.plain_text = "\f".join("\n".join(over(ln) for ln in p) for p in pages)
    doc.encoding = enc
    return out


def over(ln):
    s = ""
    for t in ln:
        s = "".join(b if a == " " else a for a, b in zip(s.ljust(len(t)), t.ljust(len(s))))
    return s.rstrip()


def expand(s):
    if "\b" in s:
        out, i = [], 0
        for c in s:
            if c == "\b":
                i = max(0, i - 1)
            else:
                if i < len(out):
                    out[i] = c if out[i] in " _" else out[i]
                else:
                    out.append(c)
                i += 1
        s = "".join(out)
    return s.expandtabs(8).rstrip()
