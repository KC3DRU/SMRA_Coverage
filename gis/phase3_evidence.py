#!/usr/bin/env python3
"""The three crops that settle the Phase 3 argument, into print/preview/.

1. counts_dpi_before_after.png - the same Adams window painted at QGIS's default
   outputDpi (100) and at the shipped PRINT_OUTPUT_DPI (300), each magnified to the same
   paper size. This is the picture that shows what the DPI defect was: type, dots and
   strokes at one third of their declared size.
2. count_under_name.png - a 60 mm window off the shipped PDF at 300 dpi with a name and
   its number, to show the number BELOW the name (briefs/COUNT_LABELS.md rule 2). yOffset
   had the wrong sign for the whole of Phase 2 and this is the picture that says it is now
   right, at the size Rick signed off.
3. page1_dots_true_size.png - a 60 mm window of the membership dot field, to show the
   exact pin at its declared 2.6 mm rather than the 0.88 mm that shipped in Phase 1.

Writes into print/preview/ because that directory is tracked and /tmp is not: a citation
in STATUS_SHIP.md has to resolve for whoever picks this up next.
"""
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gis"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
PREVIEW = os.path.join(ROOT, "print", "preview")


def _label(strip, text):
    d = ImageDraw.Draw(strip)
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
    d.rectangle([0, 0, strip.width, 30], fill=(255, 255, 255))
    d.text((8, 2), text, font=f, fill=(0, 0, 0))
    return strip


_KEEP = []          # never let QgsProject die on return: unwinding its read-only GeoPackage
                    # providers from a function epilogue segfaults the process here


def dpi_pair():
    from qgis.core import QgsApplication, QgsProject, QgsRectangle
    app = QgsApplication([], False)
    app.initQgis()
    import wp5_print as P
    proj = QgsProject()
    proj.read(P.PROJECT)
    _KEEP.extend([proj, app])
    spec = [s for s in P.specs_iter() if s.get("cut") == "Adams"][0]
    ext = P.page_extent(proj, spec)
    out = []
    for dpi in (100, P.PRINT_OUTPUT_DPI):
        P.PRINT_OUTPUT_DPI = dpi          # _render_window reads this at call time
        img, _ = P.render_map_raster(proj, spec,
                                     "/tmp/dpi_pair_%d.png" % dpi, dpi=300, ext=ext)
        # the 100 dpi paint is one third the size on the same paper; magnify it so the eye
        # compares glyphs, not pixel counts
        img = img.resize((img.width * (300 // dpi), img.height * (300 // dpi)), Image.NEAREST)
        out.append(img.crop((0, 0, 1200, 900)))
    P.PRINT_OUTPUT_DPI = 300    # restore: nothing downstream in this process may inherit 100
    strip = Image.new("RGB", (1200, 930 * 2 + 12), (255, 255, 255))
    strip.paste(_label(out[0], "outputDpi 100 - what shipped through Phase 2 "
                              "(type, dots, strokes all ~1/3 of declared)"), (0, 0))
    strip.paste(_label(out[1], "outputDpi %d - shipped now, PRINT_OUTPUT_DPI"
                              % P.PRINT_OUTPUT_DPI), (0, 918))
    p = os.path.join(PREVIEW, "counts_dpi_before_after.png")
    strip.save(p)
    print("wrote %s" % p)
    sys.stdout.flush()
    return p


def _pdf_crop(page, mm_box, name, dpi=300):
    """mm_box = (x, y, w, h) in millimetres from the page's top-left corner."""
    stem = os.path.join("/tmp", "crop_%s" % name)
    if os.path.exists(stem + ".png"):
        os.remove(stem + ".png")
    subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page),
                    "-x", str(int(mm_box[0] / 25.4 * dpi)), "-y",
                    str(int(mm_box[1] / 25.4 * dpi)), "-W", str(int(mm_box[2] / 25.4 * dpi)),
                    "-H", str(int(mm_box[3] / 25.4 * dpi)),
                    os.path.join(ROOT, "print", "SMRA_membership_maps_2026.pdf"), stem],
                   check=True)
    # pdftoppm appends the page number to the stem and never takes an extension
    got = [f for f in os.listdir("/tmp") if f.startswith("crop_%s" % name) and f.endswith(".png")]
    assert len(got) == 1, got
    p = os.path.join(PREVIEW, name + ".png")
    Image.open(os.path.join("/tmp", got[0])).save(p)
    print("wrote %s" % p)
    return p


def paper_crops():
    import json
    import wp5_print as P
    side = P.sidecar_records(P.LABELS_JSON)   # header-aware, see wp5_print.sidecar_records
    spec = [s for s in P.specs_iter() if s.get("cut") == "Cumberland"][0]
    rec = side[str(spec["no"])]
    names = {l["fid"]: l for l in rec["labels"] if l["layer"] == "name"}
    x0, y0, x1, y1 = [int(v) for v in P._frame_box(P.MAP_FRAME if spec["legend"]
                                                   else P.MAP_FRAME_FULL, 300)]
    ex0, ey0, ex1, ey1 = rec["extent"]
    sx = (x1 - x0) / (ex1 - ex0)          # px per map unit; the labelRects are map units
    sy = (y1 - y0) / (ey1 - ey0)
    assert abs(sx - sy) / sx < 0.02, "page %d is anisotropic" % spec["no"]

    def paper_mm(l):
        """Rect centre -> millimetres from the top-left of the printed sheet."""
        cx = (l["rect"][0] + l["rect"][2]) / 2.0
        cy = (l["rect"][1] + l["rect"][3]) / 2.0
        return ((x0 + (cx - ex0) * sx) / 300.0 * 25.4,
                (y0 + (ey1 - cy) * sy) / 300.0 * 25.4)

    best = None
    for l in rec["labels"]:
        if l["layer"] != "count" or l["fid"] not in names:
            continue
        px, py = paper_mm(l)
        if len(l["text"]) == 2 and 70 < px < 240 and 70 < py < 210:      # a two-digit count, clear of the legend
            best = (px, py)
            break
    assert best, "no suitable name+count pair on the Cumberland page"
    _pdf_crop(spec["no"], (best[0] - 30, best[1] - 20, 60, 40), "count_under_name")
    _pdf_crop(1, (120, 120, 60, 40), "page1_dots_true_size")


if __name__ == "__main__":
    dpi_pair()
    paper_crops()
    sys.stdout.flush()
    os._exit(0)
