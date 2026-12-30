#!/usr/bin/env python3
"""Say what is in a printer or plotter file without converting it: language, print jobs, pages, paper, fonts, text.

Examples:
  python3 info.py mystery.prn
  python3 info.py old-prints/ --json
  python3 info.py report.prn --text            # also print the text of the pages

Exit code: 0 when every file could be read, 1 when none could, 3 when some couldn't.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import convert  # noqa: E402
import prnkit  # noqa: E402
from page import Image, Path, Text  # noqa: E402


def describe(name, data, args):
    doc = prnkit.open_file(data, name, fallback_paper=args.paper, language=convert.LANGS.get(args.language), pins=args.pins)
    rec = {"file": name, "status": "ok", "bytes": len(data), "jobs": [], "pages": [], "notes": doc.notes, "damage": doc.damage}
    for j in doc.jobs:
        rec["jobs"].append({"name": j.get("name", ""), "language": j.get("kind", "not readable"), "pages": j.get("pages", 0),
                            "settings": j["settings"], "comments": j["comments"], "problem": j.get("why", "")})
    for k, p in enumerate(doc.pages, 1):
        rec["pages"].append({"page": k, "size_mm": [round(p.w * 25.4 / 72, 1), round(p.h * 25.4 / 72, 1)], "paper": prnkit.paper_name(p.w, p.h), "drawn_mm": prnkit.drawn_size(p),
                             "letters": sum(len(o.items) for o in p.ops if isinstance(o, Text)), "shapes": sum(isinstance(o, Path) for o in p.ops),
                             "pictures": sum(isinstance(o, Image) for o in p.ops)})
    rec["fonts"] = sorted(str(f) for f in doc.fonts if f)
    if doc.external:
        rec["embedded"] = {"ps": "PostScript job (needs Ghostscript to convert)", "pdf": "PDF document (can be taken out unchanged)"}[doc.external[0]]
    text = prnkit.text_of(doc) if doc.pages else ""
    rec["searchable_text"] = bool(text.strip())
    rec["text"] = text if args.text else " ".join(text.split())[:300]
    return rec


def markdown(recs):
    out = []
    for r in recs:
        out.append("# %s" % r["file"])
        if r["status"] == "failed":
            out += ["", "Can't be opened: %s" % r["reason"], ""]
            continue
        out.append("")
        for i, j in enumerate(r["jobs"], 1):
            n = prnkit.count(j["pages"], "page") if j["language"] not in ("PostScript", "PDF") else "pages not counted until it is converted"
            s = "- Job %d%s: %s, %s" % (i, ' "%s"' % j["name"] if j["name"] else "", j["language"], n)
            if j["settings"]:
                s += "; asked for " + ", ".join("%s=%s" % kv for kv in j["settings"].items())
            out.append(s + ("; " + j["problem"] if j["problem"] else ""))
        if r["pages"]:
            out.append("- Pages: %d (%s)" % (len(r["pages"]), convert.sizes(r["pages"])))
            t = {k: sum(p[k] for p in r["pages"]) for k in ("letters", "shapes", "pictures")}
            out.append("- On the pages: %s, %s, %s" % (prnkit.count(t["letters"], "letter"), prnkit.count(t["shapes"], "line or shape", "lines and shapes"),
                                                       prnkit.count(t["pictures"], "picture")))
            if t["shapes"] and (t["letters"] < 100 or any("HP-GL" in j["language"] for j in r["jobs"])):
                v = ["%g x %g mm" % tuple(p["drawn_mm"]) for p in r["pages"][:6] if p["drawn_mm"]]
                out.append("- Size of the drawing itself (edge to edge, line width included): %s" % ", ".join(v))
        if r.get("embedded"):
            out.append("- Holds a " + r["embedded"])
        if r["fonts"]:
            out.append("- Fonts: %s" % ", ".join(r["fonts"][:12]))
        out += ["- Warning: %s" % n for n in r["damage"]] + ["- Note: %s" % n for n in r["notes"]]
        if r["text"].strip():
            fence = "```" if "```" not in r["text"] else "~~~~"
            out += ["", "Text%s:" % ("" if len(r["text"]) != 300 else " (start)"), "", fence, r["text"].replace("\f", "\n--- next page ---\n"), fence]
        elif r["pages"]:
            out.append("- No text that can be copied; the pages are pictures or lines")
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="*", help="printer files, folders, or .zip files of them; none: look for them on this computer")
    ap.add_argument("--text", action="store_true", help="show all the text, not only the start")
    ap.add_argument("--paper", type=convert.parse_paper, help="paper size for files that don't name one")
    ap.add_argument("--language", choices=sorted(convert.LANGS), help="read the file as this language")
    ap.add_argument("--pins", type=int, choices=[9, 24], help="dot matrix head: 9 or 24 pins")
    ap.add_argument("--json", action="store_true", help="JSON instead of Markdown")
    args = ap.parse_args(argv)
    if not args.inputs:
        import find_files
        return find_files.main(["--json"] if args.json else [])
    items, bad = prnkit.gather(args.inputs)
    recs = []
    for name, load in items:
        try:
            recs.append(describe(name, load(), args))
        except (prnkit.InputError, OSError) as e:
            recs.append({"file": name, "status": "failed", "reason": str(e)})
        except Exception as e:
            recs.append({"file": name, "status": "failed", "reason": "unexpected problem (%s: %s)" % (type(e).__name__, str(e)[:200])})
    recs += [{"file": b[0], "status": "failed", "reason": b[1]} for b in bad]
    print(json.dumps({"files": recs}, indent=2, ensure_ascii=False) if args.json else markdown(recs))
    ok = sum(r["status"] == "ok" for r in recs)
    return 0 if ok == len(recs) and ok else 3 if ok else 1


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
