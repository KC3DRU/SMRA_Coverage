#!/usr/bin/env python3
"""DOT-COLOR — pick the operator-dot colour that is neither red, green, nor blue.

Reuses every colour measurement from gis/palette_red_lab.py (sRGB->Lab, CIEDE2000 validated
against Sharma 2005, the repo's own CVD matrices, gamma-space compositing).  Nothing here
re-implements colour maths; this file only asks new questions of it.

    python3 gis/dot_color_lab.py            # the report
    python3 gis/dot_color_lab.py --proof    # gis/proof/dot_color_contact_sheet.png
    python3 gis/dot_color_lab.py --rank normal|deut|prot|grey   # rank under one vision

Why the questions are these ones: the dot used to be constrained by "one loud colour, the
operators", which kept everything else away from red.  Rick moved the constraint (2026-11-27):
the choropleth keeps red, the DOT moves out of it, and green and blue are ruled out absolutely
because an OSM street map spends them on land use and water.  Orange and cyan were offered as
candidates, not as preferences - so they get measured against the actual road and water inks on
this exact basemap, which is what this script does.
"""
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import palette_red_lab as P                                    # noqa: E402

# --- the two choropleths on the table (both from gis/CHANGE_REQUEST_PALETTE.md) -------------
RAMP_A = ["#f6b4be", "#ef879d", "#d16180", "#a74163", "#772444", "#440923"]      # alpha 0.40
RAMP_B = ["#f1b6ba", "#f094a1", "#dc788e", "#bd627d", "#98506b", "#713e55"]      # alpha 0.65
ALPHA_A, ALPHA_B = 0.40, 0.65
RAMP_TODAY, ALPHA_TODAY = P.BASELINE_RAMP, 0.40                # still in the builder today

# The control row of every table in this lab is the RETIRED red dot, spelled out here rather than
# read from palette_red_lab, because that constant now holds the shipped violet: a report whose
# baseline silently becomes the candidate would compare violet with itself.
DOT_RETIRED = "#b2182b"                # what was on the map when this lab was written
DOT_SHIP = "#4b2e83"                   # Rick's call 2026-11-27: deep violet, casing 0.35 mm
DOT_TODAY = DOT_RETIRED
BORDER = "#1b5e20"                                             # county borders, now shipped
HATCH = P.ZERO_HATCH                                           # zero-class pen, off by default
OUTLINE = P.TOWNSHIP_OUTLINE
CASING = "#ffffff"
MM = 96.0 / 25.4            # pixels per millimetre at the 96 dpi every proof PNG is rendered at

# gis/wp5_render.py dot census: per-channel absolute tolerance around DOT_RGB
MASK_TOL = (40, 45, 45)

# Rick's absolute ban, in the bands measured on this basemap (see named_grounds):
# green land use / woodland 60-160 deg, water and its label blues 190-285 deg.
BAN_BANDS = (("green (woodland, land use)", 60.0, 160.0), ("blue (water, labels)", 190.0, 285.0))
RAMP_HUE_MARGIN = 25.0        # brief: no candidate within 25 deg of a choropleth class

CANDIDATES = [
    ("today's dot (control)", DOT_TODAY),
    ("bright orange", "#ff7f00"),
    ("burnt orange", "#f4701f"),
    ("pumpkin", "#e8590c"),
    ("amber orange", "#ff9500"),
    ("muted cyan", "#2aa8a0"),
    ("teal", "#0e9aa7"),
    ("steel cyan", "#3aa6b9"),
    ("deep teal", "#0d6b75"),
    ("dark ochre", "#b8860b"),
    ("raw umber", "#8a5a00"),
    ("signal gold", "#e0a800"),
    ("near-black", "#1a1a1a"),
    ("ink", "#2b2b2b"),
    ("graphite", "#3d3d3d"),
    ("slate ink", "#4d4d4d"),
    ("orchid", "#b0309a"),
    ("signal yellow", "#f0c000"),
    ("warm graphite", "#4a3b39"),
    ("plum (dark)", "#5c1f45"),
    ("violet (Purples mid)", "#6a3d9a"),
    ("plum-violet", "#7b2d8e"),
    ("orchid-violet", "#8e2f9e"),
    ("deep violet", "#4b2e83"),
    ("purple-magenta", "#a02c7f"),
    ("white (needs dark ring)", "#ffffff"),
]

# Reference inks, each one MEASURED to exist before it is used as a name.  The three marked
# "AOI tile" were read from osm.org z13 tiles over Lancaster / Harrisburg / York / Gettysburg
# (one-off fetch, cached in /tmp) because the stored proof tiles are rural and contain almost
# no road ink: an orange that is not on the page cannot rule a colour out.
NAMED_REFS = [
    ("OSM land background", "#f2efe9", "stored OSM tile"),
    ("OSM woodland green", "#add19e", "stored OSM tile"),
    ("OSM water", "#aad3df", "stored OSM tile"),
    ("OSM residential grey", "#e0dfdf", "stored OSM tile"),
    ("OSM trunk/secondary road fill", "#f9b29c", "AOI tile"),
    ("OSM motorway/primary road fill", "#fcd6a4", "AOI tile"),
    ("OSM residential land use pink", "#e892a2", "AOI tile"),
    ("USGS topo field cream", "#eef0d6", "stored USGS tile"),
    ("frame road orange (layer blend)", "#f6987c", "basemap_preview"),
    ("frame urban pink (layer blend)", "#e66e89", "basemap_preview"),
    ("render paper", P.PAPER, "proof PNG margin"),
]

# Project inks the dot shares the page with.  A dot can be well clear of the basemap and still
# collide with a place name: the township label pen is near-black, so "near-black dot" has to be
# measured against it and not assumed.
PROJECT_INKS = [
    ("township label ink", P.LABEL_TEXT),
    ("label buffer", P.LABEL_BUFFER),
    ("county border (shipped)", BORDER),
    ("zero hatch pen (off by default)", HATCH),
    ("township outline pen", OUTLINE),
]

VISIONS = ("normal", "deuteranopia", "protanopia", "greyscale")


