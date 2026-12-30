# PRN to PDF Converter: Open PRN, PCL and PLT Printer Files Without the Printer

An open-source **AI agent skill** that opens printer and plotter files and turns them into normal documents. Give your AI assistant a `.prn`, `.pcl` or `.plt` file and ask in plain words: what is this, show me the page, make it a PDF, get the table out.

A `.prn` is what you get from "Print to file" or from an old program that only knows how to print. It holds commands for one kind of printer, mostly binary, and double-clicking it does nothing useful. Chat assistants can't read it either, and tend to write a throwaway parser that gets some pages wrong. This skill gives your assistant **tested Python scripts** that run on your computer and draw the pages the way the printer would.

Works with **Claude Code, Claude.ai, ChatGPT, OpenAI Codex, Cursor, GitHub Copilot, Gemini CLI** and any agent that supports the open [Agent Skills](https://agentskills.io) format. The scripts are plain Python 3.9+ with no dependencies, need no printer and no HP software, and work offline.

## What you get

One command (`convert.py invoice.prn -o converted`) makes **`invoice.pdf`**: every page, sharp at any zoom, at the right paper size, with text you can search and copy.

Add `--to png`, `svg`, `dxf` or `txt` for pictures, editable drawings, CAD lines or the bare text. Point it at a folder or a zip to convert everything in it, with a report of what each file was.

It reads **HP PCL 5**, **PCL 6 (PCL XL)**, **HP-GL and HP-GL/2** plotter files, **Epson ESC/P** dot matrix output, **plain text** listings from DOS and mainframes, and PDF jobs inside a `.prn`. PostScript jobs are handed to [Ghostscript](https://ghostscript.com) if you have it.

## Questions it answers

### How do I convert a PRN file to PDF?
`convert.py file.prn -o converted`, or ask your assistant "turn this .prn into a PDF". The script works out which printer language is inside, so you don't need to know the printer.

### How do I open a PRN file?
The same way. A `.prn` has no viewer in Windows or macOS because its contents depend on the printer it was made for. The PDF opens anywhere.

### What is a PRN file?
The commands a program would have sent to a printer, saved to disk. It comes from the "Print to file" checkbox, from a printer set to the port `FILE:`, or from older business, lab and accounting programs. Excel also uses `.prn` for "Formatted Text (Space delimited)", which is plain text in columns. This skill reads both kinds.

### How do I convert PCL to PDF?
`convert.py job.pcl -o converted`. PCL 5 (including 5e and 5c) and PCL 6, also called PCL XL or PXL, both work, and so do jobs that mix them.

### How do I convert a PLT or HPGL file to PDF or DXF?
`convert.py plan.plt -o converted --to pdf,dxf`. Plots keep their true size, so an A1 sheet comes out as A1 and 100 mm is 100 mm. The DXF has the lines in millimeters, one layer per pen color, for CAD or a laser cutter.

### Can I copy the text out of a PRN file?
Usually. `--to txt` writes the text of every page, and the PDF is searchable. Many Windows drivers send their own fonts and number the letters any way they like, so other tools give you gibberish. This one recognises the letters from their shapes. If the driver sent whole pages as pictures, there is no text to copy, and the script says so.

### Can I convert PRN to PDF online free?
This is free, but it isn't a website: your assistant runs it on your computer, so invoices and patient or client data aren't uploaded anywhere.

### Does it work on a Mac or on Linux?
Yes. The scripts are the same on macOS, Windows and Linux.

### Why does it say my file belongs to one printer family?
Many low-cost printers have no language of their own. Their Windows driver does the drawing and sends a private format (Samsung SPL, Canon UFR II or CAPT, HP ZjStream and others). Only that printer understands it. The script names the format and tells you how to print the document to PDF instead.

### Can it open Zebra label files (ZPL)?
No. Labels and receipts are other languages. The script recognises them and says so.

### Is it safe? Do my files get uploaded?
No upload: the scripts run on your computer (or in your AI tool's sandbox) and make no network requests. Your files are only read, never changed.

A free **PRN to PDF converter**, **PCL viewer** and **PLT file viewer** your AI assistant can run, with no upload and no printer.

## How it compares

| | This skill | Renaming to .txt | GhostPCL (free, command line) | Online converters |
|---|---|---|---|---|
| Upload needed | No | No | No | Yes |
| Ask questions in plain words | Yes | No | No | No |
| Works out the language for you | Yes | No | Partly | Varies |
| Old HP-GL plotter files, dot matrix and DOS text | Yes | Text only | No | Varies |
| Every rare PCL command | No | No | Closest to complete | Varies |

If a complex PCL page looks wrong here, try [GhostPCL](https://ghostscript.com).

## Example output

`info.py invoice.pcl`:

```text
# invoice.pcl

- Job 1 "March invoice": PCL 5, 2 pages; asked for RESOLUTION=300, COPIES=2
- Pages: 2 (A4, 210x297 mm x2)
- On the pages: 81 letters, 2 lines and shapes, 1 picture
- Size of the drawing itself (edge to edge, line width included): 132.1 x 56.9 mm, 24.6 x 6.8 mm
- Fonts: Arial, Courier
- Note: the job asked for 2 copies; each page is included once

Text:

Invoice 2041 Bill to: Miller & Sons Café table, £120.00 Fixed width line 123 Page two
```

## Install

### Claude Code

```text
/plugin marketplace add LorchZachery/prn-to-pdf-converter
/plugin install prn-to-pdf-converter@prn-to-pdf-converter
```

### Codex, Cursor, GitHub Copilot, Gemini CLI and other agents

```bash
npx skills add LorchZachery/prn-to-pdf-converter
```

This uses the open-source [`skills`](https://github.com/vercel-labs/skills) installer (needs Node.js) and asks which agents to install for.

### Claude.ai and the Claude desktop app

1. Download `prn-to-pdf-converter.zip` from this repo's [Releases](https://github.com/LorchZachery/prn-to-pdf-converter/releases) page.
2. In Claude, open **Customize > Skills** (on some plans and versions this is under **Settings**), choose **Add**, then **Upload skill**, and select the zip.
3. Turn the skill on. Skills need code execution enabled; on Team and Enterprise plans an admin may need to allow uploads.

### ChatGPT

1. Download `prn-to-pdf-converter.zip` from [Releases](https://github.com/LorchZachery/prn-to-pdf-converter/releases).
2. In ChatGPT, open **Skills** (at the time of writing: **Plugins** in the sidebar, then the **Skills** tab), choose **Add**, then **Upload from your computer**.
3. Skills in ChatGPT are currently available on Business, Enterprise, Healthcare and Edu workspaces, and a workspace admin may need to enable skill uploads. Menu names change; check OpenAI's help center if yours differ.

### Remote MCP server: ChatGPT, Claude and other apps, nothing to install

The same scripts also run as a free remote MCP server. No account, no sign-in:

```text
https://prn-mcp.lorchlabs.com/mcp
```

- **ChatGPT**: open **Plugins**, choose **+**, then **Add custom MCP server**, paste the URL and pick **No authentication**. Then attach your file in a chat and ask.
- **Claude**: **Customize > Connectors > Add custom connector**, paste the URL, choose **No sign-in**.
- **Claude Code**: `claude mcp add --transport http prn-to-pdf-converter https://prn-mcp.lorchlabs.com/mcp`
- **Codex**: `codex mcp add prn-to-pdf-converter --url https://prn-mcp.lorchlabs.com/mcp`

ChatGPT passes attached files to the server. Other apps need a direct download link to the file, so for a file on your computer install the skill above instead.

With the server, your file is sent to it, processed in memory and deleted when the tool finishes. Results are deleted within an hour. Setup for VS Code, Cursor and other clients: [lorchlabs.com/mcp](https://lorchlabs.com/mcp).

### Manual install

Copy the `skills/prn-to-pdf-converter` folder into your agent's skills folder (for example `~/.claude/skills/` for Claude Code).

## How to use it

Point to your file and just ask, for example:

- "What is this .prn file and can you make it a PDF?"
- "Convert everything in this folder of old print jobs."
- "Get the table out of report.prn."
- "Turn this .plt into a DXF for my laser cutter."
- "Our old accounting program only prints to file. Make these readable."

## The scripts

All in `skills/prn-to-pdf-converter/scripts/`, Python 3.9+ standard library only, each with `--help`, a Markdown report by default and `--json`:

| Script | What it does |
|---|---|
| `info.py` | Language, print jobs, pages, paper, fonts and the first words of a file |
| `convert.py` | Write PDF, PNG, SVG, DXF or text; pick pages, paper and resolution |
| `find_files.py` | Find printer files in your usual folders when you don't remember where they went |

Run the tests with `python3 -m pytest -q tests` (or `python3 -m unittest discover -s tests`). They draw jobs in every supported language, check positions, sizes, text and colors, and try hundreds of damaged files.

## FAQ

**How was it checked?**
On about 45 sample files from open-source projects, instruments and Windows drivers, and on about 30 made with Ghostscript's drivers for other printers, compared by eye with GhostPCL's pages where it can open the file. One DeskJet 850 color file still comes out too pale.

**Will the PDF look exactly like the paper?**
Positions and sizes come from the file. Fonts built into the printer are replaced by close free ones, and dotted gray shows as smooth gray.

**What about SPL files from the Windows print queue?**
A `.spl` holds either printer commands, which this opens, or Windows' own page pictures (EMF), which it doesn't. The script says which.

**Can it print a PRN file?**
No, it makes a PDF, which you can print on any printer.

## License

The scripts are [MIT](LICENSE). The bundled fonts are renamed subsets of Liberation Fonts under the SIL Open Font License. See [NOTICE.md](NOTICE.md). Brand names belong to their owners; this project is not affiliated with any printer maker.

More free skills from Lorch Labs: [Embroidery file viewer (PES, DST, JEF without software)](https://github.com/LorchZachery/embroidery-file-viewer) · [Cross stitch pattern maker (photo to pattern PDF)](https://github.com/LorchZachery/cross-stitch-pattern-maker) · [MPP file viewer (Microsoft Project files without Project)](https://github.com/LorchZachery/mpp-file-viewer) · [PUB file converter (open Publisher files without Publisher)](https://github.com/LorchZachery/pub-file-converter) · [DWG to PDF converter (open CAD drawings without AutoCAD)](https://github.com/LorchZachery/dwg-to-pdf-converter) · [MSG file viewer (open .msg, PST and OLM without Outlook)](https://github.com/LorchZachery/msg-file-viewer) · [MBOX viewer (Gmail Takeout, convert MBOX to PDF)](https://github.com/LorchZachery/mbox-viewer) · [CSV to ICS converter](https://github.com/LorchZachery/csv-to-ics-converter) · [Wrapped for any app](https://github.com/LorchZachery/wrapped-anything) · [Photo date fixer (Google Takeout photo dates)](https://github.com/LorchZachery/photo-date-fixer) · [VCF contacts converter (CSV to VCF, merge duplicates)](https://github.com/LorchZachery/vcf-contacts-converter) · [Spotify all-time stats](https://github.com/LorchZachery/spotify-all-time-stats) · [GPX file fixer (merge, convert, reduce points)](https://github.com/LorchZachery/gpx-file-fixer) · [Printable topo map (GPX to PDF map)](https://github.com/LorchZachery/printable-topo-map) · [Backcountry trip planner (hiking time calculator)](https://github.com/LorchZachery/backcountry-trip-planner) · [App store age verification (Texas SB 2420, California AB 1043)](https://github.com/LorchZachery/app-store-age-verification) · [App business review (legal review and launch checklist)](https://github.com/LorchZachery/app-business-review) · [Android developer verification (package name and signing key)](https://github.com/LorchZachery/android-developer-verification)

<sub>Made by Lorch Labs LLC · [lorchlabs.com](https://lorchlabs.com) · [admin@lorchlabs.com](mailto:admin@lorchlabs.com)</sub>
