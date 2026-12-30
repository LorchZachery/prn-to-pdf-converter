"""Open a printer or plotter file: find the files, work out the language, split the jobs, read the pages."""
import io
import os
import re
import zipfile

import escp
import hpgl
import pcl5
import pclxl
import plain
import shapes
import symbols
from page import Path, Pattern, Text, page_text, scale_of

EXTS = (".prn", ".pcl", ".plt", ".pxl", ".px3", ".pcl6", ".pcl5", ".hpgl", ".hpgl2", ".hpg", ".hgl", ".hp", ".rtl", ".spl", ".escp", ".plo", ".plot", ".lpt",
        ".pjl")
MAX_BYTES = 400 * 1024 * 1024
UEL = b"\x1b%-12345X"
# languages only one printer family understands: what to tell people
HOST = {"ZJS": "Zenographics ZjStream", "ZJSTREAM": "Zenographics ZjStream", "XQX": "HP's XQX", "ACL": "HP's Smart Install format", "SPLC": "Samsung SPL",
        "SPL": "Samsung SPL", "SPL2": "Samsung SPL", "QPDL": "Samsung SPL (QPDL)", "FXHBPL": "Xerox/Dell HBPL", "HBPL": "Xerox/Dell HBPL",
        "HIPERC": "Oki HiperC", "LAVAFLOW": "Konica Minolta LavaFlow", "OPL": "Konica Minolta OPL", "GDI": "a Windows-only (GDI) printer",
        "CAPT": "Canon CAPT", "UFRII": "Canon UFR II", "UFRIILT": "Canon UFR II", "UFR2": "Canon UFR II", "RPCS": "Ricoh RPCS", "PCL3GUI": "HP DeskJet PCL3GUI",
        "PCLM": "HP PCLm", "XL2HB": "Brother GDI", "HBP": "Brother GDI", "LIPS": "Canon LIPS", "PRESCRIBE": "Kyocera PRESCRIBE", "EXPRESS": "imagePRESS",
        "DDST": "Ricoh DDST", "SLX": "Lexmark SLX", "HBP2": "Brother GDI", "LAVAFLOW2": "Konica Minolta LavaFlow", "ESCPAGE": "Epson ESC/Page"}
_PCL = re.compile(rb"\x1b(?:E|=|9|[&*()%][a-z]?[-+]?\d*\.?\d*[@A-Za-z])")
_ESCP = re.compile(rb"\x1b(?:@|[0-24MPgFHT]|[x3AJkrtRWpwlQC\-!SaU].|\*[\x00-\x07\x20-\x2e\x40\x41\x46-\x49]..|[KLYZ][^\x1b]{2}|\([UVvCctG\-].\x00|\.[\x00-\x04]|[$\\]..)", re.S)
_GL = re.compile(rb"^[\s;\x00]*(?:\x1b\.[^\x1b]{0,20}[;:)]?\s*)*(?:IN|BP|DF|PG|SP|PU|PA|PS|IP|SC|RO|CO|VS|PW|LT|TR|AA|CI|DT|LB|IW|PT|NR|CS|PR|EA|O[A-Z])\s*[-;,.\d\s\"A-Z]", re.I)
_GLCMD = re.compile(rb"(?:^|[;\s\d])(IN|SP|PU|PD|PA|PR|LB|SC|IP|SI|SR|DI|CI|AA|EA|LT|PE|PW|VS|DT)(?=[-;,.\d\s:<=>\\]|PU|PD|SP|LT|PA)", re.I)


class InputError(ValueError):
    """The file can't be opened; the message says why and what to do."""


class Doc:
    def __init__(self):
        self.pages = []
        self.jobs = []          # one dict per print job
        self.notes = []
        self.damage = []
        self.lost = {}
        self.softfonts = []
        self.copies = 1
        self.default_paper = None
        self.default_orient = 0
        self.fitted = False
        self.escp24 = False
        self.plain_text = None
        self.external = None    # ("ps" or "pdf", bytes) when another program or no conversion is needed
        self.fonts = set()
        self.pjl = {}

    def note(self, s):
        if s not in self.notes:
            self.notes.append(s)

    def damaged(self, s):
        if s not in self.damage and len(self.damage) < 12:
            self.damage.append(s)

    def missing(self, code):
        self.lost[code] = self.lost.get(code, 0) + 1


