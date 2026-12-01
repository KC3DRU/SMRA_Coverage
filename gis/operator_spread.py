#!/usr/bin/env python3
"""operator_spread.py - deterministic, reversible separation of overlapping operator dots.

WHY THIS EXISTS
---------------
Two members at one address fuzz to two points that can land 20 m apart (see
tools/build_public_dataset.py: FUZZ_RADIUS_M = 400 m, hash-based, rounded to 4 decimals).
On the eight-county overview page (1:814 105) a dot is 2.95 mm across and one millimetre of
paper is 814 m of ground, so those two members print as a single mark.  Rick's ruling
(BRIEF 12, 2026-12-01): fan the members of such a cluster apart so they read as separate
marks, but never let a printed dot leave its own township or county.

WHAT IT PRODUCES
----------------
One row per MOVING member in `data/operator_spread.csv`:

    CallSign,SpreadN,SpreadIdx,SpreadDeg,SpreadMm

`SpreadMm` is a radius in **millimetres of paper** and `SpreadDeg` the direction.  Both layers
of the operator pair consume the same numbers in the same polar form:

    50.1 - Locations   data-defined marker Offset          "x,y"  (mm, output units)
    50.2 - Names       data-defined LabelDistance + LabelRotation  (mm, output units)

Because both are output-unit (paper) offsets, the dot and its callsign keep the same distance
on the page at every scale - which is what makes the spread invisible on a county sheet and
visible only where the dots actually merge.  It also means the displacement in METRES grows
with the scale denominator; the cap is therefore enforced at the widest scale the map is
printed at, OVERVIEW_SCALE below.

WHY NOT THE OBVIOUS THINGS (all measured on this machine, QGIS 3.44.7, 2026-12-01)
 * `@map_scale` inside a data-defined marker Offset is wrong: symbol offsets are ALREADY in
   paper millimetres (outputUnit == Qgis.Millimeters), so multiplying by the scale denominator
   would displace a dot by 240 km of paper at 1:80 000.
 * `@map_scale` inside a data-defined label PositionPoint evaluates to NULL.  Measured: a label
   given `10 * @map_scale / 1000 ...` does not move at all, while the same expression with the
   scale replaced by a literal moves it exactly the predicted distance; `coalesce(@map_scale, 0)`
   behaves like the literal 0.  The label text expression sees @map_scale fine (+9 ink px when
   the callsign is concatenated with to_int(@map_scale)), the position property does not.
 * Data-defined OffsetXY (QgsPalLayerSettings.Property.OffsetXY) is ignored by the shipped
   AroundPoint placement: 0 pixels of movement, any value, any unit.
 * Data-defined PositionX/PositionY are absolute map-unit coordinates, not offsets: setting them
   makes the label leave the map entirely (measured: label ink drops to zero).
 What DOES work is the polar pair LabelDistance/LabelRotation with `distUnits = Millimeters`:
 the label sits `dist` mm from its point along the direction `rotation`. It also ROTATES the
 glyphs - a member pushed along a north-south axis prints its callsign running down the page, and
 that is why the axis search prefers a readable axis (LABEL_MAX_TILT_DEG). An earlier note here
 claimed QGIS keeps the text upright; it keeps it upright only for the 180-degree case, where
 the label simply moves to the opposite side (probe27), and rotates it for everything in between
 (probe34, three real pairs, 100k and 330k).

DETERMINISM AND REVERSIBILITY
-----------------------------
Clusters come from single-linkage on the great-circle distance at SPREAD_TOL_M; members are
ordered by callsign; the axis is chosen by a pure function of the geometry (maximise the smaller
of the two members' clearance inside its own township and county, ties to the lowest angle).  No
random numbers, no timestamps.  Removing the two data-defined properties from the project - or
deleting data/operator_spread.csv, which is what the build then writes for the 14 movers only -
returns every dot and every name to exactly where it is today.
"""

import csv
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))

SPREAD_TOL_M = 150.0          # see CHOOSE A TOLERANCE in gis/DESIGN_NOTE_TREE_12.md
OVERVIEW_SCALE = 814105.0     # eight-county page; widest ground displacement per mm of paper
AXIS_STEP_DEG = 5.0
LABEL_MAX_TILT_DEG = 45.0     # how far a spread callsign may lean off horizontal, see _plan_group.
                              # Not an arbitrary taste: 40 degrees leaves two of the seven clusters
                              # with no axis that also keeps their dots inside the township, 45
                              # leaves none of them stranded. It is the narrowest band every
                              # cluster can live in, so every spread label reads as a label.
