"""The readers: what each printer language draws, and that damaged files never crash."""
import os
import random
import re
import struct
import sys
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "prn-to-pdf-converter", "scripts"))
sys.path.insert(0, HERE)
import dxfout  # noqa: E402
import make_fixtures as mk  # noqa: E402
import pclxl  # noqa: E402
import pdfout  # noqa: E402
import pngout  # noqa: E402
import prnkit  # noqa: E402
import svgout  # noqa: E402
from page import Image, Path, Pattern, Text  # noqa: E402

F = mk.files()
E = b"\x1b"


def text(b, **kw):
    return prnkit.text_of(prnkit.open_file(b, "x.prn", **kw))


def pcl(body):
    return prnkit.open_file(E + b"E" + E + b"&l2A" + E + b"*t300R" + body + b"\x0c" + E + b"E", "x.pcl")


def ops(doc, kind, page=0):
    return [o for o in doc.pages[page].ops if isinstance(o, kind)]


def box(op):
    v = [q for s in op.segs for q in s[1:]]
    return min(v[0::2]), min(v[1::2]), max(v[0::2]), max(v[1::2])


def pixels(page, dpi=36):
    """-> (width, height, function x, y in points -> (r, g, b))"""
    b, used = pngout.render(page, dpi)
    w, h = struct.unpack(">II", b[16:24])
    p, idat = 8, b""
    while p < len(b):
        n = struct.unpack(">I", b[p:p + 4])[0]
        if b[p + 4:p + 8] == b"IDAT":
            idat += b[p + 8:p + 8 + n]
        p += 12 + n
    raw = zlib.decompress(idat)
    return w, h, lambda x, y: tuple(raw[int(y * used / 72) * (3 * w + 1) + 1 + 3 * int(x * used / 72) + c] for c in range(3))


