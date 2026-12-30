"""The commands as people run them."""
import csv
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "skills", "prn-to-pdf-converter", "scripts")
FIX = os.path.join(HERE, "fixtures")


def run(script, *args, env=None):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], capture_output=True, text=True, encoding="utf-8",
                       env=dict(os.environ, **env) if env else None)
    assert "Traceback" not in p.stderr, p.stderr
    return p


def fx(n):
    return os.path.join(FIX, n)


class Scripts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "out")

    def convert(self, *args, code=0, **kw):
        p = run("convert.py", *args, "-o", self.out, "--json", **kw)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return json.loads(p.stdout) if p.stdout else p.stderr

    def test_help(self):
        for s in ("convert.py", "info.py", "find_files.py"):
            self.assertEqual(run(s, "--help").returncode, 0)

    def test_every_format(self):
        r = self.convert(fx("invoice.pcl"), "--to", "all", "--dpi", "50")["files"][0]
        self.assertEqual(r["outputs"], ["invoice.pdf", "invoice.txt", "invoice-1.png", "invoice-1.svg", "invoice-1.dxf",
                                        "invoice-2.png", "invoice-2.svg", "invoice-2.dxf"])
        for f in r["outputs"]:
            self.assertGreater(os.path.getsize(os.path.join(self.out, f)), 5)
        with open(os.path.join(self.out, "invoice.txt"), encoding="utf-8") as fh:
            self.assertIn("Café table, £120.00", fh.read())
        self.assertEqual(r["pages"][0]["paper"], "A4")

    def test_pages(self):
        r = self.convert(fx("invoice.pcl"), "--pages", "2", "--to", "txt,png", "--dpi", "40")["files"][0]
        self.assertEqual(r["outputs"], ["invoice.txt", "invoice-2.png"])
        self.assertIn("none of them", self.convert(fx("invoice.pcl"), "--pages", "9", "--overwrite", code=1)["files"][0]["reason"])

    def test_folder_with_good_and_bad_files(self):
        r = self.convert(FIX, code=3)
        by = {f["file"]: f for f in r["files"]}
        self.assertEqual(by["empty.prn"]["status"], "failed")
        self.assertIn("Zebra", by["label.prn"]["reason"])
        names = [o for f in r["files"] for o in f["outputs"]]
        self.assertEqual(len(names), len(set(n.lower() for n in names)), "two inputs wrote the same file")
        with open(r["report"], encoding="utf-8", newline="") as fh:
            self.assertEqual(len(list(csv.reader(fh))), len(r["files"]) + 1)

    def test_never_overwrites_unless_asked(self):
        self.convert(fx("invoice.pcl"))
        self.assertIn("already exists", self.convert(fx("invoice.pcl"), code=1)["files"][0]["reason"])
        self.convert(fx("invoice.pcl"), "--overwrite")

    def test_inputs_are_not_changed(self):
        src = shutil.copy(fx("invoice.pcl"), self.tmp)
        with open(src, "rb") as fh:
            before = fh.read()
        self.convert(src, "--to", "all", "--dpi", "40")
        with open(src, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_pdf_inside_a_prn(self):
        r = self.convert(fx("pdf-inside.prn"))["files"][0]
        with open(os.path.join(self.out, r["outputs"][0]), "rb") as fh:
            b = fh.read()
        self.assertTrue(b.startswith(b"%PDF-1.4") and b.rstrip().endswith(b"%%EOF"))

    def test_postscript_without_ghostscript(self):
        empty = os.path.join(self.tmp, "empty")
        os.mkdir(empty)
        r = self.convert(fx("postscript.prn"), code=1, env={"PATH": empty, "ProgramFiles": empty})["files"][0]
        self.assertIn("Ghostscript", r["reason"])
        with open(os.path.join(self.out, "postscript.ps"), "rb") as fh:
            self.assertTrue(fh.read().startswith(b"%!PS"))

    @unittest.skipUnless(shutil.which("gs"), "Ghostscript isn't installed")
    def test_postscript_with_ghostscript(self):
        r = self.convert(fx("postscript.prn"), "--to", "pdf,txt")["files"][0]
        self.assertEqual(r["outputs"], ["postscript.pdf", "postscript.txt"])
        with open(os.path.join(self.out, "postscript.txt"), encoding="utf-8") as fh:
            self.assertIn("Hello PostScript", fh.read())

    @unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
    def test_ghostscript_pages(self):
        """A stand-in for Ghostscript that writes GSN pages."""
        gs = os.path.join(self.tmp, "gs")
        with open(gs, "w") as fh:
            fh.write('#!/bin/sh\nfor a in "$@"; do case "$a" in -sOutputFile=*) o="${a#-sOutputFile=}";; esac; done\n'
                     'i=1; while [ $i -le $GSN ]; do printf new > "$(printf "$o" $i)"; i=$((i+1)); done\n')
        os.chmod(gs, 0o755)
        self.out = os.path.join(self.tmp, "50%done")

        def go(n, *args, **kw):
            return self.convert(fx("postscript.prn"), "--to", "png", *args, env={"PATH": self.tmp + os.pathsep + os.environ["PATH"], "GSN": str(n)}, **kw)["files"][0]
        self.assertEqual(go(3)["outputs"], ["postscript-1.png", "postscript-2.png", "postscript-3.png"])
        self.assertEqual(go(1, "--overwrite")["outputs"], ["postscript-1.png"], "pages of an earlier run were reported")
        os.remove(os.path.join(self.out, "postscript-1.png"))
        with open(os.path.join(self.out, "postscript-2.png"), "w") as fh:
            fh.write("mine")
        self.assertIn("already exists", go(2, code=1)["reason"])
        with open(os.path.join(self.out, "postscript-2.png")) as fh:
            self.assertEqual(fh.read(), "mine")

    def test_zip_of_a_newer_kind_does_not_stop_the_run(self):
        z = os.path.join(self.tmp, "new.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.write(fx("invoice.pcl"), "invoice.pcl")
        with open(z, "rb") as fh:
            b = fh.read()
        i = b.index(b"PK\x01\x02")
        with open(z, "wb") as fh:
            fh.write(b[:i + 6] + b"\xb3" + b[i + 7:])     # needs zip version 17.9
        r = self.convert(z, fx("invoice.pcl"), code=3)
        self.assertEqual((r["converted"], r["failed"]), (1, 1))

    def test_page_names_never_hit_another_input(self):
        src = os.path.join(self.tmp, "in")
        os.mkdir(src)
        shutil.copy(fx("invoice.pcl"), os.path.join(src, "a.pcl"))
        shutil.copy(fx("report-xl.prn"), os.path.join(src, "a-1.prn"))
        r = self.convert(src, "--to", "png", "--dpi", "20", "--overwrite")
        names = [o for f in r["files"] for o in f["outputs"]]
        self.assertEqual(len(set(names)), 3, names)
        r = self.convert(src, "--overwrite")
        self.assertEqual([f["outputs"] for f in r["files"]], [["a-1.pdf"], ["a.pdf"]])

    def test_report_that_cannot_be_written(self):
        os.makedirs(os.path.join(self.out, "conversion-report.csv"))   # a folder in the way, like a file Excel holds open
        r = self.convert(fx("invoice.pcl"), "--overwrite")
        self.assertEqual((r["converted"], r["report"]), (1, None))

    def test_paper_only_fills_in_what_is_missing(self):
        size = lambda n: self.convert(fx(n), "--paper", "a4", "--overwrite")["files"][0]["pages"][0]["paper"]  # noqa: E731
        self.assertEqual(size("excel.prn"), "A4")
        self.assertEqual(size("report-xl.prn"), "Letter")

    def test_wrong_input(self):
        p = run("convert.py", os.path.join(self.tmp, "nope.prn"), "-o", self.out)
        self.assertEqual(p.returncode, 1)
        self.assertIn("not found", p.stderr)
        self.assertEqual(run("convert.py", fx("invoice.pcl"), "-o", self.out, "--to", "docx").returncode, 2)
        self.assertEqual(run("convert.py", FIX, "-o", FIX).returncode, 1)
        bad = os.path.join(self.tmp, "bad.zip")
        with open(bad, "wb") as fh:
            fh.write(b"PK\x03\x04broken")
        self.assertIn("damaged zip", run("convert.py", bad, "-o", self.out).stderr)

    def test_info(self):
        p = run("info.py", fx("invoice.pcl"), fx("two-jobs.prn"), "--json")
        self.assertEqual(p.returncode, 0)
        a, b = json.loads(p.stdout)["files"]
        self.assertEqual((a["jobs"][0]["name"], a["jobs"][0]["language"], len(a["pages"])), ("March invoice", "PCL 5", 2))
        self.assertEqual(len(b["jobs"]), 2)
        self.assertTrue(a["searchable_text"])
        self.assertIn("Page two", run("info.py", fx("invoice.pcl"), "--text").stdout)
        self.assertEqual(run("info.py", fx("empty.prn")).returncode, 1)
        self.assertEqual(run("info.py", fx("empty.prn"), fx("excel.prn")).returncode, 3)

    def test_drawing_size_is_told_apart_from_the_page(self):
        f = os.path.join(self.tmp, "square.plt")
        with open(f, "wb") as fh:
            fh.write(b"IN;SP1;PU0,0;PD4000,0,4000,2000,0,2000,0,0;PU;SP0;")
        t = run("info.py", f).stdout
        self.assertRegex(t, r"Size of the drawing itself .*: 100\.?\d* x 50\.?\d* mm")
        self.assertIn("names no usable sheet size", t)

    def test_messages_after_the_fresh_reader_test(self):
        f = os.path.join(self.tmp, "cut.prn")
        with open(f, "wb") as fh:
            fh.write(b"\x1b%-12345X@PJL JOB NAME=thin_rectangle.pdf\r\n@PJL ENTER LANGUAGE=PCL\r\n\x1bE\x1b*p300x300Y\x1b*c300a30b0P\x0c\x1bE\x1b%-12345X")
        self.assertIn('"thin_rectangle.pdf"', run("info.py", f).stdout)
        self.assertIn("no text to copy", self.convert(f, "--to", "txt", code=1)["files"][0]["reason"])
        self.assertIn("not counted", run("info.py", fx("postscript.prn")).stdout)

    @unittest.skipUnless(shutil.which("gs"), "Ghostscript isn't installed")
    def test_postscript_page_numbers_follow_the_range(self):
        f = os.path.join(self.tmp, "four.ps")
        with open(f, "w") as fh:
            fh.write("%!PS-Adobe-3.0\n" + "72 600 moveto 99 0 rlineto stroke showpage\n" * 4)
        self.assertEqual(self.convert(f, "--to", "png", "--pages", "3-4")["files"][0]["outputs"], ["four-3.png", "four-4.png"])

    def test_fixtures_are_up_to_date(self):
        run_dir = os.path.join(self.tmp, "fx")
        subprocess.run([sys.executable, os.path.join(HERE, "make_fixtures.py"), run_dir], check=True)
        for f in glob.glob(os.path.join(run_dir, "*")):
            if not f.endswith(".zip"):
                with open(f, "rb") as a, open(fx(os.path.basename(f)), "rb") as b:
                    self.assertEqual(a.read(), b.read(), f)


if __name__ == "__main__":
    unittest.main()