# -------------------------------------------------------------------------------------- finding files
def gather(paths):
    """Expand files, folders and .zip files into (display name, loader), plus (name, reason) for what can't be used."""
    items, bad = [], []
    for p in paths:
        if not os.path.exists(p):
            bad.append((p, "not found"))
        elif os.path.isdir(p):
            n = len(items)
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for f in sorted(files):
                    full = os.path.join(root, f)
                    if f.lower().endswith(EXTS) and not f.startswith("._"):
                        items.append((os.path.relpath(full, p), _loader(full)))
                    elif f.lower().endswith(".zip"):
                        _zip(full, items, bad)
            if len(items) == n:
                bad.append((p, "no .prn, .pcl or .plt files in this folder"))
        elif p.lower().endswith(".zip"):
            n, m = len(items), len(bad)
            _zip(p, items, bad)
            if len(items) == n and len(bad) == m:
                bad.append((p, "no .prn, .pcl or .plt files in this zip"))
        else:
            items.append((os.path.basename(p), _loader(p)))
    return items, bad


def _loader(path):
    def load():
        if os.path.getsize(path) > MAX_BYTES:
            raise InputError("the file is larger than 400 MB")
        with open(path, "rb") as fh:
            return fh.read()
    return load


def _zip(path, items, bad):
    try:
        zf = zipfile.ZipFile(path)
        infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as e:
        bad.append((path, "damaged zip file (%s)" % e))
        return
    base = os.path.basename(path)
    for i in sorted(infos, key=lambda i: i.filename):
        leaf = i.filename.rsplit("/", 1)[-1]
        if not leaf.lower().endswith(EXTS) or "__MACOSX" in i.filename or leaf.startswith("._"):
            continue

        def load(i=i):
            if i.file_size > MAX_BYTES:
                raise InputError("the file is larger than 400 MB")
            if i.flag_bits & 1:
                raise InputError("the zip is password protected; unzip it first")
            try:
                with zf.open(i) as fh:
                    b = fh.read(MAX_BYTES + 1)
            except (zipfile.BadZipFile, OSError, EOFError, NotImplementedError, RuntimeError, ValueError) as e:
                raise InputError("this file is damaged inside the zip (%s)" % e)
            except Exception as e:  # zlib.error and friends
                raise InputError("this file is damaged inside the zip (%s)" % e)
            if len(b) > MAX_BYTES:
                raise InputError("the file is larger than 400 MB")
            return b
        items.append((base + "/" + i.filename, load))


