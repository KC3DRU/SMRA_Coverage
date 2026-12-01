#!/usr/bin/env python3
"""WP-5 build — assemble data/smra_coverage.qgz.

Reads data/basemap_smra_6co.qgz (never modified), writes data/smra_coverage.qgz:

    50 - Operators                      group (mutually exclusive? no - a plain folder)
        50.1 - Locations                data/operators_public.csv, On_Map=yes only, dots
        50.2 - Names                    operator names only, paints nothing but text
    60 - Townships                      group
        60.1 - Names                    township names only, paints nothing but text
        60.2 - Borders                  township outlines only, no labels
        60.3 - Counts                   member counts only, paints nothing but text
        60.4 - Cuts                     mutually exclusive group, plain names, expanded
            All Eight                   0 / 1 / 2 / 3-5 / 6-10 / 11-20 / 21+, AOI-wide
            Adams .. York               same bands per county, COLLAPSED on open (NIGHT2_11)
    70 - County Lines                   AOI counties, transparent fill, always-on labels
    98 - Open Street Map                basemap: ticked on open, Global opacity 40 %
    99 - USGS Topo                      basemap: in the project, unticked on open

Legend ROW order is numeric (BRIEF 12, Rick 2026-12-01: "make sure the layers are in
numerical order") and it is NO LONGER the paint order. It used to be: top of the legend
is drawn LAST, i.e. on top (measured 2026-11-30, two-polygon probe), which is why the old
file listed 52 above 51 and 64 above 63 while numbering them the other way round. The
paint order is now pinned in the project - <custom-order enabled="1">, written by
QgsLayerTreeRoot.setHasCustomLayerOrder/setCustomLayerOrderByIds - and holds exactly what
the old row order produced: operator names over their dots, township names over borders,
class fills over the count numbers. gis/wp5_tree_diff.py proves the pixels are identical.
That pin is load-bearing and fragile (see the tree section for how it can be broken).

The township borders and the township names are SEPARATE legend layers since
briefs/LAYER_SPLIT_8.md (Rick, 2026-11-30: "see the segmentation without the noise of
the names"): 61 draws outlines, 62 draws names, each with its own checkbox. Both are
the same source with the same joins; 62 carries the exact label settings base used to
carry. gis/STATUS_LAYER_SPLIT.md records the measured before/after and the merge manifest
is gis/LAYER_SPLIT_MERGE.md. The OPERATOR dots/names split follows the identical pattern
(briefs/NIGHT2_TWEAKS_11.md item 4C, default ON so the screen does not change).
Item 4B: the eight per-county cut layers ship COLLAPSED (expanded="0" - persisted in the
project, round-trip measured); All Eight stays expanded and checked.

Cuts A/C/D were retired 2026-11-26 (one scheme, nine views); the cut layers were renamed
from "60 - Townships | cut B  <x>" to the plain <x> on 2026-11-27 so the legend reads
(STRUCT-FIXES). Proof PNG names are unchanged - gis/wp5_render.py maps the plain names
back to the historical cut_b_* slugs.

The hatched "0 - no operators" class is NOT rendered by default (Rick, 2026-11-27): empty
townships show the basemap; tick the class on for a "where is nobody" map. The symbol is
unchanged, only its default render state is off.

The project stores its CRS (EPSG:3857) and a pinned EPSG:4269 -> EPSG:3857 operation in
the transform context so opening the project does not pop "Select Transformation"; the
pin records the decision QGIS was already making, it moves nobody (STRUCT-FIXES 6).

Two joins are attached to the township layers, both keyed on GEOID:
  * data/mcd_operator_counts.csv   MCDGEOID  -> joined field OpCount (+ SharePct)
  * data/pa_municipalities.gpkg    GEOID     -> joined field pd_LABEL (PennDOT/PASDA
    municipality name, the name the EOC and the municipality's own EM staff use).
    Never FIPS_MUN_CODE: WP-3b found code 70352 repeating in Cumberland and Franklin.
    Geometry stays TIGER pa_mcd; only the name comes from PennDOT. Census NAME stays.

Cut C quartiles are computed from the real OpCount column. `--cutc all` (default) is the
literal quartiles of all 308 municipalities; `--cutc nonzero` takes them from the staffed
municipalities only. Both sets of numbers are printed on every run - nothing is picked
silently (with 227 of 308 zeros the two differ).

This script is deterministic and re-runnable: it rebuilds the .qgz from the
basemap copy every time.

Run:  QT_QPA_PLATFORM=offscreen python3 gis/wp5_build.py [--cutc-all] [--out PATH]

--out PATH writes the project somewhere else (default data/smra_coverage.qgz). Use it
whenever the GUI has the real project open, e.g. --out /tmp/struct_test.qgz: a GUI save
after the build would clobber the build, and a build now would be clobbered.
"""
import csv
import math
import os
import shutil
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsProject, QgsVectorLayer, QgsVectorLayerJoinInfo,
                       QgsFillSymbol, QgsLinePatternFillSymbolLayer, QgsLineSymbol,
                       QgsMarkerSymbol, QgsSimpleMarkerSymbolLayerBase, QgsRendererRange,
                       QgsGraduatedSymbolRenderer,
                       QgsSingleSymbolRenderer, QgsVectorLayerSimpleLabeling,
                       QgsPalLayerSettings, QgsTextFormat, QgsProperty,
                       QgsLayerTreeLayer, QgsRectangle, QgsCoordinateReferenceSystem, Qgis)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_QGZ = os.path.join(ROOT, "data", "basemap_smra_6co.qgz")
OUT_QGZ = os.path.join(ROOT, "data", "smra_coverage.qgz")
GPKG = os.path.join(ROOT, "data", "boundaries.gpkg")
MUNI_GPKG = os.path.join(ROOT, "data", "pa_municipalities.gpkg")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gpkg_readonly                                # noqa: E402  WP-9: QGIS opens GPKG O_RDWR
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import operator_spread                              # noqa: E402  BRIEF 12: dot spread plan
OPS_CSV = os.path.join(ROOT, "data", "mcd_operator_counts.csv")
OPERATORS_CSV = os.path.join(ROOT, "data", "operators_public.csv")
SPREAD_CSV = os.path.join(ROOT, "data", "operator_spread.csv")
# Dots only. RULING, t25 2026-12-01: "keep dots-only, do not flip SMRA_SPREAD_LABELS", and the
# reasoning is in gis/DESIGN_NOTE_TREE_12.md section 4 - a callsign was never glued to its dot to
# begin with (median 12.8 mm of paper from a label's centre to its own dot in the real density),
# so buying a tighter link the placement engine never promised is not worth 68 665 of the 89 028
# ink pixels in a county window, which is what moving 14 labels costs, because label collision is
# one queue for the whole layer. SMRA_SPREAD_LABELS=1 still writes that variant, as a written
# experiment and not as the default.
SPREAD_LABELS = os.environ.get("SMRA_SPREAD_LABELS") == "1"
# BRIEF 12 names, one place. The dotted numbers are what the legend shows; the paint order is
# pinned separately (PAINT_TOP_FIRST below), so these strings can be read in ascending order
# without changing the map. They are also the strings every other lane looks layers up by
# (wp5_render.py, wp5_print.py, tools/qa_map.py, gis/wp5_verify.py): change them here and
# those files must change in the same commit or they fail loudly, by name, not quietly.
L_OPERATOR_GROUP = "50 - Operators"
L_OP_DOTS = "50.1 - Locations"
L_OP_NAMES = "50.2 - Names"
L_TOWNSHIP_GROUP = "60 - Townships"
L_MUNI_NAMES = "60.1 - Names"
L_MUNI_BORDERS = "60.2 - Borders"
L_MUNI_COUNTS = "60.3 - Counts"
L_CUT_GROUP = "60.4 - Cuts"
L_COUNTY = "70 - County Lines"
L_OSM = "98 - Open Street Map"
L_USGS = "99 - USGS Topo"
CUT_NAMES = ["All Eight", "Adams", "Cumberland", "Dauphin", "Franklin", "Juniata",
             "Lancaster", "Perry", "York"]
# 40.72, -74.06 is the placeholder centroid WP-4 uses for operators it could not place.
PLACEHOLDER = (40.72, -74.06)
# Operators whose QRZ position was soft are drawn smaller/lighter - WP-4 kept precision
# visible and asked that the map not pretend a ZIP centroid is a front door.
# Rick chose purple for the operators, 2026-11-27, over his own first ideas of orange and cyan:
# the street map already draws roads in orange and water in pale blue, so dots in either would
# have hidden. Purple is the one colour family the basemap barely uses (0.16 % of its pixels), it
# stays furthest from every shade of the new red town shading, and it survives a black-and-white
# printout, which orange does not (orange and a grey background measure as the same lightness).
# Measurements: gis/STATUS_DOT_COLOR.md. If this colour changes, gis/wp5_render.py's DOT_RGB -
# which counts dots in the proof pictures - has to change in the same commit.
OPERATOR_COLOR = "#4b2e83"
# 2026-11-28 Rick: "slightly bigger dots" - every tier +30 %, hierarchy kept so an
# address pin still reads smaller than a ZIP centroid than a rough area. The merge
# threshold below scales with the largest tier: neighbours down the street start
# sharing one dot (see the ~190 m line in the build report) - accepted deliberately.
PRECISION_STYLE = {"exact pin": (2.6, 100), "ZIP centroid": (3.6, 70),
                   "coarse pin": (4.4, 45)}

AOI = [("42001", "Adams"), ("42041", "Cumberland"), ("42043", "Dauphin"),
       ("42055", "Franklin"), ("42067", "Juniata"), ("42071", "Lancaster"),
       ("42099", "Perry"), ("42133", "York")]
AOI_FIPS = [f for f, _ in AOI]
COUNTY_SUBSET = '"GEOID" IN (%s)' % ",".join("'%s'" % f for f in AOI_FIPS)
MCD_SUBSET = '"CO_FIPS" IN (%s)' % ",".join("'%s'" % f for f in AOI_FIPS)

# Cut C: --cutc all (default) = the literal quartiles of all 308 municipalities,
# --cutc nonzero = quartiles of the staffed ones. The build prints both and says which one
# is in the file; with 227 of 308 zeros they are not the same map (gis/STATUS_WP5C.md).
# Ruling 2026-11-26 (t1n, PLAN 8e): the quartile cut ships on the NON-ZERO basis. The literal
# quartiles of all 308 collapse to 0 / 0 / 1 and are one flag away, not one edit away.
CUT_C_BASIS = "all" if "--cutc-all" in sys.argv else "nonzero"
CUT_C_NAME = ("60 - Townships | cut C  quartiles (all 308)" if CUT_C_BASIS == "all"
              else "60 - Townships | cut C  quartiles (staffed only)")

# ---------------------------------------------------------------- styling ----
# Zero is deliberately NOT the lightest step of the ramp: pale grey + diagonal
# hatch = "no operators here", never "no data".
ZERO_FILL = "#d9d9d9"
ZERO_HATCH = "#7c7c7c"

# WP-5 ruling: the ZERO class is opaque whatever the counts do. Grey hatch is the mark
# that carries a meaning ("nobody here"), and a transparent ground makes it mean "whatever
# is underneath" instead. So counts are translucent and zero is opaque, deliberately
# unequal. (The count opacity itself is no longer a free constant - see RAMP_BY_ALPHA.)
ZERO_OPACITY = "1"

