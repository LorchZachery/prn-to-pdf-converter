"""Printer character sets (symbol sets) to Unicode, and typeface numbers and names to the bundled faces."""

_SYMBOL = {  # Adobe Symbol layout, also used for PCL 19M and 5M
    0x22: 0x2200, 0x24: 0x2203, 0x27: 0x220B, 0x2A: 0x2217, 0x2D: 0x2212, 0x40: 0x2245, 0x41: 0x391, 0x42: 0x392, 0x43: 0x3A7,
    0x44: 0x394, 0x45: 0x395, 0x46: 0x3A6, 0x47: 0x393, 0x48: 0x397, 0x49: 0x399, 0x4A: 0x3D1, 0x4B: 0x39A, 0x4C: 0x39B, 0x4D: 0x39C,
    0x4E: 0x39D, 0x4F: 0x39F, 0x50: 0x3A0, 0x51: 0x398, 0x52: 0x3A1, 0x53: 0x3A3, 0x54: 0x3A4, 0x55: 0x3A5, 0x56: 0x3C2, 0x57: 0x3A9,
    0x58: 0x39E, 0x59: 0x3A8, 0x5A: 0x396, 0x5C: 0x2234, 0x5E: 0x22A5, 0x61: 0x3B1, 0x62: 0x3B2, 0x63: 0x3C7, 0x64: 0x3B4, 0x65: 0x3B5,
    0x66: 0x3C6, 0x67: 0x3B3, 0x68: 0x3B7, 0x69: 0x3B9, 0x6A: 0x3D5, 0x6B: 0x3BA, 0x6C: 0x3BB, 0x6D: 0x3BC, 0x6E: 0x3BD, 0x6F: 0x3BF,
    0x70: 0x3C0, 0x71: 0x3B8, 0x72: 0x3C1, 0x73: 0x3C3, 0x74: 0x3C4, 0x75: 0x3C5, 0x76: 0x3D6, 0x77: 0x3C9, 0x78: 0x3BE, 0x79: 0x3C8,
    0x7A: 0x3B6, 0x7E: 0x223C, 0xA1: 0x3D2, 0xA2: 0x2032, 0xA3: 0x2264, 0xA4: 0x2044, 0xA5: 0x221E, 0xA6: 0x192, 0xA7: 0x2663, 0xA8: 0x2666,
    0xA9: 0x2665, 0xAA: 0x2660, 0xAB: 0x2194, 0xAC: 0x2190, 0xAD: 0x2191, 0xAE: 0x2192, 0xAF: 0x2193, 0xB0: 0xB0, 0xB1: 0xB1, 0xB2: 0x2033,
    0xB3: 0x2265, 0xB4: 0xD7, 0xB5: 0x221D, 0xB6: 0x2202, 0xB7: 0x2022, 0xB8: 0xF7, 0xB9: 0x2260, 0xBA: 0x2261, 0xBB: 0x2248, 0xBC: 0x2026,
    0xBD: 0x2502, 0xBE: 0x2500, 0xBF: 0x21B5, 0xC5: 0x2295, 0xC6: 0x2205, 0xC7: 0x2229, 0xC8: 0x222A, 0xD0: 0x2220, 0xD1: 0x2207, 0xD2: 0xAE,
    0xD3: 0xA9, 0xD4: 0x2122, 0xD5: 0x220F, 0xD6: 0x221A, 0xD7: 0xB7, 0xD8: 0xAC, 0xE0: 0x25CA, 0xE1: 0x2329, 0xE2: 0xAE, 0xE3: 0xA9,
    0xE4: 0x2122, 0xE5: 0x2211, 0xF1: 0x232A, 0xF2: 0x222B}
_WINGDINGS = {0x6C: 0x25CF, 0x6E: 0x25A0, 0x6F: 0x25A1, 0x71: 0x25A1, 0x75: 0x2666, 0x76: 0x2666, 0x9F: 0x2022, 0xA1: 0x25CB, 0xA7: 0x25AA,
              0xA8: 0x25A1, 0xB7: 0x2022, 0x4A: 0x263A, 0xD8: 0x25BA, 0xE0: 0x2192, 0xDF: 0x2190, 0xE1: 0x2191, 0xE2: 0x2193, 0xF0: 0x2192,
              0xFC: 0x221A, 0x74: 0x2666, 0xA0: 0x25AA}
_DESKTOP = {0xA1: 0xB6, 0xA2: 0xA7, 0xA3: 0x2020, 0xA4: 0x2021, 0xA5: 0xA9, 0xA6: 0xAE, 0xA7: 0x2122, 0xA8: 0x2105, 0xA9: 0xA2,
            0xAA: 0x2013, 0xAB: 0x2014, 0xAC: 0x2026, 0xAD: 0xFB01, 0xAE: 0xFB02, 0xB0: 0x201C, 0xB1: 0x201D, 0xB2: 0xB5, 0xB3: 0x2030,
            0xB4: 0x2022, 0xB5: 0x25CF, 0xB6: 0x25E6, 0xB7: 0x25CB, 0xB8: 0x25AA, 0xB9: 0x25A0, 0xBA: 0x25AB, 0xBB: 0x25A1, 0xBC: 0x2018,
            0xBD: 0xAC, 0xBE: 0xA6}