class Pcl5(unittest.TestCase):
    def test_invoice(self):
        d = prnkit.open_file(F["invoice.pcl"], "invoice.pcl")
        self.assertEqual([(round(p.w), round(p.h)) for p in d.pages], [(595, 842)] * 2)
        t = prnkit.text_of(d)
        for s in ("Invoice 2041", "Bill to: Miller & Sons", "Café table, £120.00", "Fixed width line 123", "Page two"):
            self.assertIn(s, t)
        self.assertEqual(d.jobs[0]["name"], "March invoice")
        self.assertTrue(any("2 copies" in n for n in d.notes))
        self.assertEqual(len(ops(d, Image)), 1)

    def test_rule_position_and_size(self):
        r = ops(pcl(E + b"*p300x600Y" + E + b"*c600a30b0P"), Path)[0]
        x0, y0, x1, y1 = box(r)
        self.assertAlmostEqual(x1 - x0, 144, delta=0.6)
        self.assertAlmostEqual(y1 - y0, 7.2, delta=0.6)

    def test_gray_never_hides_text_below(self):
        d = pcl(E + b"*p300x600YHELLO" + E + b"*p300x500Y" + E + b"*c600a200b10g2P")
        shade = [o for o in ops(d, Path)][-1]
        self.assertEqual(shade.rop, "and")

    def test_landscape(self):
        d = prnkit.open_file(E + b"E" + E + b"&l2a1OLandscape page text\x0c" + E + b"E", "x")
        self.assertEqual((round(d.pages[0].w), round(d.pages[0].h)), (792, 612))

    def test_same_orientation_command_keeps_the_page(self):
        d = prnkit.open_file(E + b"E" + E + b"&l0Oone" + E + b"&l0Otwo\x0c" + E + b"E", "x")
        self.assertEqual(len(d.pages), 1)

    def test_raster_modes_agree(self):
        row = bytes([255, 0, 0, 0, 170, 170, 3, 9])
        want = None
        for mode, data in ((0, row), (1, bytes([0, 255, 2, 0, 1, 170, 0, 3, 0, 9])), (2, bytes([7]) + row), (3, bytes([(8 - 1) << 5]) + row)):
            d = pcl(E + b"*p0x300Y" + E + b"*t100R" + E + b"*r1A" + E + b"*b%dM" % mode + E + b"*b%dW" % len(data) + data + E + b"*rC")
            im = ops(d, Image)[0]
            self.assertEqual((im.w, im.h), (64, 1))
            want = want or bytes(im.data)
            self.assertEqual(bytes(im.data), want, "compression %d" % mode)

    def test_letters_numbered_by_the_driver_are_recognised(self):
        d = prnkit.open_file(F["scrambled-font.prn"], "x")
        self.assertEqual(prnkit.text_of(d).strip(), "Total due by 14 March: 385.00")
        self.assertNotIn(b"Total", F["scrambled-font.prn"])

    def test_dos_boxes_in_a_pcl_job(self):
        b = E + b"E\xc9" + b"\xcd" * 20 + b"\xbb\r\n\xba" + b"LIST".center(20) + b"\xba\r\n\xc8" + b"\xcd" * 20 + b"\xbc\r\n\x0c" + E + b"E"
        self.assertIn("║        LIST        ║", text(b))

    def test_driver_xor_fill_becomes_a_plain_pattern(self):
        step = E + b"*p300x300Y" + E + b"*c300a300b8g2P"
        d = pcl(E + b"*l102O" + step + E + b"*l252O" + E + b"*p300x300Y" + E + b"*c300a300b0P" + E + b"*l102O" + step)
        self.assertFalse(any(o.rop == "xor" for o in ops(d, Path)))

    def test_sideways_pages_are_turned(self):
        b = E + b"E" + E + b"&l2A" + E + b"&a90P" + E + b"&a200h2000VThis page was printed sideways by the driver\x0c" + E + b"E"
        d = prnkit.open_file(b, "x")
        self.assertEqual((round(d.pages[0].w), round(d.pages[0].h)), (792, 612))
        d = prnkit.open_file(b, "x", upright=False)
        self.assertEqual((round(d.pages[0].w), round(d.pages[0].h)), (612, 792))


    def test_thousands_of_font_switches(self):
        self.assertEqual(text(E + b"E" + E + b"&l2A" + b"AB\x0eCD\x0f\r\n" * 3000 + b"\x0c" + E + b"E").count("ABCD"), 3000)

    def test_every_job_of_a_long_capture_is_read(self):
        job = b"\x1b%-12345X@PJL ENTER LANGUAGE=PCL\r\n\x1bE\x1b&l2Ahello\x0c\x1bE"
        self.assertEqual(len(prnkit.open_file(job * 6000, "x").pages), 6000)


class PclXl(unittest.TestCase):
    def test_both_byte_orders(self):
        for n in ("report-xl.prn", "report-xl-big.pxl"):
            d = prnkit.open_file(F[n], n)
            self.assertEqual((d.pages[0].w, d.pages[0].h), (612, 792))
            self.assertIn("XL sample 77", prnkit.text_of(d))
            self.assertEqual(ops(d, Path)[0].fill, (200, 0, 0))

    def test_jpeg_pictures(self):
        d = prnkit.open_file(F["report-xl.prn"], "x")
        im = [o for o in ops(d, Image) if o.kind == "jpeg"][0]
        self.assertIn(b"/DCTDecode", pdfout.write(d.pages))
        self.assertIn(b"data:image/jpeg;base64", svgout.page_svg(d.pages[0]))
        _w, _h, px = pixels(d.pages[0])
        a, _b, _c, dd, e, f = im.m
        left, right = px(e + a * .25, f + dd / 2), px(e + a * .75, f + dd / 2)
        self.assertGreater(left[0], 180)
        self.assertGreater(right[2], 180)

    def test_damaged_jpeg_is_reported(self):
        self.assertEqual(prnkit.open_file(mk.xl(), "x").damage, [])
        d = prnkit.open_file(mk.xl().replace(mk.JPEG, bytes(len(mk.JPEG))), "x")
        self.assertTrue(any("picture" in w for w in d.damage), d.damage)

    def test_session_is_read_in_place(self):
        """A capture of thousands of jobs must not be copied once per job."""
        one = mk.xl()
        r, end = pclxl.read(one.replace(b";2;0;", b";1;1;") + one, prnkit.Doc(), len(one))
        self.assertEqual((len(r.pages), r.version), (1, "2.0"))
        self.assertEqual((one + one)[end:], prnkit.UEL)

    def test_two_jobs_in_one_file(self):
        d = prnkit.open_file(F["two-jobs.prn"], "x")
        self.assertEqual([j["pages"] for j in d.jobs], [1, 1])
        self.assertIn("Second job", prnkit.text_of(d))


