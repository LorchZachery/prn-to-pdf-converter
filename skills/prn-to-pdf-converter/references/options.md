# Options and outputs

## convert.py

| Option | What it does |
|---|---|
| `-o FOLDER` | Output folder, required. Created if needed. Can't be the input folder. |
| `--to` | `pdf` (default), `png`, `svg`, `dxf`, `txt`, a comma list, or `all` |
| `--pages 1-3,5` | Only these pages. `4-` means from page 4 to the end. |
| `--dpi 200` | PNG sharpness, 10 to 1200 (default 150). Very large plots are made smaller, with a note. |
| `--paper a4` | Paper for files that don't name one: text, dot matrix and some PCL. A size named in the file always wins. |
| `--language` | Read the file as `pcl`, `pcl6`, `hpgl`, `escp`, `text` or `ps` when it is recognised wrongly |
| `--pins 9` or `24` | Dot matrix print head. Try the other one when line spacing or pictures look stretched. |
| `--as-printed` | Keep pages sideways when the driver sent them sideways |
| `--overwrite` | Replace earlier results. Without it a file that exists is never touched. |
| `--json` | Machine-readable summary |

## info.py

Shows the language, each print job (name, settings such as copies and paper), page count and size, fonts, how many letters, lines and pictures there are, and the first 300 characters. `--text` prints all the text. With no file it looks for printer files in the current folder, Downloads, Desktop and Documents.

## What each output holds

- **PDF**: all pages in one file. Lines and letters stay sharp at any zoom, and text can be searched and copied. Plots keep their true size.
- **PNG**: one picture per page.
- **SVG**: one file per page, for Illustrator, Inkscape or a web page. Letters are shapes; the page's text is in the description.
- **DXF**: one file per page, R12, in millimeters at true size. Lines and outlines are polylines on one layer per color, words are text, unless the program drew its letters as lines. Shading and pictures are left out and counted in a note. Curves become short straight pieces.
- **TXT**: the text of all pages in reading order, with a form feed between pages. Plain text listings keep their columns.
- **conversion-report.csv**: every input with its result, language, page count, outputs and notes.

One page gives `name.png`; more pages give `name-1.png`, `name-2.png` and so on. Two inputs with the same name get different output names.