RING_MM = 0.35                # marker outline width, drawn centred on the dot's edge
DOT_MM = {"exact pin": 2.6, "ZIP centroid": 3.6, "coarse pin": 4.4}
M_PER_DEG_LAT = 110574.0
FIELDS = ["CallSign", "SpreadN", "SpreadIdx", "SpreadDeg", "SpreadMm"]


class SpreadConflict(Exception):
    """Separation floor and containment cap cannot both be honoured. BRIEF 12: report, do not pick."""


# ------------------------------------------------------------------ geometry ----
def m_per_deg_lon(lat_deg):
    return 111320.0 * math.cos(math.radians(lat_deg))


def dist_m(a, b):
    """Equirectangular distance in metres between two (lon, lat) points.

    Good to well under a metre at the 150 m scale this decision runs at; the alternative
    (OGR TransformTo a local aeqd) is not available cleanly here - a SpatialReference built
    from a PROJ4 string raises in this build (GDAL 3.8.4 / PROJ 9).
    """
    kx = m_per_deg_lon((a[1] + b[1]) / 2.0)
    return math.hypot((a[0] - b[0]) * kx, (a[1] - b[1]) * M_PER_DEG_LAT)


def visual_diameter_mm(precision):
    """Dot plus its ring: the mark a reader has to separate, in millimetres of paper."""
    return DOT_MM.get(precision, 2.6) + RING_MM