# Ruling 2026-11-27 (Rick, STRUCT-FIXES 1): county borders are DEEP GREEN. The 2026-11-26
# ruling below was about red-on-red only - grey answered it, but a grey border then reads as
# "no data" next to the grey zero hatch. Green is neither the operator red nor the zero grey.
# (Old ruling, 2026-11-26: #c1121f borders and #b2182b dots were indistinguishable at AOI
# zoom, so borders went neutral dark grey #404040.)
COUNTY_BORDER_COLOR = "#1b5e20"
COUNTY_BORDER_WIDTH = "0.86"
# RAMP-SHIP (Rick, 2026-11-27): the choropleth reads RED, and (opacity, ramp) is ONE
# measurement, not two constants. gis/palette_red_lab.py solved each hex sequence against
# the 23 real basemap grounds AT ITS OWN OPACITY and inverted (gis/CHANGE_REQUEST_PALETTE.md
# - "these hexes are not Option A's hexes at a different opacity"). The old failure mode was
# FILL_OPACITY and RAMP9 as independent constants: edit one, leave the other, and every
# class silently lands on the wrong lightness. They cannot be edited apart any more: one
# table keyed by the shipped opacity, and --alpha (see alpha_choice) selects a whole row.
#   "0.4"  RETIRED 2026-11-28 (lead ruling, gis/STATUS_PALETTE_VIVID.md): at 0.40 the
#          measured deutan floor is 1.3-3.9 for any distinct-hue palette and the
#          zero-class separation is 3.9 - no palette works at this opacity - and the dark
#          end has to go near-black (#000d17 for palette B), which kills the 12 pt
#          township names. The row is gone from BOTH sides: wp5_verify.py's
#          LEGAL_FILL_OPACITY no longer blesses 0.4 either, so the builder cannot offer
#          it and the gate cannot approve it. ALPHA_TAG and the historical _040 proof
#          PNGs stay on disk untouched: they are cited documents, not live options.
#   "0.65" Option B - DEFAULT and only remaining row. min L* step 5.2 (the
#          CHANGE_REQUEST_WP5D.md §7 gate finally passes), span 29.0, dot distance 14.4,
#          zero-ground gap 12.1, none blue.
# Re-running the lab for a new opacity (palette_red_lab.py --alpha X) and NOT adding a row
# here is the same silent-wrong-lightness bug with better paperwork.
# History: until 2026-11-27 this was ColorBrewer YlGnBu ("#edf8b1"..."#225ea8") whose palest
# step was dropped so no count shared the zero grey, and whose two darkest steps were
# dropped for township-label legibility (gis/proof/townships_labels_over_choropleth.png,
# STATUS_WP5.md §5). The zero-grey-is-not-a-ramp-step and label-buffer checks live in
# tools/qa_map.py and read the written XML, so they police whichever row ships.
RAMP_BY_ALPHA = {
    # "0.4" row deleted 2026-11-28 - see the RETIRED note above; recovering it means
    # re-running the lab (palette_red_lab.py --alpha X), a new ruling, AND a new
    # wp5_verify.py literal, in that order.
    # 2026-11-28 Rick picked palette B (the steppier, colour-blind-safer order) from
    # gis/STATUS_PALETTE_VIVID.md: adjacent dE00 normal 11.6 / deutan 7.3 / protan 12.6,
    # county border #1b5e20 stays 27.5 from every class. The old Option-B red ramp is
    # superseded; its measurements live in palette_red_lab.py and the _065 proofs.
    "0.65": ["#fbf66d", "#ffbcb8", "#ff85be", "#8e79f6", "#b05506", "#005284"],
}
DEFAULT_ALPHA = "0.65"
ALPHA = DEFAULT_ALPHA                    # what this process ships; set by alpha_choice()
RAMP9 = list(RAMP_BY_ALPHA[DEFAULT_ALPHA])
FILL_OPACITY = DEFAULT_ALPHA

# How faint the street map sits under the shading. RICK'S UNITS, settled 2026-11-28 after I got
# this wrong once: when he names a percentage for a layer, he means the number in that layer's
# "Global opacity" box in the GUI - 40 % means the slider reads 40, NOT "40 % transparent" (which
# would be the same slider reading 60). Which slider that is, measured: the GUI reads the RENDERER
# opacity for this raster layer - at renderer opacity 0.60 his window displayed 60 - and the
# layer-level setter is a silent no-op on rasters (2026-11-27: reported 0.75 in memory, wrote
# nothing to disk), so the two cannot be confused here.
# History: asked for 25 on 2026-11-27, shipped as 0.75; asked for 40 on 2026-11-28, shipped as
# 0.60, which was the wrong reading of the same words. Now 0.40.
BASEMAP_OPACITY = 0.40

# The basemap is desaturated to FULL grey. Ruled by the lead 2026-11-29 while Rick was away,
# measurable reason: the salmon/rose class (#ffbcb8) washes out over OpenStreetMap's residential
# and retail pink, which is exactly the built-up ground where most members live. On the 23 real
# grounds (gis/STATUS_PALETTE_VIVID.md desaturation sweep) removing colour from the ground lifts
# that separation 4.2 -> ~9 and raises the colour-blind floor 7.3 -> 8.6 without touching our
# ramp at all. What we pay is landuse nuance BETWEEN tile colours (grass vs cropland), which
# carries no information on this map; luminance is untouched, so street names, water and shields
# still read. Reversible by editing this one number back to 0.
# Mechanism (measured on the bench, print/scratch/proto_preview_b_grey100.py): the ONLY one that
# works in QGIS 3.44 is layer.pipe().hueSaturationFilter().setSaturation(x). Scale is -100..+100
# with 0 = NEUTRAL (not 0..200/100-neutral as the older lab notes guessed), so 0 is "no change",
# not "grey", and -100 is the floor = full grey. QgsRasterPipe.replace()/replace(role, ...) both
# return False, so you mutate the existing filter in place. setSaturation() RETURNS NONE on
# success (this library's habit) - read the value back, never assert on the return.
BASEMAP_SATURATION = -100   # OSM tile layer; -100 = neutral grey, 0 = OpenStreetMap colours


def ramp(n: int):
    """n >= 1 colours from the current shipped ramp row, light -> dark."""
    if n <= 0:
        return []
    if n == 1:
        return [RAMP9[-2]]               # second-darkest: the class worth a single colour
    idx = [round(i * (len(RAMP9) - 1) / (n - 1)) for i in range(n)]
    return [RAMP9[i] for i in idx]


def zero_symbol():
    # No "opacity" key here: createSimple ignores it. The zero ground is meant to be opaque and
    # that is also the default, so the honest way to say it is to set it, not to hope a dict
    # entry is read.
    sym = QgsFillSymbol.createSimple({
        "color": ZERO_FILL, "outline_style": "no", "style": "solid"})
    sym.setOpacity(float(ZERO_OPACITY))
    lp = QgsLinePatternFillSymbolLayer()
    lp.setAngle(45.0)
    lp.setOffset(0.0)
    lp.setSubSymbol(QgsLineSymbol.createSimple(
        {"color": ZERO_HATCH, "width": "0.3", "width_unit": "MM", "style": "solid"}))
    sym.appendSymbolLayer(lp)
    return sym


def fill_symbol(color: str):
    """Choropleth fill, no outline: the base layer draws the 0.4 mm township lines.

    The opacity has to go through setOpacity(). QgsFillSymbol.createSimple() IGNORES an
    "opacity" key in its props dict (wp4 measured: dict "0.4" still reported sym.opacity()
    1.0 and painted full strength), so writing it in the dict is a silent no-op; this used to
    read as if the fills were opaque by design.
    """
    sym = QgsFillSymbol.createSimple({
        "color": color, "outline_style": "no", "style": "solid"})
    sym.setOpacity(float(FILL_OPACITY))
    return sym


def rng(lower, upper, color, label):
    sym = zero_symbol() if lower == 0 and upper == 0 else fill_symbol(color)
    return QgsRendererRange(lower, upper, sym, label)


def default_pipeline(src, dst):
    """PROJ's actual default operation src -> dst as a +proj=pipeline string, in
    traditional GIS order (x = longitude/easting).

    Second engine on purpose - not QGIS: pyproj 3.6 / PROJ 9.4. The pinned string must be
    the operation QGIS already applies, not a new one (STRUCT-FIXES 6c). pyproj builds the
    operation lazily, so transform the AOI centre once and read back what actually ran.
    (GDAL 3.8.4 on this box has NO osr CoordinateTransformation.GetPROJString binding -
    measured 2026-11-27 - which is why this is pyproj and not osgeo.osr.)

    TRAP guarded by the last assert: `projinfo -s EPSG:4269 -t EPSG:3857` in its default
    CRS axis order emits a leading "+step +proj=axisswap +order=2,1". QGIS feeds custom
    operations x,y (lon first), so pinning the axisswap variant transposes the AOI onto
    another continent - measured 2026-11-27: (-77, 40.2) lands 1.9e7 m off. Traditional-
    GIS-order pipelines carry no axisswap step; that is the one we pin.
    """
    import warnings
    from pyproj.transformer import Transformer
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tr = Transformer.from_crs(src, dst, always_xy=True)
        tr.transform(-77.0, 40.2)               # AOI centre; forces PROJ to materialise it
        op = tr.get_last_used_operation()
        s = op.definition
    assert s and "pipeline" in s, "pyproj returned no pipeline for %s->%s: %r" % (src, dst, s)
    out = " ".join(p if p.startswith("+") else "+" + p for p in s.split())
    assert "axisswap" not in out, "refusing to pin an axisswap pipeline: %s" % out
    print("default PROJ pipeline %s -> %s (accuracy %s m): %s" % (src, dst, op.accuracy, out))
    return out


# ----------------------------------------------------------------- labels ----
# PennDOT label first (WP-5c): the Commonwealth's own display name, with the Census
# LSAD_TYPE suffix kept so a 1 km boro is not mistaken for the township around it.
TOWNSHIP_LABEL_EXPR = (
    '"pd_LABEL" || CASE '
    "WHEN \"LSAD_TYPE\" = 'township' THEN '' "
    "WHEN \"LSAD_TYPE\" = 'borough' THEN ' Boro' "
    "WHEN \"LSAD_TYPE\" = 'city' THEN ' City' "
    "WHEN \"LSAD_TYPE\" = 'town' THEN ' Town' "
    "ELSE ' ' || \"LSAD_TYPE\" END")

# Priority 0-100, higher wins a collision. Small municipalities must win, so
# priority falls as land area rises: 1 km^2 -> ~99, >=100 km^2 -> 0.
AREA_PRIORITY_EXPR = "100 - clamp(\"ALAND\" / 1000000.0, 0, 100)"

# Operator labels are the text the EOC reads aloud, so they outrank municipal names when
# PAL has to choose (township priority tops out at 100 only for the smallest boroughs).
OPERATOR_LABEL_EXPR = "\"CallSign\" || ' - ' || \"FirstName\""


def label_settings(field_expr, size_pt, bold, buffer_pt, priority_expr=None,
                   always_show=False, priority=50, z_index=0):
    s = QgsPalLayerSettings()
    s.fieldName = field_expr
    s.isExpression = True
    s.placement = Qgis.LabelPlacement.AroundPoint      # cartographic
    s.dist = 0.0
    try:
        s.centroidInside = True                        # keep odd shapes inside
        s.centroidWhole = True                         # centroid of whole multipart
    except Exception as exc:                           # pragma: no cover
        print("  ! centroid placement properties unavailable: %r" % exc)

    fmt = QgsTextFormat()
    font = QFont("Sans Serif")
    font.setPointSizeF(size_pt)
    font.setBold(bold)
    fmt.setFont(font)
    fmt.setSize(size_pt)
    fmt.setColor(QColor("#1a1a1a"))
    buf = fmt.buffer()
    buf.setEnabled(True)
    buf.setSize(buffer_pt)
    buf.setColor(QColor("white"))
    buf.setJoinStyle(Qt.RoundJoin)
    fmt.buffer().setSize(buffer_pt)
    s.setFormat(fmt)

    s.drawLabels = True
    s.priority = priority
    # draw order inside the label pass: county names last, so a county name is never
    # written through by a municipality name or a callsign (see STATUS_WP5C.md)
    try:
        s.zIndex = z_index
    except Exception as exc:                           # pragma: no cover
        print("  ! label z-index unavailable: %r" % exc)
    if priority_expr:
        s.dataDefinedProperties().setProperty(
            QgsPalLayerSettings.Property.Priority,
            QgsProperty.fromExpression(priority_expr))
    # "Always show": draw the label even when it collides (3.44 name of alwaysShow)
    s.displayAll = bool(always_show)
    # never cull small features by size, never cap the number of labels
    s.minFeatureSize = 0.0
    s.limitNumLabels = False
    s.fitInPolygonOnly = False
    s.labelPerPart = False
    ps = s.placementSettings()
    if ps is None:
        from qgis.core import QgsLabelPlacementSettings
        ps = QgsLabelPlacementSettings()
    ps.setOverlapHandling(Qgis.LabelOverlapHandling.PreventOverlap
                          if not always_show else
                          Qgis.LabelOverlapHandling.AllowOverlapIfRequired)
    s.setPlacementSettings(ps)
    return s