# --------------------------------------------------------------------------------------------
# grounds
# --------------------------------------------------------------------------------------------
def basemap_grounds(keep=10):
    """Real basemap colours, raw and washed, from gis/proof/basemap_preview.png.

    The washed set is the shipped view: wp5_build.py sets the OSM renderer to 0.75 opacity, so
    what reaches the paper is 0.75 * tile + 0.25 * white.  Both are measured because the choropleth
    sits on the raw tile and the tile's own wash changes which inks are nearby.
    """
    raw = P.sample_backdrops(os.path.join(P.PROOF, "basemap_preview.png"), keep=keep)
    out = [dict(o, label=o["from"].replace(".png", "")) for o in raw]
    for o in raw:
        c = 0.75 * o["rgb"] + 0.25 * np.array([255.0, 255.0, 255.0])
        out.append({"rgb": c, "share": o["share"], "label": "washed %s" % o["from"].replace(".png", "")})
    return out


def share_in(path, rgb, tol=12.0):
    """Fraction of a proof PNG within tol (sum of |channel| diffs) of a colour."""
    a = np.asarray(Image.open(os.path.join(P.PROOF, path)).convert("RGB"), dtype=float)
    return 100.0 * float((np.abs(a.reshape(-1, 3) - np.array(P.hexrgb(rgb), dtype=float)).sum(1)
                          <= tol).mean())


def named_grounds():
    rows = []
    for label, hexv, where in NAMED_REFS:
        rows.append({"label": label, "hex": hexv, "where": where,
                     "share": share_in("basemap_preview.png", hexv),
                     "osm": share_in("tile_osm.png", hexv),
                     "usgs": share_in("tile_usgs.png", hexv),
                     "rgb": P.hexrgb(hexv)})
    for label, hexv in PROJECT_INKS:
        rows.append({"label": label, "hex": hexv, "where": "project (all_layers_aoi share)",
                     "share": share_in("all_layers_aoi.png", hexv),
                     "osm": 0.0, "usgs": 0.0, "rgb": P.hexrgb(hexv)})
    return rows


# --------------------------------------------------------------------------------------------
# the surround a dot is drawn on
# --------------------------------------------------------------------------------------------
def surrounds(grounds):
    """Every painted colour a dot can land on: each class of each ramp over each ground, plus the
    raw and washed basemap itself (the zero class is no longer rendered, and outside the AOI there
    is no fill at all, so bare basemap is a real surround for a dot)."""
    out = []
    for rname, ramp, alpha in (("A@0.40", RAMP_A, ALPHA_A), ("B@0.65", RAMP_B, ALPHA_B)):
        for cls, hexv in zip(P.CLASSES, ramp):
            f = P.hexrgb(hexv)
            for g in grounds:
                out.append({"rgb": P.over(f, g["rgb"], alpha),
                            "name": "%s %s on %s" % (rname, cls, g["label"]),
                            "kind": "ramp", "ramp": rname, "cls": cls})
    for g in grounds:
        out.append({"rgb": g["rgb"], "name": g["label"], "kind": "basemap", "ramp": None, "cls": None})
    return out


def real_surrounds():
    """The surround each of the 250 shipped dots is really drawn on.

    The Cartesian product of classes x grounds answers "where could a dot ever land"; this answers
    "where they are".  Operators cluster in towns and along valleys, so the real census is heavier
    on road orange, residential pink and pale land than the map's area is - which is exactly the
    ground an orange or cyan dot would be judged on.  Fill class comes from the same join the
    builder uses; the tile colour is sampled under the projected pin.
    """
    import csv
    from shapely.geometry import Point, Polygon
    base = np.asarray(Image.open(os.path.join(P.PROOF, "basemap_preview.png")).convert("RGB"),
                      dtype=float)
    mcds = P.read_mcds()
    polys = [(name, county, n, [Polygon(r) for r in rings]) for name, county, n, rings in mcds]
    ext = P.aoi_extent()
    out = []
    with open(os.path.join(P.ROOT, "data", "operators_public.csv")) as fh:
        for row in csv.DictReader(fh):
            if (row.get("On_Map") or "yes").strip().lower() not in ("yes", "y", "true", ""):
                continue
            try:
                lon, lat = float(row["FuzzLon"]), float(row["FuzzLat"])
            except (TypeError, ValueError, KeyError):
                continue
            px, py = P.to_px(lon, lat, ext)
            if not (0 <= px < P.IMG_W and 0 <= py < P.IMG_H):
                continue
            pt = Point(px, py)
            cls = None
            for name, county, n, gs in polys:
                if any(g.covers(pt) for g in gs):
                    cls = P.class_of(n)
                    break
            tile = base[int(round(py)), int(round(px))]
            out.append({"tile": tile, "cls": cls, "who": "%s %s" % (row.get("CallSign"), row.get("MCD", "")),
                        "prec": row.get("LocationPrecision") or "exact pin", "px": (px, py)})
    return out


def real_painted(ops, ramp, alpha):
    """Per-dot painted surround: the class fill composited over the tile that is really under it.
    A dot whose township has zero operators sits on bare tile (the zero class is not rendered)."""
    out = []
    for o in ops:
        if o["cls"] is None or o["cls"] < 0:
            out.append({"rgb": o["tile"], "name": "bare tile (%s)" % o["who"], "kind": "basemap"})
        else:
            f = P.hexrgb(ramp[o["cls"]])
            out.append({"rgb": P.over(f, o["tile"], alpha),
                        "name": "%s over %s" % (P.CLASSES[o["cls"]], o["who"]), "kind": "ramp"})
    return out


def stats(vals):
    """Worst and 5th percentile of a list of dE00 - the worst is one unlucky dot, p5 is a set."""
    v = np.array(vals, dtype=float)
    return float(v.min()), float(np.percentile(v, 5)), float(v.mean())


def eval_dot(cand, sur, vision="normal"):
    """Worst CIEDE2000 between the dot and any surround, and where it happens."""
    d = P.hexrgb(cand)
    best = (1e9, None)
    for s in sur:
        e = P.de0000(P.simulate(d, vision), P.simulate(s["rgb"], vision))
        if e < best[0]:
            best = (e, s["name"])
    return best