# Math-8 (8M) and Pi (15U), one row of sixteen codes per line; a space means no character
_MATH8 = {0x20: " √″°∞÷∝′()×+,−./", 0x30: "0123456789eε<=>≈", 0x40: "∴ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟ", 0x50: "ΠΡΣΤΥΦΧΨΩ∇∂ς≤≠≥_",
          0x60: "∵αβγδεζηθικλμνξο", 0x70: "πρστυφχψωϑφϖ≃≡≢▒", 0xA0: " ↑→↓←⇑⇒⇓⇐↕↔⇕⇔⇄⇆¯", 0xB0: "¯∀∃⊤⊥∪∩∈∋∉⊂⊃⊄⊅⊆⊇",
          0xC0: "⊕⊙⊗⊖⊘∧∨⊻¬∘·•●○†‡", 0xD0: "Å⊣⊢∟϶∫∮∠∅ℵℶℷℭℑℜℨ", 0xE0: "⌈⌊⎧⎨⎩⌠⌽⌡ ‖∠/─═*≅", 0xF0: "⌉⌋⎫⎬⎭│|⌡ 〉 \\〈∓± "}
_PI = {0x20: "  „‚“”‘’〈〉™℠®©® ", 0x30: "¯˘ˇ˙↗↘↙↖△▷▽◁≪§≫¶", 0x40: "∷≜    ϝ ℏ   ℒℓ  ", 0x50: "℘℘℞∑       ⟦‖⟧‹›",
       0x60: " ┌└╭╰┼├─║∪∩╔╚□◇ ", 0x70: "┐┘╮╯┬┤┴│⊔⊓╗╝■◆ ▒"}

# seven-bit national sets: the characters at # $ @ [ \ ] ^ ` { | } ~
_NAT_POS = "#$@[\\]^`{|}~"
_NAT = {
    (0, "D"): "#$@ÆØÅ^`æøå¯", (0, "N", 7): "", (1, "E"): "£$@[\\]^`{|}¯", (1, "F"): "£$à°ç§^µéùè¨", (0, "F"): "£$à°ç§^`éùè¨",
    (1, "G"): "#$§ÄÖÜ^`äöüß", (0, "G"): "£$§ÄÖÜ^`äöüß", (0, "I"): "£$§°çé^ùàòèì", (0, "S"): "#¤@ÄÖÅ^`äöå¯",
    (3, "S"): "#¤ÉÄÖÅÜéäöåü", (1, "S"): "#$@¡Ñ¿°`{ñ}~", (2, "S"): "£$§¡Ñ¿^`°ñç~", (4, "S"): "#$§ÃÇÕ^`ãçõ°", (5, "S"): "#$´ÃÇÕ^`ãçõ~",
    (6, "S"): "#$·¡ÑÇ¿`´ñç¨", (0, "K"): "#$@[¥]^`{|}¯", (2, "K"): "#¥@[\\]^`{|}¯",
}
_CODEC = {(8, "U"): "hp_roman8", (0, "E"): "hp_roman8", (0, "N"): "latin-1", (0, "U"): "ascii", (10, "U"): "cp437", (11, "U"): "cp865",
          (12, "U"): "cp850", (13, "U"): "cp858", (17, "U"): "cp852", (19, "U"): "cp1252", (9, "U"): "cp1252", (26, "U"): "cp775",
          (9, "E"): "cp1250", (2, "N"): "iso8859-2", (5, "N"): "iso8859-9", (6, "N"): "iso8859-10", (9, "N"): "iso8859-15", (10, "N"): "iso8859-5",
          (11, "N"): "iso8859-6", (12, "N"): "iso8859-7", (7, "N"): "iso8859-5", (5, "T"): "cp1254", (9, "T"): "cp857", (3, "R"): "cp866",
          (9, "R"): "cp1251", (9, "G"): "cp1253", (12, "G"): "cp737", (10, "G"): "cp869", (8, "G"): "iso8859-7", (19, "L"): "cp1257",
          (9, "V"): "cp1256", (10, "V"): "cp864", (7, "H"): "iso8859-8", (15, "H"): "cp862", (9, "H"): "cp1255", (12, "J"): "mac_roman",
          (9, "J"): "cp1252", (1, "U"): "ascii", (8, "K"): "shift_jis"}
NAMES = {(8, "U"): "Roman-8", (10, "U"): "PC-8", (19, "U"): "Windows Latin 1", (12, "U"): "PC-850", (0, "N"): "ISO Latin 1", (19, "M"): "Symbol", (8, "M"): "Math-8", (15, "U"): "Pi",
         (579, "L"): "Wingdings"}


def split_id(v):
    """Kind 1 number (629) -> (19, 'U')."""
    return v >> 5, chr((v & 31) + 64)


_CACHE = {}


