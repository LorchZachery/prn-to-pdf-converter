# Printer languages and file endings

The ending is only a habit: `.prn` can hold any of these. `info.py` reads the first commands and says which it is.

| Language | Who writes it | Usual endings | Read here |
|---|---|---|---|
| PCL 5 (5e, 5c, PCL 3) | HP LaserJet, DeskJet and most office lasers | .prn .pcl .spl | Yes: text, downloaded fonts, rules, patterns, raster pictures, colors, built-in HP-GL/2 |
| PCL 6, also called PCL XL | HP and compatible lasers since about 1996 | .prn .pxl .pcl .px3 | Yes: text, shapes, pictures (JPEG too), patterns, clipping |
| HP-GL, HP-GL/2, HP RTL | Pen plotters, DesignJets, vinyl and laser cutters, lab instruments | .plt .hpgl .hpg .prn .rtl | Yes: lines, arcs, curves, fills, hatching, labels, pens, true sheet size |
| ESC/P and ESC/P 2 | Epson and compatible dot matrix printers | .prn .lpt .escp | Yes: text styles, tabs, box characters, dot pictures. Lettering is a typewriter look-alike. |
| Plain text | DOS programs, mainframes, Excel's "Formatted Text (space delimited)" | .prn .lpt .txt | Yes: DOS box characters, UTF-16, paper-control columns, wide listings |
| PostScript | Apple, Adobe and many office printers | .prn .ps | Through Ghostscript, if it is installed |
| PDF | Printers that take PDF directly | .prn | Taken out unchanged |
| ZPL, EPL, TSPL | Label printers | .prn .zpl | No: named, with a suggestion |
| ESC/POS | Receipt printers | .prn .bin | No |
| SPL, QPDL, ZjStream, XQX, UFR II, CAPT, GDI, HBPL and others | Low-cost lasers whose driver does the work | .prn .spl | No: named. Only that printer's software knows them. |
| EMF spool, XPS | Windows' own print queue | .spl .xps | No: named, with what to do |

Several jobs in one file, also in different languages, come out in order in one PDF.

## How close is it to paper?

- Sizes and positions come from the file. Plotter files are true size: 100 mm in the file is 100 mm in the PDF.
- Fonts that live in the printer (Courier, Times, Arial, Univers and so on) are replaced by free look-alikes with the same or nearly the same widths. Fonts the driver sent along are drawn exactly.
- PCL shading made of dots is shown as smooth gray or color. Coarser patterns stay patterns.
- Pen colors and widths of old HP-GL files depend on the pens that were in the plotter. The usual colors are used (1 black, 2 red, 3 green and so on).

## Not drawn

Printer macros stored in the printer, forms and logos kept on the printer's disk or cartridge, bar code fonts that were built into one printer, finishing (staples, trays, duplex), and ESC/P bar code commands. A page that relies on them has gaps.
