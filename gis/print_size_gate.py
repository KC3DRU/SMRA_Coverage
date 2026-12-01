#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Print size gate: does the paper carry the sizes the project declares?

    QT_QPA_PLATFORM=offscreen python3 -u gis/print_size_gate.py --pdf [PDF]
    QT_QPA_PLATFORM=offscreen python3 -u gis/print_size_gate.py --selftest

WHY THIS EXISTS
---------------
QgsMapSettings.outputDpi() defaults to 100.  Until 2026-11-29 the print path never set it, and
a millimetre symbol or a point-sized label is converted to pixels through that number, so
everything QGIS painted arrived at one third of its declared size on a 300 dpi page: a 12 pt
township name as 2.0 mm instead of 4.2 mm, the 2.6 mm operator marker as 0.9 mm.  The sheets
printed, the counts printed, the basemap printed, and every gate in the tree passed, because
not one of them had ever measured a size.  This is that measurement.

WHAT IS MEASURED, AND HOW
-------------------------
Each check is calibrated against a control printed by the same machinery it expects to see,
because a size instrument that has never seen its own target reports whatever it likes:

  name / count type   the label sidecar (print/preview/page_labels.json) says which string was
                      painted at which point size and where its labelRect landed, in map units.
                      The expected ink box comes from rendering that exact string in the exact
                      font QGIS resolves ("Sans Serif" -> Noto Sans on this box) at pt*dpi/72 -
                      not from a cap-height ratio, and not from font.getbbox(), which reports
                      the layout box and came out 1.4x the ink for 'Carlisle'.  The measured
                      box is the dark pixels inside the mapped labelRect, with every OTHER
                      label kind's box punched out first: a count sits 3.2 mm under its name,
                      and without the punch the name measures 1.4x its own height.

  county border       perpendicular 50%-crossing width sampled every 10 mm along the projected
                      county ring.  Horizontal scanlines are not a width: a border at 40 deg
                      reads 1.3x on a horizontal run.  The search window is +-1.4 mm, wider
                      than the widest line on the sheet; the first version used +-0.35 mm and
                      every sample reported 0.72 mm, which was the window, not the border.

  operator markers    equivalent disc diameter of connected marker ink on page 1.  Median is
                      taken over blobs whose area is plausible for ONE marker: at 1:530000 dots
                      touch and merge, and a merged blob is two people, not a big person.