def table(sid):
    """sid: (number, letter) or the packed number -> function code -> Unicode code point (0 = unknown)."""
    if isinstance(sid, int):
        sid = split_id(sid)
    if sid in _CACHE:
        return _CACHE[sid]
    known = True
    t = list(range(256))
    if sid in ((19, "M"), (5, "M")):
        for k, v in _SYMBOL.items():
            t[k] = v
    elif sid in ((8, "M"), (15, "U")):
        t = [i if i <= 32 else 0 for i in range(256)]
        for k, row in (_MATH8 if sid[1] == "M" else _PI).items():
            for i, ch in enumerate(row):
                t[k + i] = ord(ch) if ch != " " else 0
    elif sid[1] == "L" and sid[0] in (579, 18540 % 1000):
        t = [_WINGDINGS.get(i, 0 if i > 32 else i) for i in range(256)]
    elif sid == (7, "J"):
        for k, v in _DESKTOP.items():
            t[k] = v
    elif sid in _NAT:
        for ch, r in zip(_NAT_POS, _NAT[sid]):
            t[ord(ch)] = ord(r)
    elif sid == (18, "N") or sid == (590, "N"):
        pass  # Unicode
    else:
        codec = _CODEC.get(sid)
        known = codec is not None
        for i in range(128, 256):
            try:
                t[i] = ord(bytes([i]).decode(codec or "latin-1"))
            except (UnicodeDecodeError, TypeError):
                t[i] = i if codec in ("ascii", None) else 0
        if codec in ("cp437", "cp850", "cp852", "cp865", "cp858"):
            for i, c in enumerate("\0☺☻♥♦♣♠•◘○◙♂♀♪♫☼►◄↕‼¶§▬↨↑↓→←∟↔▲▼"):
                if i:
                    t[i] = ord(c)
            t[127] = 0x2302
    tt = tuple(t)

    def f(c):
        return tt[c] if c < 256 else c
    f.known = known
    f.sid = sid
    f.graphics = t[1] == 0x263A
    _CACHE[sid] = f
    return f


_NEAR = {0x2217: 0x2A, 0x223C: 0x7E, 0x2044: 0x2F, 0xAD: 0x2D, 0x2010: 0x2D, 0x2011: 0x2D, 0x2500: 0x2014, 0x2502: 0x7C, 0x3D5: 0x3C6,
         0x3D1: 0x3B8, 0x2205: 0xD8, 0xFB01: None, 0xFB02: None, 0x25A1: 0x25CB, 0xA0: 0x20, 0x2003: 0x20, 0x2002: 0x20, 0x2009: 0x20,
         0x2215: 0x2F, 0x2234: None, 0x21A8: 0x2195, 0x25CF: 0x2022, 0x2212: 0x2D}


def fallback(uni, font):
    """A close character the font does have, or None."""
    v = _NEAR.get(uni)
    if v is not None and font.has(v):
        return v
    return None


# ------------------------------------------------------------------------------------------ typefaces
_MONO = {0, 3, 6, 8, 9, 10, 11, 25}
_SERIF = {5, 12, 15, 20, 23, 28, 29, 31 + 1000, 35, 36, 38, 40, 43, 44 + 1000, 46, 47, 50, 53, 101, 127, 155, 201, 517, 218 + 1000}
_NAMES = {0: "Line Printer", 3: "Courier", 4: "Helvetica", 5: "CG Times", 6: "Letter Gothic", 17: "CG Omega", 20: "Coronet", 23: "Century Schoolbook",
          15: "Palatino", 31: "ITC Avant Garde", 44: "Clarendon", 47: "ITC Bookman", 52: "Univers", 72: "Antique Olive", 101: "Garamond",
          127: "New Century Schoolbook", 201: "Marigold", 218: "Arial", 266: "Albertus", 302: "Symbol", 517: "Times New Roman", 2730: "Wingdings"}


def family_of(t):
    """PCL typeface number -> (sans/serif/mono, name)."""
    b = t & 0xFFF
    if t in (0, 128) or b in _MONO:
        fam = "mono"
    elif b in _SERIF or b in (44, 20):
        fam = "serif"
    else:
        fam = "sans"
    if b in (302, 2730):
        fam = "serif"
    return fam, _NAMES.get(b, "typeface %d" % t)


def face_of(name):
    """Font name inside PCL XL ('Arial           Bd') -> (family, bold, italic)."""
    low = name.lower()
    tail = name[-4:].strip().lower() if len(name) >= 16 else ""
    bold = "bold" in low or "bd" in tail or "db" in tail or "black" in low
    ital = "italic" in low or "oblique" in low or "it" in tail or "ob" in tail
    if any(k in low for k in ("cour", "mono", "gothic", "consol", "lineprinter", "line print", "typewriter")) and "century gothic" not in low:
        fam = "mono"
    elif any(k in low for k in ("times", "roman", "serif", "garam", "palat", "bookman", "centur", "schl", "schoolbook", "georgia", "cambria",
                                "clarendon", "coronet", "marigold", "symbol", "wingding", "dingbat", "antiqua", "minion")) and "sans" not in low \
            and "century gothic" not in low:
        fam = "serif"
    else:
        fam = "sans"
    return fam, bold, ital