# -------------------------------------------------------------------------------------- what is it?
def not_ours(d):
    """Files that carry a printer file name but are something else -> message, or None."""
    h = d[:16]
    if h[:2] == b"PK":
        try:
            names = zipfile.ZipFile(io.BytesIO(d)).namelist()
        except (zipfile.BadZipFile, OSError, ValueError):
            names = []
        if any(n.lower().endswith((".fdseq", ".fpage", ".fdseq/[0].piece")) for n in names) or b"FixedDocSeq" in d[:4000]:
            return "this is an XPS document (Microsoft's own print format), not a printer language. Rename it to .xps and open it with Windows' XPS Viewer or a PDF converter"
        return "this is a zip archive; rename it to .zip and open it"
    for sig, what in ((b"\xff\xd8\xff", "a JPEG picture"), (b"\x89PNG", "a PNG picture"), (b"GIF8", "a GIF picture"), (b"II*\0", "a TIFF picture"),
                      (b"MM\0*", "a TIFF picture"), (b"BM", "a BMP picture") if d[6:10] == b"\0\0\0\0" else (b"\xff\xd8\xff", ""),
                      (b"\xd0\xcf\x11\xe0", "a Microsoft Office document"), (b"{\\rtf", "a Rich Text (.rtf) document"), (b"MZ", "a Windows program"),
                      (b"SQLite", "a database"), (b"\x1f\x8b", "a gzip archive")):
        if h.startswith(sig):
            return "this is %s, not a printer file" % what
    if h[:4] in (b"\0\0\1\0", b"\0\1\0\0") or b" EMF" in d[36:200]:
        return ("this is a Windows spool file in EMF form (pictures of the pages for Windows itself, not printer commands). Turn off 'advanced printing features' "
                "on that printer to get a file with printer commands, or print it again")
    if h.startswith(b"UNIRAST"):
        return "this is an AirPrint raster file (URF), which this tool can't read"
    if h.startswith((b"RaS2", b"RaS3", b"2SaR", b"3SaR", b"RaSt", b"tSaR")):
        return "this is a CUPS/PWG raster file (page pictures for one printer driver), which this tool can't read"
    t = d[:20000]
    if re.search(rb"\^XA", t) and re.search(rb"\^(FO|FD|FT|XZ|LL|PW|BC|A0)", t):
        return "this is a Zebra label (ZPL), a different printer language. A ZPL viewer such as Labelary shows it"
    if re.search(rb"(^|\n)N\r?\n", t) and re.search(rb'(^|\n)[AB]\d+,\d+,\d', t):
        return "this is a label in Eltron/Zebra EPL2 language, which needs a label viewer"
    if re.search(rb"(^|\n)SIZE \d", t) and re.search(rb"(^|\n)(CLS|TEXT|BARCODE|PRINT) ?", t):
        return "this is a label in TSC's TSPL language, which needs a label viewer"
    if re.search(rb"(\x1d[VvLkw!B\x28]|\x1b[ad][\0-\x09])", t) and t.count(b"\x1d") > 1 and not re.search(rb"\x1b[&*(%]", t):
        return "this is a receipt printer file (ESC/POS), which this tool can't draw"
    if b"@BJL" in t or b"\x1b[K\x02\0" in t:
        return "this is a Canon inkjet raster file, which only that printer family understands"
    if b"ESCPR" in t:
        return "this is an Epson ESC/P-R file (page pictures for one inkjet family), which this tool can't read"
    if re.match(rb"\s*(#|set |reset|plot |splot |unset )", t) and re.search(rb"(^|\n)\s*(set (term|output|title|xlabel|xrange)|s?plot )", t) and b"\x1b" not in t:
        return "this is a gnuplot script (text instructions for the gnuplot program), not a plotter file; run it with gnuplot"
    return None


def sniff(d, p=0):
    """Language of the data at p: ps, pdf, xl, pcl, gl, escp, text or None."""
    h = d[p:min(p + 65536, next_uel(d, p + 1))]
    s = h.lstrip(b"\r\n\t \0\x04\x1a")
    if len(h) > 64 and len(set(h[:next_uel(h, 0)])) < (7 if len(h) > 1000 else 3):
        return None   # filler
    if s.startswith(b"%PDF-") or b"%PDF-" in h[:1024]:
        return "pdf"
    if s.startswith((b"%!", b"\xc5\xd0\xd3\xc6")) or (b"%!PS" in h[:4096] and b"\x1b%" not in h[:200]):
        return "ps"
    i = h.find(b" HP-PCL XL;")
    if i > 0 and h[i - 1:i] in (b")", b"(", b"'") and (i < 4096 or not _PCL.search(h[:i])):
        return "xl"
    if s.startswith(b"\x1b."):
        return "gl"
    n5 = len(_PCL.findall(h))
    ne = len(_ESCP.findall(h))
    if h.find(b"\x1b@", 0, 200) >= 0 and ne >= 1 and not h.startswith(b"\x1bE"):
        ne += 3
    if b"\x1b" in h and (n5 or ne):
        if n5 >= ne or s.startswith((b"\x1bE", b"\x1b%", b"\x1b&", b"\x1b*r", b"\x1b*t", b"\x1b(s")):
            odd = sum(1 for c in h if c < 32 and c not in b"\t\n\r\f\x1b\0")
            if len(h) > 4000 and odd > 0.04 * len(h) and n5 * 1500 < len(h) and not re.search(rb"\x1b[*(][a-z][\d.a-z]*[WVwv]", h):
                return None   # a few codes that look right among bytes that make no sense
            return "pcl"
        return "escp"
    if looks_gl(s):
        return "gl"
    if not s:
        return None
    bad = sum(1 for c in h[:20000] if c < 32 and c not in b"\t\n\r\f\b\x0b\0\x1a\x0e\x0f\x12\x14\x04")
    if h[:2] in (b"\xff\xfe", b"\xfe\xff") or (bad == 0 and h[:20000].count(0) < len(h[:20000]) * 0.02):
        return "text"
    return None