class Plotter(unittest.TestCase):
    def test_a1_sheet(self):
        d = prnkit.open_file(F["plan-a1.plt"], "x")
        p = d.pages[0]
        self.assertAlmostEqual(p.w * 25.4 / 72, 827.75, delta=0.2)
        self.assertAlmostEqual(p.h * 25.4 / 72, 584.75, delta=0.2)
        t = prnkit.text_of(d)
        self.assertIn("Scale 1:50 plan", t)
        self.assertIn("Vertical", t)

    def test_true_scale(self):
        # 40 plotter units are 1 mm
        d = prnkit.open_file(b"IN;SP1;PU0,0;PD4000,0,4000,2000,0,2000,0,0;PU;SP0;", "x.plt")
        x0, y0, x1, y1 = box(ops(d, Path)[0])
        self.assertAlmostEqual((x1 - x0) * 25.4 / 72, 100, delta=0.05)
        self.assertAlmostEqual((y1 - y0) * 25.4 / 72, 50, delta=0.05)

    def test_old_hpgl_scaling(self):
        d = prnkit.open_file(F["old-plotter.hpgl"], "x")
        self.assertIn("Hello HP-GL", prnkit.text_of(d))

    def test_file_starting_with_op(self):
        self.assertEqual(prnkit.sniff(b"OP;IN;SP1;PU100,100;PD200,200;PU;"), "gl")

    def test_wrong_label_origin(self):
        prnkit.open_file(b"IN;SP1;LO10;PU100,100;LBhi\x03;LO99;LBhi\x03;PD500,500;", "x")

    def test_dash_of_no_length_is_a_solid_line(self):
        b = pdfout.write(prnkit.open_file(b"IN;SP1;PU0,0;LT2,0;PD4000,0;PU;", "x").pages)
        streams = [zlib.decompress(q) for q in re.findall(rb"/FlateDecode[^>]*>>\nstream\n(.*?)\nendstream", b, re.S)]
        self.assertTrue(any(re.search(rb"\bS\b", q) for q in streams))
        self.assertFalse(any(b"[0 0]" in q for q in streams), "a dash pattern of only zeros is an error in PDF")

    def test_very_long_plot_stays_true_size(self):
        b = b"IN;SP1;PU0,0;PD%d,0,%d,4000;PU;" % (40 * 6000, 40 * 6000)
        out = pdfout.write(prnkit.open_file(b, "x").pages)
        unit = int(re.search(rb"/UserUnit (\d+)", out).group(1))
        size = [float(v) for v in re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", out).groups()]
        self.assertLessEqual(max(size), 14400)
        self.assertGreater(max(size) * unit * 25.4 / 72, 6000)


class DotMatrixAndText(unittest.TestCase):
    def test_escp(self):
        d = prnkit.open_file(F["dot-matrix.prn"], "x")
        self.assertEqual(len(d.pages), 2)
        t = prnkit.text_of(d)
        for s in ("INVOICE 1042", "Bold line normal italic underlined", "Double wide", "Condensed text", "Café £12.50", "Page two"):
            self.assertIn(s, t)
        self.assertEqual(len(ops(d, Image)), 1)

    def test_dos_text(self):
        t = text(F["dos-report.prn"])
        self.assertIn("Müller  £100", t)
        self.assertIn("╔", t)

    def test_mainframe_paper_control(self):
        d = prnkit.open_file(F["mainframe.prn"], "x")
        self.assertEqual(len(d.pages), 2)
        self.assertNotIn("1REPORT", prnkit.text_of(d))

    def test_wide_listing_shrinks_to_landscape(self):
        d = prnkit.open_file(b"\r\n".join(b"%05d " % i + b"x" * 126 for i in range(80)), "x")
        self.assertGreater(d.pages[0].w, d.pages[0].h)

    def test_very_long_lines_are_not_cut_off(self):
        p = prnkit.open_file(b"\r\n".join([b"abcdefghi " * 100] * 5), "x").pages[0]
        self.assertLess(max(x for o in p.ops for _k, x, _y in o.items), p.w - 30)

    def test_utf16(self):
        self.assertIn("Ünïcode €5", text("Ünïcode €5\r\n".encode("utf-16")))


class Refusals(unittest.TestCase):
    def check(self, b, *words):
        with self.assertRaises(prnkit.InputError) as c:
            prnkit.open_file(b, "x")
        for w in words:
            self.assertIn(w, str(c.exception))

    def test_messages_say_what_it_is(self):
        self.check(b"", "empty")
        self.check(b"\r\n\x0c", "blank")
        self.check(F["label.prn"], "Zebra", "ZPL")
        self.check(F["host-based.prn"], "ZjStream", "PostScript driver")
        self.check(b"\xff\xd8\xff\xe0aaaa", "JPEG")
        self.check(b'set term png\nset xlabel "x"\nplot "a.dat" using 1:2\n', "gnuplot")
        self.check(bytes((i * 7919 + i * i // 3) % 256 for i in range(5000)), "isn't a printer language")
        self.check(b"\x1b@\x1ba\x01SHOP\n\x1b!\x30TOTAL 5\n\x1dV\x00\x1dh\x50", "receipt")

    def test_raster_of_another_family_is_not_printed_as_hundreds_of_text_pages(self):
        r = random.Random(1)
        junk = bytes(r.choice((0, 255, 1, 2, 3, 127, 128, r.randrange(256))) for _ in range(60000)).replace(b"\x1b", b"\0")
        self.check(b"\x1b*rbC\x1b*t360R\x1b|J\x00j\r" + junk + b"\x1bE", "isn't a printer language")


class Outputs(unittest.TestCase):
    def test_pdf_structure(self):
        for n in ("invoice.pcl", "report-xl.prn", "plan-a1.plt", "dot-matrix.prn", "scrambled-font.prn"):
            b = pdfout.write(prnkit.open_file(F[n], n).pages, "Tïtle (1)")
            self.assertTrue(b.startswith(b"%PDF-1.5"))
            x = int(re.search(rb"startxref\n(\d+)", b).group(1))
            self.assertTrue(b[x:].startswith(b"xref"))
            for i, off in enumerate(re.findall(rb"(\d{10}) 00000 n", b), 1):
                self.assertTrue(b[int(off):].startswith(b"%d 0 obj" % i))

    def test_letters_nobody_knows_are_marked_not_guessed(self):
        d = prnkit.open_file(F["scrambled-font.prn"], "x")
        for f in d.softfonts:
            f.unicode = {}
        streams = [zlib.decompress(s) for s in re.findall(rb"/FlateDecode[^>]*>>\nstream\n(.*?)\nendstream", pdfout.write(d.pages), re.S)]
        self.assertTrue(any(b"<fffd>" in s for s in streams))

    def test_png_matches_the_page(self):
        w, h, px = pixels(prnkit.open_file(F["report-xl.prn"], "x").pages[0])
        self.assertEqual((w, h), (306, 396))
        self.assertAlmostEqual(px(200, 90)[0], 200, delta=4)
        self.assertEqual(px(500, 500), (255, 255, 255))

    def test_dxf_is_true_size_in_mm(self):
        d = prnkit.open_file(b"IN;SP1;PU0,0;PD4000,0;PU;", "x.plt")
        b, n = dxfout.page_dxf(d.pages[0])
        self.assertEqual(n["lines"], 1)
        g = b.decode().split("0\nLINE\n")[1].split("\n")
        v = dict(zip(g[0::2], g[1::2]))
        self.assertAlmostEqual(abs(float(v["11"]) - float(v["10"])), 100, delta=0.05)

    def test_svg_is_well_formed(self):
        import xml.etree.ElementTree as ET
        for n in ("invoice.pcl", "report-xl.prn", "plan-a1.plt", "dot-matrix.prn"):
            for p in prnkit.open_file(F[n], n).pages:
                ET.fromstring(svgout.page_svg(p, "a < b & c"))

    def test_patterns_reach_every_output(self):
        d = pcl(E + b"*p300x300Y" + E + b"*c600a600b4g3P")
        p = d.pages[0]
        self.assertTrue(any(isinstance(o.fill, Pattern) for o in ops(d, Path)))
        self.assertIn(b"/PatternType 1", pdfout.write([p]))
        self.assertIn(b"<pattern", svgout.page_svg(p))


class Damage(unittest.TestCase):
    def test_damaged_files_never_crash(self):
        r = random.Random(7)
        names = [n for n in F if len(F[n]) > 60 and n not in ("postscript.prn", "pdf-inside.prn")]
        for i in range(400):
            b = bytearray(F[names[i % len(names)]])
            how = r.randrange(3)
            if how == 0:
                b = b[:r.randrange(len(b))]
            elif how == 1:
                for _ in range(r.randrange(1, 12)):
                    b[r.randrange(len(b))] = r.randrange(256)
            else:
                m = list(re.finditer(rb"\d+", bytes(b)))
                if m:
                    x = r.choice(m)
                    b[x.start():x.end()] = r.choice((b"0", b"99999999", b"-1", b"65536"))
            try:
                d = prnkit.open_file(bytes(b), "x")
            except prnkit.InputError:
                continue
            pdfout.write(d.pages[:5])
            prnkit.text_of(d)

    def test_cut_file_is_reported(self):
        d = prnkit.open_file(E + b"E" + E + b"*t100R" + E + b"*r1A" + E + b"*b2W\xff\xff" + E + b"*b500W\xff", "x")
        self.assertTrue(d.damage)

    def test_one_bad_number_does_not_lose_the_file(self):
        for bad in (b"PE" + b"~" * 400 + b"\xc9\xc9;", b"PE>" + b"~" * 4 + b"\xc0\xc9\xc9;"):
            d = prnkit.open_file(b"IN;SP1;PU0,0;PD100,100;" + bad + b"PD400,400;PU;", "x")
            self.assertTrue(d.pages and d.damage, bad)
        d = prnkit.open_file(b"IN;SP1;PU0,0;PD100,100;AA200,200," + b"9" * 15 + b";PU;", "x")
        self.assertLess(len(ops(d, Path)[0].segs), 40)
        self.assertEqual(len(pcl(E + b"*v6W\0\1\0\x08\x08\x08" + E + b"*r1A" + E + b"*b2W\xff\0" + E + b"*rC").pages), 1)
        self.assertIn("hello", text(b"\x1b%-12345X@PJL SET COPIES=\xb2\r\n@PJL ENTER LANGUAGE=PCL\r\n\x1bEhello\x0c\x1bE"))

    def test_numbers_far_out_of_range(self):
        for b in (b"IN;SP1;PU0,0;PD1e200,1e200,5,5;CI1e300;PU;", b"IN;SP1;PU0,0;PD400,0;FT10,300;RA900,900;PU;"):
            for p in prnkit.open_file(b, "x").pages:
                self.assertTrue(pdfout.write([p]) and pngout.render(p, 30))
        self.assertIn("hello", text(E + b"Ehello" + E + b"%-A\x0c" + E + b"E"))
        for t in (b"\xc7", b"\xc5"):
            d = prnkit.open_file(mk.xl().replace(b"\xc8\xc1", b"\xc8" + t, 1), "x")
            self.assertTrue(any("damaged" in w for w in d.damage), d.damage)

    def test_giant_letters_are_quick(self):
        """Only the rows on the page are drawn, not the whole letter."""
        p = pcl(E + b"E" + E + b"(s1p99999999v0s0b16602T" + b"HE" + b"\x0c" + E + b"E").pages[0]
        real, seen = pngout.spans, []

        def spy(*a):
            r = real(*a)
            seen.append(len(r))
            return r
        pngout.spans = spy
        try:
            pngout.render(p, 30)
        finally:
            pngout.spans = real
        self.assertLessEqual(max(seen), 2 * 330)

    def test_missing_xl_header_parts(self):
        b = F["report-xl.prn"].replace(b"\xf8\x64", b"\xf8\x01")
        try:
            prnkit.open_file(b, "x")
        except prnkit.InputError:
            pass


if __name__ == "__main__":
    unittest.main()