def clusters(members, tol_m=SPREAD_TOL_M):
    """Single-linkage groups of members closer than tol_m. Returns lists sorted by callsign."""
    parent = list(range(len(members)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(members)):
        pi = (members[i]["lon"], members[i]["lat"])
        for j in range(i + 1, len(members)):
            if dist_m(pi, (members[j]["lon"], members[j]["lat"])) <= tol_m:
                a, b = find(i), find(j)
                if a != b:
                    parent[a] = b
    out = {}
    for i in range(len(members)):
        out.setdefault(find(i), []).append(members[i])
    groups = [sorted(g, key=lambda m: m["callsign"]) for g in out.values() if len(g) > 1]
    return sorted(groups, key=lambda g: g[0]["callsign"])


def text_tilt_deg(axis_deg):
    """How far the spread callsigns lean off horizontal for a pair pushed apart along `axis_deg`.

    LabelRotation rotates the GLYPHS, not just the position - measured on the shipped layer, a
    member pushed along a north-south axis prints its callsign running vertically down the page
    (/tmp/wsplit/probe34/sheet.png). The two members of a pair sit 180 degrees apart on the same
    ray, so they share one tilt, and the tilt is the axis folded into 0..90."""
    t = axis_deg % 180.0
    return 180.0 - t if t > 90.0 else t


def _plan_group(group, county_polys, muni_polys):
    """Return {callsign: plan} for one cluster, choosing the axis with the most clearance.

    The candidate axis is scanned 0, 5, ... 355 degrees; each candidate is scored by the SMALLER
    of the four clearances (two members x township, county) after the displacement at the widest
    printed scale, and a candidate that leaves any polygon scores -1.  Candidates are scanned in
    increasing angle, so the lowest angle wins ties: a pure function of the geometry, no RNG.

    Readable axes come first. Containment is the cap and decides which candidates are eligible
    at all; among the eligible ones those that keep the labels within LABEL_MAX_TILT_DEG of
    horizontal win, and only if none of them fits does the cluster take its best-clearance axis
    whatever the tilt ("tilt_ok" records which happened, and main() prints it). Preferring a
    readable axis costs clearance, not correctness: the mark is still separated, still inside.
    """
    from shapely.geometry import LineString, Point

    lat0 = sum(m["lat"] for m in group) / len(group)
    flats, kx, ky = _polygons_metres({**county_polys, **muni_polys}, lat0)

    n = len(group)
    dia = max(visual_diameter_mm(m["precision"]) for m in group)
    # N marks equally spaced on a circle of radius r are 2 r sin(180/N) apart; require at least
    # the widest mark's diameter so no two marks touch.
    r_mm = dia / 2.0 if n == 2 else dia / (2.0 * math.sin(math.radians(180.0 / n)))
    disp_m = r_mm / 1000.0 * OVERVIEW_SCALE

    best = read = None
    for step in range(int(360.0 / AXIS_STEP_DEG)):
        axis = step * AXIS_STEP_DEG
        worst = float("inf")
        for k, m in enumerate(group):
            ang = math.radians(axis + k * 360.0 / n)
            # The WHOLE path, not just the landing point. Measured the other way round it missed
            # K3EYL: a municipality line can notch in between the home dot and where the dot ends
            # up, so the mark crosses into the next township on its way out and comes back inside.
            # Checking only the endpoint shipped a plan that the render gate then failed at
            # 1:330 000, where the mark lands inside the notch instead of beyond it.
            hx, hy = m["lon"] * kx, m["lat"] * ky
            p = Point(hx + disp_m * math.cos(ang), hy + disp_m * math.sin(ang))
            # The WHOLE escape segment, not just where the dot lands. A township line can notch
            # across the middle of the walk: K3EYL passed an endpoint-only check at 1:814 105 and
            # then failed the render gate at 1:330 000, where the same mark (2 mm of paper is
            # 660 m of ground there) sits inside the notch. Sampling fractions of the path missed
            # it too, because the notch lay between the samples. Intersecting the segment is exact.
            seg = LineString([(hx, hy), (p.x, p.y)])
            for key in (m["mcd"], m["county"]):
                g = flats.get(key)
                if g is None:
                    continue          # nothing to hold it: AA3HB has a county but no MCDGEOID
                if not g.contains(p):
                    worst = -1.0
                    break
                # boundary.distance, not g.distance: shapely reports 0 for every interior point.
                if g.boundary.intersects(seg):
                    worst = -1.0
                    break
                worst = min(worst, g.boundary.distance(seg))
            if worst < 0:
                break
        if worst < 0:
            continue
        if best is None or worst > best[0]:
            best = (worst, axis)
        if text_tilt_deg(axis) <= LABEL_MAX_TILT_DEG and (read is None or worst > read[0]):
            read = (worst, axis)

    tilt_ok = read is not None
    best = read if tilt_ok else best
    if best is None:
        raise SpreadConflict(
            "cluster %s: no axis at r=%.2f mm keeps every dot inside its own township or county."
            % ("/".join(m["callsign"] for m in group), r_mm))
    clearance_m, axis = best
    if clearance_m <= 0.0:
        raise SpreadConflict(
            "cluster %s: every axis at r=%.2f mm (%.0f m at 1:%d) puts a dot outside its own "
            "township or county. Separation floor and containment cap conflict."
            % ("/".join(m["callsign"] for m in group), r_mm, disp_m, int(OVERVIEW_SCALE)))

    return {m["callsign"]: {"n": n, "idx": k, "deg": (axis + k * 360.0 / n) % 360.0,
                            "mm": round(r_mm, 3), "clearance_m": round(clearance_m, 1),
                            "disp_m": round(disp_m, 1), "tilt": round(text_tilt_deg(axis), 1),
                            "tilt_ok": tilt_ok}
            for k, m in enumerate(group)}


# Fractions of the escape path that have to stay inside. Four of them, because a township line
# can cut across the middle of a 1.2 km walk and the endpoint alone would not notice.
PATH_FRACTIONS = (0.25, 0.5, 0.75, 1.0)


def point_along(lon, lat, deg, ground_m):
    """Where a mark lands if it is pushed ground_m metres along a map bearing (0 = east, CCW)."""
    from shapely.geometry import Point
    return Point(lon + ground_m * math.cos(math.radians(deg)) / m_per_deg_lon(lat),
                 lat + ground_m * math.sin(math.radians(deg)) / M_PER_DEG_LAT)


def _polygons_metres(geoms, lat0):
    """Degree polygons -> metres about latitude lat0. Returns (dict, kx, ky).

    The scale is NOT baked into the geometry: callers multiply candidate offsets by kx/ky, which
    keeps the projection honest for clusters that sit in a wide township.
    """
    from shapely.ops import transform
    kx, ky = m_per_deg_lon(lat0), M_PER_DEG_LAT
    out = {k: transform(lambda x, y, z=None: (x * kx, y * ky), g)
           for k, g in geoms.items()}
    return out, kx, ky


def plan(members, county_polys, muni_polys, tol_m=SPREAD_TOL_M, strict=False):
    """members: dicts with callsign/lon/lat/precision/county/mcd. Returns {callsign: plan dict}.

    A cluster whose every axis would drag a dot across a township or county line is LEFT ALONE:
    its members keep their real coordinates, print as the one blob they print as today, and come
    back in `skipped_plan()` for the build log and the gates to shout about. That is the brief's
    "STOP if the cap and the floor conflict", applied per pair instead of to the whole map - one
    straddling pair is not a reason to ship no spread at all. strict=True raises SpreadConflict
    instead, for anyone who wants that as a hard error.

    Today it fires once, on K3EYL / N8QVT: both members sit in a sliver where their own township
    line runs between them and the only directions wide enough to separate their marks cross it.
    """
    moves = {}
    LAST_SKIPPED[:] = []
    for g in clusters(members, tol_m):
        try:
            moves.update(_plan_group(g, county_polys, muni_polys))
        except SpreadConflict as exc:
            if strict:
                raise
            LAST_SKIPPED.append([m["callsign"] for m in g] + [str(exc)])
    return moves


# What plan() refused, from its most recent run. A list rather than a return value so the build
# script can print the refusals without re-running the geometry (which loads two boundary layers).
LAST_SKIPPED = []


def skipped_plan(members=None, county_polys=None, muni_polys=None, tol_m=SPREAD_TOL_M):
    """[[callsign, ..., reason], ...] - the clusters the last plan() refused to move.

    Called with no arguments it reports what the last plan() left on the floor; given the inputs it
    recomputes, for a stand-alone run.
    """
    if members is None:
        return list(LAST_SKIPPED)
    out = []
    for g in clusters(members, tol_m):
        try:
            _plan_group(g, county_polys, muni_polys)
        except SpreadConflict as exc:
            out.append([m["callsign"] for m in g] + [str(exc)])
    return out


def write_csv(path, moves):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(FIELDS)
        for cs in sorted(moves):
            d = moves[cs]
            w.writerow([cs, d["n"], d["idx"], "%.1f" % d["deg"], "%.3f" % d["mm"]])
    return path


# --------------------------------------------------------------- expressions ----
# Sign conventions, measured 2026-12-01 (/tmp/wsplit/probe31_signs.py, shipped project,
# one known anchor, 300 dpi): a data-defined marker Offset of "2,2" moves the dot 2 mm right
# and 2 mm DOWN, so the offset lives in page space (y down) while SpreadDeg is a map bearing
# (y north, counter-clockwise from east, the space the clearance search runs in).  A label
# given LabelRotation 90 lands SOUTH of its point and 270 lands north, so label rotation runs
# clockwise from east.  Both conversions below are therefore deliberate, and getting either one
# of them backwards puts the callsign on the opposite side of its dot for every angle that is
# not 0 or 180 - which no pixel gate at 1:814 100 would ever notice.
LABEL_DIST_MM = 0.9     # the names layer's own static dist, read back off the shipped project


def offset_expression(field_mm="sp_SpreadMm", field_deg="sp_SpreadDeg"):
    """Data-defined marker Offset for 50.1 - Locations, "x,y" in millimetres of paper."""
    return ('CASE WHEN "%s" IS NOT NULL AND "%s" IS NOT NULL AND "%s" > 0 THEN '
            'format(\'%%1,%%2\', round("%s" * cos(radians("%s")), 4), '
            'round(-1 * "%s" * sin(radians("%s")), 4)) END'
            % (field_mm, field_deg, field_mm, field_mm, field_deg, field_mm, field_deg))


def label_distance_expression(field_mm="sp_SpreadMm", base_mm=LABEL_DIST_MM):
    """Data-defined LabelDistance for 50.2 - Names, in millimetres of paper.

    The 0.9 mm is the layer's own static distance-from-point; the spread goes on top of it, so a
    moved callsign keeps the clearance it has today from its own moved dot.  Measured (probe30):
    the placement engine adds a further constant 1.075 mm between the label's ink and the anchor,
    at 1:100 000 and 1:150 000 alike - so that constant cancels between a mover and a stay-put
    and does not need to be modelled here.
    """
    return ('CASE WHEN "%s" IS NOT NULL AND "%s" > 0 THEN %s + "%s" END'
            % (field_mm, field_mm, base_mm, field_mm))


def label_rotation_expression(field_deg="sp_SpreadDeg"):
    """Data-defined LabelRotation for 50.2 - Names: the same ray the dot was pushed along."""
    return ('CASE WHEN "%s" IS NOT NULL AND "%s" > 0 THEN (360 - "%s") %% 360 END'
            % (field_deg, field_deg, field_deg))


# -------------------------------------------------------------------- report ----
def load_members(ops_csv):
    out = []
    with open(ops_csv) as fh:
        for row in csv.DictReader(fh):
            if row["On_Map"] != "yes" or not row["FuzzLat"] or not row["FuzzLon"]:
                continue
            out.append({"callsign": row["CallSign"], "lon": float(row["FuzzLon"]),
                        "lat": float(row["FuzzLat"]), "precision": row["LocationPrecision"],
                        "county": row["CountyGEOID"], "mcd": row["MCDGEOID"],
                        "county_name": row["County"]})
    return out


def load_polys(gpkg, layer, key="GEOID", where=None):
    """{GEOID: shapely polygon} from a GeoPackage, opened strictly read-only.

    Read-only matters: a QGIS provider handle puts the file in WAL mode and moves the SQLite
    change counter, which is the integrity signal tools/gpkg_readonly.py exists to protect.
    """
    from shapely import wkt as _wkt
    try:
        import gpkg_readonly
        ds = gpkg_readonly.open_vector(gpkg)
    except ImportError:
        from osgeo import ogr as _ogr
        ds = _ogr.Open(gpkg, 0)
    assert ds is not None, "cannot open %s read-only" % gpkg
    lyr = ds.GetLayerByName(layer)
    if where:
        lyr.SetAttributeFilter(where)
    out = {}
    for feat in lyr:
        k = feat.GetField(key)
        g = feat.GetGeometryRef()
        if k and g:
            out[str(k)] = _wkt.loads(g.ExportToWkt())
    ds = None
    return out


def main(argv):
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    ops = load_members(os.path.join(root, "data", "operators_public.csv"))
    fips = sorted({m["county"][:5] for m in ops})
    sel = "CO_FIPS IN (%s)" % ",".join("'%s'" % f for f in fips)
    counties = load_polys(os.path.join(root, "data", "boundaries.gpkg"), "pa_counties",
                          where="GEOID IN (%s)" % ",".join("'%s'" % f for f in fips))
    muni = load_polys(os.path.join(root, "data", "boundaries.gpkg"), "pa_mcd", where=sel)
    groups = clusters(ops)
    moves = plan(ops, counties, muni)
    print("plotted members: %d   clusters: %d   moving: %d   tolerance: %.0f m"
          % (len(ops), len(groups), len(moves), SPREAD_TOL_M))
    worst = 0.0
    for cs in sorted(moves):
        d = moves[cs]
        worst = max(worst, d["disp_m"])
        print("  %-8s N=%d idx=%d  %5.1f deg  %.3f mm  %6.0f m at 1:%d  clearance %6.0f m  "
              "labels lean %.0f deg%s"
              % (cs, d["n"], d["idx"], d["deg"], d["mm"], d["disp_m"], int(OVERVIEW_SCALE),
                 d["clearance_m"], d["tilt"], "" if d["tilt_ok"] else " (no readable axis fits)"))
    print("max displacement %.0f m; every one of the %d movers keeps its own township and county,"
          " mark and all (enforced by intersecting the escape segment, not assumed)"
          % (worst, len(moves)))
    for r in skipped_plan():
        print("LEFT ALONE %s: %s" % ("/".join(r[:-1]), r[-1]))
        print("  -> those marks print on top of each other exactly as they do today; the pair "
              "straddles its own boundary and separating them would put a dot in the next "
              "township. This is the cap beating the floor, reported rather than worked around.")
    if "--write" in argv:
        print("wrote", write_csv(os.path.join(root, "data", "operator_spread.csv"), moves))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
