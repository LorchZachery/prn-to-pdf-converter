#!/usr/bin/env python3
"""Convert printer and plotter files (.prn, .pcl, .plt, .hpgl and similar) to PDF, PNG, SVG, DXF or text.

Reads HP PCL 5, PCL 6 (PCL XL), HP-GL and HP-GL/2, HP RTL, Epson ESC/P and plain text print files, with no
printer, no HP software and nothing to install. PDF jobs inside a .prn come out as they are; PostScript jobs
need Ghostscript, which is used when it is on the computer.
Every file gets:
  <name>.pdf                  all pages, sharp at any zoom, with text you can search and copy
  <name>-<page>.png / .svg / .dxf     one file per page with --to
  <name>.txt                  the text of all pages with --to txt
A conversion-report.csv lists every file, the pages written and anything that went wrong.

Examples:
  python3 convert.py invoice.prn -o converted
  python3 convert.py old-prints/ -o converted                    # a folder or a .zip
  python3 convert.py report.prn -o converted --to pdf,txt
  python3 convert.py plan.plt -o converted --to pdf,dxf          # lines for CAD or a laser cutter
  python3 convert.py job.pcl -o converted --to png --dpi 200 --pages 1-3
  python3 convert.py label.prn -o converted --paper a4           # only when the file names no paper size

Exit code: 0 when every file converted, 1 when none did or the input/output is wrong, 2 for a wrong option,
3 when some did and some didn't. Markdown summary by default, JSON with --json.
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dxfout  # noqa: E402
import pcl5  # noqa: E402
import pdfout  # noqa: E402
import pngout  # noqa: E402
import prnkit  # noqa: E402
import svgout  # noqa: E402

FORMATS = ["pdf", "png", "svg", "dxf", "txt"]
LANGS = {"pcl": "pcl", "pcl5": "pcl", "pcl6": "xl", "pclxl": "xl", "hpgl": "gl", "hpgl2": "gl", "escp": "escp", "text": "text", "ps": "ps"}


def parse_formats(value):
    if value.strip().lower() == "all":
        return list(FORMATS)
    out = []
    for part in value.split(","):
        p = part.strip().lower().lstrip(".")
        p = {"image": "png", "picture": "png", "text": "txt"}.get(p, p)
        if p and p not in FORMATS:
            raise argparse.ArgumentTypeError("unknown format %r (choose from pdf, png, svg, dxf, txt, or all)" % part)
        if p and p not in out:
            out.append(p)
    if not out:
        raise argparse.ArgumentTypeError("no formats given")
    return out


def parse_pages(value):
    out = []
    for part in value.split(","):
        m = re.match(r"^\s*(\d+)?\s*(-)?\s*(\d+)?\s*$", part)
        if not m or not (m.group(1) or m.group(3)):
            raise argparse.ArgumentTypeError("--pages looks like 1-3,5 or 4-")
        a = int(m.group(1) or 1)
        b = int(m.group(3)) if m.group(3) else (10 ** 6 if m.group(2) else a)
        if a < 1 or b < a:
            raise argparse.ArgumentTypeError("--pages looks like 1-3,5 or 4-")
        out.append((a, b))
    return out


def parse_paper(value):
    code = pcl5.PAPER_NAMES.get(re.sub(r"[^a-z0-9]", "", value.lower()))
    if not code:
        raise argparse.ArgumentTypeError("unknown paper %r (for example letter, legal, a4, a3, ledger, executive, a5)" % value)
    return code


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="printer files, folders, or .zip files of them")
    ap.add_argument("-o", "--out", required=True, help="output folder (created if needed)")
    ap.add_argument("--to", type=parse_formats, default=["pdf"], help="pdf (default), png, svg, dxf, txt, a list, or all")
    ap.add_argument("--pages", type=parse_pages, help="only these pages, like 1-3,5")
    ap.add_argument("--dpi", type=float, default=150, help="PNG resolution (default 150)")
    ap.add_argument("--paper", type=parse_paper, help="paper size for files that don't name one (default letter; text and dot matrix too)")
    ap.add_argument("--language", choices=sorted(LANGS), help="read the file as this language when it is recognised wrongly")
    ap.add_argument("--pins", type=int, choices=[9, 24], help="dot matrix head: 9 or 24 pins, when line spacing or pictures look wrong")
    ap.add_argument("--as-printed", action="store_true", help="don't turn pages whose text runs sideways")
    ap.add_argument("--overwrite", action="store_true", help="replace earlier results in the output folder")
    ap.add_argument("--json", action="store_true", help="print a JSON summary instead of Markdown")
    return ap


def find_ghostscript():
    for n in ("gs", "gswin64c", "gswin32c"):
        p = shutil.which(n)
        if p:
            return p
    base = os.environ.get("ProgramFiles", "")
    root = os.path.join(base, "gs") if base else ""
    if root and os.path.isdir(root):
        for v in sorted(os.listdir(root), reverse=True):
            p = os.path.join(root, v, "bin", "gswin64c.exe")
            if os.path.exists(p):
                return p
    return None


def run_gs(gs, kind, body, device, out, extra, td):
    """Write out ("out.pdf" or "out-%d.png") into the empty folder td. The job runs with -dSAFER, so it can't read or write other files."""
    src = "job." + kind
    with open(os.path.join(td, src), "wb") as fh:
        fh.write(body)
    cmd = [os.path.abspath(gs), "-dSAFER", "-dBATCH", "-dNOPAUSE", "-q", "-sDEVICE=" + device, "-sOutputFile=" + out]
    try:
        r = subprocess.run(cmd + extra + [src], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600, cwd=td)
    except (OSError, subprocess.SubprocessError) as e:
        raise prnkit.InputError("Ghostscript didn't finish (%s)" % type(e).__name__)
    if r.returncode:
        raise prnkit.InputError("Ghostscript could not read the job: " + r.stdout.decode("utf-8", "replace").strip()[:200])


