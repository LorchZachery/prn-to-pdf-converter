#!/usr/bin/env python3
"""Make the sample print files in tests/fixtures. Everything here is written by this script; no driver output or other people's files.

  python3 tests/make_fixtures.py [output folder]
"""
import base64
import os
import struct
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "prn-to-pdf-converter", "scripts"))
E = b"\x1b"
UEL = b"\x1b%-12345X"

# 16 x 16 pixels, left half red, right half blue
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAUDBAQEAwUEBAQFBQUGBwwIBwcHBw8LCwkMEQ8SEhEPERETFhwXExQaFRERGCEYGh0dHx8fExciJCIeJBweHx7/"
    "2wBDAQUFBQcGBw4ICA4eFBEUHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh7/wAARCAAQABADAREAAhEBAxEB/8QA"
    "HwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkK"
    "FhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXG"
    "x8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
    "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOE"
    "hYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDxyvhD+sDz"
    "2v7rP4yPQq/hQ/s089r+6z+Mj//Z")


# ------------------------------------------------------------------ PCL 5
def pcl_invoice():
    b = UEL + b'@PJL JOB NAME="March invoice"\r\n@PJL SET RESOLUTION=300\r\n@PJL SET COPIES=2\r\n@PJL ENTER LANGUAGE=PCL\r\n' + E + b"E" + E + b"&l26A" + E + b"&l0O" + E + b"*t300R"
    b += E + b"(8U" + E + b"(s1p18v0s3b16602T" + E + b"*p200x300YInvoice 2041" + E + b"(s1p10v0s0b16602T"
    b += E + b"*p200x400YBill to: Miller & Sons"
    b += E + b"(0N" + E + b"(s1p10v0s0b16602T" + E + b"*p200x450YCaf\xe9 table, \xa3120.00"
    b += E + b"(s0p10h12v0s0b3T" + E + b"*p200x520YFixed width line 123"
    b += E + b"*p200x600Y" + E + b"*c1500a6b0P"                       # a rule
    b += E + b"*p200x650Y" + E + b"*c600a90b20g2P"                    # 20 percent gray box
    b += E + b"*p200x900Y" + E + b"*t100R" + E + b"*r1A" + b"".join(E + b"*b2W" + bytes(v) for v in ((255, 255), (128, 1), (128, 1), (255, 255))) + E + b"*rC"
    b += b"\x0c" + E + b"*p200x300YPage two" + b"\x0c" + E + b"E" + UEL
    return b


def soft_font(text, cell=60):
    """A bitmap font whose codes are numbered in the order the letters appear, like Windows drivers make them. -> (font bytes, coded text)"""
    import page
    import ttf
    font = ttf.resident("sans")
    codes, body = {}, b""
    for ch in text:
        if ch == " " or ch in codes:
            continue
        codes[ch] = 33 + len(codes)
        g = font.glyph(ord(ch))
        polys = [p for p, _c in page.flatten(g.segs, 0.002)]
        xs = [x * cell for p in polys for x, _y in p]
        ys = [y * cell for p in polys for _x, y in p]
        x0, x1, y0, y1 = int(min(xs)) - 1, int(max(xs)) + 2, int(min(ys)) - 2, int(max(ys)) + 2
        rows = []
        for r in range(y1, y0, -1):
            y = (r - 0.5) / cell
            cross = []
            for p in polys:
                for (ax, ay), (bx, by) in zip(p, p[1:] + p[:1]):
                    if (ay <= y) != (by <= y):
                        cross.append((ax + (y - ay) * (bx - ax) / (by - ay), 1 if by > ay else -1))
            bits, cross = 0, sorted(cross)
            for x in range(x1 - x0):
                u = (x + x0 + 0.5) / cell
                bits = bits << 1 | (1 if sum(d for c, d in cross if c < u) else 0)
            n = (x1 - x0 + 7) // 8
            rows.append((bits << (n * 8 - (x1 - x0))).to_bytes(n, "big"))
        head = struct.pack(">BBBBBBhhHHh", 4, 0, 14, 1, 0, 0, x0, y1, x1 - x0, y1 - y0, int(round(g.adv * cell * 4)))
        data = head + b"".join(rows)
        body += E + b"*c%dE" % codes[ch] + E + b"(s%dW" % len(data) + data
    # font descriptor, format 0 (300 dpi bitmap)
    d = bytearray(64)
    struct.pack_into(">HBBHHHHBBHHHH", d, 0, 64, 0, 1, 0, int(cell * .8), cell * 2, cell * 2, 0, 1, 0x115, int(cell * .3 * 4), cell * 4, 0)
    coded = b"".join(E + b"*p+%dX" % int(cell * .28) if ch == " " else bytes([codes[ch]]) for ch in text)
    return E + b"*c7D" + E + b")s64W" + bytes(d) + body, coded