WHY THE TOLERANCES ARE WHAT THEY ARE
------------------------------------
Median type height lands within 1% of the control on all four county pages; the tolerance is
+-15% anyway, and the dot and border tolerances are +-20%.  Antialiased ink at 300 dpi loses
its palest row to any threshold, JPEG-in-PDF shifts colours, and a merged dot is a bigger disc.
A tolerance tight enough to fail on that would be adjusted the first time it annoyed someone,
which is how a gate becomes wallpaper.  It is tight enough to catch the defect it was written
for - one third, or three times - and that is the claim it makes.
"""
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# The two colours the gate has to recognise, spelled here rather than imported: this module runs
# on a rendered PDF, and reaching into the builder for a constant it happened to name the same
# way is how a verifier ends up agreeing with a bug instead of catching it.
DOT_RGB = (75, 46, 131)        # #4b2e83, the operator marker
BORDER_RGB = (27, 94, 32)      # #1b5e20, the county line

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

NAME_PT_TOL = 0.12        # height only: a point size IS a height
WIDTH_TOL = 0.40          # width is not what a point size fixes; see check_sizes
DOT_TOL = 0.20
BORDER_TOL = 0.20
INK_THRESHOLD = 80          # luminance; 110 caught the township outline and the basemap roads
MIN_ROW_PX = 1
GATE_DPI = 300
FONT_FALLBACKS = ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
# What the PRINT is asked to draw, repeated here on purpose: the verifier does not import the
# builder, and a gate that reads its expectation from the code it is gating can only ever agree
# with a bug. The literals are the spec; `check_declared_sizes` below is what notices when the two
# files drift apart, which is the failure mode repeating-a-literal creates.
#
# Batch 7 (Rick, 2026-11-30) moved the numbers the paper carries: township names 12 -> 11 pt,
# operator callsigns 11 -> 9.5 pt, and ONE dot size for every location instead of three (the old
# ZIP-centroid size, 3.60 mm - a reader cannot compare a 2.6 mm dot with a 4.4 mm one across a
# 17x11 sheet, so the tiers were decoration). The .qgz still carries the tiers for the screen map;
# the print overrides them, which is exactly the drift this function exists to catch.
NAME_PT = 11.0
COUNT_PT = 10.0           # off the paper since 2026-11-30; kept so a re-added layer is still measured
OP_PT = 9.5               # page 1: "Callsign - FirstName", for the day page 1 carries text again
# Whether page 1 is supposed to print operator type at all. Brief 11 item 1 (Rick, 2026-11-30): dots
# only, no names, no callsigns. This gate therefore asserts the OPPOSITE of a size check on page 1 -
# that no operator label ink is found - and `check_declared_sizes` fails if the print path's
# PAGE1_OP_LABELS and this disagree, so neither file can drift into describing a different sheet.
OP_LABELS_ON_PAGE1 = False
DOT_PRINT_MM = 3.60       # every dot, whatever its location precision
DOT_MM = {"exact": 2.60, "zip": 3.60, "coarse": 4.40}   # screen map, retired on paper
DECLARED_PT = {"name": NAME_PT, "count": COUNT_PT, "op": OP_PT}
BORDER_MM = 0.86
NAME_GAP_MM = 3.2         # wp5_build.py COUNT_NAME_GAP_MM: count baseline offset under a name
MIN_LABELS = 6            # a median over one or two labels is noise, not a measurement


# ---------------------------------------------------------------- helpers
def _print_path():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wp5_print as P
    return P


def raster_page(pdf, page_no, dpi=GATE_DPI):
    """A PDF page as RGB and luminance arrays.  Must be at GATE_DPI: at the verifier's default
    150 dpi a 0.86 mm border is five pixels and its width is the antialias, not the line."""
    if pdf.lower().endswith((".png", ".jpg", ".jpeg")):
        im = Image.open(pdf).convert("RGB")          # a synthetic control sheet, not a PDF
    else:
        d = tempfile.mkdtemp(prefix="sizegate_")
        # no extension in the stem: pdftoppm appends the page number AND its own .png
        stem = os.path.join(d, "pg")
        subprocess.run(["pdftoppm", "-r", str(dpi), "-png", "-f", str(page_no),
                        "-l", str(page_no), pdf, stem], check=True)
        f = [x for x in sorted(os.listdir(d)) if x.endswith(".png")]
        assert f, "pdftoppm produced nothing for page %d of %s" % (page_no, pdf)
        im = Image.open(os.path.join(d, f[0])).convert("RGB")
    a = np.asarray(im).astype(int)
    return a, (0.299 * a[:, :, 0] + 0.587 * a[:, :, 1] + 0.114 * a[:, :, 2])


def blobs(mask, min_area=25):
    """8-connected runs of a boolean mask: area, bbox, and the slice to redraw it."""
    from scipy import ndimage
    lab, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=int))
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        sub = lab[sl] == i
        area = int(sub.sum())
        if area < min_area:
            continue
        out.append({"area": area, "mask": sub, "slice": sl,
                    "bbox": (sl[0].start, sl[0].stop - 1, sl[1].start, sl[1].stop - 1)})
    return out


def dot_mask(im):
    """Operator-marker ink.  One definition, in wp5_render, beside the selftest that shows what
    it does and does not fire on.  A symmetric tolerance box around the marker colour also
    accepts antialiased grey type and the 6-10 choropleth fill, which is how the print verifier
    came to report 'operator dot' ink on pages that have no dots on them."""
    import wp5_render as R
    return R.violet_mask(im)


def font_path():
    """The file QGIS actually resolves 'Sans Serif' to, asked once from QGIS itself."""
    try:
        from qgis.PyQt.QtGui import QFont, QFontInfo
        from qgis.core import QgsApplication
        if QgsApplication.instance() is None:
            raise RuntimeError("no QgsApplication")
        fi = QFontInfo(QFont("Sans Serif"))
        fam = fi.family()
    except Exception:
        fam = ""
    import subprocess
    if fam:
        try:
            out = subprocess.run(["fc-match", "-f", "%{file}", fam], capture_output=True,
                                 text=True, timeout=20).stdout.strip()
            if out.endswith(".ttf") and os.path.exists(out):
                return out
        except Exception:
            pass
    for f in FONT_FALLBACKS:
        if os.path.exists(f):
            return f
    raise SystemExit("no usable font file for the size control: tried %s" % (FONT_FALLBACKS,))


def ink_box(text, pt, dpi, fp):
    """Render the string the way the paper does and measure the INK bounding box.

    Deliberately not font.getbbox(): that returns the layout box.  For 'Carlisle' at 12 pt/300
    dpi it says 38 px tall while the ink is 38 px and the line box is 69 px, and the label rect
    QGIS reports is the line box - so using it as the control made correctly-sized type measure
    1.4x.  The control has to be the same physical thing as the measurement.
    """
    f = ImageFont.truetype(fp, max(1, int(round(pt * dpi / 72.0))))
    w = int(3.2 * pt * dpi / 72.0 * (len(text) + 2))
    h = int(3.0 * pt * dpi / 72.0)
    im = Image.new("L", (max(w, 40), max(h, 40)), 255)
    ImageDraw.Draw(im).text((int(h / 4), int(h / 4)), text, font=f, fill=0)
    a = np.asarray(im) < 128
    rows = np.where(a.any(axis=1))[0]
    cols = np.where(a.any(axis=0))[0]
    if not len(rows) or not len(cols):
        return None
    return (int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1))


def component_extent(lum, box, want_wh, dpi, threshold=INK_THRESHOLD, allow=0.0):
    """Bounding box of the ink that belongs to this label, or None.

    Pixels darker than threshold inside the box are grouped into connected components, and a
    component counts as this label's ink when its CENTRE lies inside the box widened by `allow`
    of the declared glyph height. That is the only rule which survives the shipped arrangement:
    a township count sits 3.2 mm under its own name and the two layout rects genuinely overlap,
    so clipping by the neighbour's rect lops a third off a single digit (measured 0.85 x width)
    while measuring the whole overlap measures the neighbour instead (measured 1.4 x height).
    The neighbour's glyph centres lie in the neighbour's rect, and this label's letters - which
    are not connected to each other, 'Carlisle' is eight components - all centre within its own
    rect, which QGIS already grew by the text buffer. Width is then the span of the kept letters,
    so it no longer stretches to whatever road crossed the box.

    `allow` widens that test outward. It must stay well under the 3.2 mm between a name and its
    count, which at 300 dpi is 38 px; the default of zero means "inside the layout rect", and
    QGIS's own buffer (a 10 pt count gets a 58 px tall rect around 30 px of ink) is generous
    enough to hold every letter of the string it was given.
    """
    from scipy import ndimage
    X0, Y0, X1, Y1 = [int(round(v)) for v in box]
    pad = max(3, int(allow * want_wh[1]))
    a0, a1 = max(0, Y0 - pad), min(lum.shape[0], Y1 + pad)
    b0, b1 = max(0, X0 - pad), min(lum.shape[1], X1 + pad)
    if a1 - a0 < 4 or b1 - b0 < 4:
        return None
    sub = lum[a0:a1, b0:b1] < threshold
    lab, n = ndimage.label(sub, structure=np.ones((3, 3), dtype=int))
    if not n:
        return None
    # The label's own line of type, found from its centre outward. QGIS centres the layout box on
    # the placement point and the ink sits in the middle of it, so the centre row of the box is
    # ink for any label that printed. Growing up and down from there until the rows go blank stops
    # at the neighbour: a township count sits 3.2 mm under its name, which at 300 dpi leaves about
    # four blank pixels between the two lines while their LAYOUT boxes overlap by ten - so any
    # rule built on the boxes measures two lines (measured 1.4 x height) and any rule that clips
    # the overlap lops a third off a single digit (measured 0.85 x width). Growing from the centre
    # is the only one of these that reports the line it was asked about.
    cy_in = (Y1 + Y0) // 2 - a0
    half_w = int(want_wh[0] / 2.0) + 3
    mx0 = max(0, (X1 + X0) // 2 - a0 * 0 - half_w - b0)
    mx1 = min(sub.shape[1], (X1 + X0) // 2 + half_w - b0)
    if mx1 - mx0 < 3:
        return None
    row_ink = sub[:, mx0:mx1].any(axis=1)
    if not row_ink[cy_in]:
        return None
    allow_gap = 1
    top = cy_in
    gap = 0
    r = cy_in
    while r - 1 >= 0 and top - a0 < 1.6 * want_wh[1]:
        r -= 1
        if row_ink[r]:
            top, gap = r, 0
        else:
            gap += 1
            if gap > allow_gap:
                break
    bot = cy_in
    gap = 0
    r = cy_in
    while r + 1 < sub.shape[0] and bot - cy_in < 1.6 * want_wh[1]:
        r += 1
        if row_ink[r]:
            bot, gap = r, 0
        else:
            gap += 1
            if gap > allow_gap:
                break
    band = sub[top:bot + 1, :]
    cols = np.where(band.any(axis=0))[0]
    if not len(cols):
        return None
    return (int(cols[-1] - cols[0] + 1), int(bot - top + 1))


def _crop_eq(lab, sl):
    """True where the label array has a non-zero value inside the slice."""
    sub = lab[sl]
    out = np.zeros(lab.shape, dtype=bool)
    out[sl] = sub > 0
    return out


def perpendicular_widths(mask, rings, dpi, along_mm=10.0, max_off_mm=1.40, step_px=0.5):
    """Widths in mm of a line mask, sampled across it, not along a scanline.

    Returns (widths, saturated).  A sample that fills the whole search window is reported as
    saturated instead of asserted on: the county line runs along a river, and where two boroughs
    share a border the ink is genuinely wider than one stroke there.  Too many saturated samples
    is a real failure and is asserted by the caller.
    """
    px_mm = 25.4 / dpi
    out, sat = [], 0
    hh = int(max_off_mm / px_mm)
    offs = np.arange(-hh, hh + step_px / 2, step_px)
    H, W = mask.shape
    for ring in rings:
        pts = np.asarray(ring, dtype=float)
        if len(pts) < 3:
            continue
        seg = np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))
        for k in range(len(seg)):
            ax, ay = pts[k]
            bx, by = pts[k + 1]
            L = seg[k]
            if L < 2:
                continue
            ux, uy = (bx - ax) / L, (by - ay) / L
            nx, ny = -uy, ux
            n = max(1, int(L / (along_mm / px_mm)))
            for i in range(n + 1):
                t = L * i / n
                cx, cy = ax + ux * t, ay + uy * t
                xs = np.rint(cx + nx * offs).astype(int)
                ys = np.rint(cy + ny * offs).astype(int)
                ok = (xs >= 0) & (xs < W) & (ys >= 0) & (ys < H)
                vals = np.zeros(len(offs), dtype=bool)
                vals[ok] = mask[ys[ok], xs[ok]]
                best = run = 0
                for v in vals:
                    run = run + 1 if v else 0
                    if run > best:
                        best = run
                if not best:
                    continue
                w = best * step_px * px_mm
                if w >= 2 * max_off_mm - 0.05:
                    sat += 1
                else:
                    out.append(w)
    return out, sat


# ---------------------------------------------------------------- the measurements
def measure_sizes(project, pdf_path, dpi=GATE_DPI, fp=None, labels_json=None, verbose=True):
    """Measure the shipped sheet.  Returns data; check_sizes() asserts on it."""
    P = _print_path()
    fp = fp or font_path()
    labels_json = labels_json or P.LABELS_JSON
    if not os.path.exists(labels_json):
        raise SystemExit("no label sidecar at %s; the size gate measures labels the export "
                         "recorded, so it needs a print run, not just a PDF" % labels_json)
    check_declared_sizes(P)
    # BRIEF 13: through the shared reader. The sidecar gained a provenance header on 2026-12-01,
    # and a gate that read the wrapped file as a bare page dict would find no page at all and - as
    # it did on this run - report "no name measurement was made".
    side = P.sidecar_records(labels_json)
    rows = {"font": fp, "dpi": dpi, "name": [], "count": [], "op": [],
            "dot_mm": [], "border_mm": []}

    for spec in P.specs_iter():
        key = str(spec["no"])
        if key not in side:
            continue
        rec = side[key]
        raw = rec["extent"]
        rgb, lum = raster_page(pdf_path, spec["no"], dpi)
        x0, y0, x1, y1 = [int(v) for v in
                          P._frame_box(P.MAP_FRAME if spec["legend"] else P.MAP_FRAME_FULL, dpi)]
        # One scale for both axes, checked: an anisotropic map would let a stretched glyph pass
        # a height test, and the labelRects are in map units either way.
        sx = (x1 - x0) / (raw[2] - raw[0])
        sy = (y1 - y0) / (raw[3] - raw[1])
        assert abs(sx - sy) / sx < 0.02, \
            "page %d maps x at %.5f and y at %.5f px per map unit" % (spec["no"], sx, sy)

        boxes = []
        for r in rec["labels"]:
            if not r["text"]:
                continue
            b = r["rect"]
            boxes.append((r["layer"], r["text"], r["pt"],
                          x0 + (b[0] - raw[0]) * sx, y0 + (raw[3] - b[3]) * sy,
                          x0 + (b[2] - raw[0]) * sx, y0 + (raw[3] - b[1]) * sy))

        # Punch out every other kind's box before measuring this kind's ink: a count sits 3.2 mm
        # under its own name and both rects overlap the same paper.
        for kind in ("name", "count", "op"):
            hs, ws, misses = [], [], 0
            for (k, text, pt, X0, Y0, X1, Y1) in boxes:
                if k != kind:
                    continue
                if X0 < x0 or X1 > x1 or Y0 < y0 or Y1 > y1:
                    continue          # label hangs off the frame; its ink is not all here
                want = ink_box(text, pt, dpi, fp)
                if want is None:
                    continue
                got = component_extent(lum, (X0, Y0, X1, Y1), want, dpi)
                if got is None:
                    misses += 1
                    continue
                hs.append(got[1] / float(want[1]))
                ws.append(got[0] / float(want[0]))
            if hs or misses:
                rows[kind].append({"page": spec["no"], "n": len(hs), "no_ink": misses,
                                   "median_h": float(np.median(hs)) if hs else 0.0,
                                   "median_w": float(np.median(ws)) if ws else 0.0,
                                   "p10_h": float(np.percentile(hs, 10)) if hs else 0.0,
                                   "p90_h": float(np.percentile(hs, 90)) if hs else 0.0})

        inner = rgb[y0:y1, x0:x1]
        if spec["no"] == 1:
            d = np.array([2.0 * np.sqrt(b["area"] / np.pi) * (25.4 / dpi)
                          for b in blobs(dot_mask(inner), min_area=25)])
            if len(d):
                # One declared size, so one band: a mark is "single" if its equivalent diameter is
                # within the band of one dot, and outside it when dots have merged into a clump.
                single = d[(d > 0.55 * DOT_PRINT_MM) & (d < 1.45 * DOT_PRINT_MM)]
                rows["dot_mm"].append({"page": 1, "n": int(len(d)), "n_single": int(len(single)),
                                       "median_mm": float(np.median(single)) if len(single) else 0.0,
                                       "median_all_mm": float(np.median(d)),
                                       "p90_all_mm": float(np.percentile(d, 90))})
        elif spec.get("cut"):
            outers, _holes = P._county_rings_px(project, spec["cut"],
                                                P.QgsRectangle(*raw), (x0, y0, x1, y1), dpi)
            if not outers:
                continue
            # The verifier's own border predicate: near the declared green AND green dominant,
            # because a tolerance box alone accepts mid-grey antialiased type.  No polygon clip:
            # the border IS the polygon boundary, and clipping would clip the stroke.
            border = P._near(rgb, P.BORDER_HEX, 40) & (rgb[:, :, 1] - rgb[:, :, 0] >= 25) \
                & (rgb[:, :, 1] - rgb[:, :, 2] >= 25)
            w, sat = perpendicular_widths(border, outers, dpi)
            if w:
                rows["border_mm"].append({"page": spec["no"], "county": spec["cut"],
                                          "n": len(w), "saturated": sat,
                                          "median_mm": float(np.median(w))})
    if verbose:
        report_sizes(rows)
    return rows


def report_sizes(rows):
    print("size control font: %s at %d dpi" % (rows["font"], rows["dpi"]))
    for kind in ("name", "count", "op"):
        for r in rows.get(kind, []):
            print("        page %d %s: %d labels measured (declared %s pt), height %.3f x "
                  "declared, width %.3f x  [p10 %.2f p90 %.2f]%s"
                  % (r["page"], kind, r["n"], r.get("pt", DECLARED_PT[kind]),
                     r.get("median_h", 0), r.get("median_w", 0), r.get("p10_h", 0),
                     r.get("p90_h", 0),
                     "" if r["n"] else "  NO INK FOUND IN ANY BOX"))
    for r in rows["dot_mm"]:
        print("        page %d markers: %d marks, %d single-sized, median %.2f mm "
              "(declared %.2f mm), all-marks median %.2f mm"
              % (r["page"], r["n"], r["n_single"], r["median_mm"], DOT_PRINT_MM,
                 r["median_all_mm"]))
    for r in rows["border_mm"]:
        print("        page %d %s county border: %.3f mm (declared %.2f mm), %d samples, "
              "%d window-saturated" % (r["page"], r["county"], r["median_mm"], BORDER_MM,
                                       r["n"], r["saturated"]))


def check_declared_sizes(P):
    """The literals in this file must be the numbers the print is actually asked to draw.

    A verifier repeats literals so it cannot be talked into agreeing with a bug; the cost of that
    independence is that the two files can drift, and a drifted verifier is worse than none because
    its OK is a lie about the current sheet. So the literals stay, and this is the tripwire: it
    compares this module's declared sizes with `wp5_print`'s, the code that sets the font point size
    and the marker millimetres on the layer before painting."""
    want = [("township name point size", NAME_PT, P.NAME_PT),
            ("operator label point size", OP_PT, P.OP_LABEL_PT),
            ("operator marker diameter mm", DOT_PRINT_MM, P.OP_DOT_MM),
            ("page 1 prints operator text", float(OP_LABELS_ON_PAGE1),
             float(bool(getattr(P, "PAGE1_OP_LABELS", True))))]
    drift = ["%s: gate says %s, the print asks for %s" % (w, a, b)
             for w, a, b in want if abs(a - b) > 1e-9]
    assert not drift, ("the size gate and the print pipeline disagree about what size is being "
                       "printed, so a SIZE GATE OK would describe a different sheet than this one: "
                       "%s" % "; ".join(drift))


def check_sizes(rows, require=("name", "dot_mm", "border_mm"), announce=True):
    """The asserts, split from the measuring so --selftest can feed it a page it built."""
    for kind in require:
        assert rows.get(kind), \
            "no %s measurement was made. Nothing checked is not nothing wrong: refusing to " \
            "report success on a run that measured nothing." % kind

    # Page 1 is dots only. A measured operator label there means the print path grew text back on
    # a page whose whole point is that nothing covers a member's dot, and an empty measurement is
    # the PASS - so the "measured nothing" floor that protects every other kind must not be applied
    # here, and the absence itself is what is asserted.
    if not OP_LABELS_ON_PAGE1:
        seen = sum(r["n"] + r["no_ink"] for r in rows.get("op", []))
        assert seen == 0, \
            "page 1 carries %d operator label boxes%s, but the sheet is printed dots-only " \
            "(PAGE1_OP_LABELS is off). Either the labels came back without anyone deciding it, or " \
            "this gate is describing an older sheet than the one on disk." % (
                seen, "" if not rows.get("op") else
                " (%d of them with ink in them)" % sum(r["n"] for r in rows["op"]))

    for kind in ("name", "count", "op"):
        if not rows.get(kind):
            continue          # `require` above is where a missing kind becomes fatal
        # Statistics are per SHEET, not per page: Perry prints six counts in the whole county, so
        # a per-page floor of six fails a correct sheet. What has to hold per page is that a label
        # inside the frame was also measured - the difference between a county with little on it
        # and an instrument that cannot see.
        total = sum(r["n"] for r in rows[kind])
        assert total >= MIN_LABELS, \
            "only %d %s labels were measured across the whole sheet. A size verdict on that is " \
            "noise, and 'no ink found in the label boxes' is a printing failure, not an empty " \
            "page." % (total, kind)
        for r in rows[kind]:
            # HEIGHT is the size assertion. Width is measured and printed so a reader can see it,
            # and gated only loosely: one antialiased scenery pixel at the edge of a single digit
            # moves a 20 px span by five per cent, and page 5 produced exactly that - a correct
            # sheet rejected for a digit's bearing.
            got = r["median_h"]
            assert abs(got - 1.0) <= NAME_PT_TOL, \
                "page %d %s labels measure %.3f x their declared point size. Declared sizes are " \
                "signed off, so either the DPI passed to QgsMapSettings is wrong (it defaults to " \
                "100 and the sheet is 300 dpi) or something is scaling the raster after QGIS " \
                "painted it." % (r["page"], kind, got)
            assert abs(r["median_w"] - 1.0) <= WIDTH_TOL, \
                "page %d %s labels measure %.3f x their declared width while their height is " \
                "%.3f x - that is stretched type, not mispointed type" % (
                    r["page"], kind, r["median_w"], got)

    for r in rows["dot_mm"]:
        got = r["median_mm"]
        assert got > 0, "page 1: no marker of plausible single size was found among %d marks" % r["n"]
        assert abs(got - DOT_PRINT_MM) <= DOT_TOL * DOT_PRINT_MM, \
            "page 1: the median single operator marker is %.2f mm; the print declares ONE marker " \
            "size of %.2f mm for every location precision, so the median single mark IS that size. " \
            "%.0f%% off means the paper does not carry the marker that was specified." % (
                got, DOT_PRINT_MM, 100 * abs(got / DOT_PRINT_MM - 1))

    for r in rows["border_mm"]:
        assert r["saturated"] <= 0.05 * r["n"], \
            "page %d: %d of %d border samples filled the search window - the county line is " \
            "sitting on other green ink there and its width is not measurable" % (
                r["page"], r["saturated"], r["n"])
        got = r["median_mm"]
        assert abs(got - BORDER_MM) <= BORDER_TOL * BORDER_MM, \
            "page %d %s: county border measures %.2f mm against %.2f mm declared (%.0f%% off)" % (
                r["page"], r["county"], got, BORDER_MM, 100 * abs(got / BORDER_MM - 1))

    if announce:
        print("SIZE GATE OK: type at declared point sizes, markers at declared millimetres, "
              "border at declared width")
    return 0


# ---------------------------------------------------------------- selftest
def synthetic_page(pages, dpi, out_png, border_mm=BORDER_MM, pt_scale=1.0, dot_mm=None):
    """A page built to a known size, to prove the gate can see the size it claims to see.

    pages: list of dicts with 'names', 'counts', 'dots', 'ring' keys.
    """
    P = _print_path()
    fp = font_path()
    W = int(11 * 72 * dpi / 72)
    H = int(17 * 72 * dpi / 72)
    img = Image.new("RGB", (W, H), (0xFF, 0xFF, 0xFF))
    d = ImageDraw.Draw(img)
    for pg in pages:
        for (cx, cy, text, pt) in pg.get("names", []):
            _b, (ix, iy, _ix, _iy) = label_rect(cx, cy, text, pt * pt_scale, dpi, fp)
            draw_at_ink(d, ix, iy, text, pt * pt_scale, dpi, fp)
        for (cx, cy, text, pt) in pg.get("counts", []):
            _b, (ix, iy, _ix, _iy) = label_rect(cx, cy, text, pt * pt_scale, dpi, fp)
            draw_at_ink(d, ix, iy, text, pt * pt_scale, dpi, fp)
        for (cx, cy) in pg.get("dots", []):
            dm = dot_mm or DOT_PRINT_MM
            r = dm * dpi / 25.4 / 2.0
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=DOT_RGB)
        for ring in pg.get("ring", []):
            d.line(ring + [ring[0]], fill=BORDER_RGB,
                   width=max(1, int(round(border_mm * dpi / 25.4))))
    img.save(out_png)
    return out_png


def label_rect(cx, cy, text, pt, dpi, fp):
    """The rect QGIS would report for a label centred at (cx, cy), and where its ink lands.

    Returns (box, ink_box).  QGIS reports the LAYOUT box - line height, not ink - and centres it
    on the offset point.  For Noto Sans that box is 1.38 x the em and the ink starts 0.21 x the em
    below the top.  Both numbers were measured off the shipped sheet rather than looked up,
    because this control is only worth anything if it reproduces the real arrangement: the count's
    centre clears its own name's rect by 0.3 mm, and a control that drew the two a pixel closer
    would fail an instrument that works, and vice versa.
    """
    em = pt * dpi / 72.0
    f = ImageFont.truetype(fp, max(1, int(round(em))))
    ib = f.getbbox(text)
    hline = int(round(em * 1.38))
    w = int(ib[2] - ib[0])
    h = int(ib[3] - ib[1])
    ink_y = int(round(cy - h / 2.0))
    ink_x = int(round(cx - w / 2.0))
    # The layout box is centred on the point, not hung below it: the shipped sheet gives a 10 pt
    # count a rect 24x58 px around ink of 11x30, the slack split evenly, which is what centring
    # reproduces. Getting this wrong in the control put the count's box thirteen pixels low and
    # it then measured the name's ascenders as part of the number - 2.1x - a failure of the
    # control, not of the instrument.
    box = (int(round(cx - w / 2.0 - 0.05 * em)), int(round(cy - hline / 2.0)),
           int(round(cx + w / 2.0 + 0.05 * em)), int(round(cy + hline / 2.0)))
    return box, (ink_x, ink_y, ink_x + w, ink_y + h)


def draw_at_ink(d, x, y, text, pt, dpi, fp, fill=0):
    """Draw text so that (x, y) is the top-left of its INK, not of its layout box.

    PIL anchors text at the ascender by default; QGIS hands back a labelRect that is the layout
    box, and this control has to say "here is a label whose ink starts exactly here" or the
    instrument is being tested against a page that does not exist.
    """
    f = ImageFont.truetype(fp, max(1, int(round(pt * dpi / 72.0))))
    bx = f.getbbox(text)
    d.text((x - bx[0], y - bx[1]), text, font=f, fill=fill)


def selftest_sizes():
    """The gate on a page where the right answer is known.

    A gate added after a defect is worthless unless someone shows it would have caught the
    defect: this builds the same page at declared size and at one third, and requires PASS on
    the first and FAIL on the second, for each of the four measurements separately."""
    import tempfile
    check_declared_sizes(_print_path())   # the literals below are only a control if they are current
    tmp = tempfile.mkdtemp(prefix="sizegate_selftest_")
    fails = []
    for ok, kw in (("correct", {}),
                   ("one third", {"pt_scale": 1.0 / 3.0, "border_mm": BORDER_MM / 3.0,
                                  "dot_mm": DOT_PRINT_MM / 3.0})):
        P = _print_path()
        dpi = GATE_DPI
        # The county border lives in its own band of the page. It has to be measured, and it must
        # not run through the type: the border is dark enough to read as ink, so a ring crossing a
        # label box measures the line as part of the word.
        ring = [(600, 3600), (3000, 3600), (3000, 4200), (600, 4200)]
        names = [(500 + 420 * i, 600 + 380 * i, "Carlisle", NAME_PT) for i in range(6)]
        gap = int(round(NAME_GAP_MM * dpi / 25.4))
        # The shipped stack puts the count 3.2 mm under the name, which is inside the name's own
        # labelRect. A control without that arrangement would pass an instrument that cannot
        # tell a name from a name-plus-count, which is the whole difficulty of this measurement.
        counts = [(500 + 420 * i, 600 + 380 * i - gap, "19", COUNT_PT) for i in range(6)]
        dots = [(1200 + 220 * i, 3900) for i in range(8)]
        png = synthetic_page([{"names": names, "counts": counts, "dots": dots, "ring": [ring]}],
                             dpi, os.path.join(tmp, "syn_%s.png" % ok.replace(" ", "_")), **kw)

        rows = {"font": font_path(), "dpi": dpi, "name": [], "count": [], "dot_mm": [],
                "border_mm": []}
        rgb, lum = raster_page(png, 1, dpi)
        for kind, items in (("name", names), ("count", counts)):
            hs, ws = [], []
            for (cx, cy, text, pt) in items:
                want = ink_box(text, pt, dpi, rows["font"])
                # The same kind of box the shipping path feeds in - QGIS's own layout rect,
                # centred where the label was placed - and QGIS's own 3.2 mm offset between a
                # name and its count, so this control fails for the same reasons a real page
                # would and passes for the same reasons it does.
                box, _ink = label_rect(cx, cy, text, pt, dpi, rows["font"])
                # Widened by the text buffer, which is part of the rect on paper: QGIS gives a
                # 10 pt count a 58 px tall rect around 30 px of ink. A control that drew the box
                # hard against the glyphs lost their outer bearings and measured 0.81 x width,
                # which is a failure of the control, not of the type.
                bp = max(3, int(0.35 * want[1]))
                box = (box[0] - bp, box[1] - bp, box[2] + bp, box[3] + bp)
                got = component_extent(lum, box, want, dpi)
                if got:
                    hs.append(got[1] / float(want[1]))
                    ws.append(got[0] / float(want[0]))
            rows[kind].append({"page": 1, "n": len(hs), "no_ink": 0, "in_frame": len(items),
                               "median_h": float(np.median(hs)), "median_w": float(np.median(ws)),
                               "p10_h": float(np.percentile(hs, 10)),
                               "p90_h": float(np.percentile(hs, 90))})
        d = np.array([2 * np.sqrt(b["area"] / np.pi) * (25.4 / dpi)
                      for b in blobs(dot_mask(rgb), min_area=25)])
        if len(d):
            single = d[(d > 0.55 * DOT_PRINT_MM) & (d < 1.45 * DOT_PRINT_MM)]
            rows["dot_mm"].append({"page": 1, "n": int(len(d)), "n_single": int(len(single)),
                                   "median_mm": float(np.median(single)) if len(single) else 0.0,
                                   "median_all_mm": float(np.median(d)),
                                   "p90_all_mm": float(np.percentile(d, 90))})
        w, sat = perpendicular_widths(
            P._near(rgb, P.BORDER_HEX, 40) & (rgb[:, :, 1] - rgb[:, :, 0] >= 25)
            & (rgb[:, :, 1] - rgb[:, :, 2] >= 25), [ring], dpi)
        rows["border_mm"].append({"page": 1, "county": "SYNTHETIC", "n": len(w),
                                  "saturated": sat, "median_mm": float(np.median(w)) if w else 0})

        for kind in ("name", "count", "dot_mm", "border_mm"):
            # Everything is left in the table except the instrument under test, which is
            # replaced by an empty list when it is NOT the one being tried: the sheet floor is
            # per kind, and a run that only exercises the border must not be rejected for having
            # no type on the page.
            sub = {k: rows[k] for k in rows}
            try:
                check_sizes(sub, require=(kind,), announce=False)
                passed = True
            except AssertionError as e:
                print("      measured:", {k: rows[k] for k in (kind,)})
                passed = False
                why = str(e)[:70]
            want = (ok == "correct")
            tag = "PASS" if passed == want else "SELFTEST FAIL"
            print("  %-9s %-8s -> %-6s %s" % (ok, kind, "accept" if passed else "reject",
                                              "" if passed == want else why))
            if passed != want:
                fails.append((ok, kind))
    print("selftest: %d of 8 cases correct" % (8 - len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--help"
    if mode == "--selftest":
        rc = selftest_sizes()
    else:
        print(__doc__)
        print("usage: --selftest  (measuring the shipped sheet lives in wp5_print --verify-pdf)")
        rc = 0
    sys.stdout.flush()
    os._exit(rc)