# Per-township member counts (briefs/COUNTS_SHIP.md, Rick 2026-11-29). A bare number, never
# "3 members": the key says what it counts, and OpCount counts LOCATED members only - 249 of
# the 250 dots are shaded, and the 23 home-town members in data/EXCLUDED_operators.csv are not
# in this number at all.
COUNT_LABEL_EXPR = '"OpCount"'
# Rule 5: when space runs out the NAME wins. Township names are data-defined-priority by area
# (AREA_PRIORITY_EXPR, 0..100, small polygons rank highest). Half of that value is always
# <= the name's own priority, for every one of the 308 polygons, instead of a constant that a
# big township's name would outrank.
COUNT_PRIORITY_EXPR = ("clamp(0.5 * (100 - clamp(\"ALAND\" / 1000000.0, 0, 100)), 0, 50)")
# Rule 3: no zero labels. A blank township already says "nobody" by having no shading; a "0"
# in every third polygon would be the loudest thing on the map.
COUNT_FILTER = '"OpCount" IS NOT NULL AND "OpCount" > 0'
# 12 pt name sits on the point-on-surface anchor; 10 pt count goes under it. Half a 12 pt line
# is 2.1 mm, half a 10 pt line 1.8 mm, plus a 1.3 pt (0.46 mm) buffer each: 3.2 mm is the
# smallest offset where neither buffer eats the other. Measured, not eyeballed, in gis/
# STATUS_COUNTS.md.
COUNT_NAME_GAP_MM = 3.2


def township_count_label_settings():
    """10 pt number under the township name, inside its own polygon or not at all.

    Three properties carry the whole brief, and each is checked in `gis/STATUS_COUNTS.md` with
    a render rather than asserted here:

    * `fitInPolygonOnly` — QGIS's "only draw labels which fit inside the polygon". Without it a
      count in an elongated township hangs over the neighbour, and a member count belonging to
      the wrong township is misinformation on a sheet the EOC reads aloud.
    * `displayAll = False` and a priority that is half the name's own — the name is the thing a
      reader uses to find the place; the number is the extra.
    * `filterExpression` — zeros are excluded at the layer, not by the renderer, so the count
      can never be switched on by a style edit.

    Anchor is `centroidInside` (point on surface, inside the polygon) inherited from
    `label_settings()`, placement `OverPoint` with a millimetre offset: cartographic
    `AroundPoint` would let the resolver move the number to whichever side of the point is
    emptiest, and then "under the name" is a suggestion.
    """
    s = label_settings(COUNT_LABEL_EXPR, 10.0, False, 1.3,
                       priority_expr=COUNT_PRIORITY_EXPR, always_show=False,
                       priority=25, z_index=5)
    s.placement = Qgis.LabelPlacement.OverPoint
    s.offsetUnits = Qgis.RenderUnit.Millimeters
    s.xOffset = 0.0
    # POSITIVE is down. QGIS measures a label's yOffset downward from the anchor on paper, so the
    # intuitive -3.2 mm put every number above its name - measured on the shipped sheet 2026-11-29
    # (13 of 13 Cumberland counts sat north of their own name in the sidecar), which is the opposite
    # of what briefs/COUNT_LABELS.md asks for. Anyone who changes this sign again should re-run the
    # sidecar check, not re-read this comment.
    s.yOffset = +COUNT_NAME_GAP_MM
    s.fitInPolygonOnly = True
    # QGIS 3.44 has no `filterExpression` attribute on QgsPalLayerSettings. Setting one "works"
    # in exactly the way that is worst: Python accepts the new attribute, an assert that reads
    # the same object back agrees with you, and the written project contains no filter at all -
    # measured on 2026-11-29, every zero township would have been labelled. The mechanism that
    # exists, and that serialises, is the data-defined "Show label" property, which lands in the
    # file as <Option name="Show"> with the expression inside it.
    s.dataDefinedProperties().setProperty(QgsPalLayerSettings.Property.Show,
                                         QgsProperty.fromExpression(COUNT_FILTER))
    fmt = s.format()
    fmt.setColor(QColor("#1a1a1a"))     # same ink as the names: one text colour per page
    fmt.buffer().setColor(QColor("white"))
    s.setFormat(fmt)
    return s


def operator_label_settings():
    """11 pt black, white buffer at 50 % opacity, collision-resolved (not always-show).

    Was 8.0 pt; Rick: hard to see on screen, +3 pt everywhere (2026-11-28, briefs/
    LABELS_PLUS3.md). Same size feeds the print output.
    Deliberately NOT displayAll: 250 always-on names over South Middleton would be an
    unreadable blob. Collisions hide a name, never the dot - see gis/STATUS_WP5C.md.
    Bigger type means PAL places FEWER of the 250; the count is measured in gis/
    STATUS_RAMP.md, not guessed.
    """
    s = label_settings(OPERATOR_LABEL_EXPR, 11.0, False, 1.3,
                       priority_expr=None, always_show=False, priority=80, z_index=50)
    s.priority = 80
    s.dist = 0.9
    fmt = s.format()
    fmt.setColor(QColor("#000000"))   # the EOC reads this aloud: plain black, not #1a1a1a
    fmt.buffer().setColor(QColor("white"))
    fmt.buffer().setOpacity(0.5)      # "black text, 50 % white buffer"
    s.setFormat(fmt)
    return s


def operator_symbol():
    sym = QgsMarkerSymbol.createSimple({
        # White ring widened 0.2 -> 0.35 mm. At 0.2 mm the ring is 0.76 pixels on a normal screen,
        # so it painted nothing and the dot sat directly on woodland, road ink or a building.
        # 0.35 mm is 1.3 pixels on screen and 4.1 in print: enough to keep each operator looking
        # like a small object rather than a smudge, without thickening the dot itself.
        # Ring COLOUR ruled 2026-11-28 (lead, from gis/STATUS_PALETTE_VIVID.md): white ->
        # #1a1a1a. The shipped white ring's worst separation on the real basemap surrounds
        # is 2.5 dE00 - on pale ground the ring does not exist, for any dot hue, at screen
        # dpi - while a dark ring's worst is 21.1. The silhouette min(dot, ring) then
        # equals the dot's own contrast number instead of 2.5. Width unchanged at 0.35 mm.
        # Holds even if Rick keeps the violet dot.
        "name": "circle", "color": OPERATOR_COLOR, "outline_color": "#1a1a1a",
        "outline_width": "0.35", "outline_style": "solid", "size": "2.0",
        "size_unit": "mm", "angle": "0"})
    size_expr = "CASE " + " ".join(
        "WHEN \"LocationPrecision\" = '%s' THEN %g" % (k, v[0])
        for k, v in PRECISION_STYLE.items()) + " ELSE %g END" % PRECISION_STYLE["exact pin"][0]
    opac_expr = "CASE " + " ".join(
        "WHEN \"LocationPrecision\" = '%s' THEN %g" % (k, v[1])
        for k, v in PRECISION_STYLE.items()) + " ELSE %g END" % PRECISION_STYLE["exact pin"][1]
    # data-defined on the symbol *layer*, which is where the GUI stores it for a simple
    # marker and where the renderer actually reads it
    sl = sym.symbolLayer(0)
    sl.dataDefinedProperties().setProperty(
        QgsSimpleMarkerSymbolLayerBase.Property.Size, QgsProperty.fromExpression(size_expr))
    sl.dataDefinedProperties().setProperty(
        QgsSimpleMarkerSymbolLayerBase.Property.Opacity,
        QgsProperty.fromExpression(opac_expr))
    return sym


def operator_layer(name="Operators"):
    """Plotted operators only: the file holds 279 rows, 29 of them On_Map=no."""
    uri = ("file://%s?delimiter=,&detectTypes=yes&crs=EPSG:4326"
           "&xField=FuzzLon&yField=FuzzLat&spatialIndex=no&subsetIndex=no&watchFile=no"
           % OPERATORS_CSV)
    vl = QgsVectorLayer(uri, name, "delimitedtext")
    assert vl.isValid(), "operators CSV failed to load: %s" % vl.error()
    vl.setSubsetString('"On_Map" = \'yes\'')
    return vl


def apply_labels(layer, field_expr, size_pt, bold, buffer_pt,
                 priority_expr=None, always_show=False, priority=50, z_index=0):
    layer.setLabelsEnabled(True)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(
        label_settings(field_expr, size_pt, bold, buffer_pt, priority_expr, always_show,
                       priority, z_index)))
    # no scale-dependent visibility anywhere
    layer.setScaleBasedVisibility(False)


# ------------------------------------------------------------- data prep ----
STUB_NOTE = "STUB - replaced by WP-4"