def worst_on_ramp(cand, ramp, alpha, grounds, vision="normal"):
    """Per-class worst, so the memo can name the class the dot disappears into."""
    d = P.simulate(P.hexrgb(cand), vision)
    rows = []
    for cls, hexv in zip(P.CLASSES, ramp):
        f = P.hexrgb(hexv)
        best = (1e9, None)
        for g in grounds:
            e = P.de0000(d, P.simulate(P.over(f, g["rgb"], alpha), vision))
            if e < best[0]:
                best = (e, g["label"])
        rows.append((cls, best[0], best[1]))
    return rows


def painted_hues(ramp, alpha, grounds):
    """Median painted hue of each class - the 25 deg rule is about what the class LOOKS like,
    not about the hex in the builder."""
    out = []
    for cls, hexv in zip(P.CLASSES, ramp):
        f = P.hexrgb(hexv)
        hs = []
        for g in grounds:
            L, C, h = P.lch(P.over(f, g["rgb"], alpha))
            if C >= 6.0:
                hs.append(h)
        out.append((cls, float(np.median(hs)) if hs else None))
    return out


def arc(h1, h2):
    d = abs(h1 - h2) % 360.0
    return min(d, 360.0 - d)


def banned(cand):
    _, C, h = P.lch(P.hexrgb(cand))
    if C < 8.0:
        return None
    for label, lo, hi in BAN_BANDS:
        if lo <= h < hi:
            return "%s (h %.0f)" % (label, h)
    return None


def ramp_hue_clash(cand, grounds):
    """Closest hue arc between the candidate and any painted class of either ramp."""
    _, C, h = P.lch(P.hexrgb(cand))
    if C < 8.0:
        return (None, None)
    best = (1e9, None)
    for rname, ramp, alpha in (("A", RAMP_A, ALPHA_A), ("B", RAMP_B, ALPHA_B)):
        for cls, ph in painted_hues(ramp, alpha, grounds):
            if ph is None:
                continue
            a = arc(h, ph)
            if a < best[0]:
                best = (a, "%s class %s (painted h %.0f)" % (rname, cls, ph))
    return best


def casing_eval(cand, sur):
    """What the 0.2 mm white outline does, and how much of the separation is its work.

    A cased dot has two edges.  Inner edge = dot vs surround (this is what makes it read as a
    coloured dot).  Outer edge = white ring vs surround (this is what makes it read as a shape at
    all).  If only the outer edge contrasts, the reader sees a white ring with an invisible middle:
    detectable, but not identifiable by colour.  silhouette = min of the two.
    """
    d = P.hexrgb(cand)
    w = P.hexrgb(CASING)
    dot = min(P.de0000(d, s["rgb"]) for s in sur if s["kind"] == "ramp")
    ring = min(P.de0000(w, s["rgb"]) for s in sur if s["kind"] == "ramp")
    return dot, ring, min(dot, ring)


# --------------------------------------------------------------------------------------------
# the render script's dot census (gis/wp5_render.py line 87)
# --------------------------------------------------------------------------------------------
def mask_hits(rgb, path, tol=MASK_TOL):
    """Pixels a per-channel tolerance box around `rgb` would call a dot, plus the same count with a
    tight uniform +-12 box.  The wide box is what gis/wp5_render.py does today; the tight one is the
    fix that ships with a dark dot - a dark dot colour necessarily sits near the ramp's own dark
    classes in per-channel terms, so the census has to be told to be pickier or it counts fills."""
    a = np.asarray(Image.open(os.path.join(P.PROOF, path)).convert("RGB"), dtype=float).reshape(-1, 3)
    c = np.array(P.hexrgb(rgb), dtype=float)
    wide = int(((np.abs(a - c) < np.array(tol, dtype=float)).all(1)).sum())
    tight = int(((np.abs(a - c) < 12.0).all(1)).sum())
    return wide, wide / (a.shape[0] / 1.0e6), tight


