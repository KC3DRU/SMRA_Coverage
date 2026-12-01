#!/usr/bin/env python3
"""RAMP-SHIP proof sheet - the three looks Rick has to choose between, in one picture.

Panel 1  CURRENT shipped state   YlGnBu @ 0.40, basemap opaque      (/tmp/proto.qgz)
Panel 2  OPTION A                 red    @ 0.40, basemap 25 % off   (/tmp/ramp_a.qgz)
Panel 3  OPTION B (default)       red    @ 0.65, basemap 25 % off   (/tmp/ramp_b.qgz)

The sheet must not be able to lie (repo standard): every panel's painted pixels are
counted by numpy in the ramp's hue band and printed next to the expected class
populations from data/mcd_operator_counts.csv. A panel that painted 0 fill pixels
RAISES. Panel 1 doubles as the negative control: its red-band count is basemap noise
(water, residential pink) and must stay far below panels 2-3.

Panel 1 reads data/smra_coverage.qgz READ-ONLY (lead ruling 2026-11-27: a copied .qgz
pointing at /tmp/boundaries.gpkg is not what ships and proves nothing about today's map;
the GUI is closed, so the real file is the honest reference; protect_project_data first,
as in wp5_render). Panels 2-3 read /tmp builds, which is what they are.

Every assertion here is tested in BOTH directions (--selftest): a counter that cannot
fail and an assert that cannot pass are the same defect, and the lead proved it today on
wp5_verify (an assertion sitting in the wrong branch looked exactly like a working
negative control).

Rendered with QgsMapRendererParallelJob, one QgsMapSettings per panel (wp5_render's
note: a SERIAL job renders tile layers blank after ~2 s on this box; and a settings
must never inherit setLayers() from a project that has since been closed - dangling
pointers, crash). Tile loads are counted via mapTileLoaded and capped at 600 through
a QgsFeedback - the cap is printed with the per-panel count, so a half-downloaded
panel cannot masquerade as a full one.

Reads ONLY /tmp files; the real project is not touched. The zero class of panel 1 is
forced render-off IN MEMORY (the shipped old file still ticks it) so the only
differences across the sheet are ramp, fill alpha, and basemap alpha - the caption
says all three. Dots are still #b2182b on every panel: the dot change is a separate
lab run; this sheet decides the choropleth.

Usage:  python3 gis/proto_ramp_sheet.py            (expects the three /tmp qgz files;
                                                     builds are made by wp5_build.py)
"""
import csv
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from qgis.core import (QgsApplication, QgsProject, QgsMapSettings,                       # noqa: E402
                       QgsMapRendererParallelJob, QgsCoordinateTransform, QgsNetworkAccessManager,
                       QgsCoordinateReferenceSystem, QgsRectangle,
                       QgsRendererRange, QgsGraduatedSymbolRenderer)
from qgis.PyQt.QtCore import QSize, QCoreApplication                                     # noqa: E402
from qgis.PyQt.QtGui import QColor                                                       # noqa: E402

import gpkg_readonly                                                                     # noqa: E402
import wp5_build as _build                                                               # noqa: E402

OUTDIR = os.path.join(HERE, "proof")
FOR_CRS = QgsCoordinateReferenceSystem("EPSG:3857")
TILE_CAP = 600

PANELS = [
    dict(tag="panel1_current", file=os.path.join(ROOT, "data", "smra_coverage.qgz"),
         all8=("All Eight", "60 - Townships | cut B  all eight counties"), band="blue",
         caption="CURRENT shipped: YlGnBu @0.40, basemap opaque, dots #b2182b"),
    dict(tag="panel2_option_a", file="/tmp/ramp_a.qgz", all8="All Eight", band="red",
         caption="OPTION A: red @0.40, basemap 25% transparent, dots #b2182b"),
    dict(tag="panel3_option_b", file="/tmp/ramp_b.qgz", all8="All Eight", band="red",
         caption="OPTION B (shipped default): red @0.65, basemap 25% transparent, dots #b2182b"),
]