def looks_gl(s):
    if not _GL.match(s[:400]):
        return False
    t = s[:20000]
    hits = _GLCMD.findall(t)
    if len(hits) < 2 and not (b";" in t and hits):
        return False
    # plain sentences can start with 'In', 'Pa', 'Co'; commands are most of a plotter file
    words = len(re.findall(rb"[a-z]{3,}", re.sub(rb"(LB|CO)[^\x03;]*", b"", t)))
    return words <= max(3, len(hits))


# -------------------------------------------------------------------------------------- PJL
def parse_pjl(d, p, doc, job):
    """Read @PJL lines from p -> position after them. Stops after ENTER LANGUAGE."""
    n = len(d)
    while p < n:
        q = p
        while q < n and d[q] in b"\r\n \t\0":
            q += 1
        if d[q:q + 4].upper() != b"@PJL":
            break
        e = d.find(b"\n", q)
        u = d.find(b"\x1b", q, e if e >= 0 else n)
        if u >= 0:
            e = u - 1
        elif e < 0:
            e = n - 1
        line = d[q + 4:e + 1].decode("latin-1").strip()
        p = e + 1
        up = line.upper()
        m = re.match(r"ENTER\s+LANGUAGE\s*=\s*\"?([\w-]+)", up)
        if m:
            job["language"] = m.group(1)
            return p
        m = re.match(r"JOB\b.*?NAME\s*=\s*\"([^\"]*)\"", line, re.I) or re.match(r"SET\s+JOBNAME\s*=\s*\"?([^\"]*)", line, re.I) or \
            re.match(r"JOB\b.*?\bNAME\s*=\s*([^\s\"]\S*)", line, re.I)
        if m and m.group(1).strip():
            job.setdefault("name", m.group(1).strip()[:200])
        m = re.match(r"(?:SET|DEFAULT)\s+(?:LPARM\s*:\s*\w+\s+)?([\w-]+)\s*=\s*\"?([^\"]*)", line, re.I)
        if m:
            k, v = m.group(1).upper(), m.group(2).strip()
            if k in ("PAPER", "ORIENTATION", "COPIES", "QTY", "DUPLEX", "RENDERMODE", "RESOLUTION", "USERNAME", "TIMESTAMP", "FORMLINES", "PAPERLENGTH", "PAPERWIDTH"):
                job["settings"][k] = v
        m = re.match(r"COMMENT\s+(.*)", line, re.I)
        if m and len(job["comments"]) < 20:
            job["comments"].append(m.group(1).strip().strip('"')[:200])
    return p


def use_pjl(doc, job, opts):
    s = job["settings"]
    code = pcl5.PAPER_NAMES.get(re.sub(r"[^a-z0-9]", "", s.get("PAPER", "").lower()))
    doc.default_paper = opts.get("paper") or code or opts.get("fallback_paper")
    doc.default_orient = 1 if s.get("ORIENTATION", "").upper().startswith("LAND") else 0
    for k in ("COPIES", "QTY"):
        if s.get(k, "").isdigit():
            doc.copies = max(doc.copies, int(s[k]))


# -------------------------------------------------------------------------------------- reading
def open_file(data, name="", **opts):
    """data -> Doc with .pages. opts: paper (PCL paper code), asa, language, pins."""
    if not data:
        raise InputError("the file is empty (0 bytes); print to file again")
    if not data.strip(b"\0\r\n \t\x1a\x0c"):
        raise InputError("the file holds only blank bytes, so there is nothing to show")
    doc = Doc()
    if opts.get("language") is None:
        why = not_ours(data)
        if why:
            raise InputError(why)
    p, n, guard = 0, len(data), 0
    pend = None
    while p < n and guard < 5000:
        guard += 1
        if data.startswith(UEL, p):
            p += len(UEL)
            continue
        job = pend or {"language": None, "settings": {}, "comments": []}
        q = p
        while q < n and data[q] in b"\r\n \t\0":
            q += 1
        if data[q:q + 4].upper() == b"@PJL":
            p = parse_pjl(data, q, doc, job)
            pend = job
            if job["language"] is None:
                continue
        elif not data[p:].strip(b"\r\n \t\0\x1a\x04") if n - p < 64 else False:
            break
        pend = None
        use_pjl(doc, job, opts)
        p = read_job(data, p, doc, job, opts)
    if not doc.pages and doc.external is None:
        if doc.jobs and all(j.get("why") for j in doc.jobs):
            raise InputError(doc.jobs[0]["why"])
        extra = "; " + doc.damage[0] if doc.damage else ""
        if doc.jobs:
            raise InputError("the file holds printer commands but nothing that prints%s" % extra)
        raise InputError("only printer settings were found, no page to show")
    name_soft_fonts(doc)
    finish_notes(doc)
    return doc


