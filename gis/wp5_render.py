#!/usr/bin/env python3
"""WP-5 pixel proofs for data/smra_coverage.qgz.

Writes, into gis/proof/:
  county_labels_1_state.png          whole-pennsylvania zoom, 8 county labels
  county_labels_2_aoi.png            AOI zoom
  county_labels_3_100k_<County>.png  1:100 000 tile centred on each county
  townships_labels_over_choropleth.png     1800x1200, base labels over a shaded AOI
  townships_labels_over_choropleth_stub.png same, with the shipped all-zero stub
  townships_labels_buffer_2_2pt_comparison.png  same view, 2.2 pt buffer (not shipped)
  townships_labels_100k_york.png                dense county at 1:100 000
  cut_A_synthetic.png ... cut_D_synthetic.png  legend/ramp proof per cut
  cut_A_stub_zeros.png                what the project looks like until WP-4 lands

Since WP-4 landed the real counts, everything below [4] is rendered from the shipped
project with the shipped table.

Published proof set (decided in WP-5d, 2026-11-26, listed file by file in gis/STATUS_WP5.md
section 0a): a render is published only if it proves something a map reader could get wrong AND
this script reproduces it from data/smra_coverage.qgz as it stands. tools/qa_map.py enforces both
directions — 9a every documented render exists, 9b every PNG in gis/proof/ is documented.

The nine Phase A renders made against the all-zero stub and the synthetic operator counts
(cut_A_stub_zeros.png, cut_A..D_synthetic.png, townships_labels_over_choropleth*.png,
townships_labels_buffer_2_2pt_comparison.png, townships_labels_100k_york.png) now live in
gis/proof/phase_a_stub/. They are the audit trail for claims STATUS_WP5.md makes about Phase A,
and they are parked out of gis/proof/ because this script can no longer regenerate them — the
stub and synthetic code paths went away when the real table landed.

Run: QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_render.py
"""
import csv
import glob
import os
import sys

import numpy as np                      # pixel proofs (see glyph / marker coverage below)
from PIL import Image


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsProject, QgsMapSettings, QgsMapRendererSequentialJob,
                       QgsRectangle, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsGeometry, QgsVectorLayer, QgsVectorLayerJoinInfo, QgsPointXY,
                       QgsGraduatedSymbolRenderer, QgsLabelPlacementSettings,
                       QgsVectorLayerSimpleLabeling, QgsFeature, QgsPalLayerSettings,
                       QgsTextFormat, QgsMarkerSymbol, QgsSingleSymbolRenderer, QgsSpatialIndex,
                       QgsNetworkAccessManager, Qgis)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.path.join(ROOT, "data", "smra_coverage.qgz")
OUTDIR = os.path.join(ROOT, "gis", "proof")
FRAME = {}        # set by render(): the extent actually painted, after aspect correction
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gpkg_readonly                                # noqa: E402  WP-9: read-only guard
import wp5_build as _build                          # noqa: E402  the fill opacity lives there
# Proof pictures carry the fill opacity they were rendered at, in their file name and in the
# document that cites them. Three files were named *_040.png while the map moved to 0.65, which
# is how a proof ends up describing a map it is not: the ruling is that a proof name may not be
# recycled across a design change.
ALPHA_TAG = "%03d" % round(float(_build.FILL_OPACITY) * 100)   # it is stored as a string
OPS_CSV = os.path.join(ROOT, "data", "mcd_operator_counts.csv")
FOR_CRS = QgsCoordinateReferenceSystem("EPSG:3857")
COUNTIES = ["Adams", "Cumberland", "Dauphin", "Franklin", "Juniata", "Lancaster",
            "Perry", "York"]
# The two tile layers are excluded unless tiles=True. Tiles do load on this worker now (OSM
# answers 200 and the scheme sheet below asserts a tile-rich frame), but offline proofs are the
# default: a proof that changes because a tile server blinked is not a proof.
TILE_NAMES = {"98 - Open Street Map", "99 - USGS Topo"}
CUT_GROUP = "60.4 - Cuts"   # BRIEF 12 (2026-12-01) numbered the tree: 50.1 dots,
                               # 50.2 words, 60.1 names, 60.2 borders, 60.3 counts,
                               # 60.4 cuts. Same handles tools/qa_map.py and
                               # gis/wp5_print.py pin; comments elsewhere in this
                               # file still name the old numbers, the literals do not.


# Must be the same colour as OPERATOR_COLOR in wp5_build.py: this is what the picture checks
# look for when they ask "did the operators get drawn". Measured consequence of the two drifting:
# against the retired red dot, the purple box finds 2145 pixels of nothing (choropleth edges and
# label ink), so a stale value here reports dots that are not on the page.
DOT_RGB = (0x4b, 0x2e, 0x83)
# AREA in px^2 of one isolated operator dot, NOT a diameter. Measured on all_layers_aoi.png
# 2026-11-27: 151 isolated blobs, median 29 px^2, equivalent diameter 5.96 px - which is the
# 2.0 mm marker (7.56 px across at 96 dpi, 44.9 px^2) minus its white casing ring. The old name
# read like a diameter and a worker correctly computed 7.56 px and called this wrong by 4x; had
# it been changed, est_dots below would report 740 operators where 250 exist.
# Re-measured 2026-11-29 with the corrected mask and the +30 % dots: 10 isolated markers in
# operators_southmiddleton_1to25k.png, median 61 px^2 (range 59-65). The marker is sized in mm
# on the canvas, so its pixel area does not move with map scale; 29.0 was the 2.0 mm dot under
# the retired proximity box and it inflated every est_dots by roughly 2x after the dot grew.
# Still an area, still not a diameter, and est_dots is still not a count of operators.
SINGLE_DOT_AREA_PX2 = 61.0
# A rendered crop with fewer distinct sampled colours than this is flat, whatever else it
# looks like. Measured 2026-11-28 at the shipped see-through basemap: a correct panel
# samples 197 distinct colours out of 593 (16 tile requests). The rule used to be
# `> 200`,
# which sat three colours above a correct render - so it failed three runs in a row with
# 'basemap tiles did not load' while the tiles had in fact loaded, and the only thing that
# had changed was that Rick asked for a fainter backdrop. A threshold inside the noise
# band of normal output is not a check, it is a coin flip with an error message attached.
FLAT_CROP_COLOURS = 25


# The operator mask, and why it is not a tolerance box around DOT_RGB.
#
# The rule used to be `abs(c - DOT_RGB) < (40, 45, 45)` per channel. That box accepts
# NEUTRAL GREY: R 35..115, G 1..91, B 86..176 all hold for a grey of 86-91, and a page of
# 11-12 pt type is full of antialiased pixels in exactly that band. It did not fail loudly, it
# failed as a lie: with labels ON the mask found 674 px in 17 blobs, with labels OFF 589 px in
# 41 blobs, and "decluttering cannot hide an operator" printed FAIL over two pictures whose
# markers are pixel-identical (measured: 614 px, 10 blobs, same centres, sizes 59-65 px both ways).
#
# A marker is a CHROMA DIRECTION, not a colour. Blending with a neutral ground scales (B-R) and
# (B-G) by the same factor, so their ratio is untouched - which is exactly what the three
# opacities in wp5_build.PRECISION_STYLE do. Measured (print/scratch/pick_dot_mask.py):
#
#   dot #4b2e83 at 100 % on paper   ( 75, 46,131)  dr 56.0  dg 85.0  ratio 0.659
#   dot at  70 % on paper           (125,105,164)  dr 39.2  dg 59.5  ratio 0.659
#   dot at  45 % on paper           (167,154,192)  dr 25.2  dg 38.2  ratio 0.659
#   dot at  45 % over the 6-10 fill (131,110,193)  dr 62.4  dg 82.9  ratio 0.752   <- worst case
#   6-10 class #8e79f6 at 0.65      (177,163,245)  dr 67.6  dg 81.2  ratio 0.832   <- the enemy
#   neutral grey ink                ( 88, 88, 88)  dr  0.0  dg  0.0  ratio n/a     <- the old bug
#
# So the mask is a floor plus a direction band, and BOTH halves are load-bearing:
#   - drop the ratio band and the 6-10 class counts as ink: on ramp_shipped_065.png a
#     blue-dominant floor alone returns 295,731 px, of which 286,093 are shading, against
#     3,263 px of real marker. The scheme crop then proves "dots painted" with choropleth.
#   - keep only the strict floor dr>20/dg>40 and the 45 % coarse-pin dot falls out (dg 38.2),
#     which is how the first version of this fix found 10 blobs where the view has 19 operators.
#     The floor has to sit under the faintest honest paint, not under the prettiest one.
#   - B < 210 discards near-white blends; it costs 3 px on operators_aoi.png and removes the
#     last 29 tile pixels from the scheme sheet.
# Thresholds read off those paints with margin on both sides, not off a colour wheel.
DOT_DR_MIN = 12              # under the 45 % coarse-pin dot (dr 25.2), over any neutral ink
DOT_DG_MIN = 20              # under the 45 % coarse-pin dot (dg 38.2)
DOT_RATIO_LO = 0.50          # below the marker (0.659) and above anything warm
DOT_RATIO_HI = 0.79          # above a coarse dot over the 6-10 fill (0.752), below it (0.832)
DOT_BRIGHT_MAX = 210         # a washed-out violet this light is a blend, not a marker