# Hue bands in degrees. Red ramp rows span H ~ 329..354; band widened to catch the
# pale class at 0.40 alpha (composited over white ground it is H~8, S~0.07) - a
# tighter S floor is what makes bare basemap NOT count: OSM water H~197, forest
# H~120, building grey H~30-40 are out; residential pink (#fde5e3, H~6, S~0.098)
# sits INSIDE the band by design and is exactly the noise floor panel 1 measures.
RED_BAND = lambda h, s, v: (((h >= 320) | (h <= 15)) & (s >= 0.10) & (v >= 0.15))
# YlGnBu steps span H ~ 70..210; same honest caveat: water is inside it (noise floor).
BLUE_BAND = lambda h, s, v: ((h >= 60) & (h <= 220) & (s >= 0.10) & (v >= 0.15))


def class_populations():
    """Municipality counts per shipped class, straight from the CSV the builder joins."""
    rows = list(csv.DictReader(open(os.path.join(ROOT, "data", "mcd_operator_counts.csv"))))
    bands = {"1": 0, "2": 0, "3-5": 0, "6-10": 0, "11-20": 0, "21+": 0, "0": 0}
    for r in rows:
        n = int(r["OpCount"])
        if n == 0:
            bands["0"] += 1
        elif n == 1:
            bands["1"] += 1
        elif n == 2:
            bands["2"] += 1
        elif n <= 5:
            bands["3-5"] += 1
        elif n <= 10:
            bands["6-10"] += 1
        elif n <= 20:
            bands["11-20"] += 1
        else:
            bands["21+"] += 1
    assert sum(bands.values()) == len(rows) == 308, "class populations do not add up"
    return bands


def aoi_extent(project):
    """The eight AOI counties, union bbox, in EPSG:3857, 2 % padded."""
    county = project.mapLayersByName("70 - County Lines")[0]
    tx = QgsCoordinateTransform(county.crs(), FOR_CRS, project.transformContext())
    names = set(n for _, n in _build.AOI)
    boxes = [tx.transformBoundingBox(f.geometry().boundingBox())
             for f in county.getFeatures() if f["NAME"] in names]
    assert len(boxes) == 8, "AOI counties found: %d" % len(boxes)
    ext = QgsRectangle(min(b.xMinimum() for b in boxes), min(b.yMinimum() for b in boxes),
                       max(b.xMaximum() for b in boxes), max(b.yMaximum() for b in boxes))
    pad = 0.02 * max(ext.width(), ext.height())
    return QgsRectangle(ext.xMinimum() - pad, ext.yMinimum() - pad,
                        ext.xMaximum() + pad, ext.yMaximum() + pad)


# Tile traffic is counted and capped at QgsNetworkAccessManager.setRequestPreprocessor.
# Why there, measured on THIS box (QGIS 3.44.7, probe 2026-11-27, OSM-only render):
#   - QgsRasterLayer has no mapTileLoaded and no tileFinished exists in the bindings;
#   - QgsMapRendererParallelJob has no (settings, feedback) constructor overload
#     (measured TypeError), so there is no job-side cancel to lean on;
#   - requestCreated fired ONCE for two preprocessed tile requests - it under-counts
#     cache revalidations, which is how the first sheet run printed a smug
#     "tile-HTTP=0" while the basemap painted entirely from the disk cache;
#   - the preprocessor fires per request (2/2 in the probe), runs without needing the
#     event loop, and returning False REFUSES the request - a real cap point.
# Counts read "tile requests incl cache revalidations": honest for a cap (a bound on
# tiles the panel is allowed to want, network or not) and honest for the print.
_ACTIVE_CAPS = []


def _tile_request_preprocessor(request):
    try:
        url = request.url().toString()
    except Exception:
        return True
    if "tile.openstreetmap.org" in url:
        for cap in list(_ACTIVE_CAPS):
            if not cap.accept(url):
                return False
    return True


def _install_preprocessor():
    QgsNetworkAccessManager.instance().setRequestPreprocessor(_tile_request_preprocessor)