def pcl_scrambled():
    f, t = soft_font("Total due by 14 March: 385.00")
    return E + b"E" + E + b"&l2A" + E + b"*t300R" + f + E + b"(7X" + E + b"*p300x500Y" + t + b"\x0c" + E + b"E"


# ------------------------------------------------------------------ PCL XL
def xl(big=False):
    e = ">" if big else "<"

    def tag(v):
        if isinstance(v, bytes):
            return b"\xc8\xc1" + struct.pack(e + "H", len(v)) + v
        if isinstance(v, tuple):
            return (b"\xd3" if any(q < 0 for q in v) else b"\xd1") + struct.pack(e + ("hh" if any(q < 0 for q in v) else "HH"), *v) if len(v) == 2 else b"\xe1" + struct.pack(e + "HHHH", *v)
        if isinstance(v, float):
            return b"\xc5" + struct.pack(e + "f", v)
        return b"\xc0" + bytes([v]) if v < 256 else b"\xc1" + struct.pack(e + "H", v)

    def op(code, *attrs, data=None):
        b = b"".join(tag(v) + b"\xf8" + bytes([a]) for a, v in attrs) + bytes([code])
        if data is not None:
            b += b"\xfa" + struct.pack(e + "I", len(data)) + data
        return b

    o = (b"(" if big else b")") + b" HP-PCL XL;2;0;Comment sample\n"
    o += op(0x41, (137, (600, 600)), (134, 0), (143, 0)) + op(0x48, (136, 1), (130, 1))
    o += op(0x43, (40, 0), (37, 0)) + op(0x6A, (3, 2))
    o += op(0x63, (11, bytes((200, 0, 0)))) + op(0xA0, (66, (600, 600, 3000, 900)))
    o += op(0x63, (9, 0)) + op(0x6F, (168, b"Arial           "), (166, 200.0), (170, 629))
    import ttf
    text = b"XL sample 77"
    font = ttf.resident("sans")
    o += op(0x6B, (76, (600, 1500))) + op(0xA8, (171, text), (175, bytes(int(round(font.adv(c) * 200)) for c in text)))
    o += op(0x6B, (76, (600, 2000)))
    o += op(0xB0, (100, 0), (98, 2), (108, 16), (107, 16), (103, (800, 800)))
    o += op(0xB1, (109, 0), (99, 16), (101, 2), data=JPEG) + op(0xB2)
    o += op(0x44) + op(0x49) + op(0x42)
    return UEL + b"@PJL ENTER LANGUAGE=PCLXL\r\n" + o + UEL


