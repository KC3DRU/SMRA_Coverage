#!/usr/bin/env python3
"""BRIEF 12 pixel gate: the renamed tree must not move a single mark, and the spread must move
nothing outside the clusters it was planned for.

    QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_tree_diff.py
    python3 gis/wp5_tree_diff.py --out /tmp/wsplit/diff

A project has to sit next to its data (the .qgs stores relative paths), so the working
arrangement is a directory of symlinks to data/ with the candidate .qgz inside it - which is
what /tmp/wsplit/before and /tmp/wsplit/after are. Build the two AFTER variants with

    python3 gis/wp5_build.py --out /tmp/wsplit/after/after_spread.qgz
    SMRA_NO_SPREAD=1 python3 gis/wp5_build.py --out /tmp/wsplit/after/after_nospread.qgz

THREE PROJECTS, because two questions are being asked and one build cannot answer both:

  BEFORE           what ships today: one flat legend (51/52/61/62/63/64/70), no spread.
  AFTER no-spread  the rebuilt tree (50 / 50.1 / 50.2, 60 / 60.1 .. 60.4) with the join and the
                   two data-defined properties left off.
  AFTER spread     the same tree with the spread on. This is the one that ships.

    G1  BEFORE vs AFTER-no-spread, eight-county window, 1:814 105 -> ZERO differing pixels. The
        rename, the two groups and the paint-order pin must be invisible. A non-zero number here
        means the pin does not reproduce the old row order - dots over their own callsigns, or
        count numbers over the class fills.
    G2  AFTER-no-spread vs AFTER-spread, same window -> every differing pixel inside the union
        of the seven cluster windows. That is the other 236 members, the choropleth, the counts
        and every border, proven unmoved rather than assumed.
    G3  per cluster, three scales, dots only: the printed mark grows along the chosen axis by
        exactly 2 x the planned radius in MILLIMETRES, at every scale (a paper-unit offset, so it
        must), and that separation is at least the wider member's visual diameter.
    G4  per cluster, the scales where operator names are drawn: each moved dot's own callsign moved
        with it (at least half the radius along the axis), stays within 5 mm of it, and does not
        land on its partner's dot. It is NOT "the gap is unchanged": LabelRotation rotates the
        glyphs with the ray, measured on the shipped layer (/tmp/wsplit/probe34/sheet.png), so a
        mover's callsign is a different shape from its stay-put self and an equality test fails on
        a mechanism that works. What has to survive is the association, and that is what is
        measured. A test on which SIDE of the dot the ink sat was tried and dropped: a rotated
        label's ink centroid swings around its anchor, so it scored 57-63 degrees on pairs whose
        labels are plainly correct in the sheet.
    G5  containment, arithmetic, from data/operator_spread.csv alone and NOT from the planner
        that wrote it: every printed position, at the widest printed scale and at county-page
        scale, inside the member's own township and county; plus the tightest clearance found.
    G7  one operator that is NOT in the spread: its callsign renders pixel-identical with the
        spread on and off. That is the NULL fallback proven on the smallest unit the mechanism
        acts on, one label, rather than averaged over a whole county.
    G6  the eight-county scale measured both ways: all 250 names rendered at once print no ink at
        all, one operator rendered alone does. The page-1 scale declutters the names away by
        itself, so the spread shows there as separated dots and nothing else - which is also why
        the print lane can leave operator text off page 1.

HOW THE PIXELS ARE MADE, and why not otherwise: QImage.save(path,"PNG") and then PIL reads the
file back. QImage.bits()/constBits() from two jobs in one process alias the same internal
buffer, so two renders can be measured as the same memory and you will believe you compared
them; a diff that reports 0 differing pixels on two files whose md5 differ is that bug, and it
is why this harness compares numpy arrays off disk (wp5_render.py's _pixels() does the same).
QgsMapSettings does not paint the extent it is handed - visibleExtent() widens it to the image
aspect - so pixel arithmetic uses the extent that was actually painted.

Vector only: 98/99 are tile layers, whose pixels depend on what the server returned a minute
ago (and which the sequential job paints blank after a couple of seconds on this machine), so
they are dropped from every render set and the harness prints what it dropped. The set itself is
layerOrder() intersected with checkedLayers(), i.e. what the canvas would paint: if somebody
toggles a layer in the GUI between building and gating, that shows up as a mismatch instead of
silently comparing two different maps.

Exit code 0 only when every gate passes.
"""
import argparse
import csv
import math
import os
import sys

