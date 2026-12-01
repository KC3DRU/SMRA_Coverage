#!/usr/bin/env python3
"""Is this PNG showing anything, or is it a rectangle with a caption?

Three artifacts in this project have reported confidence while measuring or displaying nothing:
a red-dot probe whose mask was tuned for a retired dot, a marker census built from a tolerance
box that grey satisfies, and a comparison sheet whose two panels were flat 231-grey because the
window centre was in degrees and its size in metres - the coast off (0, 0), which has OSM tiles
and therefore even satisfied the "we did ask for tiles" gate. Requests are not content.

Two measurements, both cheap:

  counts    - pixels whose channel spread (max-min) exceeds CHROMA_MIN, and pixels whose mean
              luminance is below DARK_MAX. Colour proves basemap or shading; dark proves lines
              and type. A page of nothing has neither.
  coverage  - the fraction of a coarse grid whose cells hold any qualifying ink at all. This is
              the part that a caption cannot fake: a blank panel with two lines of text under it
              has plenty of dark pixels but they sit in one or two rows of cells, while a real
              map paints almost every cell on the sheet.

    python3 tools/blank_check.py print/preview/one_line_vs_stacked.png ...
"""
import sys

import numpy as np
from PIL import Image

CHROMA_MIN = 40      # channel spread; the same threshold the lead measured the sheet with
DARK_MAX = 120       # mean luminance below this is a line, a border, or type
GRID = 24            # cells per axis for the spread measurement
CELL_MIN_PX = 30     # ink pixels in a cell before that cell counts as painted

# What a real map page looks like, measured on the shipped county page at 150 dpi: chroma 340k,
# dark 240k, coverage 0.93. What the bad sheet looked like: chroma 0, dark 37k, coverage 0.04.
#
# Calibrated against the 91 proof images that shipped markdown files actually cite, because a
# nearly-empty page is sometimes the correct proof: `county_labels_3_100k_Adams.png` is 2.16 Mpx
# with 538 dark pixels and no colour, and its claim is "exactly one label per county", so it must
# pass. The two rules below are the only signatures that separate "nothing was painted" from
# "there was almost nothing to paint" across that whole corpus.
NOTHING_CHROMA = 200       # fewer than this and fewer than NOTHING_DARK dark pixels: no ink
NOTHING_DARK = 200
BAND_DARK = 5000           # lots of ink ...
BAND_COVERAGE = 0.05       # ... all of it in narrow bands, on a page with no colour at all
BAND_MIN_PX = 1_000_000    # ... only judged on page-sized images


def counts(arr):
    """(chromatic pixels, dark pixels) of an RGB numpy array."""
    mx, mn = arr.max(2), arr.min(2)
    return int(((mx - mn) > CHROMA_MIN).sum()), int((arr.mean(2) < DARK_MAX).sum())


def coverage(arr, grid=GRID):
    """Fraction of grid cells holding at least CELL_MIN_PX qualifying pixels."""
    h, w = arr.shape[:2]
    ink = (arr.max(2) - arr.min(2) > CHROMA_MIN) | (arr.mean(2) < DARK_MAX)
    gh, gw = max(1, h // grid), max(1, w // grid)
    cropped = ink[: gh * grid, : gw * grid].reshape(gh, grid, gw, grid)
    per_cell = cropped.sum((1, 3))
    return float((per_cell >= CELL_MIN_PX).mean())


def _arr(x):
    """A path or an in-memory PIL image - a producer must be able to gate what it is holding."""
    im = x if hasattr(x, "convert") else Image.open(x)
    return np.asarray(im.convert("RGB")).astype(np.int16)


def verdict(path):
    a = _arr(path)
    chroma, dark = counts(a)
    cov = coverage(a)
    px = a.shape[0] * a.shape[1]
    why = []
    if chroma < NOTHING_CHROMA and dark < NOTHING_DARK:
        why.append("no ink at all (chroma %d, dark %d)" % (chroma, dark))
    if px >= BAND_MIN_PX and chroma < NOTHING_CHROMA and dark >= BAND_DARK \
            and cov < BAND_COVERAGE:
        why.append("%.1f Mpx with no colour anywhere and all %.0fk dark pixels confined to "
                   "%.0f%% of the sheet - captions and a border on an empty panel"
                   % (px / 1e6, dark / 1000, 100 * cov))
    return dict(ok=not why, chroma=chroma, dark=dark, coverage=round(cov, 3), px=px,
                why="; ".join(why))


def assert_panel(name, arr, min_chroma=20000, min_dark=5000):
    """The map-panel gate, absolute numbers: a printed map window is mostly colour and lines.

    Used by anything that pastes a render under a caption and calls it evidence. It raises, it
    does not warn; the failure it exists to catch is a file that saves cleanly and shows nothing.
    """
    chroma, dark = counts(arr)
    cov = coverage(arr)
    assert chroma > min_chroma and dark > min_dark, (
        "%s is not a map: chromatic pixels %d (need > %d), dark pixels %d (need > %d), "
        "coverage %.2f. Refusing to write it." % (name, chroma, min_chroma, dark, min_dark, cov))
    return chroma, dark, cov


def main(argv):
    bad = 0
    for p in argv:
        v = verdict(p)
        print("%-58s %s  chroma %8d  dark %8d  coverage %.3f%s" % (
            p, "OK  " if v["ok"] else "BLANK", v["chroma"], v["dark"], v["coverage"],
            "" if v["ok"] else "\n         " + v["why"]))
        bad += 0 if v["ok"] else 1
    print("%d file(s), %d blank" % (len(argv), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