def external_outputs(doc, args, out_dir, stem, used, rec, check):
    """PostScript and PDF jobs."""
    kind, body = doc.external
    gs = find_ghostscript()
    label = {"ps": "PostScript", "pdf": "PDF"}[kind]
    lim = []
    if args.pages:
        if len(args.pages) > 1:
            rec["notes"].append("--pages with a list isn't available for %s jobs; the first range was used" % label)
        lim = ["-dFirstPage=%d" % args.pages[0][0]] + (["-dLastPage=%d" % args.pages[0][1]] if args.pages[0][1] < 10 ** 6 else [])
    if kind == "pdf" and "pdf" in args.to and not lim:
        check(stem + ".pdf")
        with open(os.path.join(out_dir, stem + ".pdf"), "wb") as fh:
            fh.write(body)
        rec["outputs"].append(stem + ".pdf")
        rec["notes"].append("the file is a finished PDF wrapped in printer commands; the PDF was taken out unchanged")
        todo = [f for f in args.to if f != "pdf"]
    else:
        todo = list(args.to)
    if not todo:
        return
    if gs is None:
        if kind == "ps":
            check(stem + ".ps")
            with open(os.path.join(out_dir, stem + ".ps"), "wb") as fh:
                fh.write(body)
            rec["outputs"].append(stem + ".ps")
            raise prnkit.InputError("this is a PostScript job, which needs the free program Ghostscript (Mac: brew install ghostscript; Windows: "
                                    "ghostscript.com; Linux: apt install ghostscript). The clean job was saved as %s.ps; install it and run this again" % stem)
        rec["notes"].append("only the PDF was written: %s from a PDF job needs Ghostscript" % ", ".join(todo))
        if not rec["outputs"]:
            raise prnkit.InputError("this file is a PDF inside printer commands; use --to pdf, or install Ghostscript for other formats")
        return
    for f in todo:
        if f == "pdf":
            out, dev, extra = "out.pdf", "pdfwrite", []
        elif f == "txt":
            out, dev, extra = "out.txt", "txtwrite", []
        elif f == "png":
            out, dev, extra = "out-%d.png", "png16m", ["-r%g" % args.dpi, "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4"]
        else:
            rec["notes"].append("%s isn't available for %s jobs" % (f.upper(), label))
            continue
        with tempfile.TemporaryDirectory() as td:
            run_gs(gs, kind, body, dev, out, extra + lim, td)
            made = sorted((n for n in os.listdir(td) if n.startswith("out")), key=lambda n: (len(n), n))
            start = args.pages[0][0] if args.pages else 1  # Ghostscript numbers its files from 1 whatever the first page is
            names = [stem + ("-%d.png" % (start + i) if f == "png" else n[3:]) for i, n in enumerate(made)]
            for fn in names:
                check(fn)
            for n, fn in zip(made, names):
                shutil.copyfile(os.path.join(td, n), os.path.join(out_dir, fn))
                used.add(os.path.splitext(fn)[0].lower())
                rec["outputs"].append(fn)
    if kind == "ps":
        rec["notes"].append("PostScript job, converted with the Ghostscript on this computer")


