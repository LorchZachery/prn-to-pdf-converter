# Troubleshooting

## "This file is in ..., a language that only that printer family understands"
The printer has no page language of its own; its Windows driver does the drawing. No general tool opens these files. Ways out:
1. Open the document again in the program it came from and print to **Microsoft Print to PDF** (Windows) or **Save as PDF** (Mac).
2. If the program is old and can only print to its printer: add a second printer in Windows with the driver **HP Universal Printing PCL 6** or **Generic / MS Publisher Color Printer** and the port **FILE:**, print to that, and convert the new file here.
3. Print the file on the printer it was made for: `copy /b file.prn \\computer\printer` in a Command Prompt.

## Zebra labels, receipts
ZPL labels start with `^XA`. Use a label viewer. Some online viewers get a copy of the label, so check for names and addresses first.

## PostScript job, no Ghostscript
Install it (Mac: `brew install ghostscript`; Windows: ghostscript.com; Linux: `apt install ghostscript`) and run the same command again. The clean `.ps` the script saved can also be opened by some viewers. Ghostscript runs with its safe mode on.

## "This isn't a printer language this tool knows"
Look at the first bytes in the message. Often the file is something else with a `.prn` or `.plt` ending: a program's own data file, a gnuplot script (`.plt`), or a half-downloaded file. Ask where it came from.

## Blank or nearly empty page
- The job may hold only printer settings (`info.py` shows 0 letters, 0 shapes).
- The form or logo may live in the printer. Only the filled-in text is in the file.
- Many programs send an extra blank page at the start or end.

## Garbled letters
- The warning "much of the text is not readable" means the file is damaged or in a dialect that isn't supported. Don't use the result.
- Files sent through email or FTP as text get their binary parts changed. Ask for the original in a zip.
- Wrong accents in old DOS text: the script assumes the US and Western Europe set (code page 437). Greek, Cyrillic and other national DOS sets come out as wrong letters; say so.

## Text can't be searched or copied
- Pages that are pictures (common for inkjets and some Windows drivers) have no letters. Make a PNG at 200 dpi or more and run OCR.
- When the driver sent its own fonts, the letters are recognised from their shapes. Unusual or symbol fonts can stay unknown; copied text then shows � for them. Capital I and small l look the same in some fonts, so check codes and serial numbers against the picture.

## Wrong paper size or cut-off edges
- Files without a paper size get Letter. Add `--paper a4`.
- Dot matrix listings are often 132 columns wide on 14 7/8 inch paper; long lines get a wide page.
- An old plotter file with no sheet size gets a page fitted to the drawing.

## Plot looks sideways, mirrored or in the wrong colors
Plotters feed paper sideways and some programs rotate for that. Rotate in the PDF viewer. Colors are pen numbers; the plotter's operator chose the real pens.

## DXF has short lines instead of arcs, or outlines where a filled shape was
The printer file no longer knows about circles or solids, only what to draw. Hatching comes out as single lines.

## For a laser or vinyl cutter
The DXF has the shapes at true size and nothing about power, speed or cut order. Thin lines usually mean "cut" and filled areas or pictures "engrave"; the machine's own software decides. Compare the size of the drawing the script prints with what was expected before cutting.

## Big jobs
A 12 MB text listing (3,300 pages) takes about half a minute. PNG for hundreds of pages is slow: use `--pages`.

## Next time
Print to **Microsoft Print to PDF** or **Save as PDF** instead of "Print to file". A PDF is made for reading; a `.prn` is made for one printer.
