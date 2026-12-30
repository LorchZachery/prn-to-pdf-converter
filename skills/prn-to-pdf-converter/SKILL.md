---
name: prn-to-pdf-converter
description: "Opens printer and plotter files (.prn, .pcl, .pxl, .plt, .hpgl, .spl) and converts them to PDF, PNG, SVG, DXF or text with tested scripts, without the printer and without guessing. Use when someone has a .prn file from Print to file or an old program and asks how to open, view, read or convert it, wants PRN to PDF, PCL to PDF, PCL6 to PDF, PLT to PDF, HPGL to DXF, or the text or table out of a print file, or asks what is in a spool or printer capture. Reads HP PCL 5, PCL 6 (PCL XL), HP-GL and HP-GL/2 plotter files, Epson ESC/P dot matrix output, DOS and mainframe text listings, and PDF or PostScript jobs wrapped in printer commands. Makes PDFs with searchable text, even when the Windows driver scrambled the letters, does whole folders and zips, and says plainly which files are something else (Zebra labels, receipts, Canon or Samsung private formats). Not for fixing a printer, installing drivers, or ordinary PDF, Word or STL and G-code files."
license: MIT
compatibility: Python 3.9+ standard library. Works offline; no printer, no HP software, no upload. PostScript jobs also need the free Ghostscript.
metadata:
  author: Lorch Labs LLC
  version: "1.0.0"
---

# PRN to PDF Converter

Open printer and plotter files with deterministic scripts. A `.prn` is the stream of commands a program sent to a printer. The ending says nothing about the language inside, and most of it is binary: **never read one in the chat, strip out the readable bits, or write your own parser**. Run the scripts and report what they print. To see a page yourself, make a PNG and look at it.

## Ground rules (always)

- **Look at the result before you say it worked.** Convert with `--to pdf,png` and open the PNGs: every page up to about five, otherwise the first, the last and one between. Check that nothing is cut off and no lines are missing where one page ends and the next begins. The scripts can read a file without errors and still get an unusual command wrong.
- **Never change the user's files.** The scripts only read them and write to a new output folder (`-o`).
- **Report every warning and note** the scripts print, in plain words. "Partial" or a warning means part of the file is damaged or wasn't understood.
- **Pages show what the printer would print**, with built-in fonts replaced by close look-alikes. Positions and sizes come from the file. For legal or archive use, say that letter shapes can differ slightly from the original printer's.
- **Don't invent text.** If the script says the pages are pictures, there is no text to copy; offer the PNG for OCR.
- **When a file isn't supported, say what it is** (the script tells you) and give the way out from `references/troubleshooting.md`. Don't retry with other languages at random.

## Running the scripts

Scripts are in `scripts/` next to this file and need only Python 3.9+. Paths are relative to this skill's folder, for example `python3 scripts/convert.py ~/Downloads/invoice.prn -o converted`. All have `--help`, print Markdown by default and JSON with `--json`. Exit code 0 means every file worked, 3 means some did and some didn't, 1 means none did or the input was wrong (the message says why), 2 is a mistyped option.

Inputs: printer files, folders (subfolders included) and `.zip` files, mixed freely.

## Which command for which request

| The user says | Run |
|---|---|
| "I printed to a file and can't find it", no path given | `info.py` with no file (or `find_files.py FOLDER`): it lists printer files, newest first; ask which one |
| "What is this .prn?", "what printer is it for?" | `info.py FILE` |
| "Open it", "PRN to PDF", "PCL to PDF", "PLT to PDF" | `convert.py FILE -o converted --to pdf,png`, then look at the PNG |
| "Convert this whole folder" | `convert.py FOLDER -o converted` and show `conversion-report.csv` |
| "Get the text or the table out" | `convert.py FILE -o converted --to txt` (columns keep their spacing in text listings) |
| "I need the drawing in CAD", "for my laser cutter", "HPGL to DXF" | `convert.py FILE -o converted --to dxf,pdf` (lines in mm at true size, one layer per color) |
| "For Illustrator, Inkscape or a website" | `--to svg` or `--to png --dpi 200` |
| "Only pages 2 to 5" | `--pages 2-5` |
| "It should be A4" | `--paper a4` (used only when the file names no size) |

Other options (`--language`, `--pins`, `--as-printed`): `references/options.md`.

## Workflow

1. **Inspect**: `python3 scripts/info.py INPUT`. It names the language, the print jobs, page sizes and the first words.
2. **Convert**: `python3 scripts/convert.py INPUT -o converted --to pdf,png` plus any other format they asked for.
3. **Look** at the PNGs. If something is off (blank page, garbled letters, wrong size), check `references/troubleshooting.md` before telling the user it's done.
4. **Report** in this shape:

```markdown
**Done:** <file> is now <output>, <n> page(s), <paper size>.

- What it was: <language in plain words, e.g. a print job for an HP laser printer (PCL 5)>
- Text: <searchable, or pictures only>
- <each note or warning, in plain words>

Next: <one line, e.g. open converted/invoice.pdf>
```

For a folder, use a table instead: file, what it is, result, note. For a question ("what's the total?"), answer it first in one line, then say where it stands on the page. For a drawing, give the **size of the drawing itself** that the script prints, not the page size: old plotter files name no sheet, and the page is fitted around the drawing.

Can't do: Zebra and other label languages, receipt printers (ESC/POS), or the private formats of low-cost "host-based" printers (Samsung SPL, Canon UFR II and CAPT, HP ZjStream, Brother and Konica GDI). Those need that printer, or printing again to PDF. PostScript jobs need Ghostscript on the computer; without it the script saves a clean `.ps` and says how to install it.

No code execution available? Explain what the scripts would do and point the user to the repository; don't try to decode the file in the chat.

## References

- `references/options.md`: every option of `convert.py` and `info.py`, and what each output holds.
- `references/languages.md`: which printers and endings go with which language, and what is and isn't drawn.
- `references/troubleshooting.md`: unsupported files, garbled or blank pages, wrong paper size, missing text, and how to print to PDF next time.