def violet_mask(im):
    """Boolean marker mask on an int RGB array: blue-dominant, in the dot's chroma direction.

    Read `selftest_dot_mask` alongside this: a mask with no failing case is not a check.
    """
    dr = im[:, :, 2] - im[:, :, 0]
    dg = im[:, :, 2] - im[:, :, 1]
    return ((dr > DOT_DR_MIN) & (dg > DOT_DG_MIN) & (dg * DOT_RATIO_LO < dr)
            & (dr < DOT_RATIO_HI * dg) & (im[:, :, 2] < DOT_BRIGHT_MAX))


def _grey_text_img(w=520, h=90, word="Gettysburg 1863 12345"):
    """Antialiased neutral type on paper: the exact ink the retired box mistook for markers."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (w, h), (0xF2, 0xF2, 0xF2))
    d = ImageDraw.Draw(img)
    for pt in (9, 11, 12):
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", pt)
        d.text((8, 6 + 26 * pt // 3), word, font=f, fill=(60, 60, 60))
    return img


def selftest_dot_mask():
    """Prove the mask discriminates, both directions, before anything quotes its numbers.

    Four synthetic cases, each of which fails one candidate rule:
      1. three markers at the shipped opacities -> all three found, none merged.
         (fails a floor set above the 45 % paint)
      2. the same markers over the 6-10 class fill -> still three.
         (fails dominance without the ratio band)
      3. antialiased grey type alone -> ZERO ink.            (fails the retired tolerance box)
      4. the 6-10 class fill alone -> ZERO ink.              (fails a dominance-only mask)
    Case 3 is the bug this replaced; case 4 is the bug the obvious fix would have introduced.
    """
    import numpy as np
    from PIL import Image, ImageDraw

    def sheet(bg):
        img = Image.new("RGB", (520, 150), bg)
        d = ImageDraw.Draw(img)
        for i, a in enumerate((1.0, 0.70, 0.45)):
            col = tuple(int(round(a * c + (1 - a) * b)) for c, b in zip(DOT_RGB, bg))
            ring = tuple(int(round(a * c + (1 - a) * b))
                         for c, b in zip((0x1a, 0x1a, 0x1a), bg))
            x = 40 + 90 * i
            d.ellipse([x - 12, 60, x + 12, 84], fill=col, outline=ring, width=2)
        return img

    from scipy import ndimage

    def stat(img):
        im = np.asarray(img.convert("RGB")).astype(int)
        m = violet_mask(im)
        lab, n = ndimage.label(m)
        big = [int(s) for s in ndimage.sum(m, lab, range(1, n + 1)) if s >= 4] if n else []
        return int(m.sum()), len(big)

    paper = (0xF2, 0xF2, 0xF2)
    cls = tuple(int(round(0.65 * c + 0.35 * p))
                for c, p in zip((0x8e, 0x79, 0xf6), paper))

    px, blobs = stat(sheet(paper))
    print("   mask selftest 1, markers on paper at 100/70/45%%: %d px in %d blobs (want 3)"
          % (px, blobs))
    assert blobs == 3, "mask selftest 1: markers at the shipped opacities not all found (%d)" % blobs

    px, blobs = stat(sheet(cls))
    print("   mask selftest 2, the same markers over the 6-10 class fill: %d px in %d blobs "
          "(want 3)" % (px, blobs))
    assert blobs == 3, "mask selftest 2: markers lost over the violet class (%d)" % blobs

    px, _ = stat(_grey_text_img())
    print("   mask selftest 3, antialiased grey type alone: %d px (want 0)" % px)
    assert px == 0, ("mask selftest 3: neutral type counted as marker ink (%d px) - this is the "
                     "retired-box failure" % px)

    swatch = Image.new("RGB", (520, 150), cls)
    px, _ = stat(swatch)
    print("   mask selftest 4, the 6-10 class fill alone: %d px (want 0)" % px)
    assert px == 0, ("mask selftest 4: the violet choropleth class counted as marker ink (%d px)"
                     % px)

    # and the retired rule, on the same images, so the fix is attributed and not assumed
    def retired(img):
        im = np.asarray(img.convert("RGB")).astype(int)
        return int(((abs(im[:, :, 0] - DOT_RGB[0]) < 40) & (abs(im[:, :, 1] - DOT_RGB[1]) < 45)
                    & (abs(im[:, :, 2] - DOT_RGB[2]) < 45)).sum())

    print("      control, the retired tolerance box on those same four: %d / %d / %d / %d px"
          % (retired(sheet(paper)), retired(sheet(cls)), retired(_grey_text_img()),
             retired(swatch)))


def dot_stats(path):
    """Marker pixels and blobs in a rendered PNG, by colour (numpy/scipy, no QGIS).

    An estimate, not a count: dots that touch merge into one blob, soft-precision dots are
    drawn at 70 %/45 % opacity so they blend with whatever is underneath, and a county line
    or label buffer crossing a dot can split it. What is used as evidence is the comparison
    between the same view with labels on and with labels off: those two must be identical,
    which is what "decluttering cannot make an operator invisible" looks like in pixels.

    See `violet_mask` for why the mask is a chroma direction and not a box around DOT_RGB,
    and `selftest_dot_mask` for the case that has to come out zero.
    """
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    im = np.asarray(Image.open(path).convert("RGB")).astype(int)
    m = violet_mask(im)
    lab, n = ndimage.label(m)
    sizes = ndimage.sum(m, lab, range(1, n + 1)) if n else []
    big = [int(s) for s in sizes if s >= 4]
    # "marker_px", not the legacy "red_px": the dot has been #4b2e83 since 2026-11-27 and a
    # key that still says red is how the next reader ends up trusting a red mask again.
    return {"blobs": len(big), "marker_px": int(m.sum()),
            "est_dots": int(round(sum(max(1.0, s / SINGLE_DOT_AREA_PX2) for s in big))),
            "largest": max(big) if big else 0}


def colour_check(image, name):
    sampled = image.convertToFormat(4)
    colors = set()
    for y in range(0, sampled.height(), 20):
        for x in range(0, sampled.width(), 20):
            colors.add(sampled.pixelColor(x, y).name())
    # bytes on disk, not a placeholder: this line is quoted as evidence, and a blank render has
    # to look different from a full one even to someone reading only the log.
    try:
        nbytes = os.path.getsize(os.path.join(OUTDIR, name))
    except OSError:
        nbytes = -1
    print("   %-52s %dx%d %7d B  distinct sampled colours=%d %s"
          % (name, image.width(), image.height(), nbytes, len(colors),
             "OK" if len(colors) > 3 else "SUSPECT BLANK"))
    return len(colors)


# ------------------------------------------------------------- colour science ----
# Everything below is arithmetic on sRGB values, no QGIS, no rendering: it is what the shading
# scheme comparison measures. Two conventions matter and are stated once here.
#
#   * Colour-deficiency simulation runs in LINEAR light, not in the gamma-encoded values a
#     framebuffer holds. Simulating a dichromacy straight on sRGB is a different (wrong) function.
#   * Every delta-E below is CIE76 in D65 Lab. It is not a perceptual uniform metric (no CCT
#     correction), so treat 12 as "clearly different, not a match" and under 3 as "the same ink".

PAPER_RGB = (0xF2, 0xF2, 0xF2)      # QgsMapSettings background in every proof on this page
ZERO_GROUND_RGB = (0xD9, 0xD9, 0xD9)
ZERO_HATCH_RGB = (0x7C, 0x7C, 0x7C)
DOT_RGB_ = DOT_RGB

_CVD_LINEAR = {
    # Viénot–Brettel–Mollon style dichromat transforms, linear sRGB, rows = output R,G,B.
    "deuteranopia": ((0.625, 0.700, 0.000),
                     (0.700, 0.300, 0.000),
                     (-0.225, 1.175, 0.050)),
    "protanopia": ((0.152286, 1.052583, -0.204868),
                   (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
}


def srgb_to_linear(a):
    a = np.asarray(a, dtype=float) / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(a):
    a = np.clip(np.asarray(a, dtype=float), 0.0, 1.0)
    s = np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1.0 / 2.4) - 0.055)
    return np.clip(s * 255.0, 0.0, 255.0)


def simulate(arr, kind):
    """Render an sRGB image (or one colour) as someone with `kind` of dichromacy sees it."""
    m = np.array(_CVD_LINEAR[kind], dtype=float)
    single = np.asarray(arr, dtype=float).ndim == 1
    a = np.atleast_2d(np.asarray(arr, dtype=float))
    out = linear_to_srgb(srgb_to_linear(a) @ m.T)
    return out.reshape(3) if single else out


def rgb_to_lab(rgb):
    lin = srgb_to_linear(np.asarray(rgb, dtype=float))
    x, y, z = lin @ np.array([[0.4124564, 0.3575761, 0.1804375],
                              [0.2126729, 0.7151522, 0.0721750],
                              [0.0193339, 0.1191920, 0.9503041]]).T
    xr, yr, zr = x / 0.95047, y / 1.0, z / 1.08883
    eps, kap = 216.0 / 24389.0, (29.0 / 3.0) ** 3
    f = lambda t: np.cbrt(t) if t > eps else kap * t + 4.0 / 29.0   # noqa: E731
    fx, fy, fz = f(xr), f(yr), f(zr)
    return np.array([116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)])


def delta_e(a, b):
    return float(np.linalg.norm(rgb_to_lab(a) - rgb_to_lab(b)))


def over(fg, alpha, bg=PAPER_RGB):
    """What a fill of `fg` at `alpha` actually puts on the paper: the map never shows the ramp."""
    f = np.asarray(fg, dtype=float)
    return alpha * f + (1.0 - alpha) * np.asarray(bg, dtype=float)


def hex_rgb(text):
    t = text.lstrip("#")
    return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))


def scheme_metrics(colors, alpha):
    """Worst-case separation a reader can get, per vision type, on the colours the map paints.

    Measured on the composited colour (fill over paper), never on the raw hex: at 0.4 alpha the
    palette is not what anybody sees, and a ramp can score 16 as swatches and 5 on the map.
    """
    painted = [over(hex_rgb(c), alpha) for c in colors]
    rows = {}
    for vision in ("normal", "deuteranopia", "protanopia"):
        seen = ([p for p in painted] if vision == "normal"
                else [simulate(p, vision) for p in painted])
        worst, pair = 999.0, None
        for i in range(len(seen)):
            for j in range(i + 1, len(seen)):
                d = delta_e(seen[i], seen[j])
                if d < worst:
                    worst, pair = d, (i, j)
        rows[vision] = (worst, pair)
    return rows


# The two candidates, from gis/CHANGE_REQUEST_WP5D.md, light-to-dark like the bands. "Red-free"
# keeps the warm end empty because red is the operators' colour on this map. The shipped scheme is
# NOT listed here on purpose: its colours are read back from the project renderer at run time, so
# this sheet cannot quietly review a palette the map no longer uses.
RAMPS_CANDIDATE = [
    ("candidate, red-free", "ramp_redfree_%s.png" % ALPHA_TAG,
     ["#99ffff", "#6ea4db", "#4a49b8", "#612c94", "#70166f", "#4d0829"]),
    ("candidate, red allowed", "ramp_redallowed_%s.png" % ALPHA_TAG,
     ["#f5ff80", "#db9758", "#b83747", "#941e73", "#500b70", "#06004d"]),
]


TILE_HOSTS = ("tile.openstreetmap.org", "basemap.nationalmap.gov", "s3.amazonaws.com",
              "tiles.wmflabs.org")
TILE_HITS = {"n": 0}


def _count_tile_request(request):
    """Count map-tile requests as they leave QGIS. The requestCreated signal under-counts
    (measured: 1 firing for 2 tile requests), the preprocessor fires per request, and it
    is the only way to tell 'the tiles did not load' from 'the tiles loaded and the map
    is genuinely pale' - which is the difference between a bug and Rick's 40 % basemap."""
    try:
        host = request.url().host()
    except Exception:
        return True
    if any(h in host for h in TILE_HOSTS):
        TILE_HITS["n"] += 1
    return True


class _Tee:
    """Every line to the console *and* to this run's own log, flushed as it is written.

    `gis/STATUS_WP5.md` and `gis/STATUS_WP5C.md` name `gis/proof/wp5_render_output.txt` as the
    full log of the proof run. For two days that file was a hand-carry from 2026-11-26: the
    proofs it was cited beside had been re-rendered, the marker mask underneath them had been
    replaced, and the log still described the old script. A citation that the pipeline cannot
    refresh is worse than no citation, because it reads like evidence. So the run writes it,
    from its real stdout, and `tools/qa_map.py` check 19a refuses to pass a log older than the
    PNGs it claims to describe.

    Stdout only. QGIS writes its own complaints (`Application path not initialized`, GDAL
    provider warnings) to stderr, and folding those in would put machine noise inside the
    artifact a reader is told to read.
    """

    def __init__(self, stream, path):
        self.stream = stream
        self.f = open(path, "w", encoding="utf-8")

    def write(self, text):
        self.stream.write(text)
        self.f.write(text)
        self.f.flush()
        self.stream.flush()

    def flush(self):
        self.f.flush()
        self.stream.flush()


def main() -> int:
    app = QgsApplication([], False)
    app.initQgis()
    QgsNetworkAccessManager.instance().setRequestPreprocessor(_count_tile_request)
    os.makedirs(OUTDIR, exist_ok=True)
    # Installed before the first print, so the log starts at the mask selftest. The flush on
    # every write is what survives the Qt teardown: this script ends in os._exit(0), which
    # discards a buffered stdio, and `main()` can also raise - in which case the log correctly
    # stops where the run stopped, and check 19a goes red on the missing SUMMARY line.
    sys.stdout = _Tee(sys.stdout, os.path.join(OUTDIR, "wp5_render_output.txt"))
    # Before any number that uses the marker mask is printed, prove the mask itself.
    selftest_dot_mask()
    # Scratch images are measurement inputs, not published proofs. Clear them first: a run that
    # crashed left one in gis/proof/, and the next gate run spent its time asking for a document
    # to vouch for a picture nobody ever published instead of looking for the real problem.
    stale = [p for p in glob.glob(os.path.join(OUTDIR, "_scratch*.png"))]
    for p in stale:
        os.remove(p)
    if stale:
        print("cleared %d leftover scratch image(s) from %s" % (len(stale), OUTDIR))

    # Reading the .qgz instantiates its OGR layers, and the OGR provider opens GeoPackages
    # read-write; a render must not be able to move the source of truth.  WP-9.
    gpkg_readonly.protect_project_data(ROOT, why="wp5_render only draws them")

    project = QgsProject.instance()
    assert project.read(PROJECT), "cannot read %s" % PROJECT
    layers = {l.name(): l for l in project.mapLayers().values()}
    base = layers["60.2 - Borders"]
    # LAYER_SPLIT_8 (2026-11-30): words live on 62, lines on 60. Proofs that used to show
    # township names through the base layer list it too; census/labels-off scratches must
    # NOT, so "was a labels-off render" stays expressible by leaving 62 out.
    names = layers["60.1 - Names"]
    county = layers["70 - County Lines"]
    # The cut views are named for what they show ("All Eight", "Adams", ...) since
    # 2026-11-27, so a name-prefix collection now returns [] and every proof sheet below
    # would silently render no choropleth at all. Collect them from the mutually exclusive
    # group instead - the same handle the QA gate pins - and assert the count, because an
    # empty selection must be an error rather than a green run (CHANGE_REQUEST_STRUCT D).
    def group_layer_names(node, group_name):
        acc = []
        for child in node.children():
            if child.name() == group_name:
                acc.extend(n.name() for n in child.findLayers())
            else:
                acc.extend(group_layer_names(child, group_name))
        return acc

    cuts = group_layer_names(project.layerTreeRoot(), CUT_GROUP)
    assert len(cuts) == 9, "expected 9 cut views in %r, got %d: %s" % (
        CUT_GROUP, len(cuts), sorted(cuts))
    cuts.sort()
    print("loaded %d layers; cuts: %s" % (len(layers), cuts))

    # AOI = the eight AOI counties, in the project CRS
    tx = QgsCoordinateTransform(county.crs(), FOR_CRS, project.transformContext())
    aoi = QgsRectangle(tx.transformBoundingBox(county.extent()))
    print("AOI extent (EPSG:3857): %.1f, %.1f, %.1f, %.1f"
          % (aoi.xMinimum(), aoi.yMinimum(), aoi.xMaximum(), aoi.yMaximum()))
    state = QgsRectangle(aoi)
    state.scale(2.6)

    def render(extent, size, top_first, out, tiles=False):
        """Render and save. `out=None` keeps the image as gis/proof/_scratch.png and stays
        quiet: it is a measurement input for another proof, not a deliverable."""
        scratch = out is None
        out = "_scratch.png" if scratch else out
        settings = QgsMapSettings()
        chosen = [l for l in top_first if l is not None]
        if not tiles:
            chosen = [l for l in chosen if l.name() not in TILE_NAMES]
        settings.setLayers(chosen)
        settings.setDestinationCrs(FOR_CRS)
        settings.setExtent(extent)
        settings.setOutputSize(QSize(*size))
        settings.setOutputDpi(96)
        settings.setBackgroundColor(QColor("#f2f2f2"))
        settings.setFlag(QgsMapSettings.Antialiasing, True)
        # QgsMapSettings does NOT paint the extent you asked for: visibleExtent() widens or
        # heightens it to the image aspect ratio (a 64 x 88 km county bbox becomes 118 x 88 km
        # at 1200x900). Anything that does pixel arithmetic has to use this extent, not the
        # requested one, or it measures a frame that was never painted.
        FRAME["ext"] = settings.visibleExtent()
        job = QgsMapRendererSequentialJob(settings)
        job.start()
        job.waitForFinished()
        image = job.renderedImage()
        assert not image.isNull(), "null image for %s" % out
        path = os.path.join(OUTDIR, out)
        assert image.save(path, "PNG"), "cannot write %s" % path
        labels = job.takeLabelingResults()
        positions = labels.allLabels() if labels is not None else []
        if not scratch:
            colour_check(image, out)
            print("   saved %s  labels drawn=%d (all layers)" % (out, len(positions)))
        return positions

    def visible(*names):
        """top-first layer list in real project order, restricted to `names`.

        No inversion here, and that is a measured decision, not an assumption: two overlapping
        test polygons rendered with setLayers([RED, BLUE]) leave RED in the centre pixel, so
        QgsMapSettings paints the FIRST item of its list LAST, i.e. on top - the same order the
        legend uses. An earlier note in this file said the opposite and was wrong."""
        tree = [n.layer() for n in project.layerTreeRoot().findLayers() if n.layer()]
        return [l for l in tree if l.name() in names]

    # ---- 1. county labels at three zooms ----------------------------------
    def county_report(positions, tag, expect):
        got = {}
        for p in positions:
            if p.layerID != county.id() or p.isUnplaced:
                continue
            got[p.labelText.strip()] = got.get(p.labelText.strip(), 0) + 1
        bad = {k: v for k, v in got.items() if k in expect and v != 1}
        missing = sorted(set(expect) - set(got))
        print("   %s: counties in view=%s -> %s" % (tag, sorted(expect), dict(sorted(got.items()))))
        print("   %s: duplicates=%s missing=%s -> %s"
              % (tag, bad or "none", missing or "none",
                 "PASS" if not bad and not missing else "FAIL"))
        return got, bad, missing

    print("\n[1] county labels, state zoom")
    p = render(state, (1800, 1200), visible("70 - County Lines", "98 - Open Street Map"),
               "county_labels_1_state.png")
    county_report(p, "state", COUNTIES)

    print("\n[2] county labels, AOI zoom")
    p = render(aoi, (1800, 1200), visible("70 - County Lines", "98 - Open Street Map"),
               "county_labels_2_aoi.png")
    county_report(p, "aoi", COUNTIES)

    print("\n[3] county labels at 1:100 000, one tile per county")
    # 1:100 000 at 96 dpi = 25.4 m per pixel
    half_w = 900 * 25.4
    half_h = 600 * 25.4
    results = {}
    for f in county.getFeatures():
        name = f["NAME"]
        c = QgsGeometry(f.geometry()).centroid()
        cp = c.get()
        pt = tx.transform(QgsPointXY(cp.x(), cp.y()))
        ext = QgsRectangle(pt.x() - half_w, pt.y() - half_h, pt.x() + half_w, pt.y() + half_h)
        pos = render(ext, (1800, 1200),
                     visible("70 - County Lines", "98 - Open Street Map"),
                     "county_labels_3_100k_%s.png" % name)
        mine = [q for q in pos if q.layerID == county.id() and not q.isUnplaced
                and q.labelText.strip() == name]
        others = sorted({q.labelText.strip() for q in pos
                         if q.layerID == county.id() and not q.isUnplaced})
        results[name] = len(mine)
        print("   1:100k %s: own labels=%d (visible county labels: %s) %s"
              % (name, len(mine), others, "PASS" if len(mine) == 1 else "FAIL"))
    print("   1:100k summary: %s -> %s"
          % (results, "PASS" if all(v == 1 for v in results.values()) else "FAIL"))

    # ---- 4. township labels over the real choropleth ----------------------
    import shutil
    print("\n[4] township labels over the real choropleth")
    values, row_county = {}, {}
    with open(OPS_CSV) as fh:
        for r in csv.DictReader(fh):
            values[r["MCDGEOID"]] = int(r["OpCount"])
            row_county[r["MCDGEOID"]] = r["County"]
    print("   operator csv: %d municipalities, %d with zero, max %d"
          % (len(values), sum(1 for v in values.values() if v == 0), max(values.values())))

    feature_names = {f.id(): (f["NAME"], f["CO_NAME"]) for f in base.getFeatures()}
    print("   base features: %d" % len(feature_names))

    def label_overlaps(mine):
        """How many drawn labels sit on top of another drawn label (map units)."""
        def rect(p):
            r = p.labelRect
            return r() if callable(r) else r
        boxes = [rect(p) for p in mine]
        hits = [False] * len(boxes)
        for i in range(len(boxes)):
            a = boxes[i]
            for j in range(i + 1, len(boxes)):
                b = boxes[j]
                if a.xMaximum() < b.xMinimum() or b.xMaximum() < a.xMinimum():
                    continue
                if a.yMaximum() < b.yMinimum() or b.yMaximum() < a.yMinimum():
                    continue
                hits[i] = hits[j] = True
        return sum(hits)

    def label_report(positions, tag):
        # LAYER_SPLIT_8: township words report on 62; on 60 this filter returned 0/308
        # while the very same render had drawn every name (log: "drawn=316 all layers").
        mine = [p for p in positions if p.layerID == names.id() and not p.isUnplaced]
        drawn = {p.featureId for p in mine}
        missing = sorted(set(feature_names) - drawn)
        per_county_missing = {}
        for fid in missing:
            nm, co = feature_names[fid]
            per_county_missing.setdefault(co, []).append(nm)
        print("   %s: %d/%d labels drawn; %d missing; %d overlapping another label"
              % (tag, len(drawn), len(feature_names), len(missing), label_overlaps(mine)))
        for co in sorted(per_county_missing):
            missing_here = per_county_missing[co]
            print("      missing in %s (%d): %s"
                  % (co, len(missing_here), ", ".join(sorted(missing_here)[:12]) +
                     (" ..." if len(missing_here) > 12 else "")))
        return len(drawn), missing, per_county_missing

    # A choropleth can be structurally perfect and paint nothing: a graduated renderer draws
    # no symbol at all for a feature whose value is NULL. File size and "many colours" (what
    # QA 9a looks at) cannot see that. So every published choropleth gets a pixel census of
    # what actually landed on the canvas, and a view whose townships are missing is a failure.
    def _quiet(name):
        import time
        path = os.path.join(OUTDIR, name)
        for _ in range(50):
            try:
                return np.asarray(Image.open(path).convert("RGB")).astype(int)
            except (IOError, OSError, ValueError):
                time.sleep(0.1)      # the file may still be being written
        raise RuntimeError("census cannot read %s" % path)

    def fill_census(where):
        """% of the frame the choropleth actually painted, measured as the pixels that appear
        when the cut layer is added to an otherwise identical render.

        Deliberately not a palette match. The zero class is a hatch whose pen (#7c7c7c) sits 18
        steps from the township outline grey (#6e6e6e), and at eight-county scale the 5 mm hatch
        spacing collapses to a pixel or two, so any colour-window answer depends on the zoom.
        "Did these pixels change?" does not, and it is the question that catches a renderer that
        classifies features and then draws nothing."""
        base_only = _quiet("_scratch_base.png")
        with_cut = _quiet("_scratch_cut.png")
        assert base_only.shape == with_cut.shape, "census renders are not the same frame"
        changed = (np.abs(base_only - with_cut).max(axis=2) > 8)
        pct = 100.0 * changed.sum() / (changed.shape[0] * changed.shape[1])
        print("   census %-42s painted by the choropleth %5.1f%% of the frame" % (where, pct))
        return pct

    def rendered_fids(layer):
        """The ids of the features whose class the legend actually draws.

        Rick ruled on 2026-11-27 that '0 - no operators' ships unchecked so empty townships show
        the street map. The census then went red on all nine views, wanting 51.5 % painted and
        finding 18.7 % in Adams: it was demanding grey fill for places the legend says are not
        drawn. An expectation must describe the map as the legend offers it, including the classes
        the reader turned off - so the census asks the renderer which classes are on."""
        r = layer.renderer()
        cls, keep = r.classAttribute(), set()
        ranges = r.ranges()
        for f in layer.getFeatures():
            try:
                v = float(f[cls])
            except (TypeError, ValueError):
                continue
            for rg in ranges:
                if rg.lowerValue() - 1e-6 <= v <= rg.upperValue():
                    if rg.renderState():
                        keep.add(f.id())
                    break
        return keep

    def expected_coverage(layer, ext, nx=64, ny=48):
        """% of the frame that the layer's own *drawn* polygons cover, computed geometrically
        with a spatial index. The census needs an expectation: a padded county bounding box is
        mostly outside that county, so an absolute 'fills must beat 25 %' rule would fail honest
        renders and pass a frame the polygons barely enter."""
        keep = rendered_fids(layer)
        idx = QgsSpatialIndex(layer.getFeatures())
        geoms = {f.id(): QgsGeometry(f.geometry()) for f in layer.getFeatures()}
        back = QgsCoordinateTransform(FOR_CRS, layer.crs(), project)
        inside = 0
        for i in range(nx):
            x = ext.xMinimum() + (i + 0.5) * ext.width() / nx
            for j in range(ny):
                y = ext.yMinimum() + (j + 0.5) * ext.height() / ny
                p4 = back.transform(QgsPointXY(x, y))
                for fid in idx.intersects(QgsRectangle(p4.x() - 1e-9, p4.y() - 1e-9,
                                                       p4.x() + 1e-9, p4.y() + 1e-9)):
                    if fid in keep and geoms[fid].contains(QgsPointXY(p4.x(), p4.y())):
                        inside += 1
                        break
        return 100.0 * inside / (nx * ny)

    def tick(name):
        for other in cuts:
            project.layerTreeRoot().findLayer(layers[other].id()).setItemVisibilityChecked(
                other == name)

    def proof_name(name):
        """Output file name DERIVED from the layer name, never a recycled letter: a proof
        called cutA that shows cut B is worse than no proof (ruling, 2026-11-26)."""
        tail = name.split("|")[-1].strip()
        tail = tail.replace("cut B", "cut_b").replace("all eight counties", "all")
        slug = "_".join(w.strip(".,").lower() for w in tail.split() if w)
        # Rick, 2026-11-27: the cut layers are now named for what they are ("Adams",
        # "All Eight") instead of "60 - Townships | cut B  Adams", because the legend
        # string was noise. The published proof FILE NAMES are cited in the docs and
        # tools/qa_map.py checks that every .png a doc names exists on disk, so they
        # keep the historical cut_b_* slug no matter what the layer is called. Rework
        # this and every doc reference in the same commit, or the gate goes red.
        if "|" not in name:
            slug = "cut_b_all" if slug in ("all_eight", "all") else "cut_b_" + slug
        return slug

    def county_extent(co_name):
        feat = [f for f in county.getFeatures() if f["NAME"] == co_name][0]
        c = QgsGeometry(feat.geometry()).centroid().get()
        p = tx.transform(QgsPointXY(c.x(), c.y()))
        env = QgsGeometry(feat.geometry()).boundingBox()
        e = QgsRectangle(tx.transformBoundingBox(env))
        pad = 0.06 * max(e.width(), e.height())
        return QgsRectangle(e.xMinimum() - pad, e.yMinimum() - pad,
                            e.xMaximum() + pad, e.yMaximum() + pad), p

    all8 = [n for n in cuts if "all eight" in n.lower()][0]

    # (a) shipped state at AOI zoom: the all-eight view + PennDOT labels + county lines
    tick(all8)
    pos = render(aoi, (1800, 1200),
                 visible("60.1 - Names", "60.2 - Borders", all8,
                                            "70 - County Lines"),
                 "cut_b_all_aoi_labels.png")
    drawn, missing, _ = label_report(pos, "real data, cut B all eight, AOI zoom")

    # (b) every published view of the one scheme, named from its layer, at the zoom it is
    # meant for: the eight-county view at AOI zoom, each county at county zoom. Class
    # populations are counted from the CSV, not from the renderer.
    census_fail = []
    for name in cuts:
        tick(name)
        layer = layers[name]
        if layer != layers[all8]:
            co = name.split("|")[-1].replace("cut B", "").strip()
            own = [v for g, v in values.items() if row_county.get(g) == co]
            ext, _ = county_extent(co)
            size = (1200, 900)
            out = "%s_county.png" % proof_name(name)
        else:
            own = list(values.values())
            ext, size = aoi, (1200, 800)
            out = "%s_aoi.png" % proof_name(name)
        pops = []
        for rg in layer.renderer().ranges():
            lo, hi = rg.lowerValue(), rg.upperValue()
            pops.append("%s=%d" % (rg.label(),
                                   sum(1 for v in own if lo - 1e-6 <= v <= hi)))
        print("   %-44s %s" % (name.split("| ")[-1].strip(), " ".join(pops)))
        render(ext, size, visible("60.1 - Names",
                                 "60.2 - Borders", name), out)
        # The census measures whether the POLYGONS painted, so it is taken from a quiet
        # labels-off render of the same frame: 308 white label buffers on the eight-county view
        # cover ~18 % of the canvas and would read as missing fill. Since LAYER_SPLIT_8 the
        # quiet renders below are quiet because 62 is NOT in their visible list; the
        # base.setLabelsEnabled toggles are kept only so the frame reads the same shape.
        base.setLabelsEnabled(False)
        render(ext, size, visible("60.2 - Borders", name), None)
        base.setLabelsEnabled(True)
        # Census renders are labels-off: 308 white label buffers on the eight-county view cover
        # ~18 % of the canvas and would read as missing fill.
        base.setLabelsEnabled(False)
        render(ext, size, visible("60.2 - Borders"), None)
        shutil.move(os.path.join(OUTDIR, "_scratch.png"), os.path.join(OUTDIR, "_scratch_base.png"))
        render(ext, size, visible("60.2 - Borders", name), None)
        shutil.move(os.path.join(OUTDIR, "_scratch.png"), os.path.join(OUTDIR, "_scratch_cut.png"))
        base.setLabelsEnabled(True)
        filled = fill_census(out)
        want = expected_coverage(layer, FRAME["ext"])
        verdict = "ok" if abs(filled - want) <= 6.0 else "MISMATCH"
        print("      expected from geometry %5.1f%%  ->  painted fill %5.1f%%  %s"
              % (want, filled, verdict))
        if verdict != "ok":
            census_fail.append((out, want, filled))
    tick(all8)
    assert not census_fail, ("painted choropleth does not match the polygons that should be "
                             "in frame (missing fills, or fills bleeding outside): %s"
                             % census_fail)

    # (c) cut C is retired (Rick, 2026-11-26): one fine scheme, grouped by county. The
    # quartile bands are printed by the build as information; no render of them is published,
    # because a published proof must show something the shipped map can produce.

    # (d) township labels at a working zoom, dense county (York)
    york = [f for f in county.getFeatures() if f["NAME"] == "York"][0]
    cy = QgsGeometry(york.geometry()).centroid().get()
    pt = tx.transform(QgsPointXY(cy.x(), cy.y()))
    ext = QgsRectangle(pt.x() - 900 * 11.3, pt.y() - 600 * 11.3,
                       pt.x() + 900 * 11.3, pt.y() + 600 * 11.3)
    pos = render(ext, (1800, 1200), visible("60.1 - Names",
                                            "60.2 - Borders", all8,
                                            "70 - County Lines"),
                 "townships_100k_york.png")
    mine = [p for p in pos if p.layerID == names.id() and not p.isUnplaced]
    print("   1:100k York view: %d township labels drawn, %d of them overlapping"
          % (len(mine), label_overlaps(mine)))

    # (e) the LAYER_SPLIT_8 toggle, shown rather than argued. STATUS_LAYER_SPLIT.md tells
    # Rick un-ticking "60.1 - Names" removes the words and nothing else, and
    # points at layer_split_toggle.png - so this file must exist, and qa_map check 9a
    # (document reference resolution) holds that promise open. Both panels are the same
    # Cumberland frame; the ONLY difference is whether 62 is in the render at all,
    # which is exactly what un-ticking the legend row does.
    def toggle_proof():
        ext, _c = county_extent("Cumberland")
        on = os.path.join(OUTDIR, "_scratch_toggle_on.png")
        off = os.path.join(OUTDIR, "_scratch_toggle_off.png")
        p_on = render(ext, (1400, 900), visible("60.1 - Names", "Cumberland",
                                                "70 - County Lines"), None)
        shutil.move(os.path.join(OUTDIR, "_scratch.png"), on)
        render(ext, (1400, 900), visible("Cumberland", "70 - County Lines"), None)
        shutil.move(os.path.join(OUTDIR, "_scratch.png"), off)
        ia, ib = Image.open(on), Image.open(off)
        sheet = Image.new("RGB", (max(ia.width, ib.width),
                                  ia.height + ib.height + 12), (255, 255, 255))
        sheet.paste(ia, (0, 0))
        sheet.paste(ib, (0, ia.height + 12))
        sheet.save(os.path.join(OUTDIR, "layer_split_toggle.png"))
        os.remove(on)
        os.remove(off)
        drawn = len([p for p in p_on if p.layerID == names.id() and not p.isUnplaced])
        print("   layer_split_toggle.png: top panel %d township names, bottom panel 0; "
              "borders, shading and county lines identical" % drawn)
    toggle_proof()

    # ---- 5. operators -----------------------------------------------------
    print("\n[5] operators: dots, labels, and the Carlisle / Hampden clusters")
    ops = layers["50.1 - Locations"]      # NIGHT2_TWEAKS_11 4C: dots only
    opnm = layers["50.2 - Names"]  # ... the words live here now; label reports must filter on THIS id or they measure zero and call it declutter

    def tile(geom_layer, where, in_county, scale_m_per_px, out, show):
        """Render a rect of the given metres-per-pixel centred on one MCD."""
        sel = [f for f in geom_layer.getFeatures()
               if f["NAME"] == where and (not in_county or f["CO_NAME"] == in_county)]
        assert sel, "no MCD named %r in %s" % (where, in_county)
        c = QgsGeometry(sel[0].geometry()).centroid().get()
        p = tx.transform(QgsPointXY(c.x(), c.y()))
        e = QgsRectangle(p.x() - 900 * scale_m_per_px, p.y() - 600 * scale_m_per_px,
                         p.x() + 900 * scale_m_per_px, p.y() + 600 * scale_m_per_px)
        pos = render(e, (1800, 1200), visible(*show), out)
        return e, pos

    def op_report(positions, tag, out, extent=None):
        """Report names drawn vs dots drawn, and prove the dots from pixels.

        The point of the second number: QGIS declutters LABELS, never markers, so an
        operator whose name loses a collision is still on the map as a dot. The pixel count
        is what turns that from an assertion into an observation.
        """
        drawn_ids = {p.featureId for p in positions
                     if p.layerID == opnm.id() and not p.isUnplaced}
        boxes = [p for p in positions if p.layerID == opnm.id() and not p.isUnplaced]
        in_view = 0
        for f in ops.getFeatures():
            c = QgsGeometry(f.geometry()).centroid().get()
            p = tx.transform(QgsPointXY(c.x(), c.y()))     # extent is in the render CRS
            if extent is None or extent.contains(p):
                in_view += 1
        st = dot_stats(os.path.join(OUTDIR, out))
        print("   %s: operators in view=%d | names drawn=%d, overlapping=%d"
              % (tag, in_view, len(drawn_ids), label_overlaps(boxes)))
        # The operator count comes from the features, and the pixels are only proof that dots
        # painted at all. Counting dots from colour used to be printed as if it were a number of
        # operators: it reported 224 where 250 exist while the dot was red. Measured on this run
        # with the corrected mask and a 61 px^2 divisor, est_dots gives 256 where 250 exist at AOI
        # zoom, and 123 where 107 operators are in frame over South Middleton at 1:100k - it drifts
        # high because `max(1, area/61)` counts every surviving speck as a whole dot, and it drifts
        # low when dots merge, and the two do not cancel in any predictable way. It is a sanity
        # signal on ink, never a census. A weaker dot colour would have quietly made the sheets
        # claim operators had vanished.
        print("      dot ink: %d px in %d blobs, biggest %d px (did the dots paint: %s)"
              % (st["marker_px"], st["blobs"], st["largest"],
                 "yes" if st["marker_px"] > 0 else "NO"))
        assert st["marker_px"] > 0 or in_view == 0, ("%s: %d operators in view and no dot ink on the "
                                                 "picture" % (tag, in_view))
        print("      rendered label text: %s" % " | ".join(p.labelText for p in boxes[:4]))
        return in_view, len(drawn_ids), st

    pos = render(aoi, (1800, 1200), visible("50.2 - Names", "50.1 - Locations", "70 - County Lines"),
                 "operators_aoi.png")
    op_report(pos, "AOI zoom", "operators_aoi.png", aoi)

    # County names must stay readable over the Cumberland cluster: they are drawn last
    # (zIndex 100) and placed first (priority 120), so a callsign never writes through one.
    def rect_of(p):
        r = p.labelRect
        return r() if callable(r) else r

    def county_collision_report(positions, tag):
        cb = [p for p in positions if p.layerID == county.id() and not p.isUnplaced]
        ob = [p for p in positions if p.layerID != county.id() and not p.isUnplaced]
        touched = 0
        for c in cb:
            rc = rect_of(c)
            n = 0
            for o in ob:
                ro = rect_of(o)
                ox = min(rc.xMaximum(), ro.xMaximum()) - max(rc.xMinimum(), ro.xMinimum())
                oy = min(rc.yMaximum(), ro.yMaximum()) - max(rc.yMinimum(), ro.yMinimum())
                # a graze thinner than the 1.4 pt buffer still leaves the two texts apart
                if ox > 4.0 * aoi.width() / 1800.0 and oy > 8.0 * aoi.height() / 1200.0:
                    n += 1
            touched += 1 if n else 0
            print("      %-11s labels written over/under it: %d" % (c.labelText, n))
        print("   %s: county names %d/8 drawn, %d of 8 clear of every other label, "
              "%d of 8 have at least one label written against them"
              % (tag, len(cb), len(cb) - touched, touched))

    county_collision_report(pos, "operators over county names")

    # the whole stack together: choropleth, municipality names, county names, operators.
    # Named from the layers it contains, not from a recycled letter (ruling 2026-11-26).
    full = render(aoi, (1800, 1200),
                  visible("50.2 - Names", "50.1 - Locations", "60.1 - Names", "60.2 - Borders",
                          all8, "70 - County Lines"),
                  "all_layers_aoi.png")
    county_collision_report(full, "every layer on")
    onames = {p.featureId for p in full if p.layerID == opnm.id() and not p.isUnplaced}
    tnames = {p.featureId for p in full if p.layerID == names.id() and not p.isUnplaced}
    print("   every layer on: municipality names %d/308, operator names %d/250"
          % (len(tnames), len(onames)))

    # Why "render it twice and diff the pixels" is the wrong test for dot-over-text here:
    # PAL solves every label on every layer together, so the moment the operator names join,
    # the municipality names it competes with get new positions. A pixel window taken from
    # the first render then lands on ink that no longer belongs to that name, and the diff
    # reports collisions that are not there. Measured, so the number is on the record:
    home = {(i.layerID, i.featureId): (rect_of(i).xMinimum(), rect_of(i).yMinimum())
            for i in render(aoi, (1800, 1200),
                            visible("60.1 - Names", "60.2 - Borders",
                                    "70 - County Lines"), None)}
    moved = [o.labelText for o in full if (o.layerID, o.featureId) in home
             and (rect_of(o).xMinimum(), rect_of(o).yMinimum()) != home[(o.layerID, o.featureId)]]
    print("   %d of %d municipality/county names change position once the operator names join "
          "the solve, so cross-render pixel diffs at this zoom measure PAL, not z-order"
          % (len(moved), len(home)))

    def zorder_probe():
        """Settle 'can a dot paint over a name' with a controlled pair instead of the AOI:
        one forced 20 pt word and one 14 mm marker sitting in the middle of it, rendered in
        both tree orders. If markers painted last, glyph ink would turn into marker ink.
        The word is placed at -79.9, 39.75, west of the AOI, where no shipped layer has anything.

        This probe was dead for a day and a half and said PASS the whole time. Its marker mask
        was red-dominant (`R > 110, R > G+40, R > B+25`) because the dot was #b2182b when it was
        written; the dot became #4b2e83 on 2026-11-27 and the mask quietly matched nothing, so
        "0 glyph pixels painted marker-red" was true of a page with no red on it at all. Same
        failure as `dot_stats`: an instrument whose negative result is not evidence. It now uses
        `violet_mask` and asserts the marker is visible in the frame before it is allowed to
        conclude anything about the glyphs."""
        import shutil
        px, py = -79.900, 39.750
        c = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), FOR_CRS,
                                   project.transformContext()).transform(QgsPointXY(px, py))
        word = QgsVectorLayer("Point?crs=EPSG:4326&field=text:string", "probe name", "memory")
        f = QgsFeature(word.fields())
        f["text"] = "ZZZZTEST"
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(px, py)))
        word.dataProvider().addFeatures([f])
        word.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
            {"color": "#ffffff", "outline_color": "#ffffff", "size": "0.1"})))
        st = QgsPalLayerSettings()
        st.fieldName = "text"
        st.displayAll = True
        st.dist = 0.0
        fmt = QgsTextFormat()
        fmt.setSize(20)
        fmt.setSizeUnit(Qgis.RenderUnit.Points)
        fmt.setColor(QColor("black"))
        buf = fmt.buffer()
        buf.setEnabled(True)
        buf.setSize(1.4)
        buf.setColor(QColor("white"))
        fmt.setBuffer(buf)
        st.setFormat(fmt)
        word.setLabeling(QgsVectorLayerSimpleLabeling(st))
        word.setLabelsEnabled(True)          # memory layers default to labels OFF
        dot = QgsVectorLayer("Point?crs=EPSG:4326", "probe dot", "memory")
        g = QgsFeature(dot.fields())
        g.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(px, py)))
        dot.dataProvider().addFeatures([g])
        dot.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
            # Painted from DOT_RGB, not from a literal: this is the legend key for a symbol the
            # builder owns. A second copy of the colour here is how a legend ends up advertising
            # a colour the map retired (it held #b2182b through the whole red-ramp redesign).
            {"name": "circle", "color": "#%02x%02x%02x" % DOT_RGB, "outline_color": "#ffffff",
             "outline_width": "0.2", "size": "14"})))
        project.addMapLayer(word, False)
        project.addMapLayer(dot, False)
        ext = QgsRectangle(c.x() - 420, c.y() - 280, c.x() + 420, c.y() + 280)

        def shot(top, name):
            render(ext, (1200, 800), top, None)
            path = os.path.join(OUTDIR, "_probe_%s.png" % name)
            shutil.copy(os.path.join(OUTDIR, "_scratch.png"), path)
            return path

        def masks(path):
            """(glyph ink, marker ink) - the marker half is the shared violet mask, and the
            glyph half is black type with a white buffer: dark and low-chroma."""
            a = np.asarray(Image.open(path).convert("RGB")).astype("int64")
            return ((a.max(axis=2) < 110) & ((a.max(axis=2) - a.min(axis=2)) < 55),
                    violet_mask(a))

        alone = shot([word], "alone")
        ink0, red0 = masks(alone)
        assert int(red0.sum()) == 0, ("the word-alone frame already contains marker ink (%d px): "
                                      "the probe is not isolated" % int(red0.sum()))
        shots = []
        for tag, top in (("dot_on_top", [dot, word]), ("dot_under", [word, dot])):
            path = shot(top, tag)
            ink, red = masks(path)
            # positive control first: a mask that cannot see the 14 mm marker in this frame is
            # not measuring z-order, it is reporting absence. That is how this probe lied.
            assert int(red.sum()) > 1000, ("%s: the 14 mm probe marker is invisible to the mask "
                                           "(%d px) - the probe proves nothing" % (tag, int(red.sum())))
            shots.append((tag, path, int(ink.sum()), int(red.sum()), int((ink0 & red).sum())))
            print("   probe, %-11s: glyph pixels painted over by the marker %d, glyph ink %d, "
                  "marker ink %d (word alone: ink %d, marker ink 0)"
                  % (tag.replace("_", " "), int((ink0 & red).sum()), int(ink.sum()),
                     int(red.sum()), int(ink0.sum())))
            assert int((ink0 & red).sum()) == 0, "markers paint over lettering (%s)" % tag
        box = (420, 300, 1020, 500)
        band = Image.new("RGB", (box[2] - box[0], 3 * (box[3] - box[1]) + 20), (190, 190, 190))
        for i, path in enumerate([alone] + [s[1] for s in shots]):
            band.paste(Image.open(path).crop(box), (0, i * 210))
        band.save(os.path.join(OUTDIR, "zorder_probe.png"))
        print("   saved zorder_probe.png  top: name only | middle: marker above the "
              "name layer (as shipped) | bottom: marker below it")
        for _p in [alone] + [s[1] for s in shots]:
            os.remove(_p)
        project.removeMapLayer(word.id())
        project.removeMapLayer(dot.id())

    zorder_probe()

    for where, in_county, tag in (("South Middleton", "Cumberland", "19 operators"),
                                  ("Hampden", "Cumberland", "17 operators")):
        for scale, zoom in ((25.4, "100k"), (6.4, "1to25k")):
            fn = "operators_%s_%s.png" % (where.replace(" ", "").lower(), zoom)
            e, pos = tile(base, where, in_county, scale, fn,
                          ("50.2 - Names", "50.1 - Locations", "60.1 - Names", "60.2 - Borders",
               "70 - County Lines"))
            op_report(pos, "%s, %s at %s (%s)" % (where, in_county, zoom, tag), fn, e)

    # the same view with decluttering OFF, so the trade is visible rather than argued
    # NIGHT2_TWEAKS_11 4C: the operator labels live on 52 now. Toggling THIS layer is the
    # whole point - on 51 (no labeling object) the same code would mutate nothing and the
    # two renders would come out identical, which is a dead check, not a passing one.
    lab = opnm.labeling().settings()
    lab.displayAll = True
    ps = lab.placementSettings() or QgsLabelPlacementSettings()
    ps.setOverlapHandling(Qgis.LabelOverlapHandling.AllowOverlapIfRequired)
    lab.setPlacementSettings(ps)
    opnm.setLabeling(QgsVectorLayerSimpleLabeling(lab))
    fn = "operators_allowoverlap_100k.png"
    e, pos = tile(base, "South Middleton", "Cumberland", 25.4, fn,
                  ("50.2 - Names", "50.1 - Locations", "60.1 - Names", "60.2 - Borders",
               "70 - County Lines"))
    op_report(pos, "South Middleton, decluttering OFF (not shipped)", fn, e)

    # and the same 1:25k view with labels switched off entirely: if the marker pixels are
    # identical to the shipped render, a hidden name can never mean a missing operator.
    shipped_labels = opnm.labelsEnabled()
    opnm.setLabelsEnabled(False)
    fn2 = "operators_labels_off_1to25k.png"
    tile(base, "South Middleton", "Cumberland", 6.4, fn2,
         ("50.2 - Names", "50.1 - Locations", "60.1 - Names", "60.2 - Borders",
               "70 - County Lines"))
    opnm.setLabelsEnabled(shipped_labels)
    a = dot_stats(os.path.join(OUTDIR, "operators_southmiddleton_1to25k.png"))
    b = dot_stats(os.path.join(OUTDIR, fn2))
    # Ruling 2026-11-30 (t25): equality was the wrong predicate - it asserted a fact that
    # was only ever true by accident in this one tight crop, because white label buffers
    # COVER dot ink (measured +70 px on a wider window; 59 members already sit under
    # printed names). The thing that must never happen is a marker that DISAPPEARS, so
    # the assert is one-sided: labels OFF can only reveal marker ink, never destroy it.
    # The difference is not a failure, it is the occlusion measurement this pair actually
    # produces, printed with its sign: dot pixels label buffers were hiding in this window.
    hidden = b["marker_px"] - a["marker_px"]
    assert hidden >= 0, ("a marker DID disappear: dot ink with labels ON %d px, with "
                         "labels OFF %d px - switching WORDS away cannot remove dots"
                         % (a["marker_px"], b["marker_px"]))
    print("   decluttering cannot hide an operator: dot ink ON %d / OFF %d -> PASS; "
          "occlusion %+d px (dot pixels label buffers hid in this window)"
          % (a["marker_px"], b["marker_px"], hidden))

    # tight crop where the labels must read as call sign + first name
    e, pos = tile(base, "Carlisle", "Cumberland", 2.4, "operators_carlisle_10k.png",
                  ("50.2 - Names", "50.1 - Locations", "60.1 - Names", "60.2 - Borders",
               "70 - County Lines"))
    op_report(pos, "Carlisle borough at ~1:10 000", "operators_carlisle_10k.png", e)

    # ---- 10. shading scheme comparison, for the 0.4-alpha decision -----------
    def ramp_sheet():
        """One PNG per shading scheme plus a contact sheet, for a human to choose on pixels.

        Why a sheet and not a table: at the shipped alpha the hex codes in the project are not what
        anybody sees, and colour-vision deficiency moves the remaining classes. So each scheme is
        rendered once, over a real basemap crop, and the same pixels are then shown through
        deuteranopia and protanopia. Nothing here touches the project file: the renderers are
        built in memory on cloned layers, and the shipped colours are read back from the project
        rather than retyped, so the sheet cannot review a palette the map no longer uses.
        """
        import wp5_build as _build           # same folder; the single source of the fill opacity
        from PIL import Image, ImageDraw, ImageFont
        cut = layers[all8]
        field = cut.renderer().classAttribute()      # OpCount, read from the project not retyped
        bands = [(r.lowerValue(), r.upperValue(), r.label(),
                  r.symbol().color().name()) for r in cut.renderer().ranges()]
        zero_band = [b for b in bands if b[0] == 0 and b[1] == 0]
        positive = [b for b in bands if b not in zero_band]
        assert len(positive) == 6, "expected six positive bands, got %d" % len(positive)
        schemes = [("shipped scheme (read from the project)", "ramp_shipped_%s.png" % ALPHA_TAG,
                    [b[3] for b in positive])] + list(RAMPS_CANDIDATE)
        print("   ... bands from the project: %s at alpha %s"
              % ([b[2] for b in bands], _build.FILL_OPACITY))

        # Crop: a real place with a zero township, several positive ones, and operators in it.
        # Carlisle is chosen by attribute, not by remembered coordinates, and the frame is grown
        # until it actually holds a zero municipality and a handful of dots.
        # One pass, and Python floats out of it. Reaching into feature geometries from inside a
        # generator expression crashed this script outright: `QgsPointXY(f.geometry().centroid()
        # .get())` walks a QgsPoint whose owning QgsGeometry was already collected, which is a
        # segfault, not an exception. Anything borrowed from a feature has to be converted to a
        # plain number while the feature is still in hand.
        centres = []
        for f in cut.getFeatures():
            c = f.geometry().centroid().get()
            centres.append((c.x(), c.y(), f["OpCount"] if f["OpCount"] is not None else -1,
                            (f["pd_LABEL"] or "?").strip()))
        op_pts = []
        for f in ops.getFeatures():
            p = f.geometry().asPoint()
            op_pts.append((p.x(), p.y()))
        print("   ... %d municipality centroids, %d operator positions read"
              % (len(centres), len(op_pts)))
        # degrees, not metres: these layers are EPSG:4269, and 0.05 deg is about 5 km here.
        # The anchor is searched, not remembered: the busiest municipality whose neighbourhood
        # actually contains an unstaffed one, so the sheet always shows both ends of the ramp.
        ext, anchor_desc = None, "?"
        for (ax, ay, av, an) in sorted(centres, key=lambda t: -t[2]):
            if av is None or av < 3:
                continue
            for pad_deg in (0.05, 0.07, 0.09, 0.12):
                r = QgsRectangle(ax - pad_deg, ay - pad_deg * 0.75,
                                 ax + pad_deg, ay + pad_deg * 0.75)
                zeros = [n for (x, y, v, n) in centres
                         if v == 0 and r.contains(QgsPointXY(x, y))]
                ndots = sum(1 for (x, y) in op_pts if r.contains(QgsPointXY(x, y)))
                if len(zeros) >= 1 and ndots >= 5:
                    # counting in the layers' CRS, painting in the map's: QgsMapSettings wants
                    # its extent in the destination CRS (EPSG:3857), not in degrees.
                    ext = QgsCoordinateTransform(base.crs(), FOR_CRS, project) \
                        .transformBoundingBox(r)
                    anchor_desc = ("%s, %d operators, +/- %.0f km" % (an, av, pad_deg * 111.0))
                    print("   crop: %s (%d operators) +/- %.2f deg (~%.0f km), zero townships "
                          "in frame=%d %s, operators=%d"
                          % (an, av, pad_deg, pad_deg * 111.0, len(zeros), zeros[:3], ndots))
                    break
            if ext is not None:
                break
        assert ext is not None and anchor_desc != "?", \
            "no municipality in the AOI has a zero neighbour and five operators in one frame"

        def scheme_layer(tag, colors):
            """A cloned cut layer wearing one scheme, in memory only."""
            lay = cut.clone()
            lay.setName("ramp %s" % tag)
            ranges = []
            k = 0
            for (lo, hi, label, _old) in bands:
                if lo == 0 and hi == 0:
                    ranges.append(_build.rng(0, 0, None, label))    # hatched grey, opacity 1
                else:
                    ranges.append(_build.rng(lo, hi, colors[k], label))
                    k += 1
            lay.setRenderer(QgsGraduatedSymbolRenderer(field, ranges))
            for r, (lo, hi, _l, _o) in zip(lay.renderer().ranges(), bands):
                want = 1.0 if (lo == 0 and hi == 0) else float(_build.FILL_OPACITY)
                assert abs(r.symbol().opacity() - want) < 0.01, \
                    "scheme sheet is not showing %d%% fills" % round(want * 100)
            lay.setLabelsEnabled(False)          # white label buffers would eat the fills
            project.addMapLayer(lay, False)
            return lay

        tiles = visible("98 - Open Street Map")
        assert tiles, "OpenStreetMap layer missing: the sheet has to sit on a real basemap"
        # Operators are in the frame with their labels off: the point of the sheet is the
        # interaction between a fill class and a red dot, and name buffers would hide the dots.
        dots = ops.clone()
        dots.setName("ramp dots")
        dots.setLabelsEnabled(False)
        project.addMapLayer(dots, False)
        maps = {}
        for title, fname, colors in schemes:
            lay = scheme_layer(fname, colors)
            shot = os.path.join(OUTDIR, "_scratch_ramp_%s.png" % fname[:-4])
            n_tiles = TILE_HITS["n"]
            render(ext, (1100, 800),
                   [dots, lay] + visible("60.1 - Names", "60.2 - Borders",
                                         "70 - County Lines") + tiles,
                   None, tiles=True)
            got = TILE_HITS["n"] - n_tiles
            os.replace(os.path.join(OUTDIR, "_scratch.png"), shot)
            arr = np.asarray(Image.open(shot).convert("RGB")).astype(float)
            ncol = len({tuple(c) for c in arr[::37, ::41].reshape(-1, 3)})
            print("   %s: %d tile requests, %d distinct sampled colours"
                  % (fname[:-4], got, ncol))
            # Two separate claims, which the old single assert conflated (and so cried
            # wolf): the network proof, and the flatness proof.
            assert got > 0, \
                "basemap tiles did not load for %s: zero tile requests were made" % fname
            # The threshold used to be 200 distinct colours, which was tuned when the
            # basemap was opaque. At the shipped see-through setting the tiles wash out
            # toward white and a *correct* render samples fewer colours than a broken one
            # under the old rule - measured, see STATUS_WP5.md. Flat still means flat.
            assert ncol >= FLAT_CROP_COLOURS, \
                ("%s is a flat crop: %d distinct colours in %d samples with %d tiles "
                 "requested - nothing here can show a contrast between fill classes"
                 % (fname, ncol, arr[::37, ::41].size, got))
            maps[fname] = arr
            project.removeMapLayer(lay.id())
            # The same box as mask() above, NOT redness written out longhand. The previous form
            # was `B < 90 and R - B > 40`, which is a claim that operators are drawn in red: it
            # passed while the dot was #b2182b and would have reported "no operator dots" (sum 0)
            # the day the dot stopped being red, killing every scheme crop. The variable name was
            # the bug.
            # `dot_px`, deliberately not `dots`: `dots` is the operator LAYER in this function and
            # naming the mask that way handed a numpy array to setLayers() on the second scheme.
            # The corrected violet mask, NOT the retired proximity box. That box is what this
            # gate was resting on, and on this very sheet it was satisfied by 295,731 px of
            # blue-dominant shading where 3,263 px of marker exist: "the dots painted" was
            # being proved by the choropleth. See `violet_mask` for the numbers.
            dot_px = violet_mask(arr)
            assert dot_px.sum() > 200, "no operator dots in the scheme crop, %s" % fname
            print("   %s: rendered over tiles (%dx%d)" % (title, arr.shape[1], arr.shape[0]))

        def card(colors, vision, w=340):
            """The legend as the map actually paints it: swatch = fill at alpha over paper."""
            h = 40 + 46 * (len(colors) + 1)
            img = Image.new("RGB", (w, h), (255, 255, 255))
            dr = ImageDraw.Draw(img)
            dr.text((10, 8), "as painted, 40% over paper", font=font_b, fill=(20, 20, 20))
            dr.text((10, 24), "dE vs paper / vs zero ground", font=font_s, fill=(110, 110, 110))
            painted = [over(hex_rgb(c), float(_build.FILL_OPACITY)) for c in colors]
            k = 0
            for i, (lo, hi, label, _o) in enumerate(bands):
                y = 44 + 46 * i
                if lo == 0 and hi == 0:
                    base_col = np.array(ZERO_GROUND_RGB, dtype=float)
                else:
                    base_col = painted[k]
                    k += 1
                col = base_col if vision == "normal" else simulate(base_col.reshape(1, -1),
                                                                   vision)[0]
                col = tuple(int(round(v)) for v in col)
                dr.rectangle((10, y, 46, y + 30), fill=col, outline=(90, 90, 90))
                if lo == 0 and hi == 0:
                    for off in range(-24, 40, 7):    # the hatch, so zero is not mistaken for a fill
                        x0, x1 = max(10, 10 + off), min(46, 10 + off + 36)
                        dr.line([(x0, y + 30 - (x0 - 10 - off)),
                                 (x1, y + 30 - (x1 - 10 - off))], fill=ZERO_HATCH_RGB)
                    txt = "no operators"
                else:
                    txt = label
                # "vs paper" is asked the same way for every row, including zero: what a reader
                # needs to know is whether the ink is distinguishable from blank ground at all.
                paper_d = delta_e(col, PAPER_RGB)
                zero_d = delta_e(col, ZERO_GROUND_RGB)
                dr.text((54, y + 2), txt, font=font_b, fill=(20, 20, 20))
                dr.text((54, y + 18), "%.1f / %.1f" % (paper_d, zero_d), font=font_s,
                        fill=(110, 110, 110))
            return img

        font_b = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 17)
        font_s = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14)
        visions = ("normal", "deuteranopia", "protanopia")
        for title, fname, colors in schemes:
            arr = maps[fname]
            metrics = scheme_metrics(colors, float(_build.FILL_OPACITY))
            mw, mh = arr.shape[1], arr.shape[0]
            rows = []
            for v in visions:
                sim = arr if v == "normal" else simulate(arr, v)
                mimg = Image.fromarray(sim.astype("uint8")).resize((660, int(660 * mh / mw)))
                cimg = card(colors, v).resize((300, mimg.height))
                rows.append((v, mimg, cimg))
            w = 660 + 300 + 30
            sheet = Image.new("RGB", (w, 96 + sum(r[1].height for r in rows) + 20 * len(rows)),
                              (255, 255, 255))
            dr = ImageDraw.Draw(sheet)
            dr.text((12, 8), title, font=ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 24), fill=(20, 20, 20))
            worst = "  ".join("%s dE %.1f" % (v[:5], metrics[v][0]) for v in visions)
            dr.text((12, 40), "worst-case class separation as painted: " + worst,
                    font=font_s, fill=(60, 60, 60))
            dr.text((12, 62), "crop: %s, OpenStreetMap tiles under, fills at %s"
                    % (anchor_desc, _build.FILL_OPACITY), font=font_s, fill=(60, 60, 60))
            y = 96
            for v, mimg, cimg in rows:
                dr.text((12, y - 2), v, font=font_b, fill=(20, 20, 20))
                sheet.paste(mimg, (0, y + 18))
                sheet.paste(cimg, (680, y + 18))
                y += 18 + mimg.height + 20
            sheet.save(os.path.join(OUTDIR, fname))
            print("   saved %s  %s  worst dE normal %.1f / deuter %.1f / protan %.1f"
                  % (fname, sheet.size, metrics["normal"][0], metrics["deuteranopia"][0],
                     metrics["protanopia"][0]))
            for v in visions:
                i, j = metrics[v][1]
                print("      %-13s worst pair: %r vs %r (dE %.1f)"
                      % (v, positive[i][2], positive[j][2], metrics[v][0]))

        # contact sheet: same crop, three schemes, three visions, one grid
        tile_w = 560
        grid = Image.new("RGB", (3 * tile_w + 40, 150 + 3 * int(tile_w * 0.727) + 60),
                         (255, 255, 255))
        gd = ImageDraw.Draw(grid)
        for c, (title, fname, colors) in enumerate(schemes):
            arr = maps[fname]
            gd.text((12 + c * (tile_w + 10), 8), title,
                    font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                                            19), fill=(20, 20, 20))
            metrics = scheme_metrics(colors, float(_build.FILL_OPACITY))
            gd.text((12 + c * (tile_w + 10), 34),
                    "  ".join("%s %.1f" % (v[:5], metrics[v][0]) for v in visions),
                    font=font_s, fill=(90, 90, 90))
            for r, v in enumerate(visions):
                sim = arr if v == "normal" else simulate(arr, v)
                im = Image.fromarray(sim.astype("uint8")).resize(
                    (tile_w, int(tile_w * arr.shape[0] / arr.shape[1])))
                grid.paste(im, (10 + c * (tile_w + 10), 150 + r * int(tile_w * 0.727)))
                gd.text((14 + c * (tile_w + 10), 152 + r * int(tile_w * 0.727)), v,
                        font=font_s, fill=(255, 255, 255))
        gd.text((12, 122), "rows: normal / deuteranopia / protanopia   ·   crop: %s on OSM "
                "tiles   ·   fills at %s" % (anchor_desc, _build.FILL_OPACITY),
                font=font_s, fill=(60, 60, 60))
        grid.save(os.path.join(OUTDIR, "ramp_comparison_contact_sheet.png"))
        print("   saved ramp_comparison_contact_sheet.png  %s" % (grid.size,))
        project.removeMapLayer(dots.id())
        for title, fname, colors in schemes:
            os.remove(os.path.join(OUTDIR, "_scratch_ramp_%s.png" % fname[:-4]))
        print("   NOTE: the project file was not modified; these renderers exist only in this "
              "script's memory")

    print("\n[10] shading schemes, %d%% alpha, real basemap, three vision types"
          % round(float(_build.FILL_OPACITY) * 100))
    ramp_sheet()

    print("\nSUMMARY mcds=%d township_labels_aoi=%d/308 operators=%d"
          % (len(feature_names), drawn, ops.featureCount()))
    print("NOTE: the .qgz was NOT modified by this script (the alternate cut C renderer and "
          "the decluttering comparison are in memory only)")
    for junk in ("_scratch_base.png", "_scratch_cut.png"):   # census inputs, not deliverables
        q = os.path.join(OUTDIR, junk)
        if os.path.exists(q):
            os.remove(q)
    scratch = os.path.join(OUTDIR, "_scratch.png")     # measurement input, not a deliverable
    if os.path.exists(scratch):
        os.remove(scratch)
    published = sorted(os.path.basename(x) for x in glob.glob(os.path.join(OUTDIR, "*.png")))
    print(f"published proof set on disk: {len(published)} PNG(s) in gis/proof/, "
          f"each named in gis/STATUS_WP5.md section 0a; "
          f"{len(glob.glob(os.path.join(OUTDIR, 'phase_a_stub', '*.png')))} archived renders "
          f"not counted")
    sys.stdout.flush()          # os._exit discards the buffer; see the QGIS crash workaround
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