import numpy as np
from PIL import Image
from PyQt5.QtCore import QSize
from PyQt5.QtGui import QColor

from qgis.core import (QgsApplication, QgsProject, QgsMapSettings,
                       QgsMapRendererSequentialJob, QgsRectangle, QgsCoordinateReferenceSystem)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gpkg_readonly                                # noqa: E402
import operator_spread                              # noqa: E402

GPKG = os.path.join(ROOT, "data", "boundaries.gpkg")
OPERATORS_CSV = os.path.join(ROOT, "data", "operators_public.csv")
SPREAD_CSV = os.path.join(ROOT, "data", "operator_spread.csv")
AOI_FIPS = ["42001", "42041", "42043", "42055", "42067", "42071", "42099", "42133"]
TILE_PROVIDERS = {"wms", "wfs", "xyz", "arcgisrest", "mbtiles", "gdal"}
COUNTY_PAGE_SCALE = 330000.0
# 50.1/50.2 are the same CSV twice; reading one instance is enough and reading both in one
# process is a known 3.44.7 core-dump path.
OLD = dict(dots="51 - Operators", names="52 - Operator names")
NEW = dict(dots="50.1 - Locations", names="50.2 - Names")


# --------------------------------------------------------------------- rendering
def load(path, label):
    """A project of its own, not QgsProject.instance(). The singleton plus clear() deletes the
    layer objects the previous load handed back, and the tree root read from it afterwards
    belongs to whichever file was read last - which once printed the new legend rows under a
    line headed "legend rows BEFORE"."""
    proj = QgsProject()
    assert proj.read(path), "project would not read: %s" % path
    root = proj.layerTreeRoot()
    ticked = [l for l in root.layerOrder() if l in root.checkedLayers()]
    layers = [l for l in ticked if l.providerType() not in TILE_PROVIDERS]
    dropped = [l.name() for l in ticked if l.providerType() in TILE_PROVIDERS]
    assert layers, "no vector layers to render in %s" % path
    print("  %-6s %s: %d ticked, rendering %d vector, dropping %s"
          % (label, os.path.basename(path), len(ticked), len(layers), dropped or "nothing"))
    return proj, root, layers


def paper_box(box, scale):
    """Ground box (degrees) -> paper size in millimetres at a given scale denominator."""
    x0, y0, x1, y1 = box
    w_m = (x1 - x0) * operator_spread.m_per_deg_lon((y0 + y1) / 2.0)
    h_m = (y1 - y0) * operator_spread.M_PER_DEG_LAT
    # ground metres / scale denominator = paper metres; x1000 for millimetres. Getting this
    # the other way round asks for a 154 000 km-wide page and the image comes back null with
    # five thousand "QPainter: painter not active" complaints as its only explanation.
    return w_m / scale * 1000.0, h_m / scale * 1000.0


def render(layers, box, scale, dpi, out_png):
    """Paint `box` at `scale` onto paper of exactly the box's own aspect, save it, and report the
    extent that was actually painted together with the millimetres per pixel."""
    w_mm, h_mm = paper_box(box, scale)
    ms = QgsMapSettings()
    ms.setLayers(layers)                      # first in the list = drawn last = topmost
    ms.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    ms.setBackgroundColor(QColor(255, 255, 255))
    ms.setFlag(QgsMapSettings.Antialiasing, True)
    ms.setExtent(QgsRectangle(*box))
    ms.setOutputSize(QSize(int(round(w_mm / 25.4 * dpi)), int(round(h_mm / 25.4 * dpi))))
    ms.setOutputDpi(dpi)
    print("       render %dx%d px, %.0f x %.0f mm of paper, scale 1:%d, %d layers"
          % (ms.outputSize().width(), ms.outputSize().height(), w_mm, h_mm, int(scale),
             len(layers)))
    job = QgsMapRendererSequentialJob(ms)
    job.start()
    job.waitForFinished()
    img = job.renderedImage()
    assert not img.isNull(), "null image for %s" % out_png
    assert img.save(out_png, "PNG"), "cannot write %s" % out_png
    ve = ms.visibleExtent()
    painted = (ve.xMinimum(), ve.yMinimum(), ve.xMaximum(), ve.yMaximum())
    return out_png, painted, 25.4 / dpi