def ensure_ops_csv(mcd_features):
    """Create the WP-4 stub CSV if absent. Never overwrite an existing file.

    NOTE on the brief's `# STUB ...` first line: QGIS 3.44's delimitedtext provider has
    no comment/skip-line option (see gis/STATUS_WP5.md, section 8) - a `#` line becomes
    the field names. The marker therefore lives in a `Note` column on every row.
    """
    if os.path.exists(OPS_CSV):
        return "existing"
    with open(OPS_CSV, "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["MCDGEOID", "MCD", "CountyGEOID", "County", "OpCount", "Note"])
        for geoid, name, co_fips, co_name in mcd_features:
            w.writerow([geoid, name, co_fips, co_name, 0, STUB_NOTE])
    return "stub created"


def load_ops_layer():
    # file:// prefix is required by the delimitedtext provider in 3.44.
    # MCDGEOID must stay text (it is a 10-digit FIPS string, and pa_mcd.GEOID is text),
    # hence the explicit types= override; detectTypes=yes alone types it as integer.
    uri = ("file://%s?delimiter=,&detectTypes=yes&crs=EPSG:4326"
           "&spatialIndex=no&subsetIndex=no&watchFile=no"
           "&types=string,string,string,string,integer,double" % OPS_CSV)
    layer = QgsVectorLayer(uri, "mcd_operator_counts", "delimitedtext")
    if not layer.isValid():
        layer = QgsVectorLayer("file://%s?delimiter=,&detectTypes=yes" % OPS_CSV,
                               "mcd_operator_counts", "delimitedtext")
    return layer


# The join is defined exactly once here and applied to every layer instance.
OPS_JOIN_TARGET = "GEOID"      # on pa_mcd
OPS_JOIN_FIELD = "MCDGEOID"    # on data/mcd_operator_counts.csv

# PennDOT/PASDA names, joined on GEOID for the same reason and with the same one call.
# GEOID and NOT FIPS_MUN_CODE: WP-3b measured municipal code 70352 repeating in
# Cumberland and Franklin, so the PennDOT code column is not a key.
MUNI_WANTED = {"LABEL", "MUNICIPAL_NAME", "CLASS_OF_MUNIC", "COUNTY_NAME",
               "MUNICIPAL_CODE", "FIPS_MUN_CODE"}
# Filled in main() from the provider's OWN field order. 3.44.7 bug: joinFieldNamesSubset
# given in an order that differs from the provider's field order stores the right names but
# shifts the values by one, so pd_LABEL came back as FIPS_MUN_CODE ("Mount Joy" borough
# labelled "51656 Boro"). Ordering the list the way the source does makes it correct.
MUNI_JOIN_FIELDS = []


def attach_named_join(layer, src_layer, field, prefix, subset=None, target="GEOID"):
    info = QgsVectorLayerJoinInfo()
    info.setJoinLayer(src_layer)
    info.setTargetFieldName(target)
    info.setJoinFieldName(field)
    info.setPrefix(prefix)
    info.setEditable(False)
    info.setUsingMemoryCache(True)
    if subset:
        info.setJoinFieldNamesSubset(subset)
    return layer.addJoin(info)


def attach_ops_join(layer, ops_layer):
    return attach_named_join(layer, ops_layer, OPS_JOIN_FIELD, "")


def attach_spread_join(layer, spread_layer):
    """Join the spread plan (data/operator_spread.csv) onto an operator layer by call sign.

    CallSign is unique among the 250 plotted members (checked in operator_spread's own run
    report), so this is a one-to-one attribute join with no prefix collisions: the joined
    fields arrive as sp_SpreadDeg / sp_SpreadMm and are what both data-defined expressions
    read. No JoinFieldNamesSubset on purpose - 3.44.7 shifts joined values by one position
    when a subset is handed field names in a different order from the provider's own.
    """
    return attach_named_join(layer, spread_layer, "CallSign", "sp_", target="CallSign")


def check_operators(layer, aoi_rect):
    """QA gate for the Operators layer. Ships ticked only if every check passes.

    aoi_rect is the AOI in EPSG:4326, taken from the county layer rather than hardcoded -
    the southern tier really sits at 39.7 N and a guessed box would cry wolf.

    The things that would be embarrassing on an EOC wall: an operator drawn at the
    placeholder centroid, an unlocated (On_Map=no) operator sneaking through the subset,
    or a label that renders as a field list instead of "call sign - first name".
    """
    import re
    from qgis.core import QgsExpression, QgsExpressionContext, QgsPointXY
    rows_in_file = sum(1 for _ in open(OPERATORS_CSV)) - 1
    want = sum(1 for r in csv.DictReader(open(OPERATORS_CSV)) if r["On_Map"] == "yes")
    exp = QgsExpression(OPERATOR_LABEL_EXPR)
    ctx = QgsExpressionContext()
    report, ok = [], True
    n = ph = nok = nogeo = noname = outside = 0
    samples = []
    pts = []
    for f in layer.getFeatures():
        n += 1
        g = f.geometry()
        if g is None or g.isEmpty():
            nogeo += 1
            continue
        p = g.get()
        xy = QgsPointXY(p.x(), p.y())
        pts.append((xy, f["CallSign"]))
        if abs(xy.x() - PLACEHOLDER[1]) < 0.05 and abs(xy.y() - PLACEHOLDER[0]) < 0.05:
            ph += 1
        # 3.44 sniffed the yes/no column as boolean, so test truthiness, not the literal
        if str(f["On_Map"]).strip().lower() not in ("yes", "true", "1"):
            nok += 1
        if not aoi_rect.contains(xy):
            outside += 1
        cs, fn = (f["CallSign"] or "").strip(), (f["FirstName"] or "").strip()
        if not cs or not fn:
            noname += 1
        ctx.setFeature(f)
        txt = (exp.evaluate(ctx) or "").strip()
        if not re.match(r"^[A-Z0-9]{3,}(-[A-Z0-9]+)? - \S", txt):
            noname += 1
        elif len(samples) < 4:
            samples.append(txt)
    within = sum(1 for i in range(len(pts)) for j in range(i + 1, len(pts))
                 if pts[i][0].distance(pts[j][0]) < 0.00195)  # ~190 m, scaled with the
                 #  larger dots (Rick 2026-11-28): pairs this close render as one marker.
    ok = (n == want == 250 and ph == 0 and nok == 0 and nogeo == 0 and noname == 0
          and outside == 0)
    report.append("features drawn %d, expected %d (On_Map=yes rows in a file of %d) -> %s"
                  % (n, want, rows_in_file, "ok" if n == want else "FAIL"))
    report.append("features at the placeholder centroid %.2f/%.2f (0.05 deg): %d -> %s"
                  % (PLACEHOLDER[0], PLACEHOLDER[1], ph, "ok" if ph == 0 else "FAIL"))
    report.append("On_Map!=yes inside the subset: %d -> %s" % (nok, "ok" if nok == 0 else "FAIL"))
    report.append("empty geometry %d, outside the AOI bbox %s %d -> %s"
                  % (nogeo, aoi_rect, outside, "ok" if nogeo == outside == 0 else "FAIL"))
    report.append("labels not matching 'CALLSIGN - First name': %d -> %s"
                  % (noname, "ok" if noname == 0 else "FAIL"))
    report.append("examples of the evaluated label text: %s" % ", ".join(samples))
    report.append("pairs closer than ~190 m: %d (cluster density, not a failure)" % within)
    return {"ok": ok, "report": report, "n": n, "clustered": within}


def _layer_xml_block(qgz_path, name_fragment):
    """The raw XML of one <maplayer> from a .qgz, chosen by a fragment of its name.

    Deliberately text, not QGIS: a reload hands back live objects with defaults filled in, and
    the failures worth catching are the ones where the file never got the setting at all.
    """
    import zipfile
    with zipfile.ZipFile(qgz_path) as z:
        xml = z.read([n for n in z.namelist() if n.endswith(".qgs")][0]).decode("utf-8", "replace")
    # [1:]: the text before the first <maplayer is the project preamble, and it mentions every
    # layer name in the legend. Without the slice this returns the preamble and proves nothing.
    hits = [b for b in xml.split("<maplayer")[1:] if name_fragment in b]
    assert hits, "no maplayer containing %r in %s" % (name_fragment, qgz_path)
    return hits[0]


def out_path():
    """Where to write: --out PATH, else the real project. The GUI holding the real
    project open makes a plain build a race (STRUCT-FIXES hard blocker)."""
    args = sys.argv[1:]
    if "--out" in args:
        i = args.index("--out")
        assert i + 1 < len(args) and not args[i + 1].startswith("--"), "--out needs a PATH"
        return args[i + 1]
    return OUT_QGZ


def alpha_choice():
    """--alpha VALUE selects the coupled (opacity, ramp) PAIR, or dies naming the legal
    values - one since 0.40 was retired 2026-11-28. Anything not exactly a
    RAMP_BY_ALPHA key is refused: the table is the only place hexes and opacity meet,
    and that is the whole protection (RAMP-SHIP)."""
    global ALPHA, RAMP9, FILL_OPACITY
    args = sys.argv[1:]
    a = DEFAULT_ALPHA
    if "--alpha" in args:
        i = args.index("--alpha")
        assert i + 1 < len(args) and not args[i + 1].startswith("--"), "--alpha needs a VALUE"
        a = args[i + 1]
        if a not in RAMP_BY_ALPHA:
            sys.exit("error: --alpha %r is not a shipped pair. The hexes are solved per "
                     "opacity; legal values are %s (see RAMP_BY_ALPHA in this file)."
                     % (a, " / ".join(sorted(RAMP_BY_ALPHA))))
    ALPHA = a
    RAMP9 = list(RAMP_BY_ALPHA[a])
    FILL_OPACITY = a
    assert len(RAMP9) == 6 and FILL_OPACITY == ALPHA, "ramp/opacity pair corrupted"
    print("ship pair: opacity %s, ramp %s -> %s" % (ALPHA, RAMP9[0], RAMP9[-1]))
    return a


# ------------------------------------------------------------------ main ----
def main() -> int:
    app = QgsApplication([], False)
    app.initQgis()

    # The OGR provider opens these two read-write, and setSubsetString() below then commits a
    # transaction into them (three per build: SQLite change counter moves, content does not).
    # Clear the write bits first so the provider cannot; see tools/gpkg_readonly.py.
    for _g in (GPKG, MUNI_GPKG):
        if os.path.exists(_g):
            gpkg_readonly.ensure_read_only(_g, why="wp5_build builds layers from them")

    out = out_path()
    alpha_choice()                       # refuse a half-edited palette before building
    shutil.copyfile(BASE_QGZ, out)
    print("copied %s -> %s" % (os.path.basename(BASE_QGZ), out))

    # QgsVectorLayerJoinInfo resolves join layers through QgsProject.instance(), so the
    # build must run against the instance project, not a local one.
    project = QgsProject.instance()
    if not project.read(out):
        print("FAILED to read %s" % out, file=sys.stderr)
        return 2

    # --- project CRS + pinned transform (no "Select Transformation" popup) ----
    # Measured 2026-11-27: the copy inherits the basemap's project CRS (EPSG:3857) so a
    # <projectCrs> element is present, but the file stored NO transform decision. The only
    # PROJ operation between EPSG:4269 (TIGER boundaries) and EPSG:3857 (tiles) is a
    # ballpark one (projinfo: "has ballpark transformation"), and QGIS asks the user to
    # confirm ballpark transforms on every open. Recording the decision in the project
    # silences the prompt; it records a choice and moves nobody, because it pins the same
    # null/ballpark operation QGIS was already applying (three-way deviation 0.0 m at the
    # AOI centre - gis/proto_struct.py).
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    PIPE = default_pipeline("EPSG:4269", "EPSG:3857")
    # TRAP (measured 2026-11-27): project.transformContext() returns a COPY. Calling
    # addCoordinateOperation() on it returns True and is silently thrown away; an EMPTY
    # proj string does the same and writes a context with no operation. Mutate a local
    # context and hand it back with setTransformContext().
    tc = project.transformContext()
    assert tc.addCoordinateOperation(QgsCoordinateReferenceSystem("EPSG:4269"),
                                     QgsCoordinateReferenceSystem("EPSG:3857"), PIPE, False)
    project.setTransformContext(tc)
    print("pinned transform context: %s" % project.transformContext().coordinateOperations())
    # 4326 -> 3857 and 4269 -> 4326 are deliberately NOT pinned: projinfo finds no ballpark
    # flag for 4326 -> 3857 (WGS84 to WGS84, no datum shift) and the project never draws in
    # 4326, so neither pair is prompted for. Re-verified by gis/proto_struct.py.

    # --- basemap defaults (Rick, 2026-11-27, STRUCT-FIXES 3; level raised to 40 % 2026-11-28) --
    # OSM is the basemap you see when the project opens, dimmed so the choropleth dominates it;
    # USGS Topo stays in the project for anyone who wants it, unticked. Where raster layer alpha
    # actually lands (measured 2026-11-27, when the level was 25 %): the maplayer <layerOpacity>
    # element is vector-only, and setOpacity() on a raster layer is a silent no-op (it reported
    # 0.75 in memory and wrote nothing to disk). The persisted value is renderer opacity:
    # <pipe><rasterrenderer ... opacity="0.75">. Set it on the renderer, never on the layer.
    def _basemap(name):
        hits = [l for l in project.mapLayers().values() if l.name() == name]
        assert len(hits) == 1, "expected exactly one %r from the basemap copy, got %d" % (
            name, len(hits))
        return hits[0]

    osm = _basemap("98 - Open Street Map")
    usgs = _basemap("99 - USGS Topo")
    osm.renderer().setOpacity(BASEMAP_OPACITY)
    assert abs(osm.renderer().opacity() - BASEMAP_OPACITY) < 1e-9, \
        "OSM renderer opacity not set in memory"
    # Grey ground, see BASEMAP_SATURATION. USGS Topo is deliberately NOT desaturated: it is an
    # unticked alternate whose colours (brown contours, green vegetation) are the data.
    hsf = osm.pipe().hueSaturationFilter()
    assert hsf is not None, \
        "no hueSaturationFilter on the OSM tile layer's pipe - cannot desaturate the basemap"
    hsf.setSaturation(BASEMAP_SATURATION)
    assert int(hsf.saturation()) == BASEMAP_SATURATION, \
        "OSM saturation reads back %s, wanted %d" % (hsf.saturation(), BASEMAP_SATURATION)
    project.layerTreeRoot().findLayer(osm.id()).setItemVisibilityChecked(True)
    project.layerTreeRoot().findLayer(usgs.id()).setItemVisibilityChecked(False)
    print("basemap defaults: OSM opacity %s (renderer), saturation %d (pipe), ticked; "
          "USGS Topo unticked, not desaturated"
          % (osm.renderer().opacity(), int(hsf.saturation())))

    # --- county lines -------------------------------------------------------
    county = QgsVectorLayer("%s|layername=pa_counties" % GPKG, L_COUNTY, "ogr")
    assert county.isValid(), "pa_counties failed to load"
    county.setSubsetString(COUNTY_SUBSET)
    print("county features after subset: %d (subset: %s)" % (county.featureCount(), COUNTY_SUBSET))
    # County borders: deep green, dashed (COUNTY_BORDER_COLOR; Rick 2026-11-27 replaced the
    # neutral grey, which read as "no data" next to the grey zero class). Dashed so a county line
    # is never mistaken for the solid 0.4 mm township outlines underneath it. The colour is held
    # away from both the operator dots and the ramp - gis/palette_red_lab.py measured the shipped
    # greens 30-41 dE00 from every red step - and wp5_verify.py asserts the stroke it finds, so
    # this comment cannot quietly outlive the colour. Historical note: the earlier ruling against
    # red borders (#c1121f against #b2182b dots, CIE76 11.9) is why borders were never red.
    county.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "style": "no",                 # transparent fill, basemap shows through
        "outline_color": COUNTY_BORDER_COLOR,
        "outline_width": COUNTY_BORDER_WIDTH,
        "outline_width_unit": "MM",
        "outline_style": "dash"})))
    # priority 120: above the area-ranked township labels (0-100) and above operators (80),
    # so PAL places a county name first and everything else gives way instead of the county
    # name being shoved off its centroid (which is what it did at priority 50).
    # 14 -> 17 pt per Rick 2026-11-28 (briefs/LABELS_PLUS3.md); buffer unchanged at 1.4.
    apply_labels(county, '"NAME"', 17.0, True, 1.4,
                 priority_expr=None, always_show=True, priority=120, z_index=100)

    # --- operator counts stub + join ---------------------------------------
    mcd_src = QgsVectorLayer("%s|layername=pa_mcd" % GPKG, "pa_mcd_src", "ogr")
    assert mcd_src.isValid(), "pa_mcd failed to load"
    mcd_src.setSubsetString(MCD_SUBSET)
    rows = []
    for f in mcd_src.getFeatures():
        rows.append((f['GEOID'], f['NAME'], f['CO_FIPS'], f['CO_NAME']))
    print("AOI MCDs read: %d" % len(rows))
    print("operator CSV: %s" % ensure_ops_csv(rows))

    # PennDOT/PASDA municipality names: join source only, deliberately not a legend row.
    muni = QgsVectorLayer("%s|layername=penndot_municipalities" % MUNI_GPKG,
                          "penndot_municipalities", "ogr")
    assert muni.isValid(), "pa_municipalities failed to load: %s" % muni.error()
    MUNI_JOIN_FIELDS.extend([f.name() for f in muni.fields() if f.name() in MUNI_WANTED])
    project.addMapLayer(muni, False)

    ops = load_ops_layer()
    if not ops.isValid():
        print("FAILED to load operator CSV: %s" % ops.error(), file=sys.stderr)
        return 3
    print("operator CSV layer: %d features, fields=%s"
          % (ops.featureCount(), [f.name() for f in ops.fields()]))
    project.addMapLayer(ops, False)

    # per-county counts straight from the boundary file (for the status report)
    per_county = {}
    for _g, _n, co_fips, _c in rows:
        per_county[co_fips] = per_county.get(co_fips, 0) + 1
    print("per-county MCD counts: %s"
          % ", ".join("%s=%d" % (name, per_county.get(fips, 0)) for fips, name in AOI))

    # PennDOT coverage: every AOI MCD must find exactly one PennDOT municipality on GEOID.
    penndot = {f["GEOID"]: f["LABEL"] for f in muni.getFeatures()}
    named = [g for g, *_ in rows if g in penndot]
    blank = [g for g in named if not (penndot.get(g) or "").strip()]
    print("PennDOT names: %d features in source, %d/%d AOI MCDs matched on GEOID, "
          "%d matched with an empty LABEL" % (muni.featureCount(), len(named), len(rows),
                                              len(blank)))
    assert len(named) == len(rows), "PennDOT GEOID coverage is incomplete - labels would go blank"
    diffs = [(g, n, penndot[g]) for g, n, _f, _c in rows
             if g in penndot and n.upper() != penndot[g].upper()]
    print("Census NAME vs PennDOT LABEL differing (case-insensitive): %d -> %s"
          % (len(diffs), "; ".join("%s: census %r / penndot %r" % d for d in diffs[:6])))
    print("PennDOT join field order (must match the provider order): %s" % MUNI_JOIN_FIELDS)

    # --- township layers: one source, five instances ------------------------
    def township_layer(name, subset=MCD_SUBSET):
        vl = QgsVectorLayer("%s|layername=pa_mcd" % GPKG, name, "ogr")
        assert vl.isValid(), name
        vl.setSubsetString(subset)
        assert attach_ops_join(vl, ops), "addJoin failed on %s" % name
        assert 'OpCount' in [f.name() for f in vl.fields()], \
            "joined OpCount missing on %s" % name
        assert attach_named_join(vl, muni, "GEOID", "pd_", MUNI_JOIN_FIELDS), \
            "PennDOT addJoin failed on %s" % name
        assert 'pd_LABEL' in [f.name() for f in vl.fields()], \
            "joined pd_LABEL missing on %s" % name
        return vl

    base = township_layer(L_MUNI_BORDERS)
    # A join with a field subset can name the fields correctly and still hand back the
    # neighbouring column, so compare every joined value against the source before anything
    # is styled on top of it.
    bad = [(f["GEOID"], f["pd_LABEL"], penndot.get(f["GEOID"]))
           for f in base.getFeatures() if f["pd_LABEL"] != penndot.get(f["GEOID"])]
    assert not bad, "PennDOT join returns wrong values for %d MCDs, e.g. %s" % (len(bad), bad[:3])
    print("PennDOT join check: %d/%d joined pd_LABEL values equal the source LABEL"
          % (base.featureCount(), len(rows)))
    base.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "style": "no",
        "outline_color": "#6e6e6e",  # township outline grey, see gis/STATUS_WP5.md
        "outline_width": "0.4",
        "outline_width_unit": "MM",
        "outline_style": "solid"})))
    # NO LABELS on 61 since LAYER_SPLIT_8 (Rick 2026-11-30, briefs/LAYER_SPLIT_8.md:
    # "see the segmentation without the noise of the names"). Borders and names became two
    # legend layers with their own checkboxes; the names live on "62 - Names", listed ABOVE
    # this layer (labels won line crossings before the split, and they still must - a fill
    # or line drawn from a layer listed above paints over earlier text, measured with the
    # 65 % tint probe, 2026-11-30). NIGHT2_TWEAKS_11 4A renamed 60 base -> 61 Base.
    # wp5_verify/qa_map/wp5_print/wp5_render update list: gis/LAYER_SPLIT_MERGE.md.

    # --- township names (LAYER_SPLIT_8) --------------------------------------
    # A second instance of the same 308 polygons carrying ONLY the names, so the outlines
    # can be shown without them. "Carry across everything the current layer does" is the
    # brief, and it is carried literally: the apply_labels call below is the call base
    # carried until tonight - 12 pt, 1.3 mm buffer, AREA_PRIORITY_EXPR, always_show True,
    # z_index 10 - inherited from the shipped code, NOT from the brief's prose, which got
    # three of those details wrong (0.14 mm stroke, minimumScale 550000, point_on_surface;
    # the file won, see gis/STATUS_LAYER_SPLIT.md). No scale gate was added: names stay
    # visible at the eight-county overview exactly as today, and Rick's answer to the
    # clutter is the checkbox (lead ruling 2026-11-30). No fill, no stroke: this layer
    # paints nothing but text, measured in STATUS_LAYER_SPLIT.md.
    names = township_layer(L_MUNI_NAMES)
    names.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "style": "no", "outline_style": "no"})))
    apply_labels(names, TOWNSHIP_LABEL_EXPR, 12.0, False, 1.3,
                 priority_expr=AREA_PRIORITY_EXPR, always_show=True, z_index=10)
    names.setLabelsEnabled(True)

    # --- per-township member counts -----------------------------------------------
    # A second instance of the same 308 polygons carrying ONLY the number, because the number
    # has to lose collisions against the name and QGIS resolves labels per layer. Same source,
    # same joins (`township_layer` attaches the OpCount join that every other view uses - this
    # is not a second join, it is the same join on a second instance), no fill and no stroke: it
    # paints nothing but text. Ruled in briefs/COUNTS_SHIP.md; measured in gis/STATUS_COUNTS.md.
    counts = township_layer(L_MUNI_COUNTS)
    counts.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "style": "no", "outline_style": "no"})))
    cset = township_count_label_settings()
    counts.setLabelsEnabled(True)
    counts.setLabeling(QgsVectorLayerSimpleLabeling(cset))
    counts.setScaleBasedVisibility(False)
    n_counts = sum(1 for r in csv.DictReader(open(OPS_CSV, newline="", encoding="utf-8"))
                   if (r.get("OpCount") or "0").isdigit() and int(r["OpCount"]) > 0)
    assert cset.fitInPolygonOnly, "the count layer lost fitInPolygonOnly (rule 4)"
    assert not cset.displayAll, "the count layer must lose to the name, so never always-show"
    print("count layer: %d of %d townships carry a number (OpCount > 0); zeros filtered, "
          "fit-inside-polygon on, priority = half the name's"
          % (n_counts, len(rows)))

    # ---------------------------------------------------------- choropleth ----
    # One classification, nine views (Rick, 2026-11-26 10:51: keep the fine scheme, group
    # the map by county). Every view uses the SAME AOI-wide bands: a county layer is a
    # filter and a print convenience, never a re-classification.
    #
    # That is measured, not taste. Distinct positive counts per county: Cumberland 11, York 5,
    # Perry 4, Adams 3, Dauphin 3, Franklin 3, Juniata 1 (one municipality, 2 operators),
    # Lancaster 1 (two municipalities, 1 operator each). Per-county quartiles would print a
    # legend in which one colour means "1 operator" in Lancaster and "9 operators" in
    # Cumberland. Shared bands mean the caveat is never needed.
    #
    # Schemes A (0/1-2/3-5/6-10/11+), C (quartiles) and D (staffed / not) are retired from
    # the project by the same instruction. Their code and proofs are in git and in
    # gis/STATUS_WP5.md sections 3 and 7.
    spec_b = [(0, 0, None, "0 - no operators"), (1, 1, 0, "1"), (2, 2, 1, "2"),
              (3, 5, 2, "3-5"), (6, 10, 3, "6-10"), (11, 20, 4, "11-20"),
              (21, 1e9, 5, "21+")]
    rb = ramp(len(spec_b) - 1)

    def cut_b_renderer():
        """Fresh symbols every call: each renderer owns the symbols it is handed.

        The hatched "0 - no operators" class is built with render state OFF (Rick,
        STRUCT-FIXES 2, 2026-11-27): the nine shipped choropleth layers let the basemap
        show through empty townships; the class is one tick away for a "where is nobody"
        map. The render state is set HERE, on freshly built ranges handed to a new
        renderer, and only here:
          * rng() keeps its old meaning - gis/wp5_render.py builds its scheme A/B
            comparison sheets from rng() directly (line ~835) and those sheets prove the
            grey hatch beats an unfilled zero; hiding the zero class inside rng() would
            silently defang that proof.
          * renderer().ranges() returns COPIES (measured 2026-11-27): setting the state
            on a range taken back out of a live renderer reports success and persists
            nothing.
        """
        ranges = []
        for lo, hi, ci, label in spec_b:
            r = rng(lo, hi, rb[ci] if ci is not None else "", label)
            if lo == 0 and hi == 0:
                r.setRenderState(False)
            ranges.append(r)
        return QgsGraduatedSymbolRenderer("OpCount", ranges)

    # The nine-layer build of 2026-11-26 15:14 lost about 85 % of its fill pixels and no
    # check noticed: a graduated renderer draws NOTHING for a feature whose value is NULL,
    # so a join that hands back the field but not the values looks like a map with only
    # outlines. Asserting that the field exists is not enough; assert the values.
    def check_opcount_values(vl, expect, who):
        null, wrong, seen = [], [], 0
        for f in vl.getFeatures():
            seen += 1
            got, want = f["OpCount"], expect.get(f["GEOID"])
            if got is None:
                null.append(f["GEOID"])
            elif want is None or int(got) != want:
                wrong.append((f["GEOID"], got, want))
        assert not null, ("%s: OpCount is NULL for %d/%d features (e.g. %s) - the join gave "
                          "the field, not the values, and the choropleth would paint nothing"
                          % (who, len(null), seen, null[:4]))
        assert not wrong, ("%s: %d/%d joined OpCount values differ from %s, e.g. %s"
                           % (who, len(wrong), seen, os.path.basename(OPS_CSV), wrong[:4]))
        print("  %-46s %3d features, OpCount values match the CSV %3d/%d"
              % (who.split("|")[-1].strip(), seen, seen, seen))

    expected_ops = {}
    with open(OPS_CSV) as fh:
        for row in csv.DictReader(l for l in fh if not l.startswith("#")):
            expected_ops[row["MCDGEOID"]] = int(row["OpCount"])

    # LAYER_SPLIT_8: base and names are now separate legend layers, and both must carry the
    # join VALUES, not just the fields - names is labeled from pd_LABEL and both are checked
    # here against the CSV (brief: "the join-value assertion must still pass for both").
    check_opcount_values(base, expected_ops, base.name())
    check_opcount_values(names, expected_ops, names.name())

    cuts = []
    # Renamed 2026-11-27 (STRUCT-FIXES 4): the legend shows the plain view name. Proof
    # PNG names stay cut_b_* - gis/wp5_render.py maps these names back (CHANGE_REQUEST).
    all8 = township_layer("All Eight")
    all8.setRenderer(cut_b_renderer())
    check_opcount_values(all8, expected_ops, all8.name())
    cuts.append(all8)
    for fips, co_name in AOI:
        vl = township_layer(co_name, subset='"CO_FIPS" = \'%s\'' % fips)
        vl.setRenderer(cut_b_renderer())
        check_opcount_values(vl, expected_ops, vl.name())
        cuts.append(vl)
    print("cut views: %d layers (All Eight + one per county), shared bands %s"
          % (len(cuts), " / ".join(s[3] for s in spec_b)))
    off = sum(1 for c in cuts
              if any(not r.renderState() for r in c.renderer().ranges()))
    assert off == len(cuts) == 9, "zero-class default-off reached %d/%d choropleth layers" % (
        off, len(cuts))
    print("zero class render state OFF on %d/%d choropleth layers (symbol unchanged)"
          % (off, len(cuts)))

    # Quartiles are still printed, as information for whoever reads the breaks next: they are
    # why the fixed bands of cut B were kept rather than a quantile scheme (0 / 0 / 1 across
    # all 308 collapses to the same map as "staffed / not").
    plan_all, sum_all = cut_c_plan(list(expected_ops.values()), "all")
    plan_nz, sum_nz = cut_c_plan(list(expected_ops.values()), "nonzero")
    print("quartiles, not shipped: literal all 308 %s | staffed only %s" % (sum_all, sum_nz))

    # --- operator spread (BRIEF 12, Rick 2026-12-01) ------------------------
    # Members of one household fuzz 0-800 m apart (tools/build_public_dataset.py: a 400 m hash
    # circle, rounded to 4 decimals), so on the eight-county page - where one millimetre of
    # paper is 814 m of ground and a dot is 2.95 mm across - two of them print as one mark.
    # operator_spread plans a polar offset for each member of such a cluster in PAPER
    # MILLIMETRES and refuses to plan one that would put a printed dot outside its own township
    # or county at the widest scale the map is printed at (1:814 105). Everything it decides is
    # a pure function of the geometry: single-linkage clusters at 150 m, members ordered by call
    # sign, the axis chosen to maximise the smaller of the two members' clearance inside its own
    # boundaries, ties to the lowest angle. No RNG, no timestamps.
    #
    # It ships as a 14-row sidecar (data/operator_spread.csv) joined by call sign, because
    # QGIS 3.44.7 has no QgsAuxiliaryFieldDefinition binding - "keep it in the project, out of
    # the data" is not available - and a table a human can read beats a 1 400 character
    # expression for whoever audits a dot next month. REVERSIBILITY: 236 of the 250 plotted
    # members are not mentioned by the plan at all, and for the 14 that are, deleting the two
    # data-defined properties (or this file) puts the dot and its name back exactly where they
    # are today. The pixel proof is gis/wp5_tree_diff.py, not this comment.
    spread = operator_spread.plan(
        operator_spread.load_members(OPERATORS_CSV),
        operator_spread.load_polys(GPKG, "pa_counties", where=COUNTY_SUBSET),
        operator_spread.load_polys(GPKG, "pa_mcd", where=MCD_SUBSET))
    for _ref in operator_spread.skipped_plan():
        print("spread: LEFT ALONE %s - %s" % ("/".join(_ref[:-1]), _ref[-1]))
        print("  their marks overlap exactly as they do today: separating them would drag a dot "
              "across its own township or county line, which the cap does not allow.")
    # SMRA_NO_SPREAD=1 writes the same project with the two data-defined properties and the
    # spread join left off. It exists for gis/wp5_tree_diff.py, which has to compare "tree
    # changed, spread off" against the shipped file expecting ZERO pixel difference: without
    # this switch that gate would have to undo data-defined properties in memory and hope,
    # which is not evidence. A project built this way is a diagnostic, never the shipped one.
    NO_SPREAD = os.environ.get("SMRA_NO_SPREAD") == "1"
    if NO_SPREAD:
        print("SMRA_NO_SPREAD=1: writing WITHOUT the spread join or its two data-defined "
              "properties - diagnostic only, this is not the shipped map")
    operator_spread.write_csv(SPREAD_CSV, spread)
    if spread:
        print("operator spread: %d of the plotted members move, %d clusters at %.0f m, "
              "worst displacement %.0f m of ground at 1:%d, every one still inside its own "
              "township and county"
              % (len(spread), sum(1 for cs, d in spread.items() if d["idx"] == 0),
                 operator_spread.SPREAD_TOL_M, max(d["disp_m"] for d in spread.values()),
                 int(operator_spread.OVERVIEW_SCALE)))
        for cs in sorted(spread):
            d = spread[cs]
            print("    %-8s pair member %d of %d: %.1f mm of paper along %.0f deg "
                  "(clearance %.0f m)" % (cs, d["idx"] + 1, d["n"], d["mm"], d["deg"],
                                          d["clearance_m"]))
    else:
        print("operator spread: nobody is within %.0f m of anybody, nothing moves"
              % operator_spread.SPREAD_TOL_M)

    # --- operators (points, on top of everything) ---------------------------
    operators = operator_layer(L_OP_DOTS)
    print("operators: %d features after subset On_Map=yes" % operators.featureCount())
    # AOI box read straight from the GPKG with OGR, not through the QGIS provider: the provider
    # used to intermittently return an empty extent ("unable to open database file" from
    # GetNextRawFeature) and an empty box would flag all 250 operators as outside.  Cause now
    # known: the provider flipped the file into WAL mode and this read then failed; with the file
    # write-protected the provider error is gone, but the OGR read stays - it is the direct one.
    _ds = gpkg_readonly.open_vector(GPKG)          # strictly read-only handle
    _lyr = _ds.GetLayer("pa_counties")
    _lyr.SetAttributeFilter("%s" % COUNTY_SUBSET.replace('"', ""))
    # GetExtent() ignores attribute filters (it answers from the spatial index = whole
    # state), so union the 8 county bounding boxes by hand.
    lo_x = lo_y = 1e9
    hi_x = hi_y = -1e9
    for _f in _lyr:
        bb = _f.GetGeometryRef().GetEnvelope()      # minx, maxx, miny, maxy
        lo_x, hi_x, lo_y, hi_y = min(lo_x, bb[0]), max(hi_x, bb[1]), min(lo_y, bb[2]), max(hi_y, bb[3])
    aoi4326 = QgsRectangle(lo_x, lo_y, hi_x, hi_y)
    _ds = None
    print("AOI bbox for the operator check: %s" % aoi4326)
    ops_qa = check_operators(operators, aoi4326)
    for line in ops_qa["report"]:
        print("  operators QA: %s" % line)
    # the spread has to be joined BEFORE anything evaluates its fields, and it has to be
    # joined to BOTH operator layers: the dots and the words are two instances of the same CSV
    # (NIGHT2_TWEAKS_11 4C), and a join attached to one of them moves a dot whose name stays
    # behind - the exact failure this file warns about everywhere else.
    spread_src = QgsVectorLayer("file://%s?delimiter=,&detectTypes=no" % SPREAD_CSV,
                                "operator spread (join source)", "delimitedtext")
    assert spread_src.isValid(), "spread sidecar will not load: %s" % spread_src.error()
    assert [f.name() for f in spread_src.fields()] == operator_spread.FIELDS, \
        "spread sidecar fields came back as %r" % [f.name() for f in spread_src.fields()]
    project.addMapLayer(spread_src, False)          # plumbing, never a legend row
    if NO_SPREAD:
        operators.setRenderer(QgsSingleSymbolRenderer(operator_symbol()))
    else:
        assert attach_spread_join(operators, spread_src), "spread join refused by %s" % operators.name()
        assert "sp_SpreadMm" in [f.name() for f in operators.fields()], \
            "spread join attached but its fields are not on %s" % operators.name()
        _op_sym = operator_symbol()
        _op_sym.symbolLayer(0).dataDefinedProperties().setProperty(
            QgsSimpleMarkerSymbolLayerBase.Property.Offset,
            QgsProperty.fromExpression(operator_spread.offset_expression()))
        operators.setRenderer(QgsSingleSymbolRenderer(_op_sym))
    # what Identify shows when someone clicks a dot in the EOC: the same text as the label
    operators.setDisplayExpression(OPERATOR_LABEL_EXPR)
    # NO LABELS on 51 since NIGHT2_TWEAKS_11 4C (Rick 2026-11-30: "add a sublayer that
    # allows you to display or hide the operator names"): the dots are dots, the words
    # live on "52 - Operator names", listed above them so the paint order is what the
    # single pre-split layer produced (dots, then text over dots).
    operators.setScaleBasedVisibility(False)
    project.addMapLayer(operators, False)

    # --- operator names (NIGHT2_TWEAKS_11 4C) ----------------------------------
    # Same CSV, same On_Map subset, same label settings the dots used to carry - built by
    # calling the same constructors, not by copying settings off an object (the township
    # split proved inheritance assumptions are where silent failures live). Value-checked
    # below against the dots layer, then asserted from the WRITTEN file at the tail.
    from qgis.core import QgsExpression, QgsExpressionContext  # used by the value check below
    opnames = operator_layer(L_OP_NAMES)
    # A marker has no "no style" string: createSimple({"style": "no"}) and
    # createSimple({"name": "no"}) BOTH keep the default red circle in silence (measured on
    # the written file tonight - the tail assert caught it). Removing the symbol layer was
    # the SECOND attempt and it failed worse: the written <symbol> with zero <layer>
    # children looks perfect from disk but the reload path re-injects a default circle
    # (measured: symbolLayerCount()==1 after project read, 52 painting 15 162 violet px
    # alone in data/smra_coverage.qgz at 13:02). A layer that PAINTS NOTHING is the third
    # and only honest option: size 0 leaves nothing for brush or pen to ink, and both
    # survive the write/reload round trip (probe E: reload props size='0',
    # outline_style='no', extreme-zoom render 0 nonwhite px).
    _opns_sym = QgsMarkerSymbol.createSimple({"name": "circle", "size": "0",
                                              "outline_style": "no"})
    assert _opns_sym.symbolLayerCount() == 1
    _opns_props = _opns_sym.symbolLayer(0).properties()
    assert str(_opns_props.get("size")) == "0" and _opns_props.get("outline_style") == "no", \
        "the no-paint marker's properties came back as %r" % dict(_opns_props)
    opnames.setRenderer(QgsSingleSymbolRenderer(_opns_sym))
    if not NO_SPREAD and SPREAD_LABELS:
        assert attach_spread_join(opnames, spread_src), "spread join refused by %s" % opnames.name()
        assert "sp_SpreadDeg" in [f.name() for f in opnames.fields()], \
            "spread join attached but its fields are not on %s" % opnames.name()
    # The words follow the dots in POLAR PAPER MILLIMETRES, which is the only way this build
    # can glue them: distance-from-point in millimetres plus a per-feature rotation. The
    # alternatives were each measured and each failed - @map_scale inside a data-defined
    # PositionPoint is NULL in that context (a literal in the same expression moves the label,
    # the scale-scaled version does not), data-defined OffsetXY is ignored by AroundPoint
    # placement, data-defined PositionX/Y are absolute map coordinates and take the names off
    # the page, and there is no Cartesian point-placement enum member to switch to. Both the
    # dot offset and the label distance are output-unit offsets, so the pair keeps the same
    # distance on the page at every scale and no scale factor appears anywhere in either
    # expression. Measured on the shipped project (/tmp/wsplit/probe30_gap.py): the placement
    # engine adds 1.075 mm of its own between the label ink and the anchor at 1:100 000 and
    # 1:150 000 alike, so the mover's gap equals the stay-put's gap and the constant cancels.
    # SHOULD THE WORDS FOLLOW THE DOTS? They can: distance-from-point in millimetres plus a
    # per-feature rotation moves a callsign out along the same ray its dot took, and every
    # alternative was measured and failed (@map_scale is NULL inside a data-defined PositionPoint;
    # data-defined OffsetXY is ignored by AroundPoint placement; PositionX/Y are absolute map
    # coordinates and take the names off the page). What killed it is the price, not the
    # mechanism. Label collision is ONE queue for the whole layer, so moving fourteen callsigns
    # re-runs it for everybody: names layer alone, spread on versus off, the eight-county window
    # changes 21 647 pixels and 19 994 of them are further than 10 mm from any mover, out to
    # 85 mm; a Cumberland window changes 68 665 pixels out to 59 mm, total ink 89 028 off and
    # 89 210 on - the same number of names, a different selection. That is the opposite of "the
    # other 236 stay exactly as they are", and it means every rebuilt sheet shows a different set
    # of callsigns. So the shipped build spreads the DOTS ONLY, which is local (2 547 pixels in
    # that same window, all at the seven pairs), and a moved dot stays within 2 mm of paper from
    # its own name at any scale while its partner is 3-4 mm away in the other direction.
    _opnset = operator_label_settings()
    if not NO_SPREAD and SPREAD_LABELS:
        _opnset.distUnits = Qgis.RenderUnit.Millimeters   # pixel-identical for a non-mover
        _opnset.dataDefinedProperties().setProperty(
            QgsPalLayerSettings.LabelDistance,
            QgsProperty.fromExpression(operator_spread.label_distance_expression()))
        _opnset.dataDefinedProperties().setProperty(
            QgsPalLayerSettings.LabelRotation,
            QgsProperty.fromExpression(operator_spread.label_rotation_expression()))
    opnames.setLabeling(QgsVectorLayerSimpleLabeling(_opnset))
    opnames.setLabelsEnabled(True)
    opnames.setScaleBasedVisibility(False)
    project.addMapLayer(opnames, False)
    # Re-attach nothing: OPERATOR_LABEL_EXPR reads CallSign/FirstName, columns of the CSV
    # itself, so there is no join to lose - but the SUBSET is a join-shaped failure: one
    # forgotten setSubsetString and 29 off-map operators get names. Assert it.
    assert opnames.subsetString() == operators.subsetString(), \
        "operator names layer lost the On_Map subset: %r vs %r" % (
            opnames.subsetString(), operators.subsetString())
    assert opnames.featureCount() == operators.featureCount() == 250, \
        "operator layers hold %s/%s features, expected 250" % (
            opnames.featureCount(), operators.featureCount())
    _exp = QgsExpression(OPERATOR_LABEL_EXPR)
    _bad = []
    _ctx = QgsExpressionContext()
    for f in opnames.getFeatures():
        _ctx.setFeature(f)
        _v = _exp.evaluate(_ctx)
        if not _v or " - " not in str(_v):
            _bad.append(f.id())
    assert not _bad, "operator names expression returns nothing usable for %d features: %s" % (
        len(_bad), _bad[:5])
    print("operator names layer: 250/250 features, subset identical to dots, "
          "CallSign - FirstName evaluates for every one")

    # --- the spread, evaluated the way the renderer will evaluate it ---------
    # Not "is the property set" (an object that was just configured always agrees) but "does
    # each feature produce the offset that was planned, on BOTH layers, and does nothing at all
    # for the 236 that were not planned". Both dictionaries must come out equal: that is the
    # gate against the one edit that lands on the dots and not on the names.
    _e_off = QgsExpression(operator_spread.offset_expression())
    _e_dist = QgsExpression(operator_spread.label_distance_expression())
    _e_rot = QgsExpression(operator_spread.label_rotation_expression())
    assert _e_off.isValid() and _e_dist.isValid() and _e_rot.isValid(), \
        "spread expressions do not parse: %s / %s / %s" % (
            _e_off.parserErrorString(), _e_dist.parserErrorString(), _e_rot.parserErrorString())

    def _eval_spread(layer):
        ctx = QgsExpressionContext()
        got = {}
        for feat in layer.getFeatures():
            ctx.setFeature(feat)
            v = _e_off.evaluate(ctx)
            if v is None or str(v).strip() in ("", "NULL"):
                continue
            try:
                ox, oy = [float(t) for t in str(v).split(",")]
            except ValueError:
                raise AssertionError("%s: offset expression returned %r, not x,y" % (layer.name(), v))
            got[feat["CallSign"]] = (ox, oy, _e_dist.evaluate(ctx), _e_rot.evaluate(ctx))
        return got

    if NO_SPREAD:
        print("spread value check skipped (SMRA_NO_SPREAD=1)")
        spread = {}
    _from_dots = _eval_spread(operators)
    if SPREAD_LABELS:
        _from_names = _eval_spread(opnames)
        assert _from_dots == _from_names, \
            "the spread evaluates differently on the dots and the names (%d vs %d features) - " \
            "the words would not follow their dots" % (len(_from_dots), len(_from_names))
    assert set(_from_dots) == set(spread), \
        "spread features moved: planned %d, evaluated %d (%s)" % (
            len(spread), len(_from_dots), sorted(set(spread) ^ set(_from_dots))[:5])
    _wrong = []
    for cs, (ox, oy, ddist, drot) in sorted(_from_dots.items()):
        want = spread[cs]
        # page space: +y is DOWN, so the planned map bearing has to come back out of -oy.
        # Measured, probe31: marker Offset '2,2' moves a dot right and down; a label rotated
        # 90 lands SOUTH of its point. Get either sign wrong and the name sits opposite its
        # dot for every angle that is not 0 or 180.
        bearing = math.degrees(math.atan2(-oy, ox)) % 360.0
        if abs(math.hypot(ox, oy) - want["mm"]) > 0.002:
            _wrong.append("%s offset %.3f mm, planned %.3f" % (cs, math.hypot(ox, oy), want["mm"]))
        if abs((bearing - want["deg"] + 180.0) % 360.0 - 180.0) > 0.2:
            _wrong.append("%s offset bearing %.1f, planned %.1f" % (cs, bearing, want["deg"]))
        if SPREAD_LABELS:
            if drot is None or abs(((float(drot) + want["deg"]) % 360.0)) > 0.2:
                _wrong.append("%s label rotation %r does not face the dot's ray (%.0f)"
                              % (cs, drot, want["deg"]))
            if ddist is None or abs(float(ddist) - (operator_spread.LABEL_DIST_MM + want["mm"])) > 0.002:
                _wrong.append("%s label distance %r, planned %.3f"
                              % (cs, ddist, operator_spread.LABEL_DIST_MM + want["mm"]))
    assert not _wrong, "spread expressions evaluate wrong: %s" % "; ".join(_wrong[:6])
    print("spread evaluated on both operator layers: %d movers offset exactly as planned, "
          "%d plotted members untouched (expression returns nothing for them)"
          % (len(_from_dots), operators.featureCount() - len(_from_dots)))

    # --- layer tree ---------------------------------------------------------
    # BRIEF 12 (Rick, 2026-12-01): two groups, rows in NUMERIC order.
    #
    #   50 - Operators     50.1 - Locations, 50.2 - Names
    #   60 - Townships     60.1 - Names, 60.2 - Borders, 60.3 - Counts, 60.4 - Cuts (group)
    #   70 - County Lines, 98 - Open Street Map, 99 - USGS Topo
    #
    # Row order used to BE paint order (top of the legend is drawn last = on top, measured
    # 2026-11-30), which is why the old flat tree listed 52 above 51 and 64 above 63 while
    # numbering them the other way round. Renumbering alone would therefore have flipped two
    # things nobody asked to flip: dots printing over the callsigns that belong to them, and
    # the class fills printing under the count numbers instead of over them. So the paint order
    # is now pinned in the project instead of implied by the rows:
    # QgsLayerTreeRoot.setHasCustomLayerOrder(True) + setCustomLayerOrderByIds, which Qt writes
    # as <custom-order enabled="1"> and which round-trips (measured, /tmp/wsplit/probe29:
    # legend rows stay in natural order, layerOrder() follows the pin, pixels follow
    # layerOrder()). PAINT_TOP_FIRST below IS the old row order, spelled in the new names.
    #
    # FRAGILITY, said out loud: this pin is a project setting, and the panels' right-click
    # "Order Layers" (QgsLayerTreeGroup.reorderGroupLayers) rewrites it from whatever the rows
    # are doing at the time. A later GUI drag can also leave it stale relative to the rows.
    # The tail of this build therefore asserts the pin's CONTENT, layer by layer, and so does
    # gis/wp5_verify.py - a stale pin fails a build instead of shipping a map with dots over
    # names. Only the ROOT group exposes a custom order in these bindings: a nested
    # QgsLayerTreeGroup in QGIS 3.44.7 has no setHasCustomLayerOrder at all (measured
    # AttributeError), which is why the pin is one flat list of all 17 layers rather than two
    # per-group pins.
    root = project.layerTreeRoot()
    g_ops = root.insertGroup(0, L_OPERATOR_GROUP)
    # (operators and opnames were registered with addMapLayer in the section above.)
    node_ops = QgsLayerTreeLayer(operators)
    g_ops.insertChildNode(0, node_ops)
    # QA gate: the layer ships ticked only if every check below passed.
    node_ops.setItemVisibilityChecked(ops_qa["ok"])
    g_ops.insertChildNode(1, QgsLayerTreeLayer(opnames))
    g_twp = root.insertGroup(1, L_TOWNSHIP_GROUP)
    project.addMapLayer(names, False)
    g_twp.insertChildNode(0, QgsLayerTreeLayer(names))
    project.addMapLayer(base, False)
    g_twp.insertChildNode(1, QgsLayerTreeLayer(base))
    # counts is 60.3 by NUMBER and sits third in the rows; by PAINT it is still last of the
    # four, under every class fill, which is what PAINT_TOP_FIRST holds open (unchanged since
    # 2026-11-29: the numbers are muted by the fills on purpose).
    project.addMapLayer(counts, False)
    g_twp.insertChildNode(2, QgsLayerTreeLayer(counts))
    cutgrp = g_twp.insertGroup(3, L_CUT_GROUP)
    for i, layer in enumerate(cuts):
        project.addMapLayer(layer, False)
        node = QgsLayerTreeLayer(layer)
        cutgrp.insertChildNode(i, node)
        node.setItemVisibilityChecked(i == 0)
        # NIGHT2_TWEAKS_11 4B (Rick): "for each county, collapse the cut values so that
        # the list is initially shorter ... initially, don't have them open". All Eight
        # (i == 0) stays EXPANDED and checked; the eight county cuts open COLLAPSED.
        # expanded is persisted (expanded="0" on the tree node, round-trip measured), and
        # the GUI shows a graduated layer's <range> classes as children - 7 rows per cut,
        # so this removes 56 of the 81 lines Rick's panel opens with.
        node.setExpanded(i == 0)
    cutgrp.setIsMutuallyExclusive(True)
    print("cut group mutually exclusive (in memory): %s" % cutgrp.isMutuallyExclusive())

    project.addMapLayer(county, False)
    root.insertChildNode(2, QgsLayerTreeLayer(county))

    # the rows, as the panel will show them, and the pin, as the renderer will use them
    assert [c.name() for c in root.children()] == [L_OPERATOR_GROUP, L_TOWNSHIP_GROUP,
                                                   L_COUNTY, L_OSM, L_USGS], \
        "root rows came out as %r" % [c.name() for c in root.children()]
    assert [c.name() for c in g_ops.children()] == [L_OP_DOTS, L_OP_NAMES], \
        "50's rows came out as %r" % [c.name() for c in g_ops.children()]
    assert [c.name() for c in g_twp.children()] == [L_MUNI_NAMES, L_MUNI_BORDERS,
                                                    L_MUNI_COUNTS, L_CUT_GROUP], \
        "60's rows came out as %r" % [c.name() for c in g_twp.children()]
    PAINT_TOP_FIRST = ([L_OP_NAMES, L_OP_DOTS, L_MUNI_NAMES, L_MUNI_BORDERS] + CUT_NAMES +
                       [L_MUNI_COUNTS, L_COUNTY, L_OSM, L_USGS])
    _by_name = {}
    for _l in root.layerOrder():
        _by_name.setdefault(_l.name(), _l)
    assert sorted(_by_name) == sorted(PAINT_TOP_FIRST), \
        "the tree holds %r, expected %r" % (sorted(_by_name), sorted(PAINT_TOP_FIRST))
    root.setHasCustomLayerOrder(True)
    root.setCustomLayerOrderByIds([_by_name[n].id() for n in PAINT_TOP_FIRST])
    assert root.hasCustomLayerOrder(), "the custom order pin did not take"
    assert [l.name() for l in root.layerOrder()] == PAINT_TOP_FIRST, \
        "paint order pin came back as %r" % [l.name() for l in root.layerOrder()]
    assert [c.name() for c in root.children()] == [L_OPERATOR_GROUP, L_TOWNSHIP_GROUP,
                                                   L_COUNTY, L_OSM, L_USGS], \
        "pinning the order rearranged the rows: %r" % [c.name() for c in root.children()]
    print("paint order pinned (%d layers, top first): %s"
          % (len(PAINT_TOP_FIRST), PAINT_TOP_FIRST))
    print("operators layer enabled in legend: %s" % ops_qa["ok"])
    root.findLayer(base.id()).setItemVisibilityChecked(True)
    root.findLayer(names.id()).setItemVisibilityChecked(True)
    root.findLayer(opnames.id()).setItemVisibilityChecked(True)  # 4C default ON: his screen
    # must not change under him; the checkbox is the whole feature.

    # Ruling 6, 2026-11-26: the two join-source tables are plumbing. They stay registered in
    # the project (the joins resolve through them) and out of the legend, where an empty-looking
    # row invites someone to switch the map's memory off. Asserted rather than assumed, so a
    # later edit that gives them a node fails the build instead of shipping.
    tree_ids = set()

    def walk(node):
        for ch in node.children():
            if isinstance(ch, QgsLayerTreeLayer):
                tree_ids.add(ch.layerId())
            else:
                walk(ch)
    walk(root)
    leaked = sorted(lyr.name() for lyr in project.mapLayers().values()
                    if lyr.id() in (ops.id(), muni.id(), spread_src.id())
                    and lyr.id() in tree_ids)
    assert not leaked, "join sources appear in the legend: %s" % leaked
    unresolve = sorted(str(i) for i in tree_ids if i not in project.mapLayers())
    assert not unresolve, "legend nodes with no registered layer: %s" % unresolve
    print("legend hygiene: %d layers registered, %d legend rows, join sources hidden"
          % (len(project.mapLayers()), len(tree_ids)))

    print("legend rows (top first): %s" % [n.name() for n in root.findLayers()])
    print("paint order read back off the tree: %s" % [n.name() for n in root.layerOrder()])
    # The buffer is the whole story of this script: it ends in os._exit(0), which does not flush,
    # so with stdout redirected to a file a successful build printed *nothing* and the log looked
    # like a crash that left no trace. Line buffering also keeps the useful half of the output
    # when the build raises part way, which is the case where a log earns its keep.
    sys.stdout.flush()
    if not project.write(out):
        print("FAILED to write %s" % out, file=sys.stderr)
        return 4
    # Read the counts layer's rules back OUT OF THE FILE, not off the object that was just set.
    # The distinction is not pedantry here: the zero filter was first written as
    # `cset.filterExpression = ...`, which QGIS 3.44 does not have, an assert on `cset` agreed, and
    # the project on disk had no filter - so every unstaffed township would have carried a "0".
    counts_block = _layer_xml_block(out, L_MUNI_COUNTS)
    for probe, why in (("fitInPolygonOnly=\"1\"", "rule 4, the number must never leave its polygon"),
                       # not '<Option name="Show"': Qt writes these attributes in whatever order it
                       # likes (measured: type="Map" name="Show" here, the other way in an earlier
                       # file), so probe the name alone and the expression it carries.
                       ('name="Show"', "rule 3, the data-defined Show label that carries the "
                        "zero filter"),
                       ("&quot;OpCount&quot; IS NOT NULL", "the zero filter's expression"),
                       ("fieldName=\"&quot;OpCount&quot;\"", "the label text, which must be the joined "
                        "count and nothing else")):
        assert probe in counts_block, \
            "the count layer ships without %s: %r is not in the written project" % (why, probe)
    print("count layer read back out of the written file: fitInPolygonOnly=1, Show-label filter "
          "present, text from OpCount")

    # NIGHT2_TWEAKS_11 tail asserts, all read OUT OF THE WRITTEN FILE for the same reason
    # the count probes above are: the object in memory is not the evidence.
    _t51 = _layer_xml_block(out, L_OP_DOTS)
    _t61 = _layer_xml_block(out, L_MUNI_BORDERS)
    _t52 = _layer_xml_block(out, L_OP_NAMES)
    _t62 = _layer_xml_block(out, L_MUNI_NAMES)
    for _nm, _blk in ((L_OP_DOTS, _t51), (L_MUNI_BORDERS, _t61)):
        assert "<labeling" not in _blk, \
            "%s carries a labeling block in the written file: labels leaked back onto the " \
            "paint layer, the toggle for the other one is decoration" % _nm
    for _nm, _blk in ((L_OP_NAMES, _t52), (L_MUNI_NAMES, _t62)):
        assert "<labeling" in _blk, \
            "%s ships without its label block: its checkbox would toggle nothing" % _nm
    assert "&quot;CallSign&quot;" in _t52, \
        "the operator label expression moved where the privacy gate cannot see it"
    # 52 must paint nothing but text, read from the FILE. The invariant is NOT "no symbol
    # layer" (zero-layer symbols get the default circle back on reload, measured) - it is
    # "a real layer that cannot ink a pixel": exactly one <layer>, its size option 0 and
    # its pen off. Option attributes serialize in random order, so each tag is parsed
    # token by token.
    _seg = _t52[_t52.find("<symbols>"):_t52.find("</symbols>")]
    _lts = _seg.split("<layer")[1:]
    assert len(_lts) == 1, \
        "52 - Operator names symbol must carry exactly one no-paint layer, got %d" % len(_lts)
    _lay_scope = _lts[0].split("</layer>")[0]
    _opts = {}
    import re as _rx
    for _om in _rx.finditer(r"<Option\b([^>]*)>", _lay_scope):
        _kv = dict(_rx.findall(r'(\w+)="([^"]*)"', _om.group(1)))
        if _kv.get("type") != "Map" and "name" in _kv:
            _opts[_kv["name"]] = _kv.get("value")
    assert _opts.get("size") == "0" and _opts.get("outline_style") == "no", \
        "52 - Operator names marker options %r: size must be 0 and outline_style no, " \
        "anything else paints a second set of dots" % _opts
    # collapse state (4B): the eight county cuts must be written collapsed, All Eight open.
    import zipfile as _zip
    with _zip.ZipFile(out) as _z:
        _xml = _z.read([n for n in _z.namelist() if n.endswith(".qgs")][0]).decode("utf-8", "replace")
    _tree = _xml[_xml.find("<layer-tree-group>"):_xml.find("<projectlayers")]
    _collapsed, _open_ = [], []
    for _tag in _tree.split("<layer-tree-layer")[1:]:
        _head = _tag.split(">")[0]
        _nm2 = None
        for _tok in _head.split():
            if _tok.startswith('name="') and not _tok.startswith('name=""'):
                _nm2 = _tok[6:-1]
        if _nm2 in ("Adams", "Cumberland", "Dauphin", "Franklin", "Juniata",
                    "Lancaster", "Perry", "York"):
            (_collapsed if 'expanded="0"' in _head else _open_).append(_nm2)
        if _nm2 == "All Eight":
            assert 'expanded="1"' in _head, "All Eight ships collapsed: Rick's key view would open folded"
    assert len(_collapsed) == 8 and not _open_, \
        "collapsed the wrong cut layers: collapsed=%s still-open=%s" % (_collapsed, _open_)
    print("night2 tail: 51/61 carry no labels, 52/62 carry theirs, 52 paints nothing, "
          "8 county cuts collapsed, All Eight open")

    # BRIEF 12 tail asserts. The paint-order pin is asserted by CONTENT, not existence: the
    # whole risk of a custom order is that it survives while going stale ("Order Layers" in the
    # panels rewrites it, a dragged row leaves it pointing at yesterday), and a check that only
    # asks "is there a custom order" passes on a wrong one.
    _co = _xml[_xml.find("<custom-order"):] if "<custom-order" in _xml else ""
    assert _co.startswith('<custom-order enabled="1"'), \
        "no enabled <custom-order> element in the written project: the legend rows would " \
        "become the paint order again and the dots would print over their own names"
    _co = _co[:_co.find("</custom-order>")]
    _ids = _rx.findall(r"<item>([^<]+)</item>", _co)
    _id2name = {_by_name[n].id(): n for n in PAINT_TOP_FIRST}
    assert [_id2name.get(i, "<unknown:%s>" % i) for i in _ids] == PAINT_TOP_FIRST, \
        "the written paint order is %r, expected %r" % (
            [_id2name.get(i, "?") for i in _ids], PAINT_TOP_FIRST)
    # and the spread, out of the file rather than off the objects that were just set: both
    # layers must carry the joined field AND the property that reads it, or the words and the
    # dots separate in the saved project while the in-memory build still looked right.
    for _nm, _blk, _prop in (() if NO_SPREAD else
                             ((L_OP_DOTS, _t51, "offset"),
                              (L_OP_NAMES, _t52, "labelrotation")) if SPREAD_LABELS else
                             ((L_OP_DOTS, _t51, "offset"),)):
        _low = _blk.lower()
        assert "sp_spreadmm" in _low and "sp_spreaddeg" in _low, \
            "%s does not mention the spread fields in the written file" % _nm
        assert ('name="%s"' % _prop) in _low, \
            "%s ships without a data-defined %s: the spread is a CSV nothing reads" % (_nm, _prop)
    if NO_SPREAD:
        print("brief 12 tail: paint order pinned by content (%d layers); spread OFF by request"
              % len(_ids))
    elif SPREAD_LABELS:
        assert "labeldistance" in _t52.lower(), \
            "%s ships without a data-defined labelDistance: the callsign would stay behind " \
            "its dot" % L_OP_NAMES
        print("brief 12 tail: paint order pinned by content (%d layers), spread read back on "
              "both operator layers (offset on the dots, labelDistance + labelRotation on the "
              "names)" % len(_ids))
    else:
        assert "sp_spreadmm" not in _t52.lower() and "labelrotation" not in _t52.lower(), \
            "%s carries spread plumbing the default build does not ship: the words would move, " \
            "and with them every other callsign on the sheet" % L_OP_NAMES
        print("brief 12 tail: paint order pinned by content (%d layers), spread on the DOTS ONLY; "
              "%s carries no spread plumbing, so no callsign on the page can reshuffle"
              % (len(_ids), L_OP_NAMES))

    print("wrote %s (%d bytes)" % (out, os.path.getsize(out)))
    # os._exit does not flush, and this is the script's own tail: without this line the build
    # report is missing the two lines that matter most (what file was written, and whether the
    # count layer's rules were found in it). Observed 2026-11-29, in the run that added them.
    sys.stdout.flush()
    os._exit(0)