def convert_one(name, data, args, out_dir, used, rec):
    t0 = time.time()
    doc = prnkit.open_file(data, name, fallback_paper=args.paper, language=LANGS.get(args.language), pins=args.pins, upright=not args.as_printed)
    rec["format"] = " + ".join(dict.fromkeys(j["kind"] for j in doc.jobs if j.get("kind")))
    rec["jobs"] = [{"name": j.get("name", ""), "language": j.get("kind", "unknown"), "pages": j.get("pages", 0)} for j in doc.jobs]
    rec["notes"] += doc.notes
    base = prnkit.safe_name(os.path.splitext(os.path.basename(name))[0], "print-job")
    ext = os.path.splitext(name)[1].lstrip(".").lower()

    def check(fn):
        if os.path.exists(os.path.join(out_dir, fn)) and not args.overwrite:
            raise prnkit.InputError("%s already exists in the output folder (use --overwrite)" % fn)

    pages = list(enumerate(doc.pages, 1))
    if args.pages and pages:
        pages = [(k, p) for k, p in pages if any(a <= k <= b for a, b in args.pages)]
        if not pages:
            raise prnkit.InputError("the file has %d page(s), none of them in --pages" % len(doc.pages))
    for k, p in pages:
        rec["pages"].append({"page": k, "size_mm": [round(p.w * 25.4 / 72, 1), round(p.h * 25.4 / 72, 1)], "paper": prnkit.paper_name(p.w, p.h),
                             "drawn_mm": prnkit.drawn_size(p)})
    many = len(doc.pages) > 1

    def stems(s):
        """Every name, without its ending, that this file writes as s."""
        return {s} | ({"%s-%d" % (s, k) for k, _p in pages} if many and {"png", "svg", "dxf"} & set(args.to) else set()) | ({s + "-2"} if pages and doc.external else set())

    def taken(s):
        s = s.lower()
        # how many pages Ghostscript makes isn't known yet
        gs_page = re.compile(re.escape(s + ("-2" if pages else "")) + r"-\d+$") if doc.external else None
        return bool(stems(s) & used) or bool(gs_page and any(gs_page.match(u) for u in used))

    stem, i = base, 2
    while taken(stem):
        stem = "%s-%s" % (base, ext) if i == 2 and ext else "%s-%d" % (base, i)
        i += 1
    used |= stems(stem.lower())
    names = {f: [stem + ("-%d" % k if many else "") + "." + f for k, _p in pages] for f in ("png", "svg", "dxf")}

    def save(fn, b):
        with open(os.path.join(out_dir, fn), "wb") as fh:
            fh.write(b)
        rec["outputs"].append(fn)

    if pages:
        for f in args.to:
            for fn in names.get(f, [stem + "." + f]):
                check(fn)
        title = next((j["name"] for j in doc.jobs if j.get("name")), stem)
        if "pdf" in args.to:
            save(stem + ".pdf", pdfout.write([p for _k, p in pages], title))
        if "txt" in args.to:
            text = prnkit.text_of(doc) if len(pages) == len(doc.pages) else "\f".join(prnkit.page_text(p) for _k, p in pages)
            if text.strip():
                save(stem + ".txt", text.encode("utf-8", "replace"))
            else:
                rec["notes"].append("no text file: the pages hold only pictures or lines (the letters are dots), so there is no text to copy out")
        left = 0
        for (k, p), png, svg, dxf in zip(pages, names["png"], names["svg"], names["dxf"]):
            if "png" in args.to:
                b, dpi = pngout.render(p, args.dpi)
                if dpi < args.dpi * 0.98:
                    rec["notes"].append("page %d is very large, so its PNG was made at %d dpi" % (k, dpi))
                save(png, b)
            if "svg" in args.to:
                save(svg, svgout.page_svg(p, title))
            if "dxf" in args.to:
                b, n = dxfout.page_dxf(p)
                left += n["left_out"]
                if n["lines"] or n["words"]:
                    save(dxf, b)
                else:
                    rec["notes"].append("page %d has no lines for a DXF, only pictures" % k)
        if left:
            rec["notes"].append("DXF holds lines and words only; %d picture(s) or dotted letter(s) were left out" % left)
    if doc.external is not None:
        s2 = stem + ("-2" if pages else "")
        external_outputs(doc, args, out_dir, s2, used, rec, check)
    if not rec["outputs"]:
        raise prnkit.InputError("nothing was written: " + ("; ".join(n for n in rec["notes"] if n.startswith("no text") or "for a DXF" in n) or
                                "the chosen format isn't available") + ". Try --to pdf or png")
    rec["status"] = "partial" if doc.damage else "ok"
    rec["damage"] = doc.damage
    rec["seconds"] = round(time.time() - t0, 1)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not 10 <= args.dpi <= 1200:
        print("--dpi must be between 10 and 1200", file=sys.stderr)
        return 2
    items, bad = prnkit.gather(args.inputs)
    if not items:
        print("Nothing to convert: %s" % ("; ".join("%s: %s" % b for b in bad) or "no input files"), file=sys.stderr)
        return 1
    out_dir = os.path.abspath(args.out)
    if any(os.path.isdir(p) and os.path.realpath(p) == os.path.realpath(out_dir) for p in args.inputs):
        print("Choose an output folder that is not the input folder.", file=sys.stderr)
        return 1
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as e:
        print("Can't create the output folder: %s" % e, file=sys.stderr)
        return 1
    records, used = [], set()
    for name, load in items:
        rec = {"file": name, "status": "failed", "format": "", "pages": [], "outputs": [], "notes": []}
        try:
            convert_one(name, load(), args, out_dir, used, rec)
        except prnkit.InputError as e:
            rec["reason"] = str(e)
        except OSError as e:
            rec["reason"] = "can't read or write: %s" % e
        except MemoryError:
            rec["reason"] = "the file needs more memory than this computer has free"
        except Exception as e:  # keep going with the other files
            rec["reason"] = "unexpected problem while converting (%s: %s)" % (type(e).__name__, str(e)[:200])
        records.append(rec)
    records += [{"file": b[0], "status": "failed", "format": "", "reason": b[1], "outputs": [], "pages": [], "notes": []} for b in bad]
    report, k = os.path.join(out_dir, "conversion-report.csv"), 2
    while os.path.exists(report) and not args.overwrite:
        report = os.path.join(out_dir, "conversion-report-%d.csv" % k)
        k += 1
    try:
        with open(report, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["file", "status", "format", "pages", "outputs", "notes"])
            for r in records:
                w.writerow([prnkit.csv_cell(v) for v in (r["file"], r["status"], r["format"], len(r["pages"]) or "", "; ".join(r["outputs"]),
                                                         "; ".join(([r["reason"]] if r.get("reason") else []) + r.get("damage", []) + r["notes"]))])
    except OSError as e:
        print("Can't write the report: %s" % e, file=sys.stderr)
        report = None
    ok = [r for r in records if r["status"] != "failed"]
    s = {"output_folder": out_dir, "converted": len(ok), "with_warnings": sum(r["status"] == "partial" for r in ok), "failed": len(records) - len(ok), "report": report, "files": records}
    print(json.dumps(s, indent=2, ensure_ascii=False) if args.json else markdown(s))
    return 1 if not ok else 0 if len(ok) == len(records) else 3