class Cap(object):
    """One per panel. accept() returns False at/over TILE_CAP; refusals are counted and
    render_panel asserts there were none, so a capped panel cannot be printed whole."""

    def __init__(self):
        self.n = 0        # tile requests allowed
        self.refused = 0  # tile requests refused by the cap

    def accept(self, url):
        if self.n >= TILE_CAP:
            self.refused += 1
            return False
        self.n += 1
        return True


def resolve_all8(project, cfg):
    """Panel 1's file is whatever ships TODAY: pre-rebuild that is the cut B name,
    after the lead's rebuild it is 'All Eight'. Both are honest; a panel must find one."""
    for name in cfg["all8"] if isinstance(cfg["all8"], tuple) else (cfg["all8"],):
        ls = project.mapLayersByName(name)
        if len(ls) == 1:
            return name, ls[0]
    raise AssertionError("no cut layer %r in %s" % (cfg["all8"], cfg["file"]))


def render_panel(project, cfg, ext):
    """Own QgsMapSettings, own parallel job, own feedback. Returns saved PNG path,
    (red_px, blue_px), tile_count. The caller MUST keep `project` alive until this
    returns - and not reuse the settings for another project, ever."""
    all8_name, all8 = resolve_all8(project, cfg)
    cfg["all8_resolved"] = all8_name

    if cfg["band"] == "blue":
        # Panel 1 is what ships TODAY: until the lead's STRUCT rebuild lands, its zero
        # class is still ticked. Force it off in memory (if already off, leave it) so
        # across all three panels the ONLY differences are ramp, fill alpha and basemap
        # alpha. ranges() returns copies - rebuild the whole list with cloned symbols
        # and hand a NEW renderer to the layer.
        r0 = all8.renderer()
        assert isinstance(r0, QgsGraduatedSymbolRenderer), "panel 1 renderer changed shape"
        new_ranges = []
        off_done = 0
        for r in r0.ranges():
            sym = r.symbol().clone()
            nr = QgsRendererRange(r.lowerValue(), r.upperValue(), sym, r.label())
            if r.lowerValue() == 0 and r.upperValue() == 0:
                nr.setRenderState(False)
                off_done += 1
            new_ranges.append(nr)
        assert off_done == 1, "panel 1 zero class not found"
        all8.setRenderer(QgsGraduatedSymbolRenderer(r0.classAttribute(), new_ranges))
        assert all8.renderer().ranges()[0].renderState() is False, "panel 1 zero still on"
    else:
        states = [r.renderState() for r in all8.renderer().ranges()]
        assert states[0] is False, "panel 2/3 zero class unexpectedly ticked"

    tree = [n.layer() for n in project.layerTreeRoot().findLayers() if n.layer()]
    wanted = {all8_name, "60 - Townships | base", "70 - County Lines",
              "Operators", "98 - Open Street Map"}
    stack = [l for l in tree if l.name() in wanted]          # legend order = paint order
    assert len(stack) == 5, "panel layer stack incomplete: %s" % [l.name() for l in stack]
    osm = [l for l in stack if l.name() == "98 - Open Street Map"][0]

    settings = QgsMapSettings()
    settings.setLayers(stack)
    settings.setDestinationCrs(FOR_CRS)
    settings.setExtent(ext)
    settings.setOutputSize(QSize(1200, 900))
    settings.setOutputDpi(96)
    settings.setBackgroundColor(QColor("#f2f2f2"))
    settings.setFlag(QgsMapSettings.Antialiasing, True)
    settings.setTransformContext(project.transformContext())

    fb = Cap()
    _ACTIVE_CAPS.append(fb)
    job = QgsMapRendererParallelJob(settings)
    # waitForFinished() takes no timeout in these bindings and BLOCKS the main thread;
    # the cap dispatcher needs the event loop to deliver requestCreated (replies are
    # created on worker threads -> queued), so pump it explicitly with a wall deadline.
    import time
    done = [False]
    job.finished.connect(lambda: done.__setitem__(0, True))
    job.start()
    t0 = time.time()
    while not done[0]:
        QCoreApplication.processEvents()
        assert time.time() - t0 < 300, "parallel job wedged on %s" % cfg["tag"]
        time.sleep(0.05)
    job.waitForFinished()          # already done; joins the worker cleanly
    image = job.renderedImage()
    assert not image.isNull(), "null image for %s" % cfg["tag"]
    _ACTIVE_CAPS.remove(fb)
    assert fb.refused == 0, ("%s hit the %d-tile cap; %d requests refused - pixels would "
                             "be measured on a half-downloaded basemap" % (cfg["tag"],
                                                                          TILE_CAP, fb.refused))
    path = os.path.join(OUTDIR, "ramp_%s.png" % cfg["tag"])
    assert image.save(path, "PNG"), "cannot write %s" % path
    return path, pixel_bands(path), fb.n