def next_uel(d, p):
    q = d.find(UEL, p)
    return len(d) if q < 0 else q


LANG = {"PCL": "pcl", "PCL5": "pcl", "PCL5C": "pcl", "PCL5E": "pcl", "PCLXL": "xl", "PCL6": "xl", "HPGL2": "plot", "HPGL": "plot", "HP-GL2": "plot", "HPGL-2": "plot",
        "RTL": "plot", "HP-RTL": "plot", "HPRTL": "plot", "POSTSCRIPT": "ps", "PS": "ps", "PDF": "pdf", "ESCP2": "escp", "EPSON": "escp", "ESCP": "escp",
        "AUTO": None, "TEXT": "text", "PCL3": "pcl"}
LABEL = {"pcl": "PCL 5", "xl": "PCL XL (PCL 6)", "gl": "HP-GL/2", "plot": "HP-GL/2", "ps": "PostScript", "pdf": "PDF", "escp": "Epson ESC/P", "text": "plain text"}


def read_job(d, p, doc, job, opts):
    end = next_uel(d, p)
    want = opts.get("language") or LANG.get(job["language"] or "")
    seen = sniff(d, p)
    kind = want or seen
    if want in ("pcl", "xl") and seen in ("ps", "pdf", "xl"):
        kind = seen
    if want == "xl" and seen != "xl" and seen:
        kind = seen
    if job["language"] and (job["language"] in HOST or job["language"] not in LANG and kind in (None, "text", "gl", "escp")):
        kind = None
    if kind == "pcl" and is_plotter(d, p, job):
        kind = "plot"
    n0 = len(doc.pages)
    if kind is None:
        lang = job["language"]
        if not d[p:end].strip(b"\r\n \t\0") or len(set(d[p:end])) < 7:
            return end if end > p else p + 1
        if lang and lang not in LANG:
            job["why"] = ("this file is in %s, a language that only that printer family understands. Print it again to a file with a PCL or PostScript driver, "
                          "or to Microsoft Print to PDF" % HOST.get(lang, "the printer language '%s'" % lang))
        else:
            job["why"] = ("this isn't a printer language this tool knows (it reads HP PCL 5, PCL 6/XL, HP-GL/2, Epson ESC/P, PostScript and plain text). "
                          "The first bytes are %s%s" % (d[p:p + 12].hex(" "), "; they look like the start of a print job, so it is probably for a printer family "
                                                         "this tool doesn't cover. Which printer or program made it?" if d[p:p + 1] == b"\x1b" else ""))
        doc.jobs.append(job)
        return max(end, p + 1)
    job["kind"] = LABEL[kind]
    doc.jobs.append(job)
    if kind == "xl":
        p2 = end
        try:
            r, k = pclxl.read(d[p:], doc)
            pages, p2 = r.pages, p + k
            while len(pages) > 1 and not pages[-1].ops:
                pages.pop()
            doc.fonts |= r.fontnames
            job["kind"] = "PCL XL (PCL 6)" + (" " + r.version if r.version else "")
        except pclxl.XLError as e:
            doc.damaged(str(e))
            pages = []
        # what follows a session is only padding, another job or the exit code
        nx = next_uel(d, p2)
        rest = d[p2:nx].strip(b"\r\n \t\0")
        q = nx if not rest or len(rest) < 8 else p2
        if q == p2 and sniff(d, q) not in ("xl", "pcl", "ps"):
            q = nx
        end = max(q, p + 1)
    elif kind == "pcl" or kind == "plot":
        body = d[p:min(end, p + 400000)]
        box = not re.search(rb"\x1b\(\d|\x1b\*b|\x1b\([s\d]\d*W|\x1b%0B", body) and plain.boxy(body)
        if box:
            doc.note("the file draws boxes without naming a character set; it was read as DOS text (PC-8)")
        if kind == "plot" and (seen == "gl" or not re.search(rb"\x1b[%*&E]", body)):
            pages = hpgl.read_plot(d, doc, p, end)
        else:
            r, k = pcl5.read(d, doc, p, None, kind == "plot", box)
            pages = r.pages
            doc.fonts |= r.fontnames
            end = max(k, p + 1)
            job["skipped"] = dict(r.skipped)
            for g in pages:
                g.source = LABEL[kind]
            while len(pages) > 1 and not pages[-1].ops:
                pages.pop()
            if pages and not any(g.ops for g in pages):
                pages = []
    elif kind == "gl":
        pages = hpgl.read_plot(d, doc, p, end)
    elif kind == "escp":
        doc.escp24 = opts.get("pins") != 9 and (opts.get("pins") == 24 or bool(re.search(rb"\x1b(?:\*[\x20-\x49]|\(|[+.kXg]|\x1c)", d[p:end])))
        r = escp.read(d, doc, p, end)
        pages = r.pages
        doc.fonts |= r.fontnames
        if any(isinstance(o, Text) for g in pages for o in g.ops):
            doc.note("dot matrix lettering is shown in a typewriter font, at the printer's spacing")
    elif kind == "text":
        pages = plain.read(d[p:end], doc, opts.get("asa"))
        pages = pages if any(g.ops for g in pages) else []
    else:
        body = d[p:end]
        if kind == "ps":
            i = max(0, body.find(b"%!"))
            body = body[i:]
        else:
            body = d[d.find(b"%PDF-", p):]
            j = body.rfind(b"%%EOF")
            if j > 0:
                body = body[:j + 6]
            end = len(d)
        if doc.external is None:
            doc.external = (kind, body)
        else:
            doc.note("the file holds more than one %s job; only the first was converted" % LABEL[kind])
        pages = []
    for g in pages:
        g.job = len(doc.jobs)
        undo_xor(g)
        smooth_dither(g)
        if kind not in ("gl", "plot") and opts.get("upright", True):
            turn_upright(g, doc)
    doc.pages += pages
    job["pages"] = len(doc.pages) - n0
    return max(end, p + 1)