def sizes(pages):
    out = {}
    for p in pages:
        k = "%s%gx%g mm" % (p["paper"] + ", " if p["paper"] else "", p["size_mm"][0], p["size_mm"][1])
        out[k] = out.get(k, 0) + 1
    v = ["%s%s" % (k, " x%d" % n if n > 1 else "") for k, n in out.items()]
    return "; ".join(v[:4]) + (" and %d other sizes" % (len(v) - 4) if len(v) > 4 else "")


def shorten(v, n=12):
    return ", ".join("`%s`" % o for o in v[:n]) + (" and %d more" % (len(v) - n) if len(v) > n else "")


def markdown(s):
    out = ["# Printer file conversion", "", "Converted **%s**%s, failed **%d**. Output folder: `%s`" % (
        prnkit.count(s["converted"], "file"), " (%d of them only partly, see the warnings)" % s["with_warnings"] if s["with_warnings"] else "", s["failed"], s["output_folder"]), ""]
    for r in s["files"]:
        if r["status"] == "failed":
            out += ["## %s: not converted" % r["file"], "- Reason: %s" % r.get("reason", "unknown")]
            if r["outputs"]:
                out.append("- Written: %s" % shorten(r["outputs"]))
            out.append("")
            continue
        out += ["## %s" % r["file"], "- Language: %s" % r["format"]]
        if r["pages"]:
            out.append("- Pages: %d (%s)" % (len(r["pages"]), sizes(r["pages"])))
            if "HP-GL" in r["format"]:
                out.append("- Size of the drawing itself: %s" % ", ".join("%g x %g mm" % tuple(p["drawn_mm"]) for p in r["pages"][:6] if p["drawn_mm"]))
        out.append("- Written: %s" % shorten(r["outputs"]))
        out += ["- Warning: %s" % d for d in r.get("damage", [])]
        out += ["- Note: %s" % n for n in r["notes"]] + [""]
    if s["report"]:
        out.append("Report: `%s`" % s["report"])
    return "\n".join(out)


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