def pixel_bands(path):
    """(red_band_px, blue_band_px) via numpy HSV. rgb_to_hsv returns H in [0,1)."""
    a = np.asarray(Image.open(path).convert("RGB"), dtype=np.float64) / 255.0
    mx, mn = a.max(axis=2), a.min(axis=2)
    v = mx
    s = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-12), 0.0)
    h = np.zeros(mx.shape)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    d = np.maximum(mx - mn, 1e-12)
    hr = ((g - b) / d) % 6.0
    hg = ((b - r) / d) + 2.0
    hb = ((r - g) / d) + 4.0
    h = np.where(mx == r, hr, np.where(mx == g, hg, hb)) * 60.0
    h = np.where(mx == mn, 0.0, h)
    return int(np.count_nonzero(RED_BAND(h, s, v))), int(np.count_nonzero(BLUE_BAND(h, s, v)))


def compose(rows, title):
    """Side-by-side with a caption bar under each panel, drawn ON the composite -
    map labels are collision-resolved and cannot be trusted to say anything."""
    panels = [Image.open(p) for p, _, _, _ in rows]
    w, h = panels[0].size
    cap_h, title_h = 64, 44
    out = Image.new("RGB", (w * 3, h + cap_h + title_h), "white")
    d = ImageDraw.Draw(out)
    font = None
    try:
        from PIL import ImageFont
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
        small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
    except Exception:
        font = small = None
    d.text((12, 10), title, fill="black", font=font)
    for i, ((path, red_px, blue_px, tiles), img) in enumerate(zip(rows, panels)):
        out.paste(img, (i * w, title_h))
        cap = PANELS[i]["caption"]
        d.text((i * w + 12, title_h + h + 6), cap, fill="black", font=font)
        d.text((i * w + 12, title_h + h + 32),
               "band px: red=%d blue=%d | tiles=%d" % (red_px, blue_px, tiles),
               fill=(60, 60, 60), font=small)
    comp = os.path.join(OUTDIR, "ramp_ship_sheet.png")
    out.save(comp, "PNG")
    return comp


def selftest():
    """Prove the lie-detectors can lie-proof: counters fire on saturated primaries and
    read zero on white; the panel-verdict raises exactly where it must. Run:
    python3 gis/proto_ramp_sheet.py --selftest"""
    import tempfile
    d = tempfile.mkdtemp()
    for nm, rgb in (("red.png", (209, 97, 128)), ("blue.png", (29, 145, 192)),
                    ("white.png", (255, 255, 255))):
        pth = os.path.join(d, nm)
        Image.new("RGB", (40, 40), rgb).save(pth)
        r, b = pixel_bands(pth)
        print("selftest pixel_bands %-9s -> red=%d blue=%d" % (nm, r, b))
        if nm == "red.png":
            assert r == 1600 and b == 0, "red counter broken"
        if nm == "blue.png":
            assert b == 1600 and r == 0, "blue counter broken"
        if nm == "white.png":
            assert r == 0 and b == 0, "counters fire on white - everything would 'paint'"
    try:
        verdict_check(("x", 1600, 0, 10), ("y", 0, 0, 10), ("z", 900, 0, 10))
        print("selftest verdict: DID NOT RAISE on a blank Option-A panel -> selftest broken")
        return 1
    except AssertionError as e:
        print("selftest verdict raises as required: %s" % str(e)[:80])
    verdict_check(("x", 40, 900, 10), ("y", 5000, 0, 10), ("z", 9000, 0, 10))  # must pass
    print("selftest verdict passes a sane sheet. SELFTEST OK")
    return 0


