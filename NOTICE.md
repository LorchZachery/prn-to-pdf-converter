# Notices

The scripts in `skills/prn-to-pdf-converter/scripts/` are Python code by Lorch Labs LLC, under the MIT license.

- **Fonts.** The files `prnkit-*.ttf` in `scripts/fonts/` are subsets of [Liberation Fonts](https://github.com/liberationfonts/liberation-fonts) 2.1.5,
  renamed as their license asks. Digitized data copyright (c) 2010 Google Corporation; copyright (c) 2012 Red Hat, Inc. They are under the
  SIL Open Font License 1.1, not MIT: see `scripts/fonts/OFL.txt`. PDF and SVG files made with them can be used freely.
- **Format facts** come from HP's published PCL 5, PCL XL and HP-GL/2 reference manuals and Epson's ESC/P reference. During development the pages
  were compared with those drawn by GhostPCL (Artifex, AGPL). None of its code is used or included here.
- **Test files** in `tests/fixtures/` are written by `tests/make_fixtures.py`.
- **Ghostscript** (Artifex, AGPL) is not included. If it is already on the computer, PostScript jobs are handed to it as a separate program.

HP, LaserJet, DeskJet, DesignJet, PCL, HP-GL, Epson, ESC/P, PostScript, Zebra, Canon, Samsung and other names are trademarks of their owners, used
only to say which files this tool works with. This project is not affiliated with or endorsed by any of them.