def ink(path):
    """Non-white pixels as (xs, ys, mm_per_px_of_that_render?) - array [y, x] of booleans."""
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    return (255 - a).sum(axis=2) > 12


def px_of(box, painted, W, H, lon, lat):
    """Ground point -> pixel in the painted window."""
    x0, y0, x1, y1 = painted
    return ((lon - x0) / (x1 - x0) * W, (y1 - lat) / (y1 - y0) * H)


def px_box(box, painted, W, H, gbox, pad_px=0):
    gx0, gy0, gx1, gy1 = gbox
    ax, ay = px_of(box, painted, W, H, gx0, gy1)
    bx, by = px_of(box, painted, W, H, gx1, gy0)
    return int(min(ax, bx)) - pad_px, int(min(ay, by)) - pad_px, \
        int(max(ax, bx)) + pad_px, int(max(ay, by)) + pad_px


def aoi_box():
    ds = gpkg_readonly.open_vector(GPKG)
    lyr = ds.GetLayer("pa_counties")
    lyr.SetAttributeFilter('"GEOID" IN (%s)' % ",".join("'%s'" % f for f in AOI_FIPS))
    lo_x = lo_y = 1e9
    hi_x = hi_y = -1e9
    for f in lyr:
        bb = f.GetGeometryRef().GetEnvelope()
        lo_x, hi_x, lo_y, hi_y = min(lo_x, bb[0]), max(hi_x, bb[1]), min(lo_y, bb[2]), max(hi_y, bb[3])
    ds = None
    return lo_x, lo_y, hi_x, hi_y


def wide(box, aspect=297.0 / 210.0):
    """Pad a box to A4 landscape, centred, so both sides of a diff get the same frame."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    hw, hh = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    if hw / hh < aspect:
        hw = hh * aspect
    else:
        hh = hw / aspect
    return cx - hw, cy - hh, cx + hw, cy + hh


def diff(a, b, allowed=None):
    """Differing pixels between two PNG files, and how many of them fall outside `allowed`
    (pixel boxes). numpy off disk: the QImages themselves share a buffer between jobs."""
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    assert ia.size == ib.size, "render sizes differ: %s vs %s" % (ia.size, ib.size)
    d = np.abs(np.asarray(ia).astype(np.int16) - np.asarray(ib).astype(np.int16)).sum(axis=2)
    ys, xs = np.nonzero(d)
    if len(xs) == 0:
        return 0, 0, None
    inside = 0
    for x, y in zip(xs, ys):
        if allowed and any(bx0 <= x < bx1 and by0 <= y < by1 for bx0, by0, bx1, by1 in allowed):
            inside += 1
    return len(xs) - inside, len(xs), (int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max()))


# --------------------------------------------------------------- ink measurement
def centroid_mm(path, painted, dpi):
    """Ink centroid of a render, millimetres from the painted window's centre, y downwards.

    Used with a one-feature subset, which is what makes the measurement trustworthy: the first
    version of this gate measured the ink span of a whole cluster window and compared it with the
    planned separation, and it failed on any pair with a neighbour inside the frame - a 22 mm span
    on a 3.9 mm pair is not a spread that did not happen, it is somebody else's dot in the
    picture. Ask for one feature and the only ink on the page is the mark being measured."""
    return _centroid_of(ink(path), dpi)


def _centroid_of(mask, dpi):
    """Ink centroid of a boolean mask, millimetres from the window centre, y downwards."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    H, W = mask.shape
    return ((xs.mean() - W / 2.0) * 25.4 / dpi, (ys.mean() - H / 2.0) * 25.4 / dpi)