def blob_stats(rgb, path="all_layers_aoi.png"):
    """How big a dot actually is, in pixels, in a shipped proof PNG.  Iterative flood fill; the
    mask is ~0.2 % of the frame so this stays small.  Answers the size question with a measurement
    instead of with the brief's arithmetic."""
    a = np.asarray(Image.open(os.path.join(P.PROOF, path)).convert("RGB"), dtype=float)
    tol = np.array(MASK_TOL, dtype=float)
    m = (np.abs(a - np.array(P.hexrgb(rgb), dtype=float)) < tol).all(2)
    seen = np.zeros_like(m)
    areas = []
    ys, xs = np.nonzero(m)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        n = 0
        while stack:
            y, x = stack.pop()
            n += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < m.shape[0] and 0 <= xx < m.shape[1] and m[yy, xx] and not seen[yy, xx]:
                        seen[yy, xx] = True
                        stack.append((yy, xx))
        if 4 <= n <= 4000:
            areas.append(n)
    if not areas:
        return None
    areas.sort()
    med = areas[len(areas) // 2]
    return {"blobs": len(areas), "median_area_px": med,
            "median_diam_px": (4.0 * med / np.pi) ** 0.5,
            "median_diam_mm": (4.0 * med / np.pi) ** 0.5 / MM}


# --------------------------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------------------------
def fmt_row(cells, widths):
    return " ".join(str(c).ljust(w) for c, w in zip(cells, widths))


def report(rank="normal"):
    P.self_test()
    grounds = basemap_grounds()
    sur = surrounds(grounds)
    print("\n[0] ANCHORS")
    print("    grounds: %d (%d raw basemap clusters + their 0.75-over-white wash), from "
          "gis/proof/basemap_preview.png" % (len(grounds), len(grounds) // 2))
    print("    surrounds scored per dot: %d (6 classes x 2 ramps x grounds, + bare basemap)" % len(sur))
    bs = blob_stats(DOT_TODAY)
    if bs:
        print("    today's dots in all_layers_aoi.png: %d blobs, median %.1f px across = %.2f mm core "
              "(the mask excludes the white ring, so the core is smaller than the nominal 2.0 mm)"
              % (bs["blobs"], bs["median_diam_px"], bs["median_diam_mm"]))
    print("    the brief's '2.0 mm at 96 dpi is ~29 px' is off by 4x: 2.0 mm at 96 dpi is %.2f px."
          % (2.0 * MM))
    print("    what the symbol is, in pixels, per resolution (this is why 'small shape' matters):")
    for dpi in (96, 150, 200, 300):
        k = dpi / 25.4
        print("      %3d dpi: dot %.1f px, 0.2 mm casing %.2f px, 0.35 mm casing %.2f px%s"
              % (dpi, 2.0 * k, 0.2 * k, 0.35 * k,
                 "   <- screen and proof: the casing is under one pixel" if dpi == 96 else
                 "   <- print: the casing is a real ring" if dpi == 300 else ""))

    print("\n[1] NAMED INKS ON THIS MAP (each verified present before it is used as a name)")
    w = [30, 9, 8, 8, 8, 22]
    print("    " + fmt_row(["ink", "hex", "frame %", "OSM tile %", "USGS tile %", "read from"], w))
    refs = named_grounds()
    for r in refs:
        print("    " + fmt_row([r["label"], r["hex"], "%.3f" % r["share"], "%.3f" % r["osm"],
                                "%.3f" % r["usgs"], r["where"]], w))
    print("    (the three 'AOI tile' inks are not in the stored rural tile; they are the road and")
    print("     residential inks of the cities on this map, measured from osm.org z13 tiles)")

    print("\n[1b] WHAT HUE FAMILIES THE BASEMAP ALREADY SPENDS (pixel census of the frame a dot has")
    print("     to survive on; a family the basemap uses is a family the dot must shout over)")
    fam = {}
    flat = np.asarray(Image.open(os.path.join(P.ROOT, "gis", "proof", "basemap_preview.png")).convert("RGB"),
                      dtype=np.uint8).reshape(-1, 3)
    seen, cnt = np.unique(flat, axis=0, return_counts=True)
    total = float(cnt.sum())
    for rgb, n in zip(seen, cnt):
        L, C, h = P.lch(tuple(int(v) for v in rgb))
        if C < 10:
            k = "achromatic (land, paper, grey)"
        elif h < 12 or h >= 340:
            k = "red / pink"
        elif h < 70:
            k = "orange / tan (roads)"
        elif h < 170:
            k = "green (woodland, parks)"
        elif h < 200:
            k = "cyan (water)"
        elif h < 285:
            k = "blue (water, labels)"
        else:
            k = "purple / violet"
        fam[k] = fam.get(k, 0.0) + 100.0 * n / total
    for k, v in sorted(fam.items(), key=lambda kv: -kv[1]):
        print("     %-34s %6.3f %% of the frame" % (k, v))

    print("\n[2] WHAT THE TWO RAMPS PAINT, in hue (the 25 deg rule is measured against this)")
    for nm, ramp, alpha in (("Option A @0.40", RAMP_A, ALPHA_A), ("Option B @0.65", RAMP_B, ALPHA_B)):
        print("    %s: %s" % (nm, " ".join("%s h%.0f" % (c, h) for c, h in painted_hues(ramp, alpha, grounds)
                                           if h is not None)))

    ops = real_surrounds()
    realA, realB = real_painted(ops, RAMP_A, ALPHA_A), real_painted(ops, RAMP_B, ALPHA_B)
    onbare = [o for o in ops if o["cls"] is None or o["cls"] < 0]
    print("\n[3] WHERE THE DOTS ACTUALLY ARE (%d shipped dots)" % len(ops))
    hist = {}
    for o in ops:
        k = "zero / bare tile" if (o["cls"] is None or o["cls"] < 0) else P.CLASSES[o["cls"]]
        hist[k] = hist.get(k, 0) + 1
    print("    per class: " + "  ".join("%s=%d" % (c, hist.get(c, 0)) for c in P.CLASSES)
          + "   %s=%d" % ("zero / bare tile", hist.get("zero / bare tile", 0)))
    fam = {}
    for o in ops:
        _, C, h = P.lch(o["tile"])
        k = ("no colour (grey/white)" if C < 8 else
             "road orange / tan" if 15 <= h < 60 else
             "green (woodland)" if 60 <= h < 160 else
             "cyan / blue (water)" if 160 <= h < 285 else
             "pink / rose (residential)")
        fam[k] = fam.get(k, 0) + 1
    print("    tile actually under each dot: " + "  ".join("%s=%d" % (k, v)
                                                          for k, v in sorted(fam.items(), key=lambda q: -q[1])))

    print("\n[4] CANDIDATES vs the real dot positions (worst dot, 5th pct, and CVD worst)")
    w = [26, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7]
    print("    " + fmt_row(["candidate", "A worst", "A p5", "B worst", "B p5", "bare tile",
                            "deut", "prot", "grey", "label ink", "vs today"], w))
    rows = []
    for name, hexv in CANDIDATES:
        d = P.hexrgb(hexv)
        dsim = {v: P.simulate(d, v) for v in VISIONS}
        rA = stats([P.de0000(d, s["rgb"]) for s in realA])
        rB = stats([P.de0000(d, s["rgb"]) for s in realB])
        bare = stats([P.de0000(d, o["tile"]) for o in onbare]) if onbare else (0.0, 0.0, 0.0)
        cv = {}
        for v in ("deuteranopia", "protanopia", "greyscale"):
            cv[v] = min([P.de0000(dsim[v], P.simulate(s["rgb"], v)) for s in realA + realB])
        lab_d = P.de0000(d, P.hexrgb(P.LABEL_TEXT))
        rows.append({"name": name, "hex": hexv, "rA": rA, "rB": rB, "bare": bare, "cvd": cv,
                     "label": lab_d})
        print("    " + fmt_row([name, "%.1f" % rA[0], "%.1f" % rA[1], "%.1f" % rB[0], "%.1f" % rB[1],
                                "%.1f" % bare[0], "%.1f" % cv["deuteranopia"],
                                "%.1f" % cv["protanopia"], "%.1f" % cv["greyscale"], "%.1f" % lab_d,
                                "%.1f" % P.de0000(d, P.hexrgb(DOT_TODAY))], w))

    print("\n[4b] THE DOT IS NOT ONE SYMBOL: wp5_build.PRECISION_STYLE draws exact pins 2.0 mm at")
    print("     100 %, ZIP centroids 3.0 mm at 70 %, coarse pins 3.8 mm at 45 %.  A translucent dot")
    print("     is a blend with whatever is under it, so it must be measured as one.")
    tally = {}
    import csv as _csv
    with open(os.path.join(P.ROOT, "data", "operators_public.csv")) as fh:
        for row in _csv.DictReader(fh):
            if (row.get("On_Map") or "yes").strip().lower() in ("yes", "y", "true", ""):
                k = row.get("LocationPrecision") or "exact pin"
                tally[k] = tally.get(k, 0) + 1
    print("     on the map: %s" % "  ".join("%s=%d" % (k, v) for k, v in sorted(tally.items())))
    w = [26, 9, 9, 9, 9, 9, 9]
    print("    " + fmt_row(["candidate", "A@1.0", "A@0.70", "A@0.45", "B@1.0", "B@0.70", "B@0.45"], w))
    for r, (name, hexv) in zip(rows, CANDIDATES):
        d = P.hexrgb(hexv)
        col = []
        for ramp, alpha in ((RAMP_A, ALPHA_A), (RAMP_B, ALPHA_B)):
            sur_r = real_painted(ops, ramp, alpha)
            for dop in (1.0, 0.70, 0.45):
                if dop == 1.0:
                    col.append(min(P.de0000(d, s["rgb"]) for s in sur_r))
                else:
                    col.append(min(P.de0000(P.over(d, s["rgb"], dop), s["rgb"]) for s in sur_r))
        r["op"] = col
        print("    " + fmt_row([name] + ["%.1f" % v for v in col], w))

    print("\n[5] CANDIDATES - worst CIEDE2000, dot vs everything it could be drawn on")
    w = [26, 9, 8, 8, 8, 8, 7, 7, 8, 9, 9]
    print("    " + fmt_row(["candidate", "ramp A", "ramp B", "basemap", "washed", "border", "hatch",
                            "deut", "prot", "grey", "worst all"], w))
    for r, (name, hexv) in zip(rows, CANDIDATES):
        a = min(e for _, e, _ in worst_on_ramp(hexv, RAMP_A, ALPHA_A, grounds))
        b = min(e for _, e, _ in worst_on_ramp(hexv, RAMP_B, ALPHA_B, grounds))
        bm = min(P.de0000(P.hexrgb(hexv), g["rgb"]) for g in grounds if g["label"].startswith("basemap"))
        bw = min(P.de0000(P.hexrgb(hexv), g["rgb"]) for g in grounds if g["label"].startswith("washed"))
        bd = P.de0000(P.hexrgb(hexv), P.hexrgb(BORDER))
        hz = P.de0000(P.hexrgb(hexv), P.hexrgb(HATCH))
        cvd = {}
        for v in ("deuteranopia", "protanopia", "greyscale"):
            cvd[v] = eval_dot(hexv, sur, v)[0]
        worst_all = min(a, b, bm, bw, bd, hz, r["label"], cvd["deuteranopia"], cvd["protanopia"],
                        cvd["greyscale"])
        r.update({"A": a, "B": b, "bm": bm, "bw": bw, "bd": bd, "hz": hz,
                  "cart_deut": cvd["deuteranopia"], "cart_prot": cvd["protanopia"],
                  "cart_grey": cvd["greyscale"], "worst": worst_all})
        print("    " + fmt_row([name, "%.1f" % a, "%.1f" % b, "%.1f" % bm, "%.1f" % bw, "%.1f" % bd,
                                "%.1f" % hz, "%.1f" % cvd["deuteranopia"], "%.1f" % cvd["protanopia"],
                                "%.1f" % cvd["greyscale"], "%.1f" % worst_all], w))

    print("\n[6] THE CLOSEST THING ALREADY ON THE PAGE (this sentence is the deliverable)")
    for r in rows:
        best = min(refs, key=lambda q: P.de0000(P.hexrgb(r["hex"]), q["rgb"]))
        e = P.de0000(P.hexrgb(r["hex"]), best["rgb"])
        r["closest"] = "%s %s at dE %.1f" % (best["label"], best["hex"], e)
        w2 = [26, 9, 62]
        print("    " + fmt_row([r["name"], r["hex"], r["closest"]], w2))

    print("\n[7] RICK'S OWN LOGIC, APPLIED BACK TO ORANGE AND CYAN WITH NUMBERS")
    road = {lab: P.hexrgb(hx) for lab, hx in (
        ("OSM trunk/secondary #f9b29c", "#f9b29c"), ("OSM motorway/primary #fcd6a4", "#fcd6a4"),
        ("frame road orange #f6987c", "#f6987c"))}
    water = {lab: P.hexrgb(hx) for lab, hx in (("OSM water #aad3df", "#aad3df"),
                                               ("USGS field cream #eef0d6", "#eef0d6"))}
    w = [26, 9, 9, 9, 9, 9, 9]
    print("    " + fmt_row(["candidate"] + list(road) + list(water), [26] + [16] * 3 + [15] * 2))
    for r in rows:
        d = P.hexrgb(r["hex"])
        cells = [r["name"]] + ["%.1f" % P.de0000(d, v) for v in road.values()] \
            + ["%.1f" % P.de0000(d, v) for v in water.values()]
        print("    " + fmt_row(cells, [26] + [16] * 3 + [15] * 2))

    print("\n[8] HUE: banned family, and distance from the choropleth's own painted hues")
    print("    " + fmt_row(["candidate", "hue", "chroma", "banned?", "closest ramp class hue"],
                           [26, 7, 8, 30, 46]))
    for r in rows:
        _, C, h = P.lch(P.hexrgb(r["hex"]))
        clash, where = ramp_hue_clash(r["hex"], grounds)
        r["ban"] = banned(r["hex"])
        r["clash"] = clash
        print("    " + fmt_row([r["name"], "%.0f" % h, "%.0f" % C, r["ban"] or "no",
                                ("%s, arc %.0f deg" % (where, clash)) if clash else "achromatic"],
                               [26, 7, 8, 30, 46]))

    print("\n[9] SIZE AND CASING - is the colour carrying it, or the white outline?")
    print("    'ring vs fill' is a property of the white casing, not of the candidate: the same")
    print("    number for every row is the worst dE00 any white ring can get on this map. At 96 dpi")
    print("    the shipped 0.2 mm outline is 0.76 px, so it cannot carry separation even when the")
    print("    number looks passable; 0.35 mm is 1.32 px, the first width that renders as a ring.")
    w = [26, 10, 10, 10, 46]
    print("    " + fmt_row(["candidate", "dot vs fill", "ring vs fill", "silhouette", "reading"], w))
    for r in rows:
        dot, ring, sil = casing_eval(r["hex"], sur)
        r["dot_edge"], r["ring_edge"], r["sil"] = dot, ring, sil
        if dot >= 14:
            read = "colour carries it; casing is decoration"
        elif dot >= 10 and ring >= 10:
            read = "both edges work; casing is redundancy"
        elif dot < 10 <= ring:
            read = "CASING CARRIES IT - the middle is invisible, only the ring reads"
        else:
            read = "weak on both edges at this size"
        r["casing_reliant"] = (dot < 10 <= ring)
        print("    " + fmt_row([r["name"], "%.1f" % dot, "%.1f" % ring, "%.1f" % sil, read], w))

    print("\n[10] DOT CENSUS HONESTY (gis/wp5_render.py counts pixels within 40/45/45 per channel)")
    w = [26, 11, 12, 9, 10, 9, 30]
    print("    " + fmt_row(["candidate", "false px (%)", "all_layers px", "vs today", "tight px",
                            "vs today", "verdict"], w))
    base_b = mask_hits(DOT_TODAY, "basemap_preview.png")[0]
    base_a = mask_hits(DOT_TODAY, "all_layers_aoi.png")[0]
    base_at = mask_hits(DOT_TODAY, "all_layers_aoi.png")[2]
    for r in rows:
        hb, db, hbt = mask_hits(r["hex"], "basemap_preview.png")
        ha, da, hat = mask_hits(r["hex"], "all_layers_aoi.png")
        # basemap_preview.png has no dots in it, so every hit there is a false positive; today's dot
        # scores 0 and its whole dot signal in the filled frame is base_a px.  Thresholds: false ink
        # from the basemap must stay under 5% of that signal, and the count on the filled frame under
        # 1.5x, because above that "are all 250 dots drawn?" stops being an answerable question.
        r["noise"] = 100.0 * hb / max(1, base_a)
        r["mask_ok"] = hb <= 0.05 * base_a and ha <= 1.5 * base_a
        r["mask_tight_ok"] = hbt <= 0.05 * base_at and hat <= 1.5 * base_at
        print("    " + fmt_row([r["name"], "%d (%.1f%%)" % (hb, r["noise"]), "%d" % ha,
                                "%.2fx" % ((ha + 1.0) / (base_a + 1.0)), "%d" % hat,
                                "%.2fx" % ((hat + 1.0) / (base_at + 1.0)),
                                "clean at both" if (r["mask_ok"] and r["mask_tight_ok"])
                                else ("needs tight census" if r["mask_tight_ok"]
                                      else "counts fills even at +-12")], w))
    print("    today's dot %s: %d px basemap_preview, %d px all_layers_aoi (wide box), %d px (tight +-12)"
          % (DOT_TODAY, base_b, base_a, base_at))
    print("    a dot colour whose wide-box count exceeds today's is not wrong on its own: it means")
    print("    DOT_RGB and its 40/45/45 tolerance in gis/wp5_render.py have to ship with it together.")

    print("\n[11] RANKING (worst dE00 over the real dot positions, all visions, plus the")
    print("     conservative floor from [5]; flags are hard rules, not taste)")
    order = {"normal": lambda r: r["worst"], "deut": lambda r: r["cvd"]["deuteranopia"],
             "prot": lambda r: r["cvd"]["protanopia"], "grey": lambda r: r["cvd"]["greyscale"]}[rank]
    for i, r in enumerate(sorted(rows, key=lambda q: -order(q)), 1):
        flags = []
        if r["ban"]:
            flags.append("BANNED:" + r["ban"].split(" ")[0])
        if r["clash"] is not None and r["clash"] < RAMP_HUE_MARGIN:
            flags.append("TOO CLOSE TO RAMP (%.0f deg)" % r["clash"])
        if r["casing_reliant"]:
            flags.append("casing-dependent")
        if not r.get("mask_tight_ok", True):
            flags.append("COUNTS FILLS even at +-12")
        elif not r.get("mask_ok", True):
            flags.append("needs DOT_RGB + tight census")
        print("    %2d. %-26s %s worst %5.1f  realA %5.1f realB %5.1f p5 %5.1f  %s"
              % (i, r["name"], r["hex"], r["worst"], r["rA"][0], r["rB"][0],
                 min(r["rA"][1], r["rB"][1]), "; ".join(flags) or "clean"))

    print("\n[12] DETAIL for the incumbent and the three best unflagged candidates")
    clean = [r for r in rows if not (r["ban"] or (r["clash"] is not None and r["clash"] < RAMP_HUE_MARGIN)
                                     or not r["mask_ok"])]
    picks = [r for r in rows if r["hex"] == DOT_TODAY] + \
            [r for r in sorted(clean, key=lambda q: -q["worst"]) if r["hex"] != DOT_TODAY][:3]
    for r in picks:
        for nm, ramp, alpha in (("A@0.40", RAMP_A, ALPHA_A), ("B@0.65", RAMP_B, ALPHA_B)):
            per = worst_on_ramp(r["hex"], ramp, alpha, grounds)
            wc = min(per, key=lambda q: q[1])
            sur_r = real_painted(ops, ramp, alpha)
            wr = min(((P.de0000(P.hexrgb(r["hex"]), s["rgb"]), s["name"]) for s in sur_r),
                     key=lambda q: q[0])
            print("    %-22s %s  worst class %-5s %5.1f on %-24s | real dot %-44s %5.1f"
                  % (r["name"], nm, wc[0], wc[1], wc[2], wr[1], wr[0]))

    print("\n[13] PER-CLASS worst dE00 over the sampled grounds (brief item 1: all six classes)")
    w = [26, 7, 7, 7, 7, 7, 7]
    for nm, ramp, alpha in (("Option A @0.40", RAMP_A, ALPHA_A), ("Option B @0.65", RAMP_B, ALPHA_B)):
        print("    %s" % nm)
        print("    " + fmt_row(["candidate"] + list(P.CLASSES), w))
        for r in rows:
            if r["hex"] in {DOT_TODAY, "#4b2e83", "#7b2d8e", "#ff7f00", "#2aa8a0", "#1a1a1a", "#5c1f45"}:
                per = worst_on_ramp(r["hex"], ramp, alpha, grounds)
                print("    " + fmt_row([r["name"]] + ["%.1f" % e for _, e, _ in per], w))
    return rows


# --------------------------------------------------------------------------------------------
# proof sheet
# --------------------------------------------------------------------------------------------
def sim_img(arr, vision):
    """Whole-image CVD simulation with the repo's own matrices (per-pixel simulate() is too slow
    for a 1600x1000 sheet).  Same linear -> matrix -> back-through-gamma path."""
    if vision == "normal":
        return arr
    lin = P.srgb_to_linear(np.clip(arr, 0.0, 255.0) / 255.0)
    if vision == "greyscale":
        y = lin @ np.array([0.2126, 0.7152, 0.0722])
        out = np.repeat(y[..., None], 3, axis=2)
    else:
        out = lin @ np.array(P._CVD_LINEAR[vision], dtype=float).T
    return np.clip(P.linear_to_srgb(np.clip(out, 0.0, 1.0)) * 255.0, 0.0, 255.0)


SHEET_SCALE = 0.625
SHEET_CANDS = [("today: red (the colour being replaced)", DOT_TODAY),
               ("RECOMMENDED deep violet", "#4b2e83"),
               ("runner-up plum", "#5c1f45"),
               ("orange #ff7f00 (arc 9 deg from the ramp)", "#ff7f00"),
               ("muted cyan #2aa8a0 (prot worst 0.4)", "#2aa8a0"),
               ("near-black #1a1a1a (the label pen)", "#1a1a1a")]


def proof(cands=None, zoom_at=(None, 3.0)):
    """The real map, the real ramp, the real dot size and casing - one row per candidate,
    one column per vision; plus a zoomed town crop so the dots can be judged at print size."""
    from PIL import ImageDraw, ImageFont
    cands = cands or SHEET_CANDS
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
        small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    except OSError:
        font = small = ImageFont.load_default()
    tile = (int(P.IMG_W * SHEET_SCALE), int(P.IMG_H * SHEET_SCALE))
    sheet = Image.new("RGB", (tile[0] * 4 + 50, (tile[1] + 40) * len(cands) + 60), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    d.text((12, 12), "DOT_COLOR - the operator dot in each candidate colour over Option B (red ramp "
                     "at 0.65) on the real basemap, shrunken to %.0f%%.  Zero class drawn hatch-only; "
                     "the shipped build paints nothing there." % (100 * SHEET_SCALE),
           fill=(0, 0, 0), font=font)
    for c, vision in enumerate(VISIONS):
        d.text((24 + c * (tile[0] + 10), 40), vision, fill=(0, 0, 0), font=small)
    crops = []
    orig_dot = P.OPERATOR_COLOR
    for i, (name, hexv) in enumerate(cands):
        P.OPERATOR_COLOR = hexv                       # draw_map reads this at call time
        img = P.draw_map(RAMP_B, zero_hatch_only=True, dots=True, labels=True)
        a = np.asarray(img, dtype=float)
        for c, vision in enumerate(VISIONS):
            frame = Image.fromarray(sim_img(a, vision).astype("uint8")).resize(tile, Image.LANCZOS)
            sheet.paste(frame, (20 + c * (tile[0] + 10), 56 + i * (tile[1] + 40)))
        d.text((24, 56 + i * (tile[1] + 40) - 16), "%s %s" % (name, hexv), fill=(0, 0, 0), font=small)
        crops.append((name, img))
    P.OPERATOR_COLOR = orig_dot
    out = os.path.join(P.PROOF, "dot_color_contact_sheet.png")
    sheet.save(out)
    print("wrote %s (%d bytes)" % (out, os.path.getsize(out)))

    # zoom crop: one town, each candidate at print magnification, dots and place names together
    mag = zoom_at[1]
    ext = P.aoi_extent()
    import csv
    dots = []
    with open(os.path.join(P.ROOT, "data", "operators_public.csv")) as fh:
        for row in csv.DictReader(fh):
            if (row.get("On_Map") or "yes").strip().lower() not in ("yes", "y", "true", ""):
                continue
            try:
                px, py = P.to_px(float(row["FuzzLon"]), float(row["FuzzLat"]), ext)
            except (TypeError, ValueError, KeyError):
                continue
            if 0 <= px < P.IMG_W and 0 <= py < P.IMG_H:
                dots.append((row.get("MCD") or "?", px, py))
    town = zoom_at[0]
    if town:
        sel = [t for t in dots if town.lower() in t[0].lower()]
    else:
        # the densest township in the frame: the place where a dot has to compete with other dots
        tally = {}
        for t, _, _ in dots:
            tally[t] = tally.get(t, 0) + 1
        town = max(tally, key=lambda k: tally[k])
        sel = [t for t in dots if t[0] == town]
    if not sel:
        print("no dots found for %r; skipping the zoom crop" % (town,))
        return
    # centroid of that township's dots: a crop centred on the town name can miss them entirely
    cx = sum(p for _, p, _ in sel) / len(sel)
    cy = sum(q for _, _, q in sel) / len(sel)
    print("    zoom crop centred on %s (%d dots on the map there)" % (town, len(sel)))
    hit = (cx, cy)
    half = int(140 / SHEET_SCALE)
    box = (max(0, int(hit[0]) - half), max(0, int(hit[1]) - half),
           min(P.IMG_W, int(hit[0]) + half), min(P.IMG_H, int(hit[1]) + half))
    zw, zh = int((box[2] - box[0]) * SHEET_SCALE * mag), int((box[3] - box[1]) * SHEET_SCALE * mag)
    zoom = Image.new("RGB", (zw * 3 + 40, (zh + 34) * len(crops) + 50), (255, 255, 255))
    zd = ImageDraw.Draw(zoom)
    zd.text((12, 10), "DOT_COLOR zoom - %s, %s at %.1fx: dots against place names and street ink"
            % (town, "Option B ramp at 0.65", mag), fill=(0, 0, 0), font=font)
    for c, vision in enumerate(VISIONS[:3]):
        zd.text((20 + c * (zw + 10), 36), vision, fill=(0, 0, 0), font=small)
    for i, (name, img) in enumerate(crops):
        a = np.asarray(img, dtype=float)
        for c, vision in enumerate(VISIONS[:3]):
            f = Image.fromarray(sim_img(a, vision).astype("uint8")).crop(box).resize((zw, zh),
                                                                                     Image.NEAREST)
            zoom.paste(f, (20 + c * (zw + 10), 54 + i * (zh + 34)))
        zd.text((22, 54 + i * (zh + 34) - 16), "%s %s" % (name, dict(cands)[name]),
                fill=(0, 0, 0), font=small)
    zout = os.path.join(P.PROOF, "dot_color_zoom.png")
    zoom.save(zout)
    print("wrote %s (%d bytes)" % (zout, os.path.getsize(zout)))


def ship_check():
    """Rick's decision, 2026-11-27: shipped choropleth = Option B (red ramp at 0.65), shipped dot =
    deep violet #4b2e83, casing 0.35 mm.  This re-measures, in one place and with the same code path,
    the numbers the older memos published against the RETIRED red dot, so the next person does not
    have to redo them:

      [14a] dot vs ramp, the palette lab's own metric and ground set - reproduces the published
            9.8 @0.4 / 14.4 @0.65 for red and gives the violet pair, side by side;
      [14b] per class, violet vs the shipped ramp B, at each of the three shipped dot opacities;
      [14c] the translucent pins by call sign: the 22 ZIP centroids and 3 coarse pins, each scored
            against the surround it is really drawn on, at its own opacity.

    Run: python3 gis/dot_color_lab.py --ship
    """
    grounds = P.build_backdrops()
    print("[14a] dot vs ramp, palette-lab metric (grounds from build_backdrops(): %d, worst over the"
          " five darker classes, class 1 excluded exactly as quick_score() does it)" % len(grounds))
    w = [26, 9, 9, 9]
    print("    " + fmt_row(["dot", "A@0.40", "B@0.65", "published"], w))
    pub = {DOT_RETIRED: "9.8 / 14.4 in STATUS_PALETTE_RED.md",
           DOT_SHIP: "none yet - measured here"}
    for dot in (DOT_RETIRED, DOT_SHIP):
        d = P.hexrgb(dot)
        vals = []
        for ramp, alpha in ((RAMP_A, ALPHA_A), (RAMP_B, ALPHA_B)):
            vals.append(min(P.de0000(P.over(P.hexrgb(h), g["rgb"], alpha), d)
                            for h, c in zip(ramp, P.CLASSES) if c != P.CLASSES[0]
                            for g in grounds))
        print("    " + fmt_row(["%s %s" % ("retired" if dot == DOT_RETIRED else "SHIPPED", dot)]
                              + ["%.1f" % v for v in vals] + [pub[dot]], w))

    print("\n[14b] SHIPPED dot %s vs SHIPPED ramp B @%.2f, per class, at the three dot opacities "
          "wp5_build.PRECISION_STYLE draws (100/70/45 %%)" % (DOT_SHIP, ALPHA_B))
    print("      worst over the %d grounds, all visions, and the same number on the 250 real "
          "surrounds" % len(grounds))
    w = [10, 11, 11, 11, 13, 13]
    print("    " + fmt_row(["class", "@1.00", "@0.70", "@0.45", "real @1.00", "real @0.45"], w))
    ops = real_surrounds()
    sur_b = real_painted(ops, RAMP_B, ALPHA_B)
    d = P.hexrgb(DOT_SHIP)
    for i, cls in enumerate(P.CLASSES):
        painted = [P.over(P.hexrgb(RAMP_B[i]), g["rgb"], ALPHA_B) for g in grounds]
        row = [min(P.de0000(P.over(d, p, dop), p) for p in painted) for dop in (1.0, 0.70, 0.45)]
        re = [s["rgb"] for s, o in zip(sur_b, ops) if o["cls"] == i]
        rr = [("%.1f" % min(P.de0000(P.over(d, p, dop), p) for p in re)) if re else "n/a"
              for dop in (1.0, 0.45)]
        note = "" if re else "  (no dots here)"
        print("    " + fmt_row([cls] + ["%.1f" % v for v in row] + rr + [note], w))

    print("\n[14c] THE TRANSLUCENT PINS, BY NAME (the 45 % figure in STATUS_DOT_COLOR.md SS2 was the")
    print("      worst over every real surround; this is what the 25 coarse/centroid pins actually")
    print("      get on the shipped ramp, at their own opacity)")
    for prec, dop in (("coarse pin", 0.45), ("ZIP centroid", 0.70)):
        sel = [(s, o) for s, o in zip(sur_b, ops) if o["prec"] == prec]
        if not sel:
            print("    %s: none on the map" % prec)
            continue
        vals = sorted(P.de0000(P.over(d, s["rgb"], dop), s["rgb"]) for s, _ in sel)
        print("    %-13s @%.0f%%: n=%d  worst %5.1f  p10 %5.1f  median %5.1f  best %5.1f   "
              "worst surround: %s" % (prec, 100 * dop, len(sel), vals[0],
                                      np.percentile(vals, 10), np.median(vals), vals[-1],
                                      min(sel, key=lambda so: P.de0000(P.over(d, so[0]["rgb"], dop),
                                                                       so[0]["rgb"]))[0]["name"]))
        for v in vals[:3]:
            who = [o["who"] for s, o in sel
                   if abs(P.de0000(P.over(d, s["rgb"], dop), s["rgb"]) - v) < 1e-9]
            print("        %5.1f  %s" % (v, ", ".join(who[:3])))
    v = [P.de0000(P.over(d, s["rgb"], 1.0), s["rgb"]) for s, o in zip(sur_b, ops)
         if o["prec"] == "exact pin"]
    print("    %-13s @100%%: n=%d  worst %5.1f  median %5.1f (control)"
          % ("exact pin", len(v), min(v), float(np.median(v))))


if __name__ == "__main__":
    if "--proof" in sys.argv:
        proof()
    elif "--ship" in sys.argv:
        ship_check()
    else:
        r = "normal"
        if "--rank" in sys.argv:
            r = sys.argv[sys.argv.index("--rank") + 1]
        report(rank=r)