def is_plotter(d, p, job):
    """Large-format jobs (HP-GL/2 with RTL pictures) set their own sheet with PS and have no paper size command."""
    h = d[p:p + 200000]
    if h.lstrip(b"\x1bE\r\n \0").startswith(b"%-1B"):
        return True
    i = re.search(rb"\x1b%-?[01]?B", h)
    if not i or re.search(rb"\x1b&l\d+[a-zA-Z]?", h[:i.start()]) or re.search(rb"\x1b&l[\d.a-z]*A|\x1b\*c\d[\d.]*[xX]", h):
        return False
    return bool(re.search(rb"PS\s*\d+\.?\d*[,\s]+\d+", h[i.end():i.end() + 4000]))


def turn_upright(page, doc):
    """Some drivers print landscape or feed-edge pages sideways. Turn the page when nearly all of its text runs one other way."""
    n = {}
    for o in page.ops:
        if isinstance(o, Text):
            a, b = o.m[0], o.m[1]
            d = (0 if a > 0 else 180) if abs(a) > abs(b) * 20 else (90 if b > 0 else 270) if abs(b) > abs(a) * 20 else -1
            n[d] = n.get(d, 0) + len(o.items)
    if not n:
        return
    d = max(n, key=n.get)
    if d <= 0 or n[d] < 12 or n[d] < 0.9 * sum(n.values()):
        return
    w, h = page.w, page.h
    m = {90: (0, -1, 1, 0, 0, w), 180: (-1, 0, 0, -1, w, h), 270: (0, 1, -1, 0, h, 0)}[d]
    page.transform(m, *((w, h) if d == 180 else (h, w)))
    doc.note("a page was printed sideways or upside down; it was turned so the text reads normally")