def quartiles(vals):
    """(q1, q2, q3), linear interpolation between order statistics (numpy 'linear')."""
    v = sorted(vals)

    def q(p):
        if len(v) == 1:
            return float(v[0])
        i = p * (len(v) - 1)
        lo, hi = int(i), min(int(i) + 1, len(v) - 1)
        return v[lo] + (v[hi] - v[lo]) * (i - lo)

    return q(0.25), q(0.5), q(0.75)


def cut_c_plan(values, basis):
    """Class bands for cut C from the real OpCount column, plus population of each band.

    basis "all"     quartiles of all 308 municipalities - the literal reading of the brief.
    basis "nonzero" quartiles of the 81 staffed municipalities; the 227 zeros stay the one
                    hatched class. Ranks the places that actually have someone.
    Zero is always its own hatched class, so it is never counted as a quartile.
    Returns (bands, summary) where bands is [(lo, hi, label), ...] starting at 0.
    """
    total, mx = len(values), float(max(values))
    src = values if basis == "all" else [v for v in values if v > 0] or values
    q = quartiles(src)
    # distinct positive quartile values become the upper bounds of the lower classes
    bounds = sorted({x for x in q if x > 0})
    bounds = [b for i, b in enumerate(bounds) if not i or b > bounds[i - 1]]
    if mx <= 0:                                   # all-zero stub
        return [(0, 0, "0 - no operators")], ("degenerate: every municipality is 0")
    edges = bounds + [mx]
    bands, prev = [(0, 0, "0 - no operators")], 0
    for e in edges:
        e = int(round(e))
        if e <= prev:
            continue
        bands.append((prev + 1, e, "%d-%d" % (prev + 1, e) if e > prev + 1 else "%d" % e))
        prev = e
    pop = [sum(1 for v in values if lo <= v <= hi) for lo, hi, _ in bands]
    summary = ("basis=%s  n=%d  quartiles=%s  bands=%s  populations=%s (of %d)"
               % (basis, len(src), tuple(round(x, 2) for x in q),
                  ["%d-%g" % (lo, hi) for lo, hi, _ in bands[1:]], pop, total))
    return bands, summary


if __name__ == "__main__":
    sys.exit(main())