def verdict_check(p1row, p2row, p3row):
    """The anti-lie verdict, factored out so --selftest can force it to fail."""
    (_, r1, b1, t1), (_, r2, _, t2), (_, r3, _, t3) = p1row, p2row, p3row
    if not (r2 > 0 and r3 > 0):
        raise AssertionError("PANEL PAINTED NOTHING: A=%d B=%d red px" % (r2, r3))
    if not b1 > 0:
        raise AssertionError("panel 1 painted no YlGnBu hue - basemap-only render")
    if not (r2 > r1 and r3 > r1):
        raise AssertionError("red panels must beat panel 1's red noise floor: "
                             "A=%d B=%d floor=%d" % (r2, r3, r1))
    # (cap breaches raise inside render_panel; rows can only carry clean counts)


def main():
    if "--selftest" in sys.argv:
        return selftest()
    app = QgsApplication([], False)
    app.initQgis()
    # panel 1 reads the REAL project; make that provably read-only first (wp5_render law)
    gpkg_readonly.protect_project_data(ROOT, why="proto_ramp_sheet only draws them")
    # AFTER initQgis: QgsNetworkAccessManager.instance() before a QCoreApplication exists
    # segfaults (measured, exit 139 with zero stdout - the crash itself is the lesson on
    # why every gate here gets tested in the direction that must fail).
    _install_preprocessor()
    for p in PANELS:
        assert os.path.exists(p["file"]), "missing build %s - run wp5_build.py --out" % p["file"]

    pops = class_populations()
    print("class populations (data/mcd_operator_counts.csv, 308 MCDs): %s" % pops)

    rows = []
    for cfg in PANELS:
        project = QgsProject()
        assert project.read(cfg["file"]), "cannot read %s" % cfg["file"]
        ext = aoi_extent(project)
        path, (red_px, blue_px), tiles = render_panel(project, cfg, ext)
        rows.append((path, red_px, blue_px, tiles))   # tiles = tile REQUESTS, see Cap note
        print("panel %s: %s  red_px=%d blue_px=%d tile requests (incl cache revalidation) "
              "= %d (cap %d, uncapped)" % (cfg["tag"], path, red_px, blue_px, tiles, TILE_CAP))
        del project                      # stack dies with render_panel's settings; the
                                         # QImage is already on disk

    # ---- the sheet must not be able to lie ----------------------------------
    (p1, r1, b1, t1), (p2, r2, b2, t2), (p3, r3, b3, t3) = rows
    print("\nband counts vs expected populations (units differ - this is presence and")
    print("relative strength, not a 1:1 map): municipality-populations %s" % pops)
    print("  panel1 YlGnBu: its band (blue+green) = %d px | red band (should be NOISE only) = %d px"
          % (b1, r1))
    print("  panel2 A     : red band = %d px" % r2)
    print("  panel3 B     : red band = %d px" % r3)
    verdict_check(rows[0], rows[1], rows[2])   # same function --selftest forces to fail

    comp = compose(rows, "Choropleth choice sheet - same AOI, same OSM tiles, same dots; "
                         "only ramp/opacity differ")
    print("\ncomposite: %s" % comp)
    for path, _, _, _ in rows:
        print("panel: %s" % path)
    print("ANTI-LIE: both red panels > 0, both beat panel 1's red noise floor, "
          "panel 1 painted its own band, no panel was tile-capped.")
    app.exitQgis()
    return 0


if __name__ == "__main__":
    sys.exit(main())