# -------------------------------------------------------------------------------------- driver tricks
def _same(a, b):
    if type(a) is not type(b) or a.rop != b.rop or len(a.segs) != len(b.segs):
        return False
    fa, fb = a.fill, b.fill
    if isinstance(fa, Pattern) != isinstance(fb, Pattern) or a.stroke or b.stroke:
        return False
    if isinstance(fa, Pattern):
        if (fa.w, fa.h, fa.rows, fa.color) != (fb.w, fb.h, fb.rows, fb.color):
            return False
    elif fa != fb:
        return False
    return all(s[0] == t[0] and all(abs(u - v) < 0.02 for u, v in zip(s[1:], t[1:])) for s, t in zip(a.segs, b.segs))


def undo_xor(page):
    """Drivers fill a shape with a pattern in three steps: XOR the pattern, paint the shape black, XOR the pattern again.
    PDF viewers smooth edges, which leaves ghosts, so paint the pattern inside the shape directly."""
    ops = page.ops
    if not any(o.rop == "xor" for o in ops):
        return
    out, i, n = [], 0, len(ops)
    isx = [isinstance(o, Path) and o.rop == "xor" for o in ops]
    while i < n:
        if not isx[i]:
            out.append(ops[i])
            i += 1
            continue
        j = i
        while j < n and isx[j]:
            j += 1
        k = j
        while k < n and not isx[k] and k - j < 6:
            k += 1
        m = j - i
        mid = ops[j:k]
        ok = mid and k + m <= n and all(o.rop in (None, "and") and getattr(o, "stroke", None) is None and o.fill == (0, 0, 0)
                                        and (isinstance(o, Path) or (m == 1 and (isinstance(o, Text) or o.kind == "mask"))) for o in mid)
        if ok and all(_same(a, b) for a, b in zip(ops[i:j], ops[k:k + m])):
            for o in mid:
                if m == 1:
                    o.fill, o.rop = ops[i].fill, None
                    out.append(o)
                else:
                    clip = (o.clip or []) + [(o.segs, o.evenodd)]
                    out += [Path(a.segs, a.fill, a.evenodd, clip=clip) for a in ops[i:j]]
            i = k + m
        else:
            out += ops[i:j]
            i = j
    page.ops = out