# ------------------------------------------------------------------ the rest
def files():
    box = b"\xc9" + b"\xcd" * 30 + b"\xbb\r\n\xba" + b"CUSTOMER LIST".center(30) + b"\xba\r\n\xc8" + b"\xcd" * 30 + b"\xbc\r\n"
    out = {
        "invoice.pcl": pcl_invoice(),
        "scrambled-font.prn": pcl_scrambled(),
        "report-xl.prn": xl(),
        "report-xl-big.pxl": xl(True),
        "plan-a1.plt": E + b"%-1BBP5,1PS33110,23390;IN;SP1;PW0.5;PU1000,1000;PD20000,1000,20000,12000,1000,12000,1000,1000;PU;SP2;LT2,2;PA2000,2000;"
                       b"PD18000,11000;LT;SP3;PU5000,5000;CI2000;FT10,30;PM0;PU12000,3000;PD15000,3000,15000,6000,12000,6000;PM2;FP;EP;FT3,200,45;"
                       b"PU16000,3000;RA18000,6000;EA18000,6000;SP1;DT*;SD1,21,2,0,4,24,7,4148;PU2000,9000;LBScale 1:50 plan*;SI1,1.5;DI0,1;"
                       b"PU19000,2000;LBVertical*;SP0;PG;" + E + b"%0A" + E + b"E",
        "old-plotter.hpgl": b"IN;SP1;IP;SC0,100,0,100;PU10,10;PD90,10,90,90,10,90,10,10;PU50,50;CI30,5;SP2;AA50,20,90;LT3;PD10,50;LT;PU20,30;SI.3,.4;LBHello HP-GL\x03PU;AF;",
        "dot-matrix.prn": E + b"@" + E + b"x1" + b"INVOICE 1042\r\n" + E + b"EBold line" + E + b"F normal " + E + b"4italic" + E + b"5 " + E + b"-1underlined" + E + b"-0\r\n"
                          + E + b"W1Double wide" + E + b"W0\r\n\x0fCondensed text\x12\r\nCaf\x82 \x9c12.50 \xda\xc4\xc4\xc4\xbf\r\n" + E + b"K\x3c\x00" + bytes([255, 129] * 30) + b"\r\n\x0cPage two\r\n\x0c",
        "dos-report.prn": box + b"M\x81ller  \x9c100\r\n" * 5 + b"\x0cpage 2\r\n",
        "mainframe.prn": b"1REPORT TITLE\n0FIRST LINE\n SECOND LINE\n+______ ____\n THIRD LINE\n1PAGE TWO\n LINE\n LINE 2\n LINE 3\n",
        "excel.prn": b"Region    Q1       Q2\r\nNorth     120.5    99\r\nSouth     80       101.25\r\n",
        "postscript.prn": UEL + b"@PJL ENTER LANGUAGE=POSTSCRIPT\r\n%!PS-Adobe-3.0\n/Helvetica findfont 24 scalefont setfont 72 700 moveto (Hello PostScript) show showpage\n%%EOF\n" + UEL,
        "pdf-inside.prn": UEL + b"@PJL ENTER LANGUAGE=PDF\n%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\n"
                          b"trailer<</Root 1 0 R>>\n%%EOF\n" + UEL,
        "label.prn": b"^XA^FO50,50^ADN,36,20^FDHello^FS^XZ",
        "host-based.prn": UEL + b"@PJL JOB\n@PJL ENTER LANGUAGE=ZJS\nJZJZ\0\0\0\1abc" + UEL,
        "empty.prn": b"",
    }
    out["two-jobs.prn"] = out["report-xl.prn"] + UEL + b"@PJL ENTER LANGUAGE=PCL\r\n" + E + b"E" + E + b"&l2ASecond job\x0c" + E + b"E" + UEL
    return out


def main(folder=None):
    folder = folder or os.path.join(HERE, "fixtures")
    os.makedirs(folder, exist_ok=True)
    made = files()
    for n, b in made.items():
        with open(os.path.join(folder, n), "wb") as fh:
            fh.write(b)
    with zipfile.ZipFile(os.path.join(folder, "prints.zip"), "w") as z:
        for n in ("invoice.pcl", "plan-a1.plt"):
            z.writestr(zipfile.ZipInfo("old prints/" + n, (2026, 1, 1, 0, 0, 0)), made[n])


if __name__ == "__main__":
    main(*sys.argv[1:2])