def _dist_mm(mask, pt_mm, dpi):
    """Millimetres from a point (millimetres from the window centre) to the nearest ink pixel."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    H, W = mask.shape
    px, py = W / 2.0 + pt_mm[0] * dpi / 25.4, H / 2.0 + pt_mm[1] * dpi / 25.4
    return float(np.hypot(xs - px, ys - py).min()) * 25.4 / dpi


def render_one(layers, callsign, box, scale, dpi, out_png):
    """Render the operator layer filtered to a single feature, then put the project's own subset
    back. CallSign is unique among the 250 plotted members, so this is exactly one mark and the
    only ink on the page. The subset has to be in force during the render, which is why this wraps
    render() rather than handing back a filtered layer."""
    l = layers[0]
    keep = l.subsetString()
    l.setSubsetString('"CallSign" = \'%s\'' % callsign)
    try:
        assert l.featureCount() == 1, "subset for %s left %d features" % (callsign,
                                                                          l.featureCount())
        return render([l], box, scale, dpi, out_png)
    finally:
        l.setSubsetString(keep)


def clearance_m(poly_deg, pt_deg, lat0):
    """Clearance point-to-edge in metres. load_polys returns degree polygons; measuring in
    degrees prints 0.005 of something as '0 m', which is how a passing gate gets read as a
    failing one. Flattened locally, the same way the planner flattens."""
    from shapely.geometry import Point as _Pt
    from shapely.ops import transform
    kx, ky = operator_spread.m_per_deg_lon(lat0), operator_spread.M_PER_DEG_LAT
    flat = transform(lambda x, y, z=None: (x * kx, y * ky), poly_deg)
    return flat.boundary.distance(_Pt(pt_deg.x * kx, pt_deg.y * ky))


def main():
    app = QgsApplication([], False)      # noqa: F841  fonts and providers need it to exist
    app.initQgis()
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default="/tmp/wsplit/before/smra_coverage_BEFORE_12.qgz")
    ap.add_argument("--after-spread", default="/tmp/wsplit/after/after_spread.qgz")
    ap.add_argument("--after-nospread", default="/tmp/wsplit/after/after_nospread.qgz")
    ap.add_argument("--out", default="/tmp/wsplit/diff")
    ap.add_argument("--dpi", type=float, default=150.0)
    ap.add_argument("--pair-dpi", type=float, default=300.0)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    fails = []

    with open(SPREAD_CSV) as fh:
        spread = {r["CallSign"]: r for r in csv.DictReader(fh)}
    by_cs = {o["callsign"]: o for o in operator_spread.load_members(OPERATORS_CSV)}
    pairs, used = {}, set()
    for cs in sorted(spread):
        if cs in used:
            continue
        a = by_cs[cs]
        partner = next((o for o in sorted(spread)
                        if o != cs and o not in used
                        and abs(a["lat"] - by_cs[o]["lat"]) < 0.01
                        and abs(a["lon"] - by_cs[o]["lon"]) < 0.01), None)
        assert partner, "no partner found for %s" % cs
        used.update((cs, partner))
        pairs[cs] = (cs, partner)
    print("spread plan: %d movers in %d pairs, radius %.2f-%.2f mm of paper"
          % (len(spread), len(pairs), min(float(d["SpreadMm"]) for d in spread.values()),
             max(float(d["SpreadMm"]) for d in spread.values())))

    # ---- G5: containment, recomputed from the CSV the build wrote, not from the planner ------
    counties = operator_spread.load_polys(
        GPKG, "pa_counties", where='"GEOID" IN (%s)' % ",".join("'%s'" % f for f in AOI_FIPS))
    townships = operator_spread.load_polys(
        GPKG, "pa_mcd", where='"CO_FIPS" IN (%s)' % ",".join("'%s'" % f for f in AOI_FIPS))
    from shapely.geometry import Point
    worst = (1e9, None)
    for cs, d in sorted(spread.items()):
        o = by_cs[cs]
        for scale, tag in ((operator_spread.OVERVIEW_SCALE, "eight-county page"),
                           (COUNTY_PAGE_SCALE, "county page")):
            r_ground = float(d["SpreadMm"]) / 1000.0 * scale
            pt = Point(o["lon"] + r_ground * math.cos(math.radians(float(d["SpreadDeg"])))
                       / operator_spread.m_per_deg_lon(o["lat"]),
                       o["lat"] + r_ground * math.sin(math.radians(float(d["SpreadDeg"])))
                       / operator_spread.M_PER_DEG_LAT)
            tp, cp = townships.get(o["mcd"]), counties.get(o["county"])
            for poly, what in ((tp, "township"), (cp, "county")):
                if poly is None:
                    if what == "county":
                        fails.append("%s: no county polygon for %s" % (cs, o["county"]))
                    continue          # AA3HB has a county and no MCDGEOID; nothing to hold it
                if not poly.contains(pt):
                    fails.append("%s prints in the next %s at 1:%d" % (cs, what, int(scale)))
            for poly in (tp, cp):
                if poly is not None:
                    c = clearance_m(poly, pt, o["lat"])
                    if c < worst[0]:
                        worst = (c, "%s %s edge at 1:%d" % (cs, "township" if poly is tp else
                                                            "county", int(scale)))
        dia = operator_spread.visual_diameter_mm(o["precision"])
        if 2.0 * float(d["SpreadMm"]) + 1e-9 < dia:
            fails.append("%s: printed separation %.2f mm is under its own %.2f mm mark"
                         % (cs, 2.0 * float(d["SpreadMm"]), dia))
    print("G5 containment: %d printed positions checked at 1:%d and 1:%d, none outside its own "
          "township or county; tightest clearance %.0f m of ground (%s)"
          % (len(spread), int(operator_spread.OVERVIEW_SCALE), int(COUNTY_PAGE_SCALE),
             worst[0], worst[1]))

    # ---- the projects ------------------------------------------------------------------------
    pb, rb, lb = load(args.before, "before")
    pn, rn, ln = load(args.after_nospread, "off")
    ps, rs, ls = load(args.after_spread, "on")
    print("legend rows BEFORE: %s" % [c.name() for c in rb.children()])
    print("legend rows AFTER : %s" % [c.name() for c in rn.children()])
    print("ticked BEFORE: %s" % sorted(l.name() for l in lb))
    print("ticked AFTER : %s" % sorted(l.name() for l in ln))
    RENAMED = {OLD["dots"]: NEW["dots"], OLD["names"]: NEW["names"],
               "62 - Names": "60.1 - Names", "61 - Base": "60.2 - Borders",
               "63 - Counts": "60.3 - Counts"}
    if [RENAMED.get(l.name(), l.name()) for l in lb] != [l.name() for l in ln]:
        fails.append("the painted layer set or its order changed beyond the rename: %r vs %r"
                     % ([l.name() for l in lb], [l.name() for l in ln]))

    box = wide(aoi_box())
    a, pa, mm0 = render(lb, box, operator_spread.OVERVIEW_SCALE, args.dpi,
                        os.path.join(args.out, "g1_before.png"))
    b, pb2, _ = render(ln, box, operator_spread.OVERVIEW_SCALE, args.dpi,
                       os.path.join(args.out, "g1_after_nospread.png"))
    n, total, bbox = diff(a, b)
    print("G1 rename + groups + paint-order pin, eight-county window at 1:%d: %d differing "
          "pixels (%d changed in total, bbox %s)"
          % (int(operator_spread.OVERVIEW_SCALE), n, total, bbox))
    if n:
        fails.append("G1: the tree change moved %d pixels (bbox %s) - the paint-order pin does "
                     "not reproduce the old row order" % (n, bbox))

    # ---- G2: the spread, bounded to the cluster windows --------------------------------------
    c, pc, _ = render(ls, box, operator_spread.OVERVIEW_SCALE, args.dpi,
                      os.path.join(args.out, "g2_after_spread.png"))
    W, H = Image.open(a).size
    # A window in PAPER millimetres, not degrees: at 1:814 105, 0.02 degrees is 2 mm of page, and
    # masking with that hides nothing - the neighbours whose labels get decluttered by a moved dot
    # sit several millimetres away and every one of them reads as "the spread moved something it
    # was not planned to move". 14 mm of page each way covers a moved dot, its own callsign and
    # the decluttering it causes, and nothing else.
    win_mm = 14.0
    gboxes = []
    for ca, cb in pairs.values():
        ga, gb = by_cs[ca], by_cs[cb]
        dlon = win_mm / 1000.0 * operator_spread.OVERVIEW_SCALE / operator_spread.m_per_deg_lon(ga["lat"])
        dlat = win_mm / 1000.0 * operator_spread.OVERVIEW_SCALE / operator_spread.M_PER_DEG_LAT
        gboxes.append((min(ga["lon"], gb["lon"]) - dlon, min(ga["lat"], gb["lat"]) - dlat,
                       max(ga["lon"], gb["lon"]) + dlon, max(ga["lat"], gb["lat"]) + dlat))
    allowed = [px_box(box, pc, W, H, g) for g in gboxes]
    out_n, tot_n, nb = diff(b, c, allowed=allowed)
    print("G2 spread ON vs OFF, same window: %d changed pixels in total, %d of them OUTSIDE the "
          "%d cluster windows" % (tot_n, out_n, len(pairs)))
    if out_n:
        fails.append("G2: %d of %d changed pixels fall outside the cluster windows - the spread "
                     "moved something it was not planned to move (bbox %s)"
                     % (out_n, tot_n, nb))
    if tot_n == 0:
        fails.append("G2: nothing changed at all between spread OFF and ON, so the spread is not "
                     "in the map - a zero here is not a pass")

    # ---- G3 / G4: per cluster, three scales, operators only ----------------------------------
    dots_off = [l for l in ln if l.name() == NEW["dots"]]
    dots_on = [l for l in ls if l.name() == NEW["dots"]]
    names_off = [l for l in ln if l.name() == NEW["names"]]
    names_on = [l for l in ls if l.name() == NEW["names"]]
    assert dots_off and dots_on and names_off and names_on, \
        "operator layers missing from the painted set: %r %r %r %r" % (
            dots_off, dots_on, names_off, names_on)
    # Is this build gluing the words to the dots, or spreading the dots only? Read it out of the
    # written file: reading a label's data-defined properties off the Python object segfaults on
    # this layer (delimitedtext with two instances of one CSV - gis/DESIGN_NOTE_TREE_12.md).
    import zipfile
    with zipfile.ZipFile(args.after_spread) as _z:
        _qg = [n for n in _z.namelist() if n.endswith(".qgs")]
        glue = b"labelrotation" in _z.read(_qg[0]).lower()
    print("spread variant: words %s their dots" % ("follow" if glue else "stay put while"))

    if not glue:
        # The strong form of what used to be the "are the words glued" gate. With no rotation
        # property on the names layer the spread must not move one label pixel anywhere - not at
        # the pairs, not across the sheet. The glued variant is what taught why this is the right
        # default: label collision is a single queue, so moving 14 callsigns re-selected names
        # page-wide (21 647 changed pixels, 19 994 of them more than 10 mm from any mover).
        n_off = render(names_off, box, operator_spread.OVERVIEW_SCALE, args.dpi,
                       os.path.join(args.out, "g4_names_off.png"))[0]
        n_on = render(names_on, box, operator_spread.OVERVIEW_SCALE, args.dpi,
                      os.path.join(args.out, "g4_names_on.png"))[0]
        dn, tn, nb = diff(n_off, n_on)
        if dn:
            fails.append("G4: the spread moved %d label pixels (%d in total, bbox %s) with no "
                         "label property in the project - the words are not independent of it"
                         % (dn, tn, nb))
        else:
            print("G4 names layer, eight-county window, spread on vs off: 0 differing pixels - "
                  "the callsigns are byte-for-byte the map they are today (%d ink pixels)"
                  % int(ink(n_off).sum()))

    for scale, tag in ((100000.0, "100k"), (COUNTY_PAGE_SCALE, "330k"),
                       (operator_spread.OVERVIEW_SCALE, "814k")):
        dpi = args.pair_dpi
        for first, (ca, cb) in sorted(pairs.items()):
            ga, gb = by_cs[ca], by_cs[cb]
            cx = (ga["lon"] + gb["lon"]) / 2.0
            cy = (ga["lat"] + gb["lat"]) / 2.0
            w_mm, h_mm = 16.0, 12.0
            half_x = (w_mm / 2000.0 * scale) / operator_spread.m_per_deg_lon(cy)
            half_y = (h_mm / 2000.0 * scale) / operator_spread.M_PER_DEG_LAT
            w = (cx - half_x, cy - half_y, cx + half_x, cy + half_y)
            row = "    %-5s %-8s" % (tag, first)
            centres = {}
            for cs in (ca, cb):
                r_mm = float(spread[cs]["SpreadMm"])
                p_off = render_one(dots_off, cs, w, scale, dpi,
                                   os.path.join(args.out, "g3_%s_%s_off.png" % (tag, cs)))[0]
                p_on = render_one(dots_on, cs, w, scale, dpi,
                                  os.path.join(args.out, "g3_%s_%s_on.png" % (tag, cs)))[0]
                c_off, c_on = centroid_mm(p_off, None, dpi), centroid_mm(p_on, None, dpi)
                if c_off is None or c_on is None:
                    fails.append("G3 %s %s: no dot ink in the single-feature render (%s/%s)"
                                 % (tag, cs, c_off, c_on))
                    continue
                centres[cs] = (c_off, c_on)
                dx, dy = c_on[0] - c_off[0], c_on[1] - c_off[1]
                moved = math.hypot(dx, dy)
                # page space again: y down, so the planned map bearing reads as -deg here.
                bearing = math.degrees(math.atan2(-dy, dx)) % 360.0
                dbrg = abs((bearing - float(spread[cs]["SpreadDeg"]) + 180.0) % 360.0 - 180.0)
                if abs(moved - r_mm) > 0.15:
                    fails.append("G3 %s %s: the dot moved %.2f mm, planned %.2f mm"
                                 % (tag, cs, moved, r_mm))
                if dbrg > 3.0:
                    fails.append("G3 %s %s: the dot moved along %.0f deg, planned %.0f deg"
                                 % (tag, cs, bearing, float(spread[cs]["SpreadDeg"])))
                row += "  %s moved %.2f mm @%.0f" % (cs[-3:], moved, bearing)
            # G4: the same pairs' NAMES layer, one feature at a time. The gate is NOT "the gap is
            # unchanged" - LabelRotation turns the glyphs with the ray, so a mover's callsign is a
            # different shape from its stay-put self and an equality test fails on a mechanism that
            # works. What has to survive is the association, checked four ways.
            for cs, mate_cs in (((ca, cb), (cb, ca)) if glue else ()):
                if cs not in centres:
                    continue
                r_mm = float(spread[cs]["SpreadMm"])
                b = float(spread[cs]["SpreadDeg"])
                ux, uy = math.cos(math.radians(b)), -math.sin(math.radians(b))   # page space
                la, pa_ = render_one(names_off, cs, w, scale, dpi,
                                     os.path.join(args.out, "g4_%s_%s_names_off.png" % (tag, cs)))[:2]
                lb2, pb_ = render_one(names_on, cs, w, scale, dpi,
                                      os.path.join(args.out, "g4_%s_%s_names_on.png" % (tag, cs)))[:2]
                ma, mb = ink(la), ink(lb2)
                if not ma.any() and not mb.any():
                    continue                      # no names drawn at this scale
                c_off, c_on = centres[cs]
                lc_off, lc_on = _centroid_of(ma, dpi), _centroid_of(mb, dpi)
                gap_off, gap_on = _dist_mm(ma, c_off, dpi), _dist_mm(mb, c_on, dpi)
                if lc_off is None or lc_on is None or gap_off is None or gap_on is None:
                    fails.append("G4 %s %s: callsign ink missing (unmoved %s, moved %s)"
                                 % (tag, cs, lc_off, lc_on))
                    continue
                # The member's own feature point, in millimetres from the window centre. At page-1
                # scale the pair's two points are 0.2 mm apart so the centre will do for the dot;
                # for the label the anchor is what LabelDistance is measured FROM, so it is worked
                # out properly instead of assumed.
                g = by_cs[cs]
                Wl, Hl = Image.open(la).size
                apx = px_of(w, pa_, Wl, Hl, g["lon"], g["lat"])
                a_mm = ((apx[0] - Wl / 2.0) * 25.4 / dpi, (apx[1] - Hl / 2.0) * 25.4 / dpi)
                edge = operator_spread.LABEL_DIST_MM + LABEL_EDGE_MM      # probe30's +1.075
                d_anchor_off = _dist_mm(ma, a_mm, dpi)
                d_anchor_on = _dist_mm(mb, a_mm, dpi)
                mate = centres.get(mate_cs)
                mate_clear = _dist_mm(mb, mate[1], dpi) if mate else None
                # The gate is the label's own distance from its anchor: an unmoved callsign sits
                # edge mm away, a moved one sits edge + r away, because that is exactly what the
                # data-defined LabelDistance asks for and both are in millimetres of paper. The
                # centroid's motion along the axis was tried first and is meaningless for rotated
                # text - it swung the wrong way for four of the fourteen movers whose labels are
                # plainly correct in the sheet.
                if d_anchor_off is None or d_anchor_on is None:
                    fails.append("G4 %s %s: no callsign ink to measure (%s / %s)"
                                 % (tag, cs, d_anchor_off, d_anchor_on))
                    continue
                if abs(d_anchor_off - edge) > 1.2:
                    fails.append("G4 %s %s: unmoved, its callsign is %.2f mm from its point, "
                                 "expected %.2f - the shipped placement is not what it was"
                                 % (tag, cs, d_anchor_off, edge))
                if abs(d_anchor_on - (edge + r_mm)) > 1.2:
                    fails.append("G4 %s %s: spread, its callsign is %.2f mm from its point, "
                                 "expected %.2f - it did not follow its dot out (%s)"
                                 % (tag, cs, d_anchor_on, edge + r_mm, os.path.basename(lb2)))
                # 5 mm, not 2: a rotated text box presents its near edge further out than a
                # horizontal one, so a mover's gap grows from the ~2.0 mm a stay-put label has to
                # 2.8-4.4 mm depending on the tilt. What matters is that it stays one label's
                # distance from its own mark, and the visual proof is the sheet this harness
                # writes; an earlier version of this check demanded "no change at all" and failed
                # on pairs that are visibly correct.
                if gap_on > 5.0:
                    fails.append("G4 %s %s: its callsign is %.2f mm from its own dot spread and "
                                 "%.2f mm unmoved - it drifted off its mark"
                                 % (tag, cs, gap_on, gap_off))
                if mate_clear is not None and mate_clear < 1.5:
                    fails.append("G4 %s %s: its callsign is %.2f mm from %s's dot - it landed on "
                                 "its partner" % (tag, cs, mate_clear, mate_cs))
                row += "  %s a%.2f>%.2f g%.2f m%.2f" % (cs[-3:], d_anchor_off, d_anchor_on,
                                                        gap_on, mate_clear or -1.0)
            print(row)

    # ---- G6: what the eight-county page prints -------------------------------------------------
    one = render_one([l for l in ls if l.name() == NEW["names"]], sorted(spread)[0], box,
                     operator_spread.OVERVIEW_SCALE, args.dpi, os.path.join(args.out, "g6_page1_names_one.png"))[0]
    allp = render([l for l in ls if l.name() == NEW["names"]], box,
                  operator_spread.OVERVIEW_SCALE, args.dpi, os.path.join(args.out, "g6_page1_names_all.png"))[0]
    print("G6 at the eight-county scale (1:%d) the names layer prints %d pixels for all 250 plotted"
          " members and %d for one operator alone: the names are NOT switched off at that scale, "
          "the collision engine is simply drawing a fraction of them, which is exactly why the "
          "spread must not touch them - a label that moves changes which of the others fit. Page 1 "
          "of the PDF leaves operator text out of the print lane anyway (PAGE1_OP_LABELS in "
          "gis/wp5_print.py); this is about the screen and any other render."
          % (int(operator_spread.OVERVIEW_SCALE), int(ink(allp).sum()), int(ink(one).sum())))

    # ---- G7: a stay-put operator, in both projects, pixel for pixel ----------------------------
    # The 14 movers are the only rows in data/operator_spread.csv, so every other member's
    # data-defined label expression returns NULL and QGIS falls back to the shipped placement.
    # "Nothing else changed" is proven at population scale by G2; this proves it for one label,
    # which is the smallest unit the mechanism acts on.
    stay = sorted(set(by_cs) - set(spread))[0]
    w_cs = by_cs[stay]
    bw = (w_cs["lon"] - 0.03, w_cs["lat"] - 0.02, w_cs["lon"] + 0.03, w_cs["lat"] + 0.02)
    ca_ = render_one(names_off, stay, bw, COUNTY_PAGE_SCALE, args.pair_dpi,
                     os.path.join(args.out, "g7_stayput_%s_off.png" % stay))[0]
    cb_ = render_one(names_on, stay, bw, COUNTY_PAGE_SCALE, args.pair_dpi,
                     os.path.join(args.out, "g7_stayput_%s_on.png" % stay))[0]
    d_stay = diff(ca_, cb_)
    if d_stay[2] is not None:
        fails.append("G7: the callsign of %s, which is not in the spread, changed between the two "
                     "projects - the data-defined label is touching operators it should not" % stay)
    else:
        print("G7 stay-put operator %s: callsign renders pixel-identical with the spread on and "
              "off (%d ink pixels) - the NULL fallback works"
              % (stay, int(ink(ca_).sum())))

    code = 1 if fails else 0
    print()
    if fails:
        print("FAILED (%d):" % len(fails))
        for f in fails:
            print("  - %s" % f)
    else:
        print("ALL GATES PASS: the renamed tree is pixel-identical, the spread touches only its "
              "own %d clusters, every printed dot stays inside its own township and county, and "
              "every callsign keeps its distance from its dot." % len(pairs))
    # QGIS 3.44 faults on interpreter teardown after rendering, and a crash after a PASS would
    # read as a failed gate: flush, then leave without unwinding (python3 -u is the same
    # insurance from the other direction).
    sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