def smooth_dither(page):
    """Tiles smaller than 1/72 inch are shades of gray or color made of dots; show the shade."""
    done = {}

    def avg(p):
        if not isinstance(p, Pattern) or max(p.w, p.h) * scale_of(p.m) > 1.01:
            return None
        key = (p.w, p.h, bytes(p.color), tuple(p.rows))
        if key not in done:
            n = p.w * p.h
            if p.rgb:
                b = b"".join(p.rows)
                done[key] = tuple(sum(b[c::3]) // n for c in range(3))
            else:
                ink = sum(1 for r in p.rows for x in range(p.w) if r[x >> 3] & (128 >> (x & 7))) / float(n)
                done[key] = tuple(int(round(255 - (255 - c) * ink)) for c in p.color)
        return done[key]

    for o in page.ops:
        if o.rop is None:
            c = avg(o.fill)
            if c is not None:
                if not o.fill.rgb and c != (0, 0, 0):
                    o.rop = "and"
                o.fill = c
            if isinstance(o, Path):
                c = avg(o.stroke)
                o.stroke = o.stroke if c is None else c


# -------------------------------------------------------------------------------------- searchable text
_WORD = re.compile(r"[A-Za-z]{2,}")
_COMMON = set("the of and to in is for on with by at from total date name page no number order invoice amount price tax address phone test print printer document file "
              "de la le der die und das en el y a por para del que un une les des et est mit von zu den im".split())


def _score(s):
    """How much a string looks like writing: 0 to about 1."""
    if not s:
        return 0.0
    ok = sum(1 for c in s if c.isalnum() or c in " .,:;-/()'\"$%&#@+*=?!\n")
    letters = [c for c in s if c.isalpha()]
    vowels = sum(1 for c in letters if c.lower() in "aeiouyäöüéèáóíàêôâ")
    ratio = vowels / float(len(letters)) if letters else 0.35
    v = 1.0 - min(1.0, abs(ratio - 0.38) * 2.2)
    flips = sum(1 for a, b in zip(s, s[1:]) if a.islower() and b.isupper()) / float(max(1, len(letters)))
    words = _WORD.findall(s)
    com = sum(1 for w in words if w.lower() in _COMMON) / float(max(1, len(words)))
    return ok / float(len(s)) * 0.5 + v * 0.35 + com * 0.4 - min(0.4, flips * 2)


def name_soft_fonts(doc):
    """Downloaded fonts carry shapes, not letters. Work out which code is which letter so the PDF can be searched."""
    fonts = [f for f in doc.softfonts if f.used]
    if not fonts:
        return
    seqs = {}
    for pg in doc.pages:
        for op in pg.ops:
            f = getattr(op, "font", None)
            if f is not None and hasattr(f, "unicode"):
                seqs.setdefault(id(f), []).append([k for k, _x, _y in op.items])
    lost = total = 0
    for f in fonts:
        seq = seqs.get(id(f), [])
        if not seq:
            continue
        table = symbols.table(f.symset) if getattr(f, "symset", 0) else None
        maps = [lambda c: chr(c) if 32 <= c < 0xD800 or 0xE000 <= c < 0x110000 else ""]
        if table is not None:
            maps.append(lambda c, t=table: chr(t(c)) if c < 256 and t(c) else "")
        maps.append(lambda c: chr(c - 0xF000) if 0xF020 <= c <= 0xF0FF else "")
        if f.kind == "outline":
            def gid(c, f=f):
                g = f.raw[c][0] + 29 if c in f.raw else 0
                return chr(g) if 32 <= g < 127 else ""
            maps.append(gid)
        maps.append(lambda c: chr(c + 29) if 3 <= c <= 97 else "")
        best, how = 0.0, None
        for m in maps:
            s = "\n".join("".join(m(c) for c in run) or "\x00" * len(run) for run in seq)[:20000]
            n = float(sum(len(r) for r in seq)) or 1.0
            sc = _score(s) * min(1.0, len(s.replace("\n", "")) / n)
            if sc > best + 0.02:
                best, how = sc, m
        used = sum(f.used.values())
        total += used
        got, sure = shapes.letters(f, maps, seq)
        if sure:
            f.unicode = got
            lost += sum(v for c, v in f.used.items() if c not in got)
        elif best >= 0.8 and how:
            f.unicode = {c: how(c) for c in f.used if how(c)}
        else:
            lost += used
    if total and lost > 0.3 * total:
        doc.note("some text uses fonts the file made itself, without saying which letter is which: it looks right but can't be searched or copied")


def finish_notes(doc):
    n = sum(doc.lost.values())
    shown = sum(len(o.items) for p in doc.pages for o in p.ops if isinstance(o, Text))
    if n > 200 and n > 0.05 * shown:
        doc.damaged("much of the text is not readable, so the file is probably damaged or in a dialect this tool doesn't know; don't trust these pages")
    elif n:
        doc.note("%d character(s) have no shape in the fonts used here and were left blank" % n)
    if doc.copies > 1:
        doc.note("the job asked for %d copies; each page is included once" % doc.copies)


def text_of(doc):
    if doc.plain_text is not None and len(doc.jobs) == 1:
        return doc.plain_text
    return "\f".join(page_text(p) for p in doc.pages)


def csv_cell(v):
    if isinstance(v, str) and (v[:1] in ("=", "+", "@", "\t", "\r") or (v[:1] == "-" and not re.fullmatch(r"-\d+(\.\d+)?", v))):
        return "'" + v
    return v


def safe_name(s, fallback="page"):
    s = re.sub(r"[^\w\-. ]+", "_", s, flags=re.UNICODE).strip(" ._")
    return (s or fallback)[:80]


def drawn_size(page):
    """Width and height in mm of what is drawn on a page, or None. For drawings; text pages give a rough answer."""
    b = page.bbox()
    return [round((b[2] - b[0]) * 25.4 / 72, 1), round((b[3] - b[1]) * 25.4 / 72, 1)] if b else None


def count(n, one, many=None):
    return "%d %s" % (n, one if n == 1 else many or one + "s")


def paper_name(w, h):
    for n, a, b in [(v[0], v[1], v[2]) for v in pcl5.PAPER.values()]:
        if abs(w - a) < 3 and abs(h - b) < 3:
            return n
        if abs(w - b) < 3 and abs(h - a) < 3:
            return n + " landscape"
    return ""
