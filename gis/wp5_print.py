#!/usr/bin/env python3
"""wp5_print - five print pages for the SMRA membership maps, one merged PDF.

Brief: briefs/PRINT_LAYOUTS.md (2026-11-28), rebuilt under PRINT_FIT (same date).
Owner: t23. Owned files: this script, print/**, gis/STATUS_PRINT.md.

    QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --check
    QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --page1 [OUT.pdf]
    QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --pdf     [OUT.pdf]
    QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --verify-pdf [PDF]
    QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --lines-control [COUNTY]
    QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --selftest-table

THE 2026-11-30 BATCH (Rick, with the printed sheet in his hands) reshaped four things, all of
them print-side so the screen map did not have to move: the footer and class key went 7 -> 9 pt;
page 1 is dots at ONE size (3.6 mm) with 9.5 pt callsigns and a one-line key that counts the
roster instead of describing dot sizes; the member-count labels are off the county pages and a
MEMBERS BY TOWNSHIP table sits under the map instead (map frame 8.10 -> 6.60 in); township names
are 11 pt and a county page prints only its own county's names. See STATUS_PRINT.md section 13
for what each of those cost - the table is refused before it is drawn unless its numbers match
the shading (--selftest-table proves the check can say no).

BRANCH B (lead ruling 2026-11-28): the map is painted by QgsMapRendererParallelJob
straight into a 300-dpi raster, the page is composed with PIL (map pasted into the
frame, text drawn with DejaVu), and the five pages are saved as one PDF. The QGIS
print-layout engine is used for NOTHING any more. The project file is never written:
no project.write() call exists anywhere in this file.

Why the layout map item was abandoned (all measured today, QGIS 3.44.7, on the page
that ships - full notes in gis/STATUS_PRINT.md):
  * probe_vertical_window.py: a #00ff00 rectangle 2x the AOI height SOUTH of the AOI
    (the only content change between two renders at identical extent): 0 probe pixels,
    and the county boundary did not move by one pixel (525 px row both times). The
    vertical window IGNORES content - the "invisible margin polygon" fix is dead.
  * probe_window_anchor.py: even the raw, aspect-matched extent is not the painted
    window: 16.6 mm of requested top padding came back as 44.4 mm, and inflating the
    rectangle's yMaximum by 40 % changed both the top AND bottom margins. Horizontal
    is exact; vertical is not. QgsLayoutItemMap.setExtent does not do what its docs say.
  * The earlier north "headroom compensation" in page_extent() was written to cancel
    that item misbehaviour. QgsMapRendererJob honours setExtent exactly, so the
    compensation was DELETED (lead ruling): keeping it would shove the geography
    12.8 km off centre in a raster that needs no cancelling.
  * Everything else learned the hard way about the layout era still stands and is
    preserved in print/scratch/wp5_print_layout_era.py.bak (labels needed setPos not
    setRect; legends unplaceable; pictures render nothing; LayoutInches inflates text;
    profile dpi=300; removeLayout segfaults; remove the .bak if you miss it, but the
    pixel-verification half of THIS file came out of that era unchanged).

Text is RASTER in this build (lead chose route a: one artifact; verify_pdf rasterizes
anyway so the gate is identical). Consequence stated honestly: pdftotext returns
nothing from this PDF. If Rick wants selectable text, route b (QGIS text-only layout
merged under/over the map raster with pdftk) is the documented alternative; the
prototype in print/scratch/proto_branchB_page1.py proves both halves of it.

Fit discipline is unchanged in spirit: the geography is only allowed to ship after a
render MEASURES >= TARGET_EDGE_MM of white between ink and frame on every side
(fit_raster), the shipped PDF is re-rasterized and re-measured (verify_pdf), and the
margin gate proves ITSELF first (selftest_margins: an ink-flush frame must fail).
"""
import copy
import csv
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gpkg_readonly  # noqa: E402
import print_size_gate as SIZE  # noqa: E402  (does not import QGIS at module scope)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsProject, QgsMapSettings,  # noqa: E402
                       QgsMapRendererParallelJob, QgsRectangle,
                       QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsNetworkAccessManager, QgsGraduatedSymbolRenderer,
                       QgsGeometry, QgsWkbTypes, Qgis, QgsVectorLayerSimpleLabeling,
                       QgsExpression, QgsExpressionContext, QgsPointXY,
                       QgsExpressionContextUtils)
from qgis.PyQt.QtCore import QRectF, QCoreApplication, QSize  # noqa: E402
from qgis.PyQt.QtGui import QImage, QColor  # noqa: E402
import numpy as np  # noqa: E402  (pixel measurement of the printed pages)
# shapely + pyproj, not QgsPolygonXY: this QGIS 3.44 build does not expose QgsPolygonXY
# to Python at all (ImportError), and re-implementing ring parsing by hand is how a
# county boundary ends up silently mis-filled on the page that is supposed to prove it.
from shapely import wkt as shapely_wkt  # noqa: E402
from shapely.ops import transform as shapely_transform  # noqa: E402
from pyproj import Transformer  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

PROJECT = os.path.join(ROOT, "data", "smra_coverage.qgz")
PRINT_DIR = os.path.join(ROOT, "print")
PREVIEW_DIR = os.path.join(PRINT_DIR, "preview")
OUT_PDF = os.path.join(PRINT_DIR, "SMRA_membership_maps_2026.pdf")
# Where the export records the extent each page's raster was actually painted with,
# so --verify-pdf can map polygons onto pixels without re-guessing the fit.
EXTENTS_JSON = os.path.join(PREVIEW_DIR, "page_extents.json")

# Where every placed label ended up, per page, next to the extent it was placed in. The extent
# sidecar says what window was painted; this says what the labeler did inside it, in map units,
# with the text and the declared point size. Without it, a script that wants to check whether a
# 12 pt name really arrives 12 pt on the paper has to guess which of the hundred-odd labels on a
# page it is looking at - and guessing is how you end up measuring a basemap road label and
# calling it a township name. Written by the print run, read by print/scratch/measure_print_sizes.py
# and by the size asserts in verify_pdf().
LABELS_JSON = os.path.join(PREVIEW_DIR, "page_labels.json")

# MILLIMETRES as the design unit, INCHES only where the brief spoke inches. The page
# is 11x17 in landscape; at EXPORT_DPI the raster page is exactly 5100x3300 px and
# PIL writes it back at exactly 17x11 in (px / dpi), which is what pdfinfo must say.
PAGE_W_MM, PAGE_H_MM = 431.8, 279.4
IN2MM = 25.4
EXPORT_DPI = 300

# QgsMapSettings turns every millimetre- and point-sized thing in the project - label sizes,
# dot diameters, stroke widths - into device pixels using its OWN outputDpi, which defaults to
# 100 and has nothing to do with the dpi of the raster you asked for. The print path paints a
# 300 dpi raster, so leaving it alone drew everything at 100/300 of the size wp5_build.py
# declares. Measured on the shipped sheet on 2026-11-29 (print/scratch/measure_render_dpi.py,
# print/scratch/dpi_ink.py): a 12 pt township name arrived 2.03 mm tall instead of 4.23 mm, a
# 10 pt member count 1.69 mm, an operator dot specified at 2.6 mm came out at 0.88 mm, and the
# 0.86 mm county border at about 0.28 mm. The legend always looked better set than the map
# because the legend is PIL and PIL was never told the wrong dpi. Lead ruling 2026-11-29: the
# sheet must print the sizes the builder declares.
#
# Set this to 100 and you get that sheet back, three times smaller, and with it the crowding
# that hid: at true size the member counts on the Cumberland page go from 24 placed to 13
# (print/scratch/dpi_cost.py), because bigger type collides more. That is the cost of honesty
# here, and the answer is priority and offsets, not shrinking the type back down.
PRINT_OUTPUT_DPI = EXPORT_DPI


def _r(*inches):
    return QRectF(*[v * IN2MM for v in inches])


# Rick 2026-11-28: 'the top of each map is being cut off, probably due to adding the
# title'. He was right in effect: the frame used to start at 1.3 in with the subtitle
# ending at 1.32 in, so the geography began flush against the type with no white band
# between them, and the extent padding was 7 % on the all-counties page and ZERO on the
# county pages - so the north row of townships touched the top edge of the frame and
# read as cropped. The frame now starts at 1.75 in, leaving a 0.43 in white band under
# the subtitle, and EXTENT_PAD below guarantees the geography never reaches the frame.
# Rick 2026-11-30 batch, item 4: the county pages carry a MEMBERS-BY-TOWNSHIP TABLE where the
# member-count labels used to be, and the labels are gone because they covered the map. The table
# needs about two inches, so the county-page frame is 8.10 -> 6.60 in. Page 1 keeps its tall frame:
# it has no table, only the one-line key. `frame_px`, `page_extent` and both verifiers all read
# this constant, so nothing else had to be told the map got shorter.
MAP_FRAME_FULL = _r(0.6, 1.75, 15.8, 8.10)  # page 1: nothing else on the sheet

# WHERE THE MEMBERS TABLE SITS. Two layouts, one switch, because the choice is a trade and Rick is
# the one holding the paper:
#   'band' - Batch 7: table across the full width under the map, three columns, map 12.00 x 6.60 in.
#   'side' - table in the right-hand column under the class key, two columns, map 11.71 x 8.10 in.
# 'side' gives the map back the band it had lost - the frame is 93.6 in2 against 79.2 (+18 %), and
# every county's scale improves: Cumberland 1:394k -> 1:344k, Adams 1:358k -> 1:291k, Perry
# 1:456k -> 1:371k, York 1:518k -> 1:422k (extents from `--check`, ground metres per millimetre of
# paper). What it costs is 0.44 in of map width, which is also what buys the second column: the
# column width is set by the longest township name on the sheet, because two columns have to hold
# 'Mount Holly Springs Boro   5' at the approved 9 pt - 50 mm of row, and the old 3.4 in legend
# column only offers 43 mm. The arithmetic, per county, is print/scratch/table_vertical_fit.py.
# The environment override is a MEASUREMENT hook, not a shipping setting: it lets the before/after
# sheet render yesterday's geometry from the same code path instead of a re-typed copy.
TABLE_LAYOUT = os.environ.get("SMRA_TABLE_LAYOUT", "side")
# Trim-to-keep margin, left and right: 0.6 in, the number the band layout used on both sides.
PAGE_EDGE_MM = 0.6 * IN2MM
if TABLE_LAYOUT == "side":
    # Rick, 2026-11-30: "the data could probably take half as much space, or even a quarter, by
    # running it vertically, where the name of the township is listed along with the number, and it
    # would use two columns rather than 4" - so: two columns of (name, number), stacked down the
    # right-hand column under the class key, and the band under the map given back to the map.
    #
    # The column width is set by the roster, not by taste. Measured with this table's own font
    # (DejaVu Sans 9 pt at 300 dpi, 0.0846 mm per px) against each county's real display names -
    # print/scratch/table_width_probe.py, run 2026-11-30:
    #   Cumberland  25 rows  longest 'Mount Holly Springs Boro'  40.69 mm + widest number 4.09 mm
    #   Adams        8 rows  longest 'Cumberland'                19.71 mm
    #   Perry       11 rows  longest 'Southwest Madison'         31.29 mm
    #   York        14 rows  longest 'West Manchester'           27.75 mm
    # The worst line on any page is therefore 44.78 mm of ink; 48.5 mm carries it with 3.7 mm spare
    # and stays one column of type per reading line rather than the four-column illusion the first
    # draft made (see TABLE_NAME_NUM_GAP_MM below).
    # Rick, 2026-11-30, correcting my reading of the earlier note: "I was asking if you could list
    # all the townships in a county in one tall list under the legend. So for Cumberland these would
    # be removed from the right column and added below North Middleton." ONE column, top to bottom,
    # highest first. The two-column version I shipped tonight was a misreading - it bought nothing
    # (a single column needs 47.78 mm of the 105 mm the two-column block occupied, so the map area is
    # identical either way, see `MAP_W_PX` below) and it cost a second column for a reader to scan.
    # ONE SETTING, AND IT IS RICK'S TO FLIP: SMRA_TABLE_COLS=2 puts the roster back into two
    # side-by-side columns of this same width. He asked for one tall list in his own words, then
    # conceded two once it was clear the single column bought no map room; one ships because it is
    # what he asked for and because a ranked list read straight down does not make the eye jump. The
    # first county with a long tail is re-split with this one setting - `SMRA_TABLE_COLS=2` on the
    # print command, no edit required - and the asserts below are what make the two-column choice
    # honest about the width it then needs.
    TABLE_COLS = int(os.environ.get("SMRA_TABLE_COLS", "1"))
    # One column wide enough for the widest thing that stands in it, measured with this page's own
    # fonts (DejaVu Sans at 300 dpi, print/scratch/table_head_widths.py):
    #   longest roster row   'Mount Holly Springs Boro' + 3 mm + '19'   47.78 mm
    #   class-key heading    'Operators per township' bold 10 pt          47.71 mm
    #   table tally          '146 members in 25 townships'                48.75 mm
    # 52.0 mm carries the worst of the three with 3.25 mm to spare, and it still does not touch the
    # map: the column starts 60.1 mm from the frame's right edge against a 7.0 mm requirement. The
    # phrase 'highest first' lives in the heading only because the longer heading - 'Members per
    # township, highest first', 66.2 mm - is what failed to fit and forced this measurement.
    TABLE_COL_MM = 52.0 if TABLE_COLS == 1 else 49.75
    TABLE_COL_GUTTER_MM = 0.0 if TABLE_COLS == 1 else 8.0
    TABLE_BLOCK_MM = TABLE_COLS * TABLE_COL_MM + (TABLE_COLS - 1) * TABLE_COL_GUTTER_MM   # 48.5
    TABLE_X_MM = PAGE_W_MM - PAGE_EDGE_MM - TABLE_BLOCK_MM                                # 311.56
    # Clear paper between the right edge of the map frame and the left edge of the type column.
    MAP_TABLE_GAP_MM = 7.0
    # The map frame is sized in WHOLE RENDER PIXELS, not in millimetres of my own arithmetic.
    # QgsMapSettings widens whatever extent it is handed to match its integer output size, and
    # `page_extent` builds its aspect from these millimetres: a frame of 289.32 x 205.74 mm is
    # 1.40624 in mm but 3417 x 2430 px = 1.40617 at 300 dpi, and the 7e-5 difference grew Cumberland's
    # painted window 3.5 m south and east - which `_render_map_raster_inner` refuses (it asserts the
    # window it asked for is the window it got, because the fit maths depends on it). Measured on the
    # first rebuild attempt with this layout, 2026-11-30. The frame that fits inside the clearance is
    # 3416 px wide (289.20 mm), which leaves 7.12 mm between the map and the type.
    # 3416 x 2430 PIXELS IS A MEASURED CEILING, NOT A DEFAULT, so that nobody rediscovers the room
    # this layout leaves and mistakes it for an oversight. The single-column roster freed 53 mm of
    # furniture, and spending it was measured (print/scratch/frame_widen_probe.py): Adams, Perry and
    # York are HEIGHT-bound (polygon aspect 1.13 / 1.30 / 1.36 against the frame's 1.41), so a wider
    # frame adds blank paper at the sides and exactly +0.0 % scale; Cumberland alone is WIDTH-bound
    # (1.53) and gains +8.7 % (1:349k -> 1:321k) at a 342.2 mm frame, but its vertical margins fall
    # 17.5 -> 11.2 mm against the 12.0 mm TARGET_EDGE_MM, which fit_raster answers by zooming back
    # out. Nothing touches at either scale, so the ceiling is whitespace and not crowding. Lead ruling
    # 2026-11-30: take neither. The 1:250k ambition is a paper-size or pages-per-county question, not
    # a furniture question: the zero-whitespace ceilings on this sheet are 1:247k Adams, 1:296k
    # Cumberland, 1:315k Perry, 1:358k York.
    MAP_W_PX = 3416
    MAP_FRAME = _r(PAGE_EDGE_MM / IN2MM, 1.75, MAP_W_PX / EXPORT_DPI, 8.10)   # px / dpi = inches
    LEGEND_RECT = _r(TABLE_X_MM / IN2MM, 1.95, TABLE_BLOCK_MM / IN2MM, 6.5)
    # The class key is heading + six rows, which is 1.81 in; 4.05 in leaves a quarter-inch of air.
    TABLE_RECT = _r(TABLE_X_MM / IN2MM, 4.05, TABLE_BLOCK_MM / IN2MM, 10.40 - 4.05)
else:
    MAP_FRAME = _r(0.6, 1.75, 12.0, 6.60)       # pages 2-5: class key lives to the right
    LEGEND_RECT = _r(13.0, 1.95, 3.4, 6.5)
    # The table band: under the map (which now ends at 1.75 + 6.60 = 8.35 in), above the footer
    # (10.55 in). Three columns of 4.1 in, biggest count first, reading down each column.
    TABLE_RECT = _r(0.6, 8.50, 12.3, 2.00)
    TABLE_COLS = 3
    TABLE_COL_MM = 4.10 * IN2MM
    TABLE_COL_GUTTER_MM = 0.0
    TABLE_BLOCK_MM = 12.3 * IN2MM
    MAP_TABLE_GAP_MM = 0.0

# Both layouts, checked rather than trusted: a frame whose size is not a whole number of render
# pixels makes QgsMapSettings widen the extent, and the page then paints a window nobody asked for
# (or, with the assert in _render_map_raster_inner, refuses to export at all). Even, so a 150 dpi
# probe - half the pixels - keeps the identical aspect and measures the same geography.
for _f, _nm in ((MAP_FRAME, "MAP_FRAME"), (MAP_FRAME_FULL, "MAP_FRAME_FULL")):
    for _v, _ax in ((_f.width(), "width"), (_f.height(), "height")):
        _px = _v * EXPORT_DPI / IN2MM
        assert abs(_px - round(_px)) < 1e-6 and round(_px) % 2 == 0, \
            ("%s %s is %.4f mm, which is %.2f px at %d dpi. Size the map frame in whole even render "
             "pixels (px * 25.4 / dpi in mm) or QgsMapSettings widens every extent by the rounding "
             "error: %.1f m across a 73 km page.") % (_nm, _ax, _v, _px, EXPORT_DPI,
                                                      abs(_px - round(_px)) / _px * 73000)
TITLE_RECT = _r(0.6, 0.25, 15.8, 0.8)
SUBTITLE_RECT = _r(0.6, 1.02, 15.8, 0.3)
# Fraction of the geography's own width/height added on every side, before the extent is
# fitted to the frame's aspect ratio. 9 % of the ~110 km AOI is ~10 km of white margin;
# MIN_EDGE_MM is what that has to buy in print, checked per page in --verify-pdf.
# Every one of the five current pages holds >= 12 mm on every side from this padding
# alone (arithmetic in STATUS_PRINT.md); fit_raster measures it on painted pixels.
EXTENT_PAD = 0.09
MIN_EDGE_MM = 2.0
FOOTER_RECT = _r(2.35, 10.55, 12.3, 0.35)
KEYBOX_RECT = _r(0.6, 9.98, 12.3, 0.5)

# Rick, 2026-11-30: "On the footer add Pi.Dev e.g. using Pi.Dev and Qwen3.8-Flash-Next". The tool
# credit is the only thing that changed; the size is the one he approved (FOOTER_PT), and the width
# and edge clearances are asserted where the line is drawn.
FOOTER_TEXT = ("%s \u00b7 %s \u00b7 Generated in QGIS by KC3DRU using "
               "Pi.Dev and Qwen3.8-Flash-Next")

# ---- the 2026-11-30 batch. Every size a reader complained about, in one place, and every one of
# them applied on the PRINT PATH ONLY: the project file is never written by this script (there is
# still no project.write() anywhere), so the screen map keeps the 12 pt names, the 11 pt callsigns
# and the three-tier dots until Rick says otherwise. `apply_page_style` mutates the layers in
# memory for the duration of one render and `restore_page_style` puts them back in a finally block
# - which is also why --verify-pdf, --lines-control and wp5_render all still see what ships.
FOOTER_PT = 9.0        # was 7. 'Barely readable on paper' - Rick, with the printed sheet in hand
KEYBOX_PT = 9.0        # item 1: the class key must not be smaller than the footer
TABLE_HEAD_PT = 9.0
TABLE_PT = 9.0         # item 4: 'at least as large as the footer'
# Rick, 2026-11-30, on the first side-layout sheet: "it looks like the data table is showing 4
# columns and they're spilling off the page ... reduce the space between township and count". He was
# right on both counts: the numbers were right-aligned 104 mm apart - the band layout's column width
# - so a reading line looked like name, gap, number, name, and the fourth column started at 16.4 in
# on a 17 in sheet. The gap is now derived from each county's own longest name, so the digits line
# up one gap past the text they belong to instead of at a margin nobody chose.
TABLE_NAME_NUM_GAP_MM = float(os.environ.get("SMRA_TABLE_GAP_MM", "3.0"))
# Clear paper the table must keep from the trim, asserted where it is drawn and again on the raster.
# The env override is a MEASUREMENT hook: widening it is how the gate is shown to be alive.
TABLE_PAGE_EDGE_MM = float(os.environ.get("SMRA_TABLE_PAGE_EDGE_MM", "12.0"))
NAME_PT = 11.0         # item 5: was 12 pt, 'a little smaller'
# Every table length above is MILLIMETRES, like the rest of the geometry in this file - `_r` turns
# its inches into mm on the way in, and a first draft of this table fed an inches-named number
# through the mm formula and drew 48 px columns at 300 dpi (the row assert caught it, which is why
# the row assert is there).
TABLE_ROW_STEP_MM = 0.185 * IN2MM   # 9 pt type at 1.48 line spacing; 9 rows is the worst county
OP_LABEL_PT = 9.5      # item 3: page 1 callsigns, was 11 pt
OP_DOT_MM = 3.60       # item 3: one size for every dot, the old ZIP-centroid tier's size
# PAGE 1 NAMES ARE PINNED, NOT ORBITED (Rick's complaint 2026-11-30: "the PDF is a bit messy").
# The shipped Operators labelling is PointArea placement, which on a POINT layer behaves like a ring
# hunt: measured on the shipped sheet, every one of the 81 printed names sits 3.0-19.8 mm from its
# own dot (median 12.78 mm) and 69 of 81 are further than half their own box, so at 814 m per mm of
# paper a reader cannot tell which member a name belongs to. OverPoint honours xOffset/yOffset and
# gives exactly one candidate, directly over the dot, at a fixed distance for all 250 members.
# Measured with the real engine on the shipped page (print/scratch/page1_label_render.py):
#   shipped ring   80 names,  3.1 members per name, worst nearest-name gap 0.3 mm
#   pinned         55 names,  4.5 members per name, worst gap 1.25 mm
# 185 of the 250 mapped members have another member's dot within 3 mm of paper, so no placement rule
# can name them all.
#
# PARKED, 2026-11-30 (brief 11 item 1): Rick looked at the five measured variants and chose the one
# with no operator text at all - see PAGE1_OP_LABELS below. Pinning is not shipped, and the ruler
# that priced it stays live: print/scratch/pin_gap_measure.py, measure_page1_panels.py, and the
# variant runner print/scratch/page1_variants_run.py, which is where this branch's behaviour can be
# reproduced if he changes his mind. Keeping the switch instead of deleting the branch is deliberate:
# the branch is one assignment block and the measurements above are worthless without it.
OP_PIN_NAMES = False
# Page 1 prints dots, not names. The white halo every label carries was erasing members' dots -
# measured on the Batch 7 sheet: 121 of 250 dots had their violet core under 1.5 mm, 59 of them
# provably inside a printed operator label box (print/scratch/dots_erased_sheet.py) - and no
# placement rule fixes that, because the halo belongs to the label. `apply_page_style` turns the
# labels off for the duration of the page render and puts them back afterwards; the .qgz is never
# written, so the screen map still shows names and brief 11 item 4C is what gives Rick a checkbox.
PAGE1_OP_LABELS = False
# A pinned box must not sit ON its dot: the label's white buffer would erase the member it labels,
# which is the defect the shipped ring already causes (measured: 66 of 250 members have their printed
# dot reduced below 75% of the ink the same dot holds with the names switched off, and all 66 sit
# under a printed name box). The offset is measured from the dot CENTRE, so the printed dot radius
# has to come out of it, or the "clearance" is measured from a circle nobody prints.
OP_PIN_CLEAR_MM = 0.9  # clearance between dot casing and the label's layout box, as a reader sees it
OP_LABEL_TEXT_EXPR = '"CallSign" || \' - \' || "FirstName"'   # the screen's own expression, on paper too
# Rick's ruling, 2026-11-30: page 1 must not promise names, because under option E names are nowhere
# on paper - the county pages carry counts. "Operator names by township are listed on the county
# pages" therefore read as a missing member rather than a crowded one, which is worse than no
# sentence at all. The band's overflow assert (`draw_page`, measured in mm by print/scratch/
# footband_proof.py) is unchanged and still refuses a longer string.
PAGE1_POINTER_TEXT = "Township member counts are listed on the county pages."
# The key line no longer describes dot sizes - on paper they are all one size now - so it says
# what a dot IS and how many members are not on the sheet. The numbers are COUNTED from the roster
# at print time (keybox_text), never typed: a caption that hard-codes 250/29 goes stale the day
# someone joins.
OPERATORS_CSV = os.path.join(ROOT, "data", "operators_public.csv")
COUNTS_CSV = os.path.join(ROOT, "data", "mcd_operator_counts.csv")


def key_text_with_pointer():
    """Page 1's key lines: the dot explanation, then where the unnamed members' names live.

    The pointer sentence is what stops a reader from reading an unnamed dot as a missing member.
    It is copy rather than cartography and it costs one wrapped line in a band sized for three, so
    Rick can reword it in a minute without a rebuild.
    """
    return keybox_text() + "  " + PAGE1_POINTER_TEXT


def keybox_lines(font, max_px):
    """Page 1's key band, broken at the sentence boundary and gated against orphan words.

    Rick's ruling, 2026-11-30, through the lead: **no orphaned words on a printed page.** The band
    used to be a single `_wrap` over both sentences, which at 9 pt fills 303.56 mm of the 312.42 mm
    band - legal, and one roster digit away from a last line that reads "pages." alone, which is what
    the 11:35 sheet actually printed. So each sentence wraps on its own and no line may be a single
    word or exceed the band: a roster that grows reflows here instead of orphaning on paper.

    Chosen layout, measured with this drawer's own font at 300 dpi:
      line 1   the dot explanation                    211.80 mm   100.62 mm of slack
      line 2   the pointer sentence                    89.77 mm   222.65 mm of slack
    Two complete sentences rather than one 97 %-full line, because the slack is what stops the next
    membership change from clipping one. `--selftest-keybox` plants the orphan and refuses it.
    """
    out = []
    for sentence in key_text_with_pointer().split("  "):
        out.extend(_wrap(sentence, font, max_px))
    for ln in out:
        assert len(ln.split()) >= 2, \
            "key band would print the orphan line %r - no single-word line on a printed page " \
            "(Rick's ruling 2026-11-30); reword it or widen KEYBOX_RECT, the band is %.2f mm" \
            % (ln, max_px * 25.4 / 300.0)
        assert font.getlength(ln) <= max_px, \
            "key band line measures %.2f mm of a %.2f mm band" % (
                font.getlength(ln) * 25.4 / 300.0, max_px * 25.4 / 300.0)
    return out


def keybox_text():
    """Page 1's one key line, with the membership numbers measured from the roster."""
    with open(OPERATORS_CSV, newline="") as fh:
        rows = list(csv.DictReader(fh))
    mapped = sum(1 for r in rows if r["On_Map"].strip().lower() == "yes")
    # 250 is the count of PLOTTED members in the eight counties, and it is a different number from
    # the 249 the county rosters sum to. The difference is AA3HB, a member plotted inside Cumberland
    # whose roster CSV carries no MCD: page 1 therefore shows 250 dots and the Cumberland roster
    # prints 146. tools/qa_map.py check 11 asserts the same gap from the other side (Cumberland is
    # the only county with an unexplained shortfall). Do not "fix" one number to match the other -
    # fix the record, and both move together.
    assert mapped == 250, \
        "the roster maps %d members but the Operators layer on the page paints 250 dots - the " \
        "key line and the ink would disagree; re-check data/operators_public.csv" % mapped
    return ("One dot is one member's location. %d of %d members have a mapped location; "
            "%d have no location on file and are not on this sheet."
            % (mapped, len(rows), len(rows) - mapped))

# County bounding boxes in EPSG:4269 degrees. The four that were already printing are the values the
# brief supplied, measured from `70 - County Lines`, and they are UNTOUCHED - the pages they frame are
# shipped and re-measuring them would move geography Rick has already ok'd. The four added for brief
# 13 are the stored `wgs84extent` of each county's own cut layer in `data/smra_coverage.qgz`, and each
# one was cross-checked against the union of that county's municipalities in `data/pa_municipalities.gpkg`
# (EPSG:4269 -> 3857): the two agree to within a metre, which is what lets `page_extent()` frame the
# county rather than guess at it. Page 1 is different and unchanged: it frames the union of
# `county_lines`' actual extent, so it never needed a per-county entry.
BBOX_DEG = {
    "Cumberland": (-77.6276, 39.9441, -76.8586, 40.3288),
    "Adams":      (-77.4711, 39.7198, -76.9549, 40.0699),
    "Perry":      (-77.6718, 40.1854, -76.9150, 40.6282),
    "York":       (-77.1374, 39.7198, -76.2387, 40.2263),
    "Dauphin":    (-77.0293, 40.1201, -76.5354, 40.6596),
    "Franklin":   (-78.0994, 39.7199, -77.4541, 40.2899),
    "Juniata":    (-77.7521, 40.2636, -76.9395, 40.6936),
    "Lancaster":  (-76.7216, 39.7211, -75.8734, 40.3160),
}

# BRIEF 13 (Rick, 2026-11-30): "now include all the counties and put them in alphabetical order".
# The order is spelled out AND re-derived, so a future edit has to break a stated promise to change
# it. Not the project's tree order (the cut group is in build order), not member count, not position
# on the map: a sheet whose page numbers move when a member joins cannot be cited page by page, and
# `page_extents.json` / `page_labels.json` are keyed by page number (see SIDEcar_SCHEMA).
COUNTIES_ALPHA = ("Adams", "Cumberland", "Dauphin", "Franklin",
                  "Juniata", "Lancaster", "Perry", "York")
OVERVIEW_PAGE_NO = 1        # the only page without a cut layer; the gates mean THIS, not "page 1"
N_PAGES_EXPECTED = len(COUNTIES_ALPHA) + 1


def is_overview(spec):
    """The one honest spelling of "the eight-county overview page". Anything that used to ask
    `spec["no"] == 1` means this; `no` is a position, and every gate below cares about the role."""
    return spec["cut"] is None


def assert_page_order(specs):
    """Four separate promises about page order, each with its own message.

    1. the tuple is its own `sorted()` - Rick's word is the sort key, byte order, no locale;
    2. eight distinct counties - catches a name swapped for a near-duplicate (there IS a township
       called `Cumberland` inside Adams County, so a typo here is not hypothetical);
    3. the built spec list, read in order, is the overview followed by exactly that tuple - catches a
       loop that drops, duplicates or re-sorts a page;
    4. page numbers are contiguous from 1 - the sidecars are keyed by `no`, so a hole in the numbers
       is a hole in the evidence."""
    assert list(COUNTIES_ALPHA) == sorted(COUNTIES_ALPHA), (
        "COUNTIES_ALPHA is not alphabetical: %s (sorted: %s). Rick's ruling is alphabetical order by "
        "county name." % (list(COUNTIES_ALPHA), sorted(COUNTIES_ALPHA)))
    assert len(set(COUNTIES_ALPHA)) == 8, "COUNTIES_ALPHA has %d names, expected 8 distinct" % len(set(COUNTIES_ALPHA))
    assert [s["cut"] for s in specs] == [None] + list(COUNTIES_ALPHA), (
        "the page plan is not the overview followed by COUNTIES_ALPHA in order: %s" % [
            s["cut"] for s in specs])
    assert [s["no"] for s in specs] == list(range(1, len(specs) + 1)), (
        "page numbers are not contiguous from 1: %s. page_extents.json and page_labels.json are "
        "keyed by page number, so a gap silently re-assigns every page after it." % [
            s["no"] for s in specs])
    assert specs[OVERVIEW_PAGE_NO - 1]["cut"] is None, (
        "page %d is not the overview; every gate that distinguishes the eight-county page from a "
        "county page assumes the overview comes first" % OVERVIEW_PAGE_NO)
    assert all(s["bbox"] is not None for s in specs if not is_overview(s)), (
        "a county page has no bbox in BBOX_DEG: %s" % [s["name"] for s in specs
                                                       if not is_overview(s) and s["bbox"] is None])
# `Adams`, `Cumberland`, `Dauphin`, `Franklin`, `Juniata`, `Lancaster`, `Perry`, `York` are the
# county CUT layers, named by county and unchanged by the 2026-11-30 project rebuild. Verified from
# `data/pa_municipalities.gpkg` (EPSG:4269, `COUNTY` = 2-digit FIPS), not from a note: the eight
# per-county municipality counts are 34 / 33 / 40 / 22 / 17 / 60 / 30 / 72 and they sum to **308**,
# which is also the township-base feature count `check()` asserts. That sum is the proof the eight
# cuts are mutually exclusive and complete, and `check()` now asserts it again at print time.
CUT_FEATURES = {"Adams": 34, "Cumberland": 33, "Dauphin": 40, "Franklin": 22,
                "Juniata": 17, "Lancaster": 60, "Perry": 30, "York": 72}
DOT_PURPLE = "#4b2e83"
# (BASEMAP used to be spelled here; it is `LAYERS["basemap"]` now, like every other project name.)

# ---- BRIEF 13: the one place a project layer name is spelled.
# The project side renames everything on 2026-11-30 night (`51 -> 50.1 - Locations`,
# `52 -> 50.2 - Names`, `61 -> 60.2 - Borders`, `62 -> 60.1 - Names`, `63 -> 60.3 - Counts`, the
# cuts group `64 -> 60.4 - Cuts`). Before this dict, those spellings were six loose module constants
# scattered through a 2 900-line file, and the last rename was a nine-site edit that shipped a
# 13:00 export against the OLD names by accident. Now: the rename is an edit HERE and nowhere else,
# and `assert_layer_names()` fails the run at startup - printing what the project really holds -
# rather than letting a missed name degrade into "a county page with no words on it".
#
# Two of these will end in the same string (`50.2 - Names` for operators, `60.1 - Names` for
# townships), which is safe only because `get()` matches a FULL name. Never select a layer by
# suffix, and never re-spell one of these inline: add a key to this dict.
# BRIEF 12 landed on 2026-12-01: the project was rebuilt with the numbered, grouped tree, so the
# right-hand column below is what data/smra_coverage.qgz actually holds (verified against the file
# by assert_layer_names(), and by gis/wp5_tree_diff.py rendering it). The old spellings are kept in
# the comments because every proof image and note written before this hour names them.
LAYERS = {
    "overview_dots":    "50.1 - Locations",      # was 51 - Operators     (geometry, no labeling)
    "overview_names":   "50.2 - Names",          # was 52 - Operator names (not printed: option E)
    "township_borders": "60.2 - Borders",        # was 61 - Base          (stroke only, no fill)
    "township_names":   "60.1 - Names",          # was 62 - Names
    "counts":           "60.3 - Counts",         # was 63 - Counts        (off the paper)
    "county_lines":     "70 - County Lines",     # unchanged by the rename
    "basemap":          "98 - Open Street Map",  # unchanged by the rename
}
COUNTS_LAYER = LAYERS["counts"]
TOWNSHIP_LINES = LAYERS["township_borders"]
TOWNSHIP_NAMES = LAYERS["township_names"]
COUNTY_LINES = LAYERS["county_lines"]
OP_DOTS = LAYERS["overview_dots"]
OP_LABELS = LAYERS["overview_names"]
BASEMAP = LAYERS["basemap"]
# LAYER_SPLIT_9 (2026-11-30 13:02, project side): the split became a rename too, so the numbers
# now say what each layer does instead of what generation of hack it was. Renamed here as soon as
# the rebuilt project was on disk - the export that finished at 13:00 ran on the OLD names and is
# preserved at /tmp/shiplog/b9/, and every artifact after this point is built against the project
# whose name list is quoted below. Read the file, not the notes: `61 - Base` prints nothing, it is
# geometry only, which is exactly why the outline gate and the name gate are now separate asserts.
# (BRIEF 13: the four bare assignments that used to sit here are gone. They are the reason the
# 13:00 export ran on old names - the rename happened here and NOT at the eight other sites that
# spelled the strings inline. Every name now comes from `LAYERS` above and nothing re-spells it.)
# Every label-side reference targets TOWNSHIP_NAMES, every geometry/outline reference stays on
# TOWNSHIP_LINES. gis/LAYER_SPLIT_MERGE.md S5-S7.
# The operators layer split the same way: 51 paints the dots and carries no labeling object at all,
# 52 carries the callsign labels. Option E (Rick, 2026-11-30: dots only on page 1) means the page
# list carries 51 and never 52, so the absence of operator type on paper is now a property of the
# layer list, not of a setLabelsEnabled call nobody would think to check.
# (the `OP_DOTS = "51 - Operators"` / `OP_LABELS = "52 - Operator names"` pair that used to sit here
# is folded into `LAYERS` too - see the note above.)
# Lead ruling 2026-11-29: on a county page, an out-of-county name is the first thing to lose
# its space. Set False to print the shipped always-show arrangement (used by the A/B
# measurement in print/scratch/name_budget_ab.py, which needs both states in one process).
DEMOTE_OUT_OF_COUNTY = True
# The two colours the verification greps for in the rasterized PDF. Both are drawn at
# full opacity, so they survive to the page exactly; the choropleth does not (it is a
# 65 % fill over a varying basemap) and is tested as a red-family family test instead.
BORDER_GREEN = "#1b5e20"
DOT_HEX = DOT_PURPLE          # one spelling is enough, but the verifier reads better
BORDER_HEX = BORDER_GREEN

TILE_HOSTS = ("tile.openstreetmap.org", "basemap.nationalmap.gov", "s3.amazonaws.com",
              "tiles.wmflabs.org")
tile_hits = {"n": 0, "refused": 0}

# DejaVu Sans, the family the layout era proved legible here (embedded fine at every
# size this page uses). Lead's environment note: reportlab and fpdf are NOT installed;
# PIL text + PIL PDF is the composition path, and it needs no PDF library at all.
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _tile_preprocessor(request):
    """Count tile requests even while the render blocks (the preprocessor runs on the
    requesting thread; requestCreated under-counts cache revalidations - measured in
    proto_ramp_sheet). Pages 2-5 must show this > 0 or they printed a white rectangle
    and called it a basemap."""
    try:
        url = request.url().toString()
    except Exception:
        return True
    if any(h in url for h in TILE_HOSTS):
        tile_hits["n"] += 1
    return True


def get(project, name):
    ls = project.mapLayersByName(name)
    assert len(ls) == 1, "expected exactly one %r, found %d" % (name, len(ls))
    return ls[0]


def assert_layer_names(project, why="the page plan asks for them"):
    """Fail at startup, loudly, if any spelling in LAYERS is not in the project.

    `get()` already refuses an absent layer, but with a one-name message and usually halfway through
    a render. A project rename is exactly the failure that should stop the run BEFORE a tile is
    fetched, and it should print the project's own layer list so the switch is mechanical. Not
    optional: the 2026-11-30 13:00 export ran on names the project no longer had."""
    have = sorted(l.name() for l in project.mapLayers().values())
    missing = ["%s = %r" % (k, v) for k, v in sorted(LAYERS.items())
               if len(project.mapLayersByName(v)) != 1]
    found = ["%s: %r" % (v, len(project.mapLayersByName(v)))
             for _, v in sorted(LAYERS.items()) if len(project.mapLayersByName(v)) != 1]
    assert not missing, (
        "the project does not hold every layer %s: %s.\n  layers named %s each resolve to the "
        "number of layers in brackets.\n  LAYERS in %s is the single place these are spelled; edit "
        "that dict to match the project (or restore the project), then re-run.\n  project layer "
        "list: %s" % (why, "; ".join(found), "; ".join(missing),
                      "gis/wp5_print.py", ", ".join(have)))
    for county in COUNTIES_ALPHA:
        assert len(project.mapLayersByName(county)) == 1, (
            "county cut layer %r is not in the project exactly once (%d). The eight cuts named in "
            "COUNTIES_ALPHA are what the eight county pages print; a rename or an added county is a "
            "page-set change, not something to print around." % (
                county, len(project.mapLayersByName(county))))


def page_specs():
    """The nine pages, in print order: the eight-county overview first, then all eight counties in
    alphabetical order (Rick, brief 13: "now include all the counties and put them in alphabetical
    order"). Layers in legend (top-to-bottom) order - the first entry is drawn LAST (on top), which
    is how wp5_render measured setLayers (two-polygon test, wp5_render.py:353) and QgsMapSettings
    follows the same rule."""
    specs = [dict(no=1, name="P1 - Membership Locations",
                  title="SMRA Membership Locations - 2026", subtitle=None,
                  cut=None, bbox=None, legend=False, keybox=True,
                  layers=([OP_LABELS] if PAGE1_OP_LABELS else []) + [OP_DOTS, COUNTY_LINES])]
    for county in COUNTIES_ALPHA:
        specs.append(dict(no=specs[-1]["no"] + 1, name="P%d - %s" % (specs[-1]["no"] + 1, county),
                          title="SMRA Membership in %s County" % county,
                          subtitle="By Township", cut=county, bbox=BBOX_DEG[county],
                          legend=True, keybox=False,
                          # TOWNSHIP_LINES ('61 - Base') is the township OUTLINE layer (fill
                          # style 'no brush', solid stroke, all 308 municipalities). It is
                          # required on a county page: the county cut layer ships with the
                          # '0 - no operators' class unchecked, so a township with no
                          # members draws nothing at all - no fill AND no border - and
                          # without this layer those towns are invisible holes in the map
                          # (Rick, 2026-11-28: 'the county specific maps are also supposed
                          # to include the township border lines too').
                          # The member counts go on the county pages and nowhere else: page 1 is
                          # dots on white, and a number there would be a third thing to decode on a
                          # page whose whole job is "where is a person". (Corrected 2026-11-30:
                          # this comment used to assert the draw rule backwards; first entry is
                          # drawn LAST, see the measured note below.)
                          # The member-count labels are OFF the paper (Rick, 2026-11-30 batch,
                          # item 4: 'the numbers over the map make it hard to read'). The table
                          # below the map carries the same numbers, so nothing is lost - and the
                          # layer still exists in the project, still labeled, still on screen.
                          # Removing it from THIS list is the whole mechanism; the count gates in
                          # _render_map_raster_inner then see no counts and stand down.
                          # Draw rule, measured again 2026-11-30 with two overlapping polygons:
                          # first entry in setLayers = drawn LAST = on top (this file's docstring
                          # says so; an older inline comment here claimed the opposite and was
                          # removed - trust the measurement, gis/LAYER_SPLIT_MERGE.md S7).
                          # LAYER_SPLIT_8/9: names ride their own layer, listed directly above
                          # the geometry layer so the glyphs keep winning line crossings.
                          layers=[COUNTY_LINES, county, TOWNSHIP_NAMES,
                                  TOWNSHIP_LINES, BASEMAP]))
    assert_page_order(specs)
    return specs


def specs_iter():
    return page_specs()


def _transform(project):
    return QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4269"),
                                  project.crs(), project.transformContext())


def page_extent(project, spec):
    """Extent in the MAP's CRS (project is EPSG:3857), padded to the frame's aspect
    ratio so nothing is squashed and nothing is cropped.

    THIS IS THE HONEST RECTANGLE (lead ruling 2026-11-28, branch B). The north
    'headroom compensation' that lived here was written to cancel a QgsLayoutItemMap
    misbehaviour (painted window shifted south by exactly the geo-to-rect headroom,
    15.7 mm at 9 % pad / 38.6 mm at 30 %, probe-measured). QgsMapRendererJob honours
    setExtent exactly, so the shift would now put the geography 12.8 km off centre in
    the raster. It is gone; do not put anything back here until a RENDER says so."""
    tx = _transform(project)
    if spec["bbox"] is None:
        # union of the eight counties from the actual layer, not hand-typed numbers
        county = get(project, COUNTY_LINES)
        src = QgsCoordinateTransform(county.crs(), project.crs(), project.transformContext())
        ext = src.transform(county.extent())     # NOT QgsRectangle()+combine first: a
    else:                       # 'null' rect silently drags 0,0 into the union
        x0, y0, x1, y1 = spec["bbox"]
        ext = tx.transform(QgsRectangle(x0, y0, x1, y1))
    geo = QgsRectangle(ext)          # what must be visible, before any padding
    px, py = EXTENT_PAD * ext.width(), EXTENT_PAD * ext.height()
    ext = QgsRectangle(ext.xMinimum() - px, ext.yMinimum() - py,
                       ext.xMaximum() + px, ext.yMaximum() + py)
    frame = MAP_FRAME if spec["legend"] else MAP_FRAME_FULL
    want_ar = frame.width() / frame.height()
    w, h = ext.width(), ext.height()
    assert w > 0 and h > 0, "empty extent for page %d" % spec["no"]
    ar = w / h
    if ar > want_ar:                      # too wide: grow height
        h = w / want_ar
    else:                                 # too tall: grow width
        w = h * want_ar
    cx, cy = ext.center().x(), ext.center().y()
    want = QgsRectangle(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    assert want.yMinimum() < geo.yMinimum() < geo.yMaximum() < want.yMaximum(), \
        "page %d extent %s no longer straddles the geography" % (spec["no"],
                                                                 want.toString(1))
    if spec["bbox"] is not None:
        # A data check, not a geometry check: does this page's frame actually ask for
        # its own county?
        inner = tx.transform(QgsRectangle(*spec["bbox"]))
        # NOT want.contains(inner): the binding answered False for a rectangle strictly
        # inside (measured 2026-11-28 - it dispatches like a point test). Compare the
        # four numbers, the thing nobody can mis-bind.
        EPS = 1e-6   # centre-then-rebuild loses ~1 ulp; 1 micron of a metre is not a gap
        assert (want.xMinimum() <= inner.xMinimum() + EPS
                and want.yMinimum() <= inner.yMinimum() + EPS
                and want.xMaximum() >= inner.xMaximum() - EPS
                and want.yMaximum() >= inner.yMaximum() - EPS), \
            ("page %d extent %s does not contain %s bbox %s"
             % (spec["no"], want.toString(1), spec["cut"], inner.toString(1)))
    return want


def frame_px(spec, dpi=EXPORT_DPI):
    """(x0, y0, w, h) integer pixels of the map frame on the composed page."""
    f = MAP_FRAME_FULL if not spec["legend"] else MAP_FRAME
    s = dpi / 25.4
    return (int(round(f.x() * s)), int(round(f.y() * s)),
            int(round(f.width() * s)), int(round(f.height() * s)))


# -------------------------------------------------------------------- map rendering
def township_geoms(project):
    """{feature id: geometry in the map CRS} for the township outline layer, computed once.

    The count labels have to be tested against the polygon they belong to, and a count label's
    rectangle comes back from the renderer in map units - so the polygons are transformed once
    here rather than per label per page."""
    if "_township_geoms" not in township_geoms.__dict__:
        base = get(project, TOWNSHIP_LINES)
        tx = QgsCoordinateTransform(base.crs(), project.crs(), project.transformContext())
        geoms, county_of = {}, {}
        for f in base.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(tx)
            geoms[f.id()] = g
            county_of[f.id()] = f["CO_NAME"]
        township_geoms.__dict__["_township_geoms"] = (geoms, county_of)
    return township_geoms.__dict__["_township_geoms"]


def attribution_failures(counts, names):
    """Revised rule 2 (`briefs/COUNT_LABELS.md`, lead ruling 2026-11-29 ~21:20), as pure maths.

    A printed number must be nearer the name of its own township than the name of any other
    township printed on that page. If it is not, the number is not evidence of anything: it reads
    as the neighbour's count. What the rule protects is attribution, not aesthetics - whether the
    digit sits above or below its word does not matter to a reader who can tell which place it
    belongs to.

    `counts` and `names` map township id -> (x, y) label centre in the same units, so the test is
    scale-free. A number whose own name did not print fails: an orphan digit has nothing to
    attribute to, and a number that survives its own name disappearing is a bug, not a feature."""
    bad = []
    for fid in sorted(counts):
        cx, cy = counts[fid]
        own = names.get(fid)
        if own is None:
            bad.append(fid)
            continue
        d_own = (cx - own[0]) ** 2 + (cy - own[1]) ** 2
        for other, (ox, oy) in names.items():
            if other != fid and (cx - ox) ** 2 + (cy - oy) ** 2 < d_own:
                bad.append(fid)
                break
    return bad


def placed_centres(positions, layer):
    """{township id: label centre} for the labels of one layer that actually painted."""
    out = {}
    if layer is None or not positions:
        return out
    for p in positions:
        if p.layerID != layer.id() or p.isUnplaced:
            continue
        r = p.labelRect
        r = r() if callable(r) else r
        out[p.featureId] = (r.center().x(), r.center().y())
    return out


def unattributed_counts(project, positions, counts_layer, county=None, page_no=None):
    """Placed member counts that fail the attribution test, feature ids, nothing else."""
    if counts_layer is None or not positions:
        return []
    names = placed_centres(positions, get(project, TOWNSHIP_NAMES))
    return attribution_failures(placed_centres(positions, counts_layer), names)


def centres_outside(placed, geoms):
    """Ids whose point falls outside its own geometry. Pure: no QGIS state, same units in and out.

    Centre, not rectangle: a long name in a small borough can be legal with its centre inside and
    its shoulder over the boundary, and that is the metric the lead agreed (2026-11-29 ~22:30)."""
    bad = []
    for fid, (x, y) in sorted(placed.items()):
        g = geoms.get(fid)
        if g is None or not g.contains(QgsPointXY(x, y)):
            bad.append(fid)
    return bad


def misplaced_names(project, positions, name_layer):
    """Placed township names sitting on somebody else's ground, as feature ids.

    Lead ruling 2026-11-29 ~22:30: "a township name painted over a neighbouring township is
    misinformation on an EOC map." Measured on the shipped Phase 5 sheet, 158 name rectangles had
    their centre outside their own polygon - names the collision engine had pushed off their own
    ground to dodge a neighbour. Dickinson was 33.7 km from its own centroid.

    This is the same measurement name_anchors.py made, moved inside the print path so a page cannot
    ship with it. It counts borrowed names too: a neighbouring county's name is allowed on the page,
    but it must still sit on its own township, or the reader has no way to tell where that place is."""
    if name_layer is None or not positions:
        return []
    geoms, _county_of = township_geoms(project)
    return centres_outside(placed_centres(positions, name_layer), geoms)


def label_text(lay, fid):
    """The words a layer would draw for one feature, evaluated the way the labeler evaluates them.

    Used to put dropped names in the log instead of dropped feature ids: the question the lead asks
    is "which townships lost their name", and a fid answers nothing."""
    s = lay.labeling().settings()
    expr = QgsExpression(s.fieldName)
    f = lay.getFeature(fid)
    if not f.isValid():
        return "?%s" % fid
    ctx = QgsExpressionContext()
    ctx.setFeature(f)
    ctx.appendScope(QgsExpressionContextUtils.layerScope(lay))
    return str(expr.evaluate(ctx) or "")


def suppress_labels(lay, fids, base_expr=""):
    """Hide the labels of exactly these features, and nothing else.

    Not `setSubsetString`: the township layer draws the OUTLINES as well as the names, and the
    outlines are load-bearing - the graduated cut layer ships with the zero-operator class off, so
    suppressing a feature there would open a hole in the map. A data-defined `Show` touches type
    only. Measured (print/scratch/show_channel_probe.py): `Show` hides the planted feature, its
    neighbours survive, and the budget's data-defined AlwaysShow does not bring it back."""
    from qgis.core import QgsPalLayerSettings, QgsProperty
    keep = '"fid" NOT IN (%s)' % ",".join(str(int(i)) for i in sorted(set(fids)))
    s = lay.labeling().settings()
    s.dataDefinedProperties().setProperty(
        QgsPalLayerSettings.Property.Show,
        QgsProperty.fromExpression("(%s) AND %s" % (base_expr, keep) if base_expr else keep))
    lay.setLabeling(QgsVectorLayerSimpleLabeling(s))


def name_layer_show(lay):
    """The name layer's existing data-defined Show expression, or "" if it has none.

    Read back rather than assumed empty so that a filter added to the project later survives the
    drop loop instead of being replaced by it."""
    from qgis.core import QgsPalLayerSettings
    settings = lay.labeling().settings()      # hold this: dataDefinedProperties() borrows from it,
    dp = settings.dataDefinedProperties()     # a chained call reads freed memory (measured, 139)
    key = QgsPalLayerSettings.Property.Show
    return dp.property(key).asExpression() if dp.hasProperty(key) else ""


def selftest_attribution():
    """One green, one red, one red for the orphan case. Metres on a page, no QGIS needed.

    The red case is the failure the rule exists for: Mechanicsburg-shaped, a number that is legal
    inside its own polygon and closer to somebody else's name."""
    names = {1: (0.0, 0.0), 2: (100.0, 0.0)}
    sane = {1: (0.0, -6.0), 2: (100.0, -6.0)}
    assert attribution_failures(sane, names) == [], \
        "selftest green case failed: %s" % attribution_failures(sane, names)
    # 1's number is legal inside polygon 1 and still 8 m from 2's name against 92 m from its own
    stolen = {1: (92.0, -6.0), 2: (100.0, -6.0)}
    assert attribution_failures(stolen, names) == [1], \
        "selftest red case failed: attribution_failures saw %s" % (
            attribution_failures(stolen, names),)
    orphan = {1: (0.0, -6.0)}
    assert attribution_failures(orphan, {2: (100.0, 0.0)}) == [1], \
        "selftest orphan case failed: a number with no name of its own passed"
    print("ATTRIBUTION SELFTEST OK - sane case 0 failures, stolen case [1], orphan case [1]")
    return 0


class _StandInLabel:
    """The four attributes `check_count_labels` reads off a QgsLabelPosition, and nothing else.

    Used only by the selftest. Constructing a real QgsLabelPosition is not worth the fight with the
    sip overloads (measured: the 9- and 10-argument forms both refuse a bool in slot 8); the gate
    should be testable with a rectangle and an id, which is all it ever looks at."""

    def __init__(self, layer_id, feature_id, cx, cy, half=1.0, unplaced=False):
        self.layerID = layer_id
        self.featureId = feature_id
        self.labelRect = QgsRectangle(cx - half, cy - half, cx + half, cy + half)
        self.isUnplaced = unplaced


def selftest_gate(project):
    """The shipping gate, one red and one green, on synthetic labels over a real township.

    The case is Hampden-shaped: the number is legal - inside its own polygon, inside the page's
    county - and it still reads as the neighbour's count because the neighbour's name is nearer.
    Nothing renders, so nothing about the map depends on the page extent: this runs in a second.
    """
    # LAYER_SPLIT_8: the stand-in names must carry the id of the layer that actually paints
    # names (62), not the outline layer (60) - attribution asks which NAME is nearer.
    tl = get(project, TOWNSHIP_NAMES)
    cl = get(project, COUNTS_LAYER)
    big = None
    for f in cl.getFeatures():
        if (f["CO_NAME"] == "Cumberland" and (f["OpCount"] or 0) >= 5 and f["ALAND"] and
                (big is None or f["ALAND"] > big["ALAND"])):
            big = f
    assert big is not None, "selftest needs a member township in Cumberland"
    geoms, county_of = township_geoms(project)
    anchor = geoms[big.id()].pointOnSurface().asPoint()
    ax, ay = anchor.x(), anchor.y()
    tag = "selftest %s" % big["NAME"]
    assert county_of[big.id()] == "Cumberland", "selftest anchor left the page's county"

    green = [_StandInLabel(tl.id(), big.id(), ax - 2.0, ay),
             _StandInLabel(cl.id(), big.id(), ax, ay),
             _StandInLabel(tl.id(), 1 + big.id(), ax + 400.0, ay)]
    assert check_count_labels(project, green, cl, "Cumberland", tag + " green") == 1, \
        "selftest green case: the gate refused a number that is nearer its own name than any other"

    red = [_StandInLabel(tl.id(), big.id(), ax - 2.0, ay),
           _StandInLabel(cl.id(), big.id(), ax, ay),
           _StandInLabel(tl.id(), 1 + big.id(), ax + 0.5, ay)]
    try:
        check_count_labels(project, red, cl, "Cumberland", tag + " red")
    except AssertionError as e:
        assert "nearer their own township's name" in str(e), \
            "selftest red case failed for the wrong reason: %s" % e
        print("GATE SELFTEST OK - %s: attribution green accepted, red raised (%s)"
              % (big["NAME"], str(e).split(": ", 1)[-1][:80]))
    else:
        raise AssertionError("selftest red case: the gate accepted a number sitting next to a foreign "
                             "township's name")

    # Containment, same shape and the same stand-in labels. Green is the name on its own ground; red
    # is the name the collision engine pushed 60 km east, which is what Mount Holly Springs Boro and
    # Dickinson looked like on the shipped sheet - a word that points at the wrong place.
    green_names = [_StandInLabel(tl.id(), big.id(), ax, ay)]
    assert check_names_inside(project, green_names, tl, tag + " names green") == (1, 0), \
        "containment selftest green case: the gate refused a name standing on its own polygon"
    # The red name must be a PROTECTED one: the gate's whole claim is about townships with five or
    # more members, and a name the loop is allowed to delete would raise nothing by design.
    assert big.id() in protected_name_fids(project), \
        "containment selftest anchor township is not protected (OpCount < %d)" % NAME_MIN_PROTECT
    red_names = [_StandInLabel(tl.id(), big.id(), ax + 60000.0, ay)]
    try:
        check_names_inside(project, red_names, tl, tag + " names red")
    except AssertionError as e:
        assert "own polygon" in str(e), \
            "containment selftest red case failed for the wrong reason: %s" % e
        print("CONTAINMENT SELFTEST OK - %s: name on its own ground accepted, name 60 km east "
              "raised (%s)" % (big["NAME"], str(e).split(": ", 1)[-1][:90]))
        return 0
    raise AssertionError("containment selftest: the gate accepted a name 60 km off its own polygon")


def protected_name_fids(project):
    """The fids whose township has at least NAME_MIN_PROTECT members.

    Two roles, and they pull in opposite directions, which is the whole compromise of this batch:
    these names may NEVER be dropped by the containment loop (a 19-member township losing its name
    is a worse page than a 1-member borough losing its name), and they are the only names the print
    REFUSES over - the bar the lead set: every township with five or more members prints its name
    inside its own polygon. A small township's name that cannot be made to sit on its own ground is
    dropped instead, which costs less than it used to now that every township with members is
    listed in the table under the map."""
    cache = protected_name_fids.__dict__
    if "fids" not in cache:
        base = get(project, TOWNSHIP_LINES)
        cache["fids"] = {f.id() for f in base.getFeatures()
                         if (f["OpCount"] or 0) >= NAME_MIN_PROTECT}
    return cache["fids"]


def check_names_inside(project, positions, name_layer, tag):
    """No township with five or more members may have its name drawn off its own ground.

    Returns (names placed, names of smaller townships still off their own ground) - the second
    number is reported, not fatal, and is the honest residue of a page where a one-member borough
    is smaller than the word for it. Raises for the first number: the drop loop upstream deletes
    every offender it is ALLOWED to delete, so a big township still standing on a neighbour's ground
    means the engine cannot place the page as promised, and the print stops rather than shipping
    misinformation on an EOC map."""
    if name_layer is None or not positions:
        return 0, 0
    protect = protected_name_fids(project)
    bad = misplaced_names(project, positions, name_layer)
    big_bad = [f for f in bad if f in protect]
    placed = [p for p in positions if p.layerID == name_layer.id() and not p.isUnplaced]
    assert not big_bad, ("%s: %d township names with %d+ members sit outside their own polygon - "
                         "fids %s (%s); a name over a neighbouring township is misinformation on an "
                         "EOC map" % (tag, len(big_bad), NAME_MIN_PROTECT, big_bad[:6],
                                      ", ".join(label_text(name_layer, f) for f in big_bad[:6])))
    return len(placed), len(bad) - len(big_bad)


def name_overlaps(positions, name_layer, m_per_mm):
    """How much the anchored names physically sit on each other: (pairs, worst overlap in mm of paper).

    This is the price of `apply_page_style`'s OverPoint pin, and it is reported on every page rather
    than discovered by Rick with the sheet in his hands: an anchored name cannot step aside when a
    neighbour arrives, so a dense corridor gets denser type. `worst` is the smaller overlap dimension
    (the square root of the intersection area), because "12 mm of overlap" is a sentence about a
    smear and "one pair of names shares 3 mm" is a sentence about two words touching.

    Rectangles include the label buffer, which is the box the reader actually sees cleared.

    `who` names the worst pairs, because "4 pairs touch" is a statistic and "Hampden is printed on
    top of Wormleysburg Boro" is something a person can decide about."""
    if name_layer is None or not positions:
        return 0, 0.0, []
    boxes = []
    for p in positions:
        if p.layerID != name_layer.id() or p.isUnplaced:
            continue
        r = p.labelRect
        r = r() if callable(r) else r
        boxes.append((r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum(), p.featureId))
    hits = []
    for i in range(len(boxes)):
        ax0, ay0, ax1, ay1, aid = boxes[i]
        for j in range(i + 1, len(boxes)):
            bx0, by0, bx1, by1, bid = boxes[j]
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            if ox > 0 and oy > 0:
                hits.append(((ox * oy) ** 0.5 / m_per_mm, aid, bid))
    hits.sort(reverse=True)
    who = ["%s / %s (%.1f mm)" % (label_text(name_layer, a), label_text(name_layer, b), mm)
           for mm, a, b in hits[:4]]
    return len(hits), (hits[0][0] if hits else 0.0), who


def check_count_labels(project, positions, counts_layer, county, tag):
    """Every placed member count, on the page that is about to be printed, tested two ways:
    inside its own township, and inside the county the page is titled after.

    The second test is not paranoia. A county page's window reaches past its border (EXTENT_PAD,
    plus a county whose shape leaves room), the outline layer draws all 308 townships, and the
    member counts cover all 308 - so with the layer simply switched on, the Cumberland page put
    20 of its 33 numbers on townships in OTHER counties (measured 2026-11-29, print/scratch/
    measure_counts.py). Those townships carry no class colour on this page, so the number sits on
    white and the reader cannot check it against the shading it is supposed to belong to - the one
    thing the count label was allowed to do. Hence the per-page subset, and this assertion."""
    if counts_layer is None or not positions:
        return 0
    geoms, county_of = township_geoms(project)
    placed = [p for p in positions if p.layerID == counts_layer.id() and not p.isUnplaced]
    bad_shape, bad_county = [], []
    for p in placed:
        r = p.labelRect
        r = r() if callable(r) else r
        box = QgsGeometry.fromRect(QgsRectangle(r))
        g = geoms.get(p.featureId)
        if g is None or not g.contains(box):
            bad_shape.append(p.featureId)
        elif county and county_of.get(p.featureId) != county:
            bad_county.append(p.featureId)
    assert not bad_shape, \
        "%s: %d member counts render outside their own township: %s" % (
            tag, len(bad_shape), sorted(bad_shape)[:6])
    assert not bad_county, \
        "%s: %d member counts belong to another county than the page: %s" % (
            tag, len(bad_county), sorted(county_of[i] for i in bad_county)[:6])
    names = placed_centres(positions, get(project, TOWNSHIP_NAMES))
    bad_home = attribution_failures(placed_centres(positions, counts_layer), names)
    assert not bad_home, \
        "%s: %d member counts are not nearer their own township's name than another township's "\
        "name (revised rule 2): fids %s" % (tag, len(bad_home), bad_home[:6])
    return len(placed)


# The three label layers the paper carries, named short so the sidecar and every script that reads
# it do not have to know the tree's numbering. 'count' has painted nothing since 2026-11-30 (Rick
# took member counts off the county maps and put them in the table); it stays listed so that if a
# future build puts numbers back on the map, the size gate is already looking at them.
# {page number: (touching pairs, worst overlap mm, names of the worst pairs)} from the LAST render
# of that page. See `_render_map_raster_inner` for why this is not a return value.
PAGE_CROWDING = {}

LABEL_KINDS = ((TOWNSHIP_NAMES, "name"),
               (COUNTS_LAYER, "count"),
               (OP_LABELS, "op"))
PAGE_LABELS = {}


def record_labels(project, spec, ext, positions):
    """Remember the placed labels of this page in map units (see LABELS_JSON).

    Read from the layer's own labeling settings rather than from a constant in this file: the
    point size being tested is the one in the project, and a gate that re-declares it can only
    ever agree with itself."""
    recs = []
    for lname, kind in LABEL_KINDS:
        lay = get(project, lname)
        if lay is None or not positions:
            continue
        s = lay.labeling().settings()
        expr = QgsExpression(s.fieldName)
        pt = float(s.format().size())   # size() is a method in this build, not a property
        for p in positions:
            if p.layerID != lay.id() or p.isUnplaced:
                continue
            f = lay.getFeature(p.featureId)
            if not f.isValid():
                continue
            ctx = QgsExpressionContext()
            ctx.setFeature(f)
            ctx.appendScope(QgsExpressionContextUtils.layerScope(lay))
            txt = expr.evaluate(ctx)
            r = p.labelRect
            r = r() if callable(r) else r
            recs.append({"layer": kind, "fid": p.featureId, "text": str(txt or ""), "pt": pt,
                         "rect": [r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()]})
    PAGE_LABELS[spec["no"]] = {
        "extent": [ext.xMinimum(), ext.yMinimum(), ext.xMaximum(), ext.yMaximum()],
        "labels": recs}


def _render_window(settings, out_png, tag):
    # Every print-path render goes through here, so this is where the size of the sheet is
    # guaranteed. Setting PRINT_OUTPUT_DPI at the one QgsMapSettings in the file would be
    # enough today; asserting it here means the next QgsMapSettings someone adds - a legend
    # inset, a locator map, a test window - cannot arrive at the default 100 dpi and quietly
    # draw its labels a third too small.
    settings.setOutputDpi(PRINT_OUTPUT_DPI)
    assert abs(settings.outputDpi() - PRINT_OUTPUT_DPI) < 1e-6, \
        "%s: painting at outputDpi %g, expected %g - at 100 every label, dot and stroke on " \
        "the paper is one third of the size wp5_build.py declares" % (
            tag, settings.outputDpi(), PRINT_OUTPUT_DPI)
    job = QgsMapRendererParallelJob(settings)
    done = []
    job.finished.connect(lambda *a: done.append(True))
    job.start()
    t0 = time.time()
    while not done and time.time() - t0 < 900:
        QCoreApplication.processEvents()
    assert done, "%s: parallel render never finished in 900 s" % tag
    job.waitForFinished()
    img = job.renderedImage()
    assert not img.isNull(), "%s: rendered image is null" % tag
    # takeLabelingResults is a TAKE: the first call hands the results over and the next returns
    # None (measured). Call it once, into a local.
    res = job.takeLabelingResults()
    _render_window.__dict__["positions"] = res.allLabels() if res is not None else []
    # one unique path per render: GDAL's PNG driver cannot write over an existing file
    # ('ERROR 6 ... update access') and STILL reports success downstream (measured
    # 2026-11-28), so a reused name silently measures a stale page.
    assert img.save(out_png, "PNG"), "%s: QImage save failed" % tag
    return out_png


# ---------------------------------------------------------------------------
# The label budget on a county page belongs to that county (lead ruling 2026-11-29).
#
# The shipped project keeps the township name layer always-show, because on screen a name is
# the thing you zoom in to read (WP-5e). On a county *page* that costs the page its life: an
# always-show label is never dropped and it blocks every PreventOverlap layer around it, so
# Marysville, Menallen, Reading and the rest of Adams County were painted across the bottom of
# the Cumberland sheet - places the OSM tiles already label - while Carlisle, Mechanicsburg,
# Shiremanstown and Lemoyne, the boroughs in the darkest shading, printed no number at all.
#
# Three tiers. Inside the member tier the tie used to go to the SMALLER polygon, which was right
# while names could move: a 1 km2 borough has few candidate positions and a 100 km2 township has
# many, so the borough needed the head start to find any room at all.
#
# Since `apply_page_style` anchors every name at its centroid (OverPoint, so a name is guaranteed
# to sit on its own ground), that ordering became actively wrong. An anchored name cannot step
# aside, and the engine places labels in priority order: the first one down keeps its spot, and a
# later ALWAYS-SHOW label is painted over it rather than dropped. Measured on the 2026-11-30 trial
# sheet with the old smallness tie: Wormleysburg Boro (1 member, tiny, therefore priority-first)
# kept its centroid, and Hampden (17 members, always-show) was painted on top of it - the log
# reported four such pairs on the Cumberland page, worst 7 mm of paper, which is the same run-on
# failure that got the one-line labels rejected. So inside the member tier the MEMBERS decide:
# whoever's carrying people keeps the ground, and the one-member borough is dropped - its name and
# its number are both in the table under the map anyway.
# ---------------------------------------------------------------------------
NAME_TIER_OUT = 35.0        # a neighbouring county's name: drawn only where nothing wants the space
NAME_TIER_IN_EMPTY = 65.0   # this county, no members: must not go down from the shipped page
NAME_TIER_IN_MEMBER = 100.0  # this county, has members: the reason the page exists
COUNT_TIER = 50.0           # above a borrowed name, below every in-county name (rule 5)
SMALLNESS_EXPR = '(100 - clamp("ALAND" / 1000000.0, 0, 100)) / 100.0'   # 0..1, small wins


def name_budget_expr(county):
    """Data-defined priority for the name layer, with this page's county baked in.

    Baked in rather than read from a project variable: whether the labeling engine's expression
    context carries project scopes is a thing I have not verified, and an unverified mechanism
    silently evaluates to NULL, which silently means "every name is tier 35".

    The member tier is ordered by member count, not by polygon size - see the block above. The
    counts layer keeps the smallness tie because its labels still move (they are placed on a ring
    around their centroid, so a head start genuinely buys them an extra candidate position)."""
    assert "'" not in county, county
    return ('CASE WHEN "CO_NAME" = \'%s\' AND "OpCount" > 0 THEN %s + "OpCount" '
            'WHEN "CO_NAME" = \'%s\' THEN %s ELSE %s END') % (
        county, NAME_TIER_IN_MEMBER, county, NAME_TIER_IN_EMPTY, NAME_TIER_OUT)


# A member count may win space from a borrowed name but never from a name of its own county,
# and rule 5 still holds because its own name sits two tiers above it. The tier expression that
# ships is COUNT_BUDGET_TIER_EXPR below, plus SMALLNESS_EXPR for the tie-break.

# The lever that actually works, measured (print/scratch/count_placement_levers.py, Cumberland,
# same window, one process): priority tier 50 and priority tier 200 both printed 8 counts, and
# relaxing containment printed 13 of which 6 sat in a neighbouring township, which the in-print
# gate refuses. Changing the number's placement from OverPoint-with-one-fixed-offset (exactly one
# candidate position) to a ring of candidates around the centroid printed 17 - inside their own
# townships, and the 33 in-county names unchanged. A number that cannot fit where the name put it
# is not a number that cannot fit anywhere; it needed somewhere else to try.
COUNT_PLACE_DIST_MM = 3.2

# Which tier a township's number is worth, for the pages that use the label budget. Two things
# were measured before this was chosen (print/scratch/busy_tiers.py, Cumberland):
#   * a flat tier of 50 and a flat tier of 200 printed the same 8 counts - ranking is not what
#     starves a number, so the number is not worth climbing the ladder for its own sake;
#   * a big township's number is the one that has room to search, so a busy township may spend
#     that room: a township with five or more members may take space from a neighbouring name
#     that has no members, which is the same trade the demotion makes, one tier down.
# It still loses to every name of its own county, so rule 5 (a township's number disappears
# before its own name does) is untouched.
COUNT_BUSY_TIER = 80
COUNT_BUSY_MIN_OPS = 5
# Render -> measure attribution -> drop -> re-render (see `attribution_failures`). Each round can
# only remove a number, so this always ends; a page that still fails after this many rounds raises
# instead of shipping, and the log line reports how many numbers were dropped on the pages that
# did settle.
ATTRIBUTION_MAX_ROUNDS = 4
# A misplaced name is dropped by the same render-measure-drop loop (see `misplaced_names`), so it
# shares the round budget: each round can only remove type, never add it.
NAME_INSIDE_POLYGON = True
# The bar the containment rule enforces, and the line the drop loop is not allowed to cross: names
# of townships at or above this many members must sit on their own ground or the print stops; names
# below it are dropped instead of enforced. (Lead, 2026-11-29: "every township with five or more
# members prints its name inside its own polygon"; Rick, 2026-11-30: "where possible".)
NAME_MIN_PROTECT = 5
COUNT_BUDGET_TIER_EXPR = ('CASE WHEN "OpCount" >= %d THEN %d ELSE %d END'
                          % (COUNT_BUSY_MIN_OPS, COUNT_BUSY_TIER, COUNT_TIER))


def apply_label_budget(project, county):
    """Demote out-of-county names for the duration of one county page; returns restore state.

    In memory only. The .qgz is never written by this script, so the screen map keeps
    always-show names; `restore_label_budget` puts the layer back even if the render raises.
    Settings are re-set through a fresh QgsVectorLayerSimpleLabeling rather than mutated in
    place, because QgsPalLayerSettings is copy-on-read (setting an attribute on the object
    returned by labeling().settings() changes nothing at render time), and handing the layer's
    own live labeling pointer back to setLabeling would be a use-after-free.
    """
    from qgis.core import QgsPalLayerSettings, QgsProperty, QgsLabelPlacementSettings
    state = []
    for name, expr in ((TOWNSHIP_NAMES, name_budget_expr(county)),
                       (COUNTS_LAYER, '%s + %s' % (COUNT_BUDGET_TIER_EXPR, SMALLNESS_EXPR))):
        lay = get(project, name)
        saved = lay.labeling().settings()      # COW snapshot of what ships
        s = lay.labeling().settings()
        s.displayAll = False                   # per-feature AlwaysShow below decides who is a
        ps = s.placementSettings() or QgsLabelPlacementSettings()
        ps.setOverlapHandling(Qgis.LabelOverlapHandling.PreventOverlap)
        s.setPlacementSettings(ps)             # must-show; neighbours are droppable
        s.dataDefinedProperties().setProperty(
            QgsPalLayerSettings.Property.Priority, QgsProperty.fromExpression(expr))
        if name == COUNTS_LAYER:
            # the ring; the offset below stays as the engine's first-try position, so a count
            # that has room still lands exactly where it used to and only the crowded ones move
            s.placement = Qgis.LabelPlacement.AroundPoint
            s.dist = COUNT_PLACE_DIST_MM
            s.offsetUnits = Qgis.RenderUnit.Millimeters
        if name == TOWNSHIP_NAMES:
            # Only a township the bar promises a name to may print on top of a neighbour. Since
            # `apply_page_style` anchors names at the centroid, a name can no longer step aside to
            # avoid a collision, so `AlwaysShow` is what decides whether the corridor is legible or
            # a smear: at 5+ members a name insists on its spot, below that it yields and is dropped
            # - and the table under the map still carries that township and its people.
            s.dataDefinedProperties().setProperty(
                QgsPalLayerSettings.Property.AlwaysShow,
                QgsProperty.fromExpression('"CO_NAME" = \'%s\' AND "OpCount" >= %d'
                                           % (county, NAME_MIN_PROTECT)))
        lay.setLabeling(QgsVectorLayerSimpleLabeling(s))
        state.append((lay, saved))
    return state


def restore_label_budget(state):
    for lay, saved in state:
        lay.setLabeling(QgsVectorLayerSimpleLabeling(saved))


def apply_page_style(project, spec):
    """Rick's 2026-11-30 batch, applied where the paper is made and NOWHERE else.

    Three overrides, each for the duration of one page render:
      * page 1 draws every member dot at OP_DOT_MM. The size on screen is not a symbol size, it is
        a data-defined CASE expression on the symbol LAYER (measured, print/scratch/style_probe.py),
        so overriding it means rewriting that property on a cloned renderer - setting symbol size
        alone would have been silently ignored at render time. Opacity goes flat for the same
        reason it goes flat on size: the sheet no longer claims to say how precisely a location is
        known, so a faint dot would still say it while the key line says nothing of the kind.
      * page 1 prints no operator text at all (PAGE1_OP_LABELS); county-page names at NAME_PT.
      * a county page prints only its OWN county's township names. The neighbours keep their
        outlines (a map with a hard blank edge reads as missing data) but not their words: Rick,
        'do not let it borrow another county's town names'.

    The .qgz is never written by this script, so `restore_page_style` is courtesy to the rest of
    the process - and it is load-bearing for --verify-pdf, which runs in the same interpreter.
    Returns state for `restore_page_style`.
    """
    from qgis.core import (QgsPalLayerSettings, QgsProperty, QgsSymbolLayer)
    state = []
    want = {TOWNSHIP_NAMES: NAME_PT} if spec.get("cut") else {}
    if OP_LABELS in spec["layers"] and PAGE1_OP_LABELS:
        want[OP_LABELS] = OP_LABEL_PT
    for name, pt in want.items():
        lay = get(project, name)
        saved = lay.labeling().settings()          # COW snapshot of what ships
        s = lay.labeling().settings()
        fmt = s.format()
        fmt.setSize(pt)
        s.setFormat(fmt)
        if name == OP_LABELS and OP_PIN_NAMES:
            # Pinned above the dot, centred on it. yOffset is negative because QGIS measures page
            # offsets with y increasing downward: negative moves the label UP (verified by rendering).
            # The magnitude is half the type's em box plus the clearance, so `OP_PIN_CLEAR_MM` is the
            # distance from the box's lower edge to the dot centre line the engine would otherwise
            # put under the glyphs. Measured at 9.5 pt this prints a 4.25 mm dot-centre distance and
            # leaves ~0.5 mm of paper between box bottom and the printed dot top - measured per label
            # on the rendered page by print/scratch/pin_gap_measure.py, which refuses to ship the
            # constant if any label's minimum comes out at or below zero.
            s.placement = Qgis.LabelPlacement.OverPoint
            s.xOffset = 0.0
            s.yOffset = -(pt / 72.0 * 25.4 + OP_PIN_CLEAR_MM)
            s.dist = OP_PIN_CLEAR_MM
        if name == TOWNSHIP_NAMES:
            # Only this county's names. Data-defined Show, the same channel the containment drop
            # loop narrows later in the same render - it reads the layer's existing Show first, so
            # the filter is carried into the loop instead of being replaced by it.
            s.dataDefinedProperties().setProperty(
                QgsPalLayerSettings.Property.Show,
                QgsProperty.fromExpression('"CO_NAME" = \'%s\'' % spec["cut"]))
            # NAMES ARE ANCHORED, NOT HUNTED. The shipped placement is a polygon-area hunt: the
            # engine is handed the polygon as a region and picks wherever it thinks best, and on the
            # east-Cumberland corridor that meant 19 of 33 names with their rectangle centre on
            # somebody else's ground, 3.7-8.9 km from their own point_on_surface (measured, tile-free
            # 300 dpi, print/scratch/name_placement_probe.py). A data-defined Census interior point
            # changed nothing - byte-identical placements - so it was never the anchor, it was the
            # hunting. OverPoint gives the engine exactly one candidate, the centroid, which
            # centroidInside/centroidWhole already guarantee to be inside: containment stops being a
            # negotiation with the collision engine and becomes a property of the geometry.
            # Measured on the same page: 33 names placed, 0 off their own ground, nothing dropped.
            # The cost is the mirror image: a name that collides can no longer step aside, so the
            # corridor is denser in type - which is what the table under the map and 11 pt are for,
            # and `name_overlaps` reports it on every page instead of pretending it is not there.
            s.placement = Qgis.LabelPlacement.OverPoint
            s.dist = 0.0
            s.xOffset = 0.0
            s.yOffset = 0.0
        lay.setLabeling(QgsVectorLayerSimpleLabeling(s))
        state.append(("label", lay, saved))
    if OP_DOTS in spec["layers"]:
        op = get(project, OP_DOTS)
        # op.renderer() is BORROWED: hold the shipped renderer as a clone BEFORE the swap or the
        # restore touches a deleted object (measured: core dump, print/scratch/style_probe.py).
        was = op.renderer().clone()
        r = op.renderer().clone()
        for i in range(r.symbol().symbolLayerCount()):
            dd = r.symbol().symbolLayer(i).dataDefinedProperties()
            dd.setProperty(QgsSymbolLayer.Property.Size,
                           QgsProperty.fromExpression("%s" % OP_DOT_MM))
            dd.setProperty(QgsSymbolLayer.Property.Opacity,
                           QgsProperty.fromExpression("100"))
        op.setRenderer(r)
        state.append(("renderer", op, was))
        if not PAGE1_OP_LABELS:
            # Belt on top of the layer list: since the split the callsign text lives on a layer this
            # page does not even carry, so this call is redundant by construction. It stays because
            # "redundant by construction" is only true until someone re-adds OP_LABELS to page 1 for
            # a different reason, and then this is the thing that still keeps names off the paper.
            # setLabelsEnabled, not setLabeling(None): takes the labels off the render without
            # throwing away the labelling configuration, so the restore is one call.
            op.setLabelsEnabled(False)
            state.append(("labels", op, True))
    return state


def restore_page_style(state):
    for kind, lay, saved in state:
        if kind == "label":
            lay.setLabeling(QgsVectorLayerSimpleLabeling(saved))
        elif kind == "labels":
            lay.setLabelsEnabled(saved)
        else:
            lay.setRenderer(saved)


def render_map_raster(project, spec, out_png, dpi=EXPORT_DPI, ext=None, drop_layers=()):
    """Paint one page's map window to a PNG at `dpi` with QgsMapRendererParallelJob.
    Parallel, not sequential: the sequential job renders XYZ tile layers blank after
    ~2 s on this machine (hard environment fact from the ramp sheet). Returns the
    extent actually painted (visibleExtent, which equals `ext` because the extent is
    built to the frame's aspect ratio - asserted, not assumed)."""
    st = QgsMapSettings()
    st.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    names = [n for n in spec["layers"] if n not in drop_layers]
    st.setLayers([get(project, n) for n in names])
    # QGIS 3.44 has no per-job layer subset on QgsMapSettings (measured: no *ubset* attribute),
    # so the count layer is narrowed on the layer itself for the duration of this one page and
    # put back afterwards. Pages render one at a time, so nothing else sees the narrowed layer.
    counts, was = None, ""
    if COUNTS_LAYER in names:
        counts = get(project, COUNTS_LAYER)
        # Restore what was there, not "": the layer ships with a subset that keeps it to the eight
        # counties, and blanking it on the way out would quietly widen it to all 308 Pennsylvania
        # municipalities for everything rendered after the last county page.
        was = counts.subsetString()
        counts.setSubsetString('"CO_NAME" = \'%s\'' % spec["cut"])
    # page 1 (membership locations) has no titled county and no township labels at all, so the
    # budget - which is defined relative to the page's county - is not applicable there.
    style = apply_page_style(project, spec)
    budget = (apply_label_budget(project, spec["cut"]) if DEMOTE_OUT_OF_COUNTY and spec.get("cut")
              else [])
    try:
        return _render_map_raster_inner(project, spec, st, out_png, dpi, ext, counts)
    finally:
        # innermost first: the budget snapshotted the 11 pt names this function installed, and the
        # style snapshot is the shipped 12 pt, so unwinding in this order lands on what ships.
        restore_label_budget(budget)
        restore_page_style(style)
        if counts is not None:
            counts.setSubsetString(was)


def _render_map_raster_inner(project, spec, st, out_png, dpi, ext, counts):
    st.setExtent(ext if ext is not None else page_extent(project, spec))
    st.setBackgroundColor(QColor("#ffffff"))   # a str raises TypeError (measured)
    st.setFlag(QgsMapSettings.Antialiasing, True)
    _x, _y, pw, ph = frame_px(spec, dpi)
    st.setOutputSize(QSize(pw, ph))            # a (w, h) tuple raises TypeError (measured)
    vis = st.visibleExtent()
    if ext is not None:
        EPS = 1e-3   # a metre; aspect widening is the only thing that may move these
        assert abs(vis.xMinimum() - ext.xMinimum()) < EPS and \
            abs(vis.yMinimum() - ext.yMinimum()) < EPS and \
            abs(vis.xMaximum() - ext.xMaximum()) < EPS and \
            abs(vis.yMaximum() - ext.yMaximum()) < EPS, \
            "page %d: QgsMapSettings widened the window (%s -> %s); the fit maths below " \
            "assumes the extent it hands in is the window it gets" % (
                spec["no"], ext.toString(1), vis.toString(1))
    tag = "page %d %s" % (spec["no"], spec["name"])
    # Revised rule 2 asks for a number to be dropped when it cannot be attributed to its own name,
    # and the label engine decides placement at render time, so the only honest way to honour it is
    # to render, measure, and re-render without the numbers that failed. A page gets
    # ATTRIBUTION_MAX_ROUNDS of those; failing to converge is a bug and raises rather than shipping.
    # A number can only be dropped, never added, so each round strictly shrinks the label set and
    # the loop terminates. The counts layer then carries the suppression, which is why the dropped
    # ids reach the log and the sidecar records exactly what painted.
    base_subset = counts.subsetString() if counts is not None else ""
    # Names are only policed on a page with a titled county (page 1 carries neither townships nor a
    # county to be inside), and the suppression channel is the layer's own data-defined Show, whose
    # existing value is captured first so the loop narrows it rather than replacing it.
    names = get(project, TOWNSHIP_NAMES) if (NAME_INSIDE_POLYGON and spec.get("cut")) else None
    base_show = name_layer_show(names) if names is not None else ""
    protect = protected_name_fids(project) if names is not None else set()
    dropped, dropped_names = [], []
    pending, pending_names, positions = [], [], None
    for _round in range(ATTRIBUTION_MAX_ROUNDS):
        _render_window(st, out_png, tag)
        positions = _render_window.__dict__.get("positions")
        pending = ([f for f in unattributed_counts(project, positions, counts) if f not in dropped]
                   if counts is not None else [])
        # A big township's name is never deleted to make the rule true: it is either on its own
        # ground or the print stops. Only small townships are exiled, and `check_names_inside`
        # below is what decides which of the two happened.
        pending_names = ([f for f in misplaced_names(project, positions, names)
                          if f not in dropped_names and f not in protect]
                         if names is not None else [])
        if not pending and not pending_names:
            break
        dropped += pending
        dropped_names += pending_names
        if pending:
            counts.setSubsetString('%s AND "fid" NOT IN (%s)' % (
                base_subset, ",".join(str(i) for i in sorted(dropped))))
        if pending_names:
            suppress_labels(names, dropped_names, base_show)
    else:
        raise AssertionError(
            "%s: after %d rounds still %d counts nearer another township's name than their own "
            "(fids %s) and %d names off their own polygon (fids %s)"
            % (tag, ATTRIBUTION_MAX_ROUNDS, len(pending), sorted(pending)[:6],
               len(pending_names), sorted(pending_names)[:6]))
    record_labels(project, spec, vis, positions)
    n_counts = check_count_labels(project, positions, counts, spec["cut"], tag)
    n_names, n_small_off = check_names_inside(project, positions, names, tag)
    if counts is not None:
        print("page %s: %d member counts placed, all inside their own township, inside %s, and "
              "nearer their own name than any other%s"
              % (tag, n_counts, spec["cut"],
                 "; %d dropped for attribution (fids %s)" % (len(dropped), sorted(dropped))
                 if dropped else ""))
    if names is not None:
        _fx, _fy, _fw, _fh = frame_px(spec, dpi)
        m_per_mm = vis.width() / (_fw / dpi * 25.4)
        touch, worst, who = name_overlaps(positions, names, m_per_mm)
    else:
        touch, worst, who = 0, 0.0, []
    # `fit_raster` needs this to decide whether zooming out for whitespace bought it at the cost of
    # legible type. It is a side channel rather than a return value because `render_map_raster` is
    # called directly by a dozen probe scripts with a two-tuple contract, and a third element would
    # have broken every one of them to serve one caller. Written on EVERY render, including the
    # pages with no name layer, so a stale value from a previous page can never be read as current.
    PAGE_CROWDING[spec["no"]] = (touch, worst, who)
    if names is not None:
        print("page %s: %d township names placed, none of them a %d+-member township off its own "
              "polygon%s%s" % (tag, n_names, NAME_MIN_PROTECT,
                               "; %d small names dropped for sitting on a neighbour (%s)"
                               % (len(dropped_names),
                                  ", ".join(label_text(names, f)
                                            for f in sorted(dropped_names)[:12]))
                               if dropped_names else "",
                               "; %d small names still rest just off their own ground" % n_small_off
                               if n_small_off else ""))
        print("        name crowding: %s" % (
            "no two name boxes touch" if not touch else
            "%d pairs of name boxes touch, worst %.1f mm of paper: %s"
            % (touch, worst, "; ".join(who))))
    return Image.open(out_png).convert("RGB"), vis


def _county_pixel_mask(project, county, ext, w, h, dpi, dilate_mm=4.5):
    """Pixels inside the framed county, dilated `dilate_mm` past its outline (stroke
    width + antialiasing live there). This is what the margin gate measures on a county
    page: '70 - County Lines' draws ALL eight counties, so NEIGHBOUR borders cross a
    small window and legitimately run off the frame edge - measured on the first branch-B
    render, the Perry/Dauphin line sat pixel-flush at the top of the Cumberland window
    while Cumberland itself had 38 mm of air. Requiring every green line to respect the
    frame would fail a page that is exactly what Rick asked for. Shared (and only shared)
    boundaries still count: the dilation reaches the county's own outline, which is the
    same pixels."""
    outers, holes = _county_rings_px(project, county, ext, (0, 0, w, h), dpi)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    for outer in outers:
        d.polygon(outer, fill=255)
    for hl in holes:
        d.polygon(hl, fill=0)
    r = max(1, int(round(dilate_mm / 25.4 * dpi)))
    m = m.filter(ImageFilter.MaxFilter(2 * r + 1))
    return np.asarray(m).astype(bool)


def geo_margins(img_or_arr, dpi=EXPORT_DPI, overview=False, mask=None):
    """(top, bottom, left, right) mm between geography ink and the edge of THE MAP
    RASTER itself (which is exactly the frame). Uses geo_ink: county green (+ page 1
    purple dots), never the basemap, never grey type. `mask` (county pages) restricts
    which green counts - see _county_pixel_mask."""
    arr = np.asarray(img_or_arr).astype(int) if not isinstance(img_or_arr, np.ndarray) \
        else img_or_arr
    ink = geo_ink(arr, overview)
    if mask is not None:
        ink = ink & mask
    return edge_gaps_mm(ink, arr.shape[0], arr.shape[1], dpi)


CAL_DPI = 75              # (layout-era constant, kept for verify defaults provenance)
TARGET_EDGE_MM = 12.0     # whitespace between geography ink and the map frame, every side
FIT_PASSES = 4


def _drop_keep(keep):
    """Delete the spare uncrowded copy once the pass on disk is the one that ships."""
    if keep and os.path.exists(keep[0]):
        os.remove(keep[0])


def _restore(keep, out_png):
    """Put the saved uncrowded raster back where the caller expects the page, and hand it back.

    Every pass overwrites `out_png`, so "keep the earlier pass" has to mean putting its bytes back -
    otherwise the page that ships and the page that was measured are different pictures.

    The label record is part of the pass, not metadata about the export. `record_labels` runs at the
    end of every render, so without restoring it too, the page that ships is the uncrowded zoom while
    LABELS_JSON describes the rejected zoom-out: every gate that reads the sidecar (the size gate,
    containment, the privacy roster) would then be measuring a page nobody printed. Found by
    measuring Batch 7 against its own sidecar: Cumberland's shipped page had 23 names and the
    sidecar said 24 with two pairs touching 6.6 mm - the extra pair existed only in the pass that
    was thrown away."""
    shutil.copyfile(keep[0], out_png)
    os.remove(keep[0])
    if keep[3] is not None:
        PAGE_LABELS[keep[4]] = keep[3]
    return Image.open(out_png).convert("RGB"), keep[1], keep[2]


def fit_raster(project, spec, out_png, dpi=EXPORT_DPI, target_mm=TARGET_EDGE_MM,
               passes=FIT_PASSES):
    """Render the page's map, measure white space on painted pixels, and zoom the
    window out (centre-preserving) until every side holds `target_mm`. With the honest
    extent this is a MEASUREMENT pass, not a correction pass: on the current five pages
    the first render already clears 12 mm (padding arithmetic, STATUS_PRINT.md), so the
    loop body should never run. If it does run and still fails, that raises: no page
    ships on a model that was never painted."""
    # Whitespace is a wish; legible type is a gate. `TARGET_EDGE_MM` is our own construction target
    # (STATUS_PRINT.md:6 item 6), never a client ruling, and on a short frame it can only be met by
    # shrinking the geography - which makes the type bigger RELATIVE to the ground and starts name
    # boxes landing on each other. Measured on the 2026-11-30 trial sheet: the Cumberland page at its
    # first pass cleared 8.3 mm on top with no two names touching, and by the pass that reached
    # 14.9 mm it had four touching pairs, worst 7 mm, Hampden printed over Wormleysburg Boro. That
    # is the exact run-on failure the one-line labels were rejected for, bought with paper nobody
    # was going to read. So: keep the last pass that had no crowding, and say so in the log rather
    # than quietly shipping whichever pass happened to be last.
    ext = page_extent(project, spec)
    hist = []
    keep = None                       # (png copy, extent, margins) of the last uncrowded pass
    for attempt in range(passes):
        img, vis = render_map_raster(project, spec, out_png, dpi=dpi, ext=ext)
        mask = None
        if not is_overview(spec):
            mask = _county_pixel_mask(project, spec["cut"], vis, img.size[0], img.size[1], dpi)
        gaps = geo_margins(img, dpi, overview=is_overview(spec), mask=mask)
        hist.append(gaps)
        touch, worst, who = PAGE_CROWDING.get(spec["no"], (0, 0.0, []))
        print("  page %d pass %d: map-raster margins T %+.1f B %+.1f L %+.1f R %+.1f mm"
              % (spec["no"], attempt, gaps[0], gaps[1], gaps[2], gaps[3]))
        if not touch:
            # The label record travels with the raster: snapshot it here so `_restore` can put the
            # whole pass back, ink and words together.
            keep = (out_png + ".uncrowded", ext, gaps,
                    copy.deepcopy(PAGE_LABELS.get(spec["no"])), spec["no"])
            shutil.copyfile(out_png, keep[0])
        elif keep is not None:
            print("  page %d: the next zoom out reached for whitespace by pushing %s; keeping the "
                  "previous render, which holds %+.1f mm (target %.1f) and prints every name on its "
                  "own paper" % (spec["no"], "; ".join(who), min(keep[2]), target_mm))
            return _restore(keep, out_png)
        if min(gaps) >= target_mm:
            if touch:
                print("  page %d: target reached, but %s touch and no uncrowded pass was ever "
                      "rendered for this page, so this is the best available and the log says so"
                      % (spec["no"], "; ".join(who)))
            _drop_keep(keep)
            return img, ext, gaps
        # zoom about the painted centre so the ink box keeps its place; keep the aspect
        # matched to the frame or visibleExtent() will widen the window for us and the
        # assertion in render_map_raster will (rightly) refuse the next pass.
        need = 1.0 + 2.0 * (target_mm - min(gaps)) / (
            MAP_FRAME.height() if spec["legend"] else MAP_FRAME_FULL.height())
        c = vis.center()
        w, h = vis.width() * max(need, 1.05), vis.height() * max(need, 1.05)
        ext = QgsRectangle(c.x() - w / 2, c.y() - h / 2, c.x() + w / 2, c.y() + h / 2)
    if keep is not None:
        print("  page %d: %.1f mm was not reachable in %d passes without crowding names, so the "
              "uncrowded pass ships at %+.1f mm (history %s)" % (
                  spec["no"], target_mm, passes, min(keep[2]),
                  ["(%.1f,%.1f,%.1f,%.1f)" % g for g in hist]))
        return _restore(keep, out_png)
    raise AssertionError(
        "page %d could not be fitted: margins after %d passes are %s mm, need %.1f. "
        "History %s" % (spec["no"], passes, tuple(round(g, 1) for g in hist[-1]),
                        target_mm, ["(%.1f,%.1f,%.1f,%.1f)" % g for g in hist]))


# --------------------------------------------------------------------------- sidecars
#
# `page_extents.json` and `page_labels.json` are keyed by PAGE NUMBER, which was harmless while the
# order was fixed and the count was five. Brief 13 re-orders and lengthens the sheet, and that turns
# a stale file into a lie: with alphabetical pages, page 2 is Adams, and the five-page file still
# holds Cumberland's record under "2". `verify_pdf` compares a sidecar extent with the plan and
# clamps at 20 % - and Adams' window (84.26 km) sits 16.6 % from Cumberland's (101.01 km), INSIDE the
# clamp. So the old file would not have been caught: every containment, crowding and label-size number
# on that page would have been measured against the wrong geography and reported as fact.
#
# The files therefore carry their own provenance now, and a reader refuses one it cannot identify.
SIDECAR_SCHEMA = "smra-print/2"


def provenance_stamp(why, out_pdf=None):
    """Print the md5 and mtime of the project, and of the PDF if it exists, under one labelled line.

    Brief 13 provenance rule: the operator reports the project file and the PDF md5 + timestamp BEFORE
    and AFTER every export. The reason is unglamorous - on 2026-11-30 the project was renamed while an
    export was running, and afterwards nobody could say which project a PDF had come from. A line in
    the log answers it, and the same md5 goes into the sidecar header so a stale record is refused."""
    def one(label, path):
        if not os.path.exists(path):
            return "%s: ABSENT (%s)" % (label, os.path.relpath(path, ROOT))
        st = os.stat(path)
        return "%s md5 %s mtime %s (%d bytes)" % (
            label, file_md5(path),
            datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"), st.st_size)
    print("PROVENANCE %s | %s | %s" % (why, one("project", PROJECT),
                                       one("pdf", out_pdf) if out_pdf else "pdf: -"))


def file_md5(path):
    import hashlib
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sidecar_page_map(specs=None):
    """Which county is printed on which page number - the fact a positional key cannot carry."""
    return {str(s["no"]): s["cut"] for s in (specs if specs is not None else page_specs())}


def sidecar_payload(records, specs, project_md5, partial=False):
    return {"schema": SIDECAR_SCHEMA,
            "project_md5": project_md5,
            "run_stamp": datetime.datetime.now().isoformat(timespec="seconds"),
            "project": os.path.relpath(PROJECT, ROOT),
            "partial": partial,
            "n_pages": len(specs),
            "pages": sidecar_page_map(specs),
            "records": {str(k): v for k, v in records.items()}}


def sidecar_records(path):
    """The page -> record map, whether or not the file carries the smra-print/2 header.

    The sidecars used to be a bare dict keyed by page number. They are now wrapped, because a
    five-page record must not be able to verify a nine-page sheet (see read_sidecar). Tools that
    only want the records - the size gate, the missing-counts report, the evidence writer - go
    through here so they keep working on both shapes and on archived files. Tools that judge a
    shipped sheet use read_sidecar, which refuses a stale header instead of quietly trusting it."""
    doc = json.load(open(path))
    if isinstance(doc, dict) and doc.get("schema") == SIDECAR_SCHEMA:
        return doc["records"]
    return doc


def read_sidecar(path, specs, why, allow_partial=False):
    """Read a sidecar, or refuse it and say which file to delete.

    Checks, in order: it is a sidecar at all; it is THIS schema; it was written for the same page PLAN
    (count and county-per-page); it was written against the project we are checking; and it is a whole
    sheet, not a `--page1` stub. Each failure names the file, because the fix is always the same: run
    the export again, or delete the file and find out what it was."""
    with open(path) as fh:
        doc = json.load(fh)
    if "schema" not in doc:
        raise AssertionError(
            "%s is a pre-%s sidecar (no %r header, keys %s): %s. It is keyed by page number against "
            "a page plan this file cannot see, and the plan changed on 2026-11-30 (five pages, "
            "Cumberland first; now nine, alphabetical). Refusing to measure %s with it: re-run the "
            "export, or delete the file and find out what it was."
            % (os.path.relpath(path, ROOT), SIDECAR_SCHEMA, "schema",
               sorted(doc.keys())[:6], why, why))
    assert doc["schema"] == SIDECAR_SCHEMA, \
        "%s is schema %r, this build writes %r; re-run the export so %s measures this sheet" % (
            path, doc["schema"], SIDECAR_SCHEMA, why)
    assert doc["n_pages"] == len(specs), \
        "%s was written for %d pages, the plan is %d (%s); re-run the export" % (
            path, doc["n_pages"], len(specs), why)
    want = sidecar_page_map(specs)
    assert doc["pages"] == want, \
        ("%s says the sheet is %s, the plan is %s - the page order or the county set changed since "
         "it was written, so its positional keys point at the wrong geography (%s). Re-run the "
         "export.") % (path, doc["pages"], want, why)
    assert not doc.get("partial") or allow_partial, \
        "%s was written by a PARTIAL export (only_pages), so it describes part of a sheet; %s needs " \
        "the whole one" % (path, why)
    if doc.get("project_md5"):
        assert doc["project_md5"] == file_md5(PROJECT), \
            ("%s was written against project md5 %s, the project on disk is %s. The sidecar records "
             "extents and label placements for a project that is no longer there (%s): re-run the "
             "export before believing any number from it.") % (
                path, doc["project_md5"], file_md5(PROJECT), why)
    print("        sidecar %s: schema %s, %d pages, project md5 %s, run %s%s"
          % (os.path.basename(path), doc["schema"], doc["n_pages"],
             (doc.get("project_md5") or "?")[:8], doc.get("run_stamp", "?"),
             " (PARTIAL)" if doc.get("partial") else ""))
    return doc["records"]


def selftest_class_ink(project):
    """Red case for the shading gate, and the reason that gate was rewritten.

    The gate used to ask whether a page contained RED-family ink. This paints every one of the six
    class colours over the two grounds a township fill actually lands on - bare paper and an OSM
    residential tile - and scores both predicates. The old rule MUST fail on the classes it cannot
    see; that failure is the bug that refused Lancaster's correct page on 2026-12-01, and if a
    future palette ever makes the new rule blind in the same way, this is the test that says so.
    Writes gis/proof/class_ink_proof.txt."""
    from PIL import ImageDraw
    log = []
    hexes = class_hexes(project, get(project, "Cumberland"))
    grounds = {"paper": (247, 247, 247), "osm_residential": (224, 223, 223)}
    cases = []
    for gname, g in grounds.items():
        for label, rgb in hexes:
            im = Image.new("RGB", (140, 140), g)
            ImageDraw.Draw(im).rectangle([20, 20, 119, 119], fill=tuple(int(c) for c in rgb))
            a = np.asarray(im).astype(float)
            cases.append((gname, label,
                          int(class_ink(a, hexes)[20:120, 20:120].sum()),
                          int(((a[:, :, 0] - a[:, :, 1] > 18) &
                               (a[:, :, 0] - a[:, :, 2] > 8))[20:120, 20:120].sum())))
    print("selftest-class-ink: 12 swatches (6 classes x 2 grounds), class mask vs old red-family rule")
    blind_old = []
    for gname, label, new_n, old_n in cases:
        want = 100 * 100
        print("        %-16s class %-5s  class-ink %5d/%d   old-red %5d/%d" % (
            gname, label, new_n, want, old_n, want))
        log.append("%-16s class %-5s  class-ink %5d/%d   old-red %5d/%d\n" % (
            gname, label, new_n, want, old_n, want))
        assert new_n >= 0.9 * want, \
            "the class mask cannot see class %s printed over %s (%d of %d px); a gate built on it " \
            "would refuse that county's page as unshaded" % (label, gname, new_n, want)
        if old_n < 0.5 * want:
            blind_old.append("%s/%s" % (gname, label))
    assert len(blind_old) >= 4, \
        "expected the old red-family rule to be blind to at least four of the twelve swatches; it " \
        "now sees them all, which means this test has stopped proving what it is for: %s" % blind_old
    print("        the old red-family rule was blind to %d of 12: %s" % (
        len(blind_old), ", ".join(blind_old)))
    log.append("old rule blind to %d of 12: %s\n" % (len(blind_old), ", ".join(blind_old)))

    # Shape, not colour, is what a shaded township is. Grey type and a tile seam carry direction
    # noise without magnitude; an operator dot is a mark, not a region. Neither may satisfy the
    # presence test that a fill satisfies.
    im = Image.new("RGB", (400, 160), (247, 247, 247))
    d = ImageDraw.Draw(im)
    d.text((10, 60), "Schellsburg Township 12", fill=(90, 90, 90))
    d.line([(0, 120), (400, 120)], fill=(200, 190, 180), width=2)
    a = np.asarray(im).astype(float)
    reg = class_regions(a, hexes, SHADING_REGION_MIN_PX)
    print("        grey type + tile seam: %d class-coloured px, %d region(s) >= %d px" % (
        int(class_ink(a, hexes).sum()), len(reg), SHADING_REGION_MIN_PX))
    assert not reg, "type and a seam satisfied the shading-presence test: %s" % [r["area"] for r in reg]
    im = Image.new("RGB", (400, 400), (247, 247, 247))
    ImageDraw.Draw(im).rectangle([40, 40, 260, 260], fill=tuple(int(c) for c in hexes[0][1]))
    reg = class_regions(np.asarray(im).astype(float), hexes, SHADING_REGION_MIN_PX)
    print("        a 220x220 class-1 square (a small shaded borough): %d region(s)" % len(reg))
    assert len(reg) == 1, "a clearly shaded township did not satisfy the presence test"
    print("        floor %d px sits between the largest dot cluster measured on page 1 (4,753 px) "
          "and the smallest shaded township on the sheet (31,761 px, Juniata)" % SHADING_REGION_MIN_PX)
    log.append("grey type + seam: 0 regions; 220px class-1 square: 1 region; floor %d px\n"
               % SHADING_REGION_MIN_PX)
    with open(os.path.join(ROOT, "gis", "proof", "class_ink_proof.txt"), "w") as fh:
        fh.writelines(log)
    print("selftest-class-ink OK (proof: %s)" % os.path.join(ROOT, "gis", "proof", "class_ink_proof.txt"))
    return 0


def selftest_sidecar():
    """The sidecar provenance gate: a five-page record must not be able to verify a nine-page sheet.

    Why this exists, in the words of the failure it prevents. `page_extents.json` and
    `page_labels.json` are keyed by PAGE NUMBER. Under the shipped five-page sheet, page 2 was
    Cumberland; under alphabetical ordering page 2 is Adams. `verify_pdf` compares the sidecar extent
    against the plan and refuses a disagreement over 20 %, and Adams (84.26 km wide) against Cumberland
    (101.01 km) is 16.6 % - INSIDE the clamp. So a stale sidecar would not fail the clamp, it would
    quietly judge Adams's printed page by Cumberland's planned extent, and every gate that reads the
    label record - size, containment, the privacy roster - would be measuring the wrong county.

    Four red cases, because "stale" has more than one shape, and one green case so the gate is not
    simply always-on. Writes gis/proof/sidecar_provenance_proof.txt."""
    out = []
    W = out.append
    specs = page_specs()
    tmp = tempfile.mkdtemp(prefix="sidecar_red_")
    rec = {str(s["no"]): [0.0, 0.0, 1.0, 1.0] for s in specs}

    def probe(doc, why, allow_partial=False):
        p = os.path.join(tmp, "probe.json")
        with open(p, "w") as fh:
            json.dump(doc, fh)
        try:
            read_sidecar(p, specs, why, allow_partial=allow_partial)
            return None
        except AssertionError as exc:
            return str(exc).splitlines()[0]

    # ---- green: what this build writes for this plan
    green = probe(sidecar_payload(rec, specs, file_md5(PROJECT), False), "green")
    assert green is None, "the gate refused its own record: %s" % green
    W("GREEN: a %s record for %d pages, page map %s, project md5 %s - accepted"
      % (SIDECAR_SCHEMA, len(specs), sidecar_page_map(specs), file_md5(PROJECT)[:8]))

    # ---- red 1: the file that exists on disk today. Bare page numbers, no header, no county names.
    r = probe({str(s["no"]): [0.0, 0.0, 1.0, 1.0] for s in specs[:5]}, "legacy v1")
    assert r and "pre-" in r, "a headerless legacy sidecar was accepted: %r" % r
    W("RED legacy: the five-page file (keys 1..5, no %r header) - refused: %s" % ("schema", r))

    # ---- red 2: correct header, five-page COUNTY MAP. This is the swap the clamp cannot see.
    five = sidecar_payload({str(n): [0.0, 0.0, 1.0, 1.0] for n in range(1, 6)}, specs[:5],
                           file_md5(PROJECT), False)
    r = probe(five, "five-page plan")
    assert r and ("5 pages" in r or "the sheet is" in r), "a five-page record was accepted: %r" % r
    W("RED plan: a well-formed five-page record against a nine-page plan - refused: %s" % r)
    swapped = sidecar_payload(rec, specs, file_md5(PROJECT), False)
    swapped["n_pages"] = len(specs)
    swapped["pages"] = {"1": None, "2": "Cumberland", "3": "Adams", "4": "Dauphin", "5": "Franklin",
                        "6": "Juniata", "7": "Lancaster", "8": "Perry", "9": "York"}
    r = probe(swapped, "swapped page 2/3")
    assert r and "page order" in r, "a swapped page map was accepted: %r" % r
    W("RED swap: nine pages, right count, page 2 and page 3 exchanged (Cumberland where the plan "
      "says Adams) - refused: %s" % r)

    # ---- red 3: right plan, different project
    r = probe(sidecar_payload(rec, specs, "0" * 32, False), "wrong md5")
    assert r and "md5" in r, "a sidecar from another project was accepted: %r" % r
    W("RED md5: nine pages, right page map, project md5 0000... - refused: %s" % r)

    # ---- red 4: a --page1 stub presented as the sheet
    stub = sidecar_payload({str(specs[0]["no"]): [0.0, 0.0, 1.0, 1.0]}, specs,
                           file_md5(PROJECT), True)
    r = probe(stub, "partial")
    assert r and "PARTIAL" in r.upper(), "a partial-export stub was accepted as the sheet: %r" % r
    W("RED partial: a --page1 stub (nine-page header, one record, partial=true), offered as the whole "
      "sheet - refused: %s" % r)
    assert read_sidecar(os.path.join(tmp, "probe.json"), specs, "partial again",
                        allow_partial=True), \
        "the same stub must be readable when a partial export is what is expected"
    W("GREEN partial: the same stub is accepted by the partial path (only_pages=[1]), which is what "
      "--page1 writes to .partial.json and nothing else reads")

    txt = "\n".join(out)
    print(txt)
    path = os.path.join(ROOT, "gis", "proof", "sidecar_provenance_proof.txt")
    with open(path, "w") as fh:
        fh.write("Selftest of read_sidecar / sidecar_payload - regenerated by "
                 "gis/wp5_print.py --selftest-sidecar\n\n" + txt + "\n")
    print("SIDECAR SELFTEST OK (%d cases) -> %s" % (len(out), path))
    return 0


def assert_label_sidecars_agree(extents, labels, nos, tol_m=1.0):
    """Refuse to write a pair of sidecars that disagree about what was printed.

    `page_extents.json` says where the map was painted; `page_labels.json` says which labels landed
    in that window and is the input to the size gate, the containment gate and the roster check. The
    two are written from different places - the first from what `fit_raster` returned, the second
    from whatever the LAST render pass recorded - so a page that shipped on an earlier pass than it
    ended on (uncrowded-keep) used to publish two different geographies in the same breath.

    Measured, not theoretical: Batch 7 shipped Cumberland on pass 0 and published a label record
    from pass 1, 24 names with two pairs overlapping by 6.6 mm on a page that printed 23 names with
    nothing touching. Every gate that read that file was reading a page that does not exist.

    `nos` is the pages built by this export. `labels` is the module-level accumulator, which also
    holds earlier exports' pages in the same process - those are not this artifact's business."""
    for no in nos:
        rec = labels.get(no)
        ext = extents[str(no)]
        assert rec is not None, \
            "page %d painted a map but has no label record at all; the gates would read nothing and " \
            "call that clean" % no
        got = rec["extent"]
        bad = [i for i in range(4) if abs(got[i] - ext[i]) > tol_m]
        assert not bad, \
            "page %d ships at extent %s but its label record was written at %s - the two disagree by " \
            "%s m on axis/axes %s (x0,y0,x1,y1). A label sidecar from a rejected render pass means " \
            "every gate that reads it is measuring a page nobody printed: fit_raster must restore the " \
            "labels with the raster." % (no, [round(v) for v in ext], [round(v) for v in got],
                                         [round(abs(got[i] - ext[i])) for i in bad], bad)
    assert sorted(nos) == list(range(1, len(nos) + 1)), \
        "this export painted pages %s, which are not contiguous from 1; the sidecars are keyed by " \
        "page number and a gap re-assigns every page after it" % sorted(nos)
    print("label sidecar agrees with the painted extent on pages %s (within %.0f m)" %
          (nos, tol_m))


# ------------------------------------------------------------------ page composition
def _pt(px_scale=EXPORT_DPI):
    """points -> page pixels at export resolution."""
    return lambda pt: int(round(pt / 72.0 * px_scale))


def _load_font(path, pt, px_scale=EXPORT_DPI):
    assert os.path.exists(path), "font missing: %s" % path
    return ImageFont.truetype(path, int(round(pt / 72.0 * px_scale)))


def _wrap(text, font, max_px):
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if font.getlength(trial) <= max_px or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def class_key_rows(project, cut_layer):
    """The six positive graduated classes as [(hex, label), ...], read from the SHIPPED
    renderer; writes nothing. The zero class is deliberately absent - it paints nothing
    on the map (renderState False), so a swatch for it would be a lie about what the
    page shows. (The legend widget this replaced turned out to print hidden ranges.)"""
    assert isinstance(cut_layer.renderer(), QgsGraduatedSymbolRenderer), \
        "county cut must stay graduated"
    ranges = list(cut_layer.renderer().ranges())
    assert len(ranges) == 7 and sum(1 for rg in ranges if rg.renderState() is False) == 1, \
        "county cut renderer changed shape: %d ranges" % len(ranges)
    rows = []
    for rg in ranges:
        if rg.lowerValue() == 0 and rg.upperValue() == 0:
            continue
        col = rg.symbol().color()          # QgsFillSymbol.color() convenience getter
        assert col.isValid() and col.name().startswith("#"), "bad class colour %s" % rg.label()
        rows.append((col.name(), rg.label()))
    assert len(rows) == 6, "expected 6 positive classes, got %d" % len(rows)
    return rows


def members_table(county, csv_path=None):
    """The rows of the county page's table: [(map words, members, GEOID), ...], biggest first.

    The roster CSV is the source of the NUMBER (it is what the shading was built from, and what
    a reader can check); the WORDS come from the project's own label expression, so the table
    says "Carlisle Boro" exactly where the map says "Carlisle Boro" and a borough is never
    confused with the township of the same name. Tie-break is alphabetical, so the order is
    reproducible from the CSV alone."""
    rows = []
    with open(csv_path or COUNTS_CSV, newline="") as fh:
        for r in csv.DictReader(fh):
            if r["County"] != county:
                continue
            n = int(r["OpCount"] or 0)
            if n > 0:
                rows.append((r["MCD"].strip(), n, r["MCDGEOID"].strip()))
    rows.sort(key=lambda t: (-t[1], t[0]))
    # BRIEF 13 answer D (Rick): an empty roster is a FACT about a county, not a broken page, so this
    # no longer asserts. What still guards it is everything downstream: `check_table_matches_map`
    # refuses an empty table over a map that shades something (`selftest_empty_county` red case), and
    # `paint_members_table` prints `EMPTY_COUNTY_LINE` instead of a tally. No county of the eight is
    # empty today - Juniata is the thinnest at one township - so this branch ships unexercised by the
    # sheet and exercised only by the selftest.
    return rows


def map_words(project):
    """{GEOID: the words the map prints for that municipality}, evaluated with the NAME LAYER's own
    label expression - not a hand-written suffix rule.

    The table and the map must use the same words or "Carlisle" in the table could be the borough
    or the township (both exist, both have members). Evaluating `settings().fieldName` is the same
    code path `label_text` uses, so the two can never drift apart."""
    # LAYER_SPLIT_8: read the words from the layer that carries the labels (62); the table
    # and the map must evaluate the SAME expression, and 60 no longer has one.
    base = get(project, TOWNSHIP_NAMES)
    gi = base.fields().lookupField("GEOID")
    assert gi >= 0, "%s has no GEOID field" % TOWNSHIP_NAMES
    expr = QgsExpression(base.labeling().settings().fieldName)
    out = {}
    for f in base.getFeatures():
        ctx = QgsExpressionContext()
        ctx.setFeature(f)
        ctx.appendScope(QgsExpressionContextUtils.layerScope(base))
        out[str(f[gi]).strip()] = str(expr.evaluate(ctx) or f["NAME"])
    return out


def table_rows(project, county, csv_path=None):
    """The county page's table rows with the MAP's words: [(words, members, GEOID), ...]."""
    words = map_words(project)
    rows = []
    for name, n, geoid in members_table(county, csv_path):
        rows.append((words.get(geoid, name + " (?)"), n, geoid))
    return rows


def class_of_value(renderer, value):
    """(hex, label, painted) of the graduated class a value falls in, or None.

    Read off the SHIPPED renderer, including renderState: a class ticked off in the legend draws
    nothing, and a table row whose class is off would print a number the map does not shade."""
    hits = [rg for rg in renderer.ranges()
            if rg.lowerValue() <= value <= rg.upperValue()]
    if len(hits) != 1:
        return None
    rg = hits[0]
    return (rg.symbol().color().name(), rg.label(), rg.renderState() is not False)


def check_table_matches_map(project, county, rows, tag, csv_path=None):
    """Every number in the table must be the number the shading says, and every shaded township
    must be in the table. This is the whole point of the table: it is a second statement about the
    same data as the choropleth, and a reader who cannot trust one cannot trust the sheet.

    Four things are asserted, all by joining the roster CSV to the printed features on GEOID:
      * each row's count equals the OpCount the FEATURE carries (not the CSV's own total);
      * the value falls in exactly one graduated class and that class is painted (renderState);
      * the row's class colour is one of the six colours in the class key on the page;
      * no township with members is missing, and the rows sum to the county's feature total.
    Returns the county total. `csv_path` exists so the red selftest can point it at a scratch copy
    of the CSV with one number changed - the check must refuse to print that table."""
    cut = get(project, county)
    assert isinstance(cut.renderer(), QgsGraduatedSymbolRenderer), \
        "%s cut layer is not graduated; the table's class test has no meaning" % county
    key_hexes = {h for h, _l in class_key_rows(project, cut)}
    gi = cut.fields().lookupField("GEOID")
    assert gi >= 0, "%s has no GEOID field to join the roster table on" % county
    feat = {}
    for f in cut.getFeatures():
        feat[str(f[gi]).strip()] = int(f["OpCount"] or 0)
    problems = []
    for words, n, geoid in rows:
        if geoid not in feat:
            problems.append("%s (%s): in the table, not on this county's map" % (words, geoid))
            continue
        if feat[geoid] != n:
            problems.append("%s: table says %d, the map's feature says %d" % (words, n, feat[geoid]))
            continue
        cls = class_of_value(cut.renderer(), n)
        if cls is None:
            problems.append("%s: %d members fall in no single graduated class" % (words, n))
        elif not cls[2]:
            problems.append("%s: %d members, but class %s is switched off and paints nothing" %
                            (words, n, cls[1]))
        elif cls[0] not in key_hexes:
            problems.append("%s: class %s (%s) is not one of the six colours in the class key" %
                            (words, cls[1], cls[0]))
    # The other direction: the MAP says a township has members, the table does not print it. This
    # is the direction a stale CSV breaks in - a member joins, the roster extract is old, and the
    # shading darkens while the table stays silent.
    listed = {g for _w, _n, g in rows}
    absent = [g for g, n in feat.items() if n > 0 and g not in listed]
    if absent:
        # Words from the map, not the roster: the roster is precisely the artifact that failed here.
        words = map_words(project)
        named = [words.get(g, g) for g in sorted(absent)]
        problems.append("%d townships the map shades have no row in the table: %s" %
                        (len(named), named[:6]))
    total = sum(n for _w, n, _g in rows)
    feat_total = sum(feat.values())
    if total != feat_total:
        problems.append("the table sums to %d but the %s features carry %d" %
                        (total, county, feat_total))
    assert not problems, "%s: the members table does not match the map: %s" % (
        tag, "; ".join(problems[:8]))
    print("        table check %s: %d rows, %d members, every count matches the feature it is "
          "printed over and lands in a painted class" % (tag, len(rows), total))
    return total


def selftest_table(project):
    """The table check, green on the real roster and red on a scratch copy with one number changed.

    A check that has never refused anything is a check that has never run. The red case writes a
    copy of data/mcd_operator_counts.csv with one township's count raised by one (the way a stale
    extract, or a hand edit, would) and asserts the gate names that township; a second red case
    deletes a row and asserts the gate notices the missing township AND the wrong total.
    Writes gis/proof/table_gate_proof.txt."""
    out = []
    W = out.append
    tmp = tempfile.mkdtemp(prefix="table_red_")
    for county in COUNTIES_ALPHA:
        rows = table_rows(project, county)
        total = check_table_matches_map(project, county, rows, "green %s" % county)
        W("GREEN %s: %d rows, %d members - accepted. Rows: %s" %
          (county, len(rows), total, ", ".join("%s %d" % (w, n) for w, n, _g in rows[:4])))
    # red 1: Cumberland's biggest township gets one member it does not have
    base = [r for r in members_table("Cumberland")]
    with open(COUNTS_CSV, newline="") as fh:
        allrows = list(csv.DictReader(fh))
    fields = list(allrows[0].keys())
    words, n, geoid = base[0]
    bad = os.path.join(tmp, "counts_plus_one.csv")
    with open(bad, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in allrows:
            if r["MCDGEOID"] == geoid:
                r = dict(r, OpCount=str(int(r["OpCount"]) + 1))
            w.writerow(r)
    try:
        check_table_matches_map(project, "Cumberland", table_rows(project, "Cumberland", bad),
                                "red +1", csv_path=bad)
        raise AssertionError("the table check accepted a roster with one number inflated")
    except AssertionError as exc:
        assert "says" in str(exc), "the refusal did not name the mismatch: %s" % exc
        W("RED +1 (%s): refused - %s" % (words, str(exc).splitlines()[0]))
    # red 2: a township removed from the roster - the total and the row count both go wrong
    bad2 = os.path.join(tmp, "counts_missing.csv")
    with open(bad2, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in allrows:
            if r["MCDGEOID"] != geoid:
                w.writerow(r)
    try:
        check_table_matches_map(project, "Cumberland", table_rows(project, "Cumberland", bad2),
                                "red missing", csv_path=bad2)
        raise AssertionError("the table check accepted a roster missing %s" % words)
    except AssertionError as exc:
        assert "shades have no row" in str(exc) or "sums to" in str(exc), \
            "the refusal did not name the missing township: %s" % exc
        W("RED missing (%s): refused - %s" % (words, str(exc).splitlines()[0]))
    txt = "\n".join(out)
    print(txt)
    path = os.path.join(ROOT, "gis", "proof", "table_gate_proof.txt")
    with open(path, "w") as fh:
        fh.write("Selftest of check_table_matches_map - regenerated by "
                 "gis/wp5_print.py --selftest-table\n\n" + txt + "\n")
    print("TABLE GATE SELFTEST OK (%d cases) -> %s" % (len(out), path))
    return 0


# BRIEF 13 answer D (Rick, 2026-11-30): "Print the page. A county with no members is a fact worth
# showing, not a reason for the export to abort. Heading with the county name, the class key, and a
# line that reads 'No members yet in this county.' Nothing invented, nothing hidden."
# The words are his. The furniture is deliberately UNCHANGED - same heading, same rule, same class
# key - so an empty county page differs from a full one by the roster, not by the layout, and a reader
# comparing pages is not told the page is a different kind of thing.
EMPTY_COUNTY_LINE = "No members yet in this county."


def tally_text(total, n_rows):
    """The right-hand tally line, in honest English. Two of the eight counties have one and two
    townships, and '2 members in 1 townships' is the kind of error a reader remembers: the plural was
    hard-coded when every page printed here had eight rows or more."""
    if not n_rows:
        return EMPTY_COUNTY_LINE
    return "%d member%s in %d township%s" % (
        total, "" if total == 1 else "s", n_rows, "" if n_rows == 1 else "s")


def paint_members_table(d, dpi, rows, total, county):
    """Draw this county's roster into the furniture column and return what it measured.

    Split out of `draw_members_table` (which adds the log line) so the SAME code can be run on blank
    paper at the verifier's dpi to answer "how much ink should this page's roster put in that band?".
    A gate whose expectation is drawn by the drawing code cannot drift from what is printed; a gate
    with a flat floor refused two correct pages the moment the sheet grew to eight counties
    (`TABLE_MIN_INK`, brief 13).

    Two numbers decide the geometry and both are measured from this page's own roster rather than
    taken from a margin someone picked: `name_px`, the widest township name the county actually
    prints, and `num_px`, its widest count. The digits sit `TABLE_NAME_NUM_GAP_MM` past the longest
    name, so on every page a number follows the text it belongs to without touching it, and a narrow
    county (Adams, longest name 'Cumberland', 19.7 mm) keeps its numbers nearer the left instead of
    drifting out to a fixed column edge 4 in away. That drift is what made the first side-layout
    sheet read as four columns and run off the trim.

    Every row drawn has already been checked against the map by `check_table_matches_map` (called by
    `compose_page`, which draws nothing if it fails). Three things then guard the ink: the widest row
    must fit its column, the whole block must keep `TABLE_PAGE_EDGE_MM` of clear paper from the trim,
    and no row may run past the bottom of its band. A name clipped at a column edge would move the
    number beside it and put 19 members on the wrong township - the one error this table is not
    allowed to make - and a column that runs off the page is the error Rick found on paper."""
    if TABLE_LAYOUT == "side":
        gap_map = TABLE_RECT.x() - (MAP_FRAME.x() + MAP_FRAME.width())
        # (the assert below is what stopped the off-page spill Rick found on paper)
        assert gap_map >= MAP_TABLE_GAP_MM - 0.01, \
            ("the table column starts inside the map's clearance: %.2f mm between the map frame "
             "(ends %.2f mm) and the type (starts %.2f mm), needs %.1f mm") % (
                gap_map, MAP_FRAME.x() + MAP_FRAME.width(), TABLE_RECT.x(), MAP_TABLE_GAP_MM)
    else:
        assert TABLE_RECT.y() >= MAP_FRAME.y() + MAP_FRAME.height() + 1.0, \
            "the table band starts inside the map frame (%.2f mm)" % MAP_FRAME.y()
    x0, y0 = mm_pt(TABLE_RECT.x(), dpi), mm_pt(TABLE_RECT.y(), dpi)
    band_w = mm_pt(TABLE_RECT.width(), dpi)
    col_w = mm_pt(TABLE_COL_MM, dpi)
    gut = mm_pt(TABLE_COL_GUTTER_MM, dpi)
    gap_px = mm_pt(TABLE_NAME_NUM_GAP_MM, dpi)
    pad = mm_pt(0.20 * IN2MM, dpi)
    head = _load_font(FONT_BOLD, TABLE_HEAD_PT, dpi)
    body = _load_font(FONT_REG, TABLE_PT, dpi)
    title = "Members, highest first"
    right = tally_text(total, len(rows))
    # 1.0 mm, not the 0.20 in `pad` the band layout uses: the band layout has 312 mm to spend and
    # this column has 52, and a clearance of a fifth of an inch on a line that is 48.75 mm wide is a
    # rule about the padding, not about the type. The block-edge rule below still measures ink.
    clr = mm_pt(1.0, dpi)
    assert d.textlength(title, font=head) + clr <= band_w, \
        ("the table heading is %.2f mm and the furniture column is %.2f mm: %r") % (
            d.textlength(title, font=head) * 25.4 / dpi, TABLE_COL_MM, title)
    d.text((x0, y0), title, font=head, fill="#1a1a1a", anchor="lt")
    if TABLE_LAYOUT == "side":
        # A column this narrow holds the heading OR the tally on a line, not both, so the tally
        # drops under it in body type. The county name is not repeated here: the page title already
        # says which county it is, and 'Cumberland County: 146 members in 25 townships' is 82.81 mm
        # against a 52 mm column - that is the line that had to be cut, not the counts.
        assert d.textlength(right, font=body) + clr <= band_w, \
            ("the table tally line is %.2f mm and the furniture column is %.2f mm: %r") % (
                d.textlength(right, font=body) * 25.4 / dpi, TABLE_COL_MM, right)
        d.text((x0, y0 + int(head.size * 1.25)), right, font=body, fill="#444444", anchor="lt")
        rule_y = y0 + int(head.size * 1.30) + int(body.size * 1.25)
    else:
        assert d.textlength(title, font=head) + d.textlength(right, font=head) + pad <= band_w, \
            "the table heading line does not fit its band: %r + %r" % (title, right)
        d.text((x0 + band_w, y0), right, font=head, fill="#1a1a1a", anchor="rt")
        rule_y = y0 + int(head.size * 1.30)
    d.line(((x0, rule_y), (x0 + band_w, rule_y)), fill="#8a8a8a", width=2)
    if not rows:
        # BRIEF 13 answer D. Nothing to draw under the rule and nothing to measure: an empty county
        # prints its heading, its rule and `EMPTY_COUNTY_LINE`, then stops. The band gate's floor for
        # this page comes from the same call (see `table_band_expectation`), so "the roster is empty"
        # can never be confused with "the roster failed to print" - the two hold different ink by
        # construction, and the red case in `selftest_table_band` proves the difference is measurable.
        return dict(name_px=0.0, num_px=0.0, digits_at=0, block_px=col_w,
                    right_mm=(x0 + col_w) * 25.4 / dpi, bottom=rule_y, n_rows=0, n_cols=0)
    name_px = max(d.textlength(w, font=body) for w, _n, _g in rows)
    num_px = max(d.textlength(str(n), font=body) for _w, n, _g in rows)
    assert name_px + gap_px + num_px <= col_w, \
        ("%s: the widest row is %.2f mm of name + %.2f mm of gap + %.2f mm of number = %.2f mm, "
         "which does not fit a %.2f mm column - %d columns would need %.2f mm of the %.2f mm the "
         "page offers. Either the county roster outgrew the column or the gap did.") % (
            county, name_px * 25.4 / dpi, TABLE_NAME_NUM_GAP_MM, num_px * 25.4 / dpi,
            (name_px + gap_px + num_px) * 25.4 / dpi, TABLE_COL_MM, TABLE_COLS,
            TABLE_COLS * (name_px + gap_px + num_px) * 25.4 / dpi
            + (TABLE_COLS - 1) * TABLE_COL_GUTTER_MM, PAGE_W_MM)
    per_col = -(-len(rows) // TABLE_COLS)
    top = rule_y + int(round(body.size * 0.55))
    step = int(round(TABLE_ROW_STEP_MM / 25.4 * dpi))
    # The shared digits line, measured from a column's left edge. One value for the whole county,
    # so both columns' numbers line up with each other and with the longest name above them.
    digits_at = int(round(name_px)) + gap_px + int(round(num_px))
    block_px = TABLE_COLS * col_w + (TABLE_COLS - 1) * gut
    right_mm = (x0 + block_px) * 25.4 / dpi
    assert right_mm <= PAGE_W_MM - TABLE_PAGE_EDGE_MM, \
        ("the table block ends %.2f mm from the left trim on a %.2f mm page: %.2f mm of clear paper "
         "left, needs %.1f mm. %d columns of %.2f mm do not fit beside a %.2f mm map frame - say so "
         "and the map gives some back, or the type shrinks.") % (
            right_mm, PAGE_W_MM, PAGE_W_MM - right_mm, TABLE_PAGE_EDGE_MM, TABLE_COLS, TABLE_COL_MM,
            MAP_FRAME.width())
    widest = 0
    for i, (words, n, _g) in enumerate(rows):
        col, row = divmod(i, per_col)
        cx = x0 + col * (col_w + gut)
        cy = top + row * step
        w = d.textlength(words, font=body)
        widest = max(widest, int(w))
        d.text((cx, cy), words, font=body, fill="#1a1a1a", anchor="lt")
        d.text((cx + digits_at, cy), str(n), font=body, fill="#1a1a1a", anchor="rt")
        assert cx + digits_at <= x0 + block_px, \
            "table row %r: its number is drawn past the right edge of its column" % words
        assert cy + body.size <= mm_pt(TABLE_RECT.y() + TABLE_RECT.height(), dpi), \
            "table row %r ran past the bottom of its band" % words
    return dict(name_px=name_px, num_px=num_px, digits_at=digits_at, block_px=block_px,
                right_mm=right_mm, bottom=top + per_col * step, n_rows=len(rows),
                n_cols=TABLE_COLS)


def draw_members_table(d, project, spec, dpi, rows, total):
    """`paint_members_table` plus the log line the export prints. Returns the y of the last row's
    bottom so a caller knows where the block ended."""
    st = paint_members_table(d, dpi, rows, total, spec["cut"])
    print("        table %s: %d rows in %d columns, widest name %.2f mm, digits %.2f mm past it, "
          "block %.2f mm wide, %.2f mm clear paper to the right trim"
          % (spec["cut"], st["n_rows"], st["n_cols"], st["name_px"] * 25.4 / dpi,
             TABLE_NAME_NUM_GAP_MM, st["block_px"] * 25.4 / dpi, PAGE_W_MM - st["right_mm"]))
    return st["bottom"]


def selftest_empty_county(project, dpi=150):
    """A county with no members prints a page, and only a county with no members prints THAT page.

    Brief 13 answer D: "Print the page. A county with no members is a fact worth showing, not a
    reason for the export to abort. Heading with the county name, the class key, and a line that reads
    'No members yet in this county.' Nothing invented, nothing hidden."

    Three cases, because the risk is two-sided. It is bad if an empty county aborts the sheet; it is
    worse if a page prints 'no members' over a map that shades two, which is what a stale roster
    extract would do. So:
      GREEN  a scratch roster with Juniata zeroed -> no rows, the no-members line, a band the gate
             accepts on its OWN derived floor (which is where the flat 4000 px floor would have
             refused it: the empty band holds ~1072 px);
      RED a  the same empty table against the REAL Juniata features -> refused, naming both shaded
             townships and both totals;
      RED b  a county that HAS members asked to print the empty page -> refused by the roster itself.
    Writes gis/proof/empty_county_proof.txt."""
    out = []
    W = out.append
    tmp = tempfile.mkdtemp(prefix="empty_county_")
    with open(COUNTS_CSV, newline="") as fh:
        allrows = list(csv.DictReader(fh))
    fields = list(allrows[0].keys())
    zeroed = os.path.join(tmp, "counts_juniata_zero.csv")
    with open(zeroed, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in allrows:
            if r["County"] == "Juniata":
                r = dict(r, OpCount="0")
            w.writerow(r)

    # ---- green: the roster is empty, the page still composes
    rows = members_table("Juniata", zeroed)
    assert rows == [], "a zeroed roster still returned %d rows: %s" % (len(rows), rows[:3])
    line = tally_text(0, 0)
    assert line == EMPTY_COUNTY_LINE, "the empty tally line reads %r" % line
    pw, ph = int(round(PAGE_W_MM / 25.4 * dpi)), int(round(PAGE_H_MM / 25.4 * dpi))
    img = Image.new("RGB", (pw, ph), (255, 255, 255))
    st = paint_members_table(ImageDraw.Draw(img), dpi, rows, 0, "Juniata")
    band = table_band_stats(np.asarray(img).astype(int), dpi)
    expect = table_band_expectation(rows, 0, dpi)
    assert_table_band(band, dict(no=6, cut="Juniata"), expect)
    W("GREEN empty Juniata: roster 0 rows, tally line %r, band %d px against a derived floor of %d "
      "px (the flat 4000 px floor this replaced would have refused it) - page composes, gate accepts, "
      "nothing under the rule because there is nothing to print"
      % (line, band["dark"], expect["floor"]))
    # The heading and the class key are untouched by the empty case: the heading is drawn before the
    # rows are looked at, and the class key comes from the renderer, not the roster - so an empty
    # county page still shows the same six classes the map could have shaded.
    assert st["n_rows"] == 0 and st["bottom"] > 0, "the empty block did not stop at its rule"

    # ---- red a: an empty table over a map that shades something. The roster says nothing; the
    # features say two members in Delaware Township. That is a lie about the same page.
    try:
        check_table_matches_map(project, "Juniata", [], "red empty-over-shaded", csv_path=zeroed)
        raise AssertionError("an empty table was accepted over a county the map shades")
    except AssertionError as exc:
        assert "shades have no row" in str(exc) or "sums to" in str(exc), \
            "the refusal did not name the shaded townships: %s" % exc
        W("RED empty-over-shaded: refused - %s" % str(exc).splitlines()[0])

    # ---- red b: a county that has members must never fall into the empty branch by accident (a
    # mis-keyed County value in the CSV would look empty, and the page would print 'no members').
    real = members_table("Juniata")
    assert len(real) == 1 and real[0][1] == 2, \
        "Juniata's shipped roster is not the one the selftest assumes: %s" % real
    assert tally_text(sum(n for _w, n, _g in real), len(real)) == "2 members in 1 township", \
        "the plural rule is wrong: %r" % tally_text(sum(n for _w, n, _g in real), len(real))
    W("RED county-with-members-as-empty: Juniata's shipped roster is %d row(s), %d member(s), tally "
      "%r - the empty branch needs 0 rows, so a mis-keyed county cannot borrow the line" % (
          len(real), real[0][1], tally_text(sum(n for _w, n, _g in real), len(real))))

    txt = "\n".join(out)
    print(txt)
    path = os.path.join(ROOT, "gis", "proof", "empty_county_proof.txt")
    with open(path, "w") as fh:
        fh.write("Selftest of the zero-member county page - regenerated by "
                 "gis/wp5_print.py --selftest-empty-county\n\n" + txt + "\n")
    print("EMPTY COUNTY SELFTEST OK (%d cases) -> %s" % (len(out), path))
    return 0


def mm_pt(v, dpi):
    return int(round(v / 25.4 * dpi))


def compose_page(project, spec, map_img, dpi=EXPORT_DPI, date_str=None):
    """One full page: white 17x11 in canvas, map raster pasted into the frame, then the
    text the page needs, drawn with DejaVu at print resolution. Rect constants are mm
    (layout-era geometry, unchanged); text sizes are the brief's points."""
    assert dpi == EXPORT_DPI, "composition geometry assumes %d dpi, got %d" % (EXPORT_DPI, dpi)
    pw = int(round(PAGE_W_MM / 25.4 * dpi))
    ph = int(round(PAGE_H_MM / 25.4 * dpi))
    page = Image.new("RGB", (pw, ph), (255, 255, 255))
    fx, fy, fw, fh = frame_px(spec, dpi)
    assert map_img.size == (fw, fh), \
        "map raster %s does not fill the frame %s" % (map_img.size, (fw, fh))
    page.paste(map_img, (fx, fy))
    d = ImageDraw.Draw(page)

    def mm2px(v):
        return int(round(v / 25.4 * dpi))

    title = _load_font(FONT_BOLD, 22, dpi)
    d.text((mm2px(TITLE_RECT.x()), mm2px(TITLE_RECT.y())), spec["title"],
           font=title, fill="#1a1a1a", anchor="lt")
    if spec["subtitle"]:
        sub = _load_font(FONT_REG, 13, dpi)
        d.text((mm2px(SUBTITLE_RECT.x()), mm2px(SUBTITLE_RECT.y())), spec["subtitle"],
               font=sub, fill="#333333", anchor="lt")
    foot = _load_font(FONT_REG, FOOTER_PT, dpi)
    footer = FOOTER_TEXT % (date_str or datetime.date.today().isoformat(),
                            os.path.basename(PROJECT))
    assert d.textlength(footer, font=foot) <= mm2px(FOOTER_RECT.width()), \
        "the footer at %.1f pt is %d px wide and its band is %d px" % (
            FOOTER_PT, d.textlength(footer, font=foot), mm2px(FOOTER_RECT.width()))
    # centred on the page: the layout-era lesson is that 'centred' is COMPUTED, and
    # with PIL it is one anchor string - 'mm' measures from the glyph em box.
    d.text((pw // 2, mm2px(FOOTER_RECT.y() + FOOTER_RECT.height() / 2.0)), footer,
           font=foot, fill="#666666", anchor="mm")
    if spec["keybox"]:
        kb = _load_font(FONT_REG, KEYBOX_PT, dpi)
        lines = keybox_lines(kb, mm2px(KEYBOX_RECT.width()))
        step = int(kb.size * 1.35)
        for i, ln in enumerate(lines):
            d.text((mm2px(KEYBOX_RECT.x()), mm2px(KEYBOX_RECT.y()) + i * step), ln,
                   font=kb, fill="#444444", anchor="lt")
        assert len(lines) <= int(mm2px(KEYBOX_RECT.height()) * 2 / step) + 1, \
            "keybox text overflowed its band into the map frame"
    if spec["legend"]:
        rows = class_key_rows(project, get(project, spec["cut"]))
        head = _load_font(FONT_BOLD, 10, dpi)
        lab = _load_font(FONT_REG, 10, dpi)
        x0 = mm2px(LEGEND_RECT.x())
        y = mm2px(LEGEND_RECT.y())
        # LAYER_SPLIT_7 added the width assert: with one roster column the furniture column is 52 mm
        # wide instead of 105 mm, and a class-key row that overflowed it would print over the map's
        # right margin - the same off-block ink the members table is guarded against below.
        klw = mm2px(LEGEND_RECT.width()) - mm2px(1.0)   # same 1.0 mm clearance the table heading gets
        assert d.textlength("Operators per township", font=head) <= klw, \
            "the class key heading is %.1f mm and its column is %.1f mm" % (
                d.textlength("Operators per township", font=head) * 25.4 / dpi, LEGEND_RECT.width())
        d.text((x0, y), "Operators per township", font=head, fill="#1a1a1a", anchor="lt")
        y += int(head.size * 1.8)
        sw = int(0.30 * dpi)                       # swatch block, inches of colour ink
        step = int(lab.size * 1.9)
        for hexcol, label in rows:
            d.rectangle((x0, y, x0 + sw, y + int(0.75 * lab.size / 1.2)), fill=hexcol,
                        outline="#333333", width=2)
            assert sw + int(0.12 * dpi) + d.textlength(label, font=lab) <= klw, \
                ("class key row %r is %.1f mm wide from the swatch, which does not fit the %.1f mm "
                 "furniture column") % (label, (sw + int(0.12 * dpi) + d.textlength(label, font=lab))
                                        * 25.4 / dpi, LEGEND_RECT.width())
            d.text((x0 + sw + int(0.12 * dpi), y + int(0.75 * lab.size / 2.4)), label,
                   font=lab, fill="#1a1a1a", anchor="lm")
            y += step
        assert y - mm2px(LEGEND_RECT.y()) <= mm2px(LEGEND_RECT.height()), \
            "class key overflowed LEGEND_RECT"
    if spec["cut"]:
        # Composition is the shipping path, so this is where the table's promise is enforced: the
        # words come from the map's own label expression and the numbers are refused before they
        # are drawn unless they match the features the page shades.
        rows = table_rows(project, spec["cut"])
        total = check_table_matches_map(project, spec["cut"], rows, "page %d" % spec["no"])
        draw_members_table(d, project, spec, dpi, rows, total)
    return page


# ------------------------------------------------------------------------ gate notes
# Two defects Rick found by eye on 2026-11-28, converted into pixel measurements so
# neither can come back on a later build:
#   "the top of each map is being cut off, probably due to adding the title"
#   "the county specific maps are also supposed to include the township border lines"


def _hex(rgb):
    """'#rrggbb' or 'r,g,b[,a]' - QGIS hands back both spellings depending on which API
    you asked."""
    if isinstance(rgb, (tuple, list)):
        return list(rgb)[:3]
    rgb = rgb.strip()
    if "," in rgb:
        return [int(v) for v in rgb.split(",")][:3]
    rgb = rgb.lstrip("#")
    return [int(rgb[i:i + 2], 16) for i in (0, 2, 4)]


def _stroke_rgb(layer):
    """The outline colour a fill symbol layer actually draws with. strokeStyle() is the
    pen STYLE (solid/dash), not the colour - calling .name() on it is an AttributeError,
    which is how this was first found."""
    sl = layer.renderer().symbol().symbolLayer(0)
    for attr in ("strokeColor", "outlineColor"):
        fn = getattr(sl, attr, None)
        if callable(fn):
            v = fn()
            if hasattr(v, "name"):
                return v.name()
    pr = sl.properties()
    for k in ("outline_color", "color"):
        if k in pr:
            return pr[k]
    raise AssertionError("%s: no outline colour found on %s" % (layer.name(), sl.layerType()))


def _near(arr, rgb, tol):
    """Pixels within `tol` of rgb on EVERY channel - the symmetric box, not a redness
    test. A colour-specific test silently reports nothing when the colour changes."""
    want = np.array(_hex(rgb) if isinstance(rgb, str) else rgb)
    return (np.abs(arr - want).max(axis=-1) <= tol)


# BRIEF 13, gate audit item 2. The floor used to be flat: TABLE_MIN_INK = 4000 dark px, which was
# never chosen against a roster - it was chosen against Cumberland, the one county of the four that
# had a long list. Measured on the shipped sheet (print/scratch/ac13_measure.py, band as printed at
# 150 dpi vs a synthesis drawn with these same fonts and geometry):
#     Cumberland  25 rows   printed 15542   synthesised 15049
#     York        14 rows   printed  9112
#     Perry       11 rows   printed  6116
#     Adams        8 rows   printed  4629   synthesised  4838   (floor 4000, 116 px of headroom)
# Extrapolating that line, a ONE-row roster draws about 2464 px and a two-row roster about 2700 px,
# so on the day the sheet grew to eight counties the flat floor would have refused Juniata (1 row,
# 2 members) and Lancaster (2 rows, 2 members) as "the table did not print". A correct page refused
# is not a safe gate; it is a gate that will be lowered the next time someone is in a hurry.
#
# So the floor is now derived from the page's own roster: `table_band_expectation` runs the drawing
# code itself on blank paper and keeps 45 % of the result, with an absolute base for the furniture
# every county page carries, so it means "something was drawn in the band at all". It has to sit
# BELOW a correct empty-county page: the no-members page draws heading + line + rule and nothing else,
# measured 2146 px (`selftest_empty_county`), and a floor above that would refuse the very page brief
# 13 answer D asked for. It
# still refuses a blank band (0 px) and a band whose type failed to load. The 45 % is not precision, it
# is the distance to the nearest thing that could fool it: half the expected ink is still a table, and
# a page that claims Perry's 11 rows while carrying Juniata's 1 measures 2430 px against an expectation
# of 6208 - 39 %, refused (`selftest_table_band` red case 2).
TABLE_MIN_INK_BASE = 1100
TABLE_MIN_INK_FRACTION = 0.45
TABLE_MIN_RUNS = 2 * TABLE_COLS   # horizontal ink runs across the band: each column contributes a
                                  # name group AND a number group, so a one-column list must still
                                  # show two, and the old three-column band showed six.


def table_band_stats(arr, dpi):
    """Ink statistics for the members-table band of one page, in page pixels."""
    x0, y0, x1, y1 = [int(round(v)) for v in _frame_box(TABLE_RECT, dpi)]
    band = arr[y0:y1, x0:x1]
    lum = band.mean(axis=2)
    dark = lum < 120
    # "runs" = how many separate vertical strips of ink the band holds. Three columns of
    # name+number is at least six; a 1-2 px strip is antialiased debris and does not count.
    colink = (dark.sum(axis=0) > 0).astype(int)
    edges = np.diff(np.concatenate(([0], colink, [0])))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    runs = int(sum(1 for a, b in zip(starts, ends) if b - a >= 3))
    # How far the type actually got, and whether anything printed beyond the block towards the trim.
    # `spill` starts two pixels past the block edge so the last pixel of the rule line - which is
    # drawn to the block edge inclusive - does not read as a spill; the page-edge assert below is the
    # gate with teeth.
    pw = arr.shape[1]
    cut = min(x1 + 2, pw)
    spill = int((arr[y0:y1, cut:pw].mean(axis=2) < 120).sum()) if cut < pw else 0
    cols = np.flatnonzero(colink)
    right_mm = (x0 + int(cols.max()) + 1) * 25.4 / dpi if len(cols) else 0.0
    return dict(dark=int(dark.sum()), runs=runs, band=(x0, y0, x1, y1), spill=spill,
                right_mm=right_mm, page_right=pw * 25.4 / dpi)


def table_band_expectation(rows, total, dpi):
    """How much ink this roster should put in the band, drawn by the code that draws it.

    Blank paper, real geometry, real fonts, the page's own rows - nothing else. Returns the same
    stats dict `table_band_stats` gives, plus the derived `floor`. Doing it this way (rather than a
    constant) is what lets a 1-row county page and a 25-row county page both be gated: the question
    was never 'is 4000 px a lot of ink?', it was 'is the ink this page promised there?'."""
    pw, ph = int(round(PAGE_W_MM / 25.4 * dpi)), int(round(PAGE_H_MM / 25.4 * dpi))
    img = Image.new("RGB", (pw, ph), (255, 255, 255))
    paint_members_table(ImageDraw.Draw(img), dpi, rows, total, "expectation")
    st = table_band_stats(np.asarray(img).astype(int), dpi)
    st["floor"] = max(TABLE_MIN_INK_BASE, int(TABLE_MIN_INK_FRACTION * st["dark"]))
    return st


def assert_table_band(st, spec, expect=None):
    """The band must be full of type and contain nothing else. Called from --verify-pdf, so the
    claim 'the county page lists its townships' is a measurement of the printed sheet.

    `expect` comes from `table_band_expectation` for this page's roster. Without it the gate falls
    back to the furniture floor, which is what the blank-band red case needs."""
    floor = TABLE_MIN_INK_BASE if expect is None else expect["floor"]
    why = ("this page's roster synthesises %d dark px, so the floor is %d"
           % (expect["dark"], floor)) if expect else "no roster given, furniture floor only"
    assert st["dark"] >= floor, \
        "page %d: the members-table band has %d dark px, need %d (%s) - the table did not print" % (
            spec["no"], st["dark"], floor, why)
    assert st["runs"] >= TABLE_MIN_RUNS, \
        "page %d: the table band has only %d ink runs across it, need %d - that is not %d columns "\
        "of type (%s)" % (spec["no"], st["runs"], TABLE_MIN_RUNS, TABLE_COLS, st["band"])
    # Spilling off the page is a failure, not a note. The first side-layout sheet did exactly this -
    # the second column started at 16.4 in on a 17 in sheet and Rick read the names being cut in half
    # - so the paper is measured, not the plan: nothing dark beyond the block, and the last glyph
    # still keeps TABLE_PAGE_EDGE_MM of clear paper from the trim.
    assert st["spill"] == 0, \
        ("page %d: %d dark pixels print beyond the right edge of the members-table block, all the way "
         "to the trim - the table is wider than the paper (%s)") % (
            spec["no"], st["spill"], st["band"])
    assert st["right_mm"] <= st["page_right"] - TABLE_PAGE_EDGE_MM, \
        ("page %d: the last glyph of the table is at %.2f mm on a %.2f mm page - %.2f mm of clear "
         "paper to the trim, needs %.1f mm. Read the column widths back: %d columns of %.2f mm with "
         "%.2f mm of gutter.") % (spec["no"], st["right_mm"], st["page_right"],
                                  st["page_right"] - st["right_mm"], TABLE_PAGE_EDGE_MM,
                                  TABLE_COLS, TABLE_COL_MM, TABLE_COL_GUTTER_MM)


def selftest_table_band(dpi=150):
    """The band gate on pages it must accept and pages it must refuse, all four drawn from the real
    roster CSV (no project, no QGIS, no network) so this runs before the project is even read.

    The green cases are the two ends of the real roster: Juniata, one township and two members, and
    Cumberland, twenty-five townships and a hundred and forty-six. Both must pass on a floor derived
    from their own page, because the flat 4000 px floor this replaced accepted Cumberland and refused
    Juniata (brief 13 item 2).

    The red cases are the three ways a band can lie:
      1. nothing in it - the page failed to compose;
      2. the wrong amount in it - a page whose plan says eleven townships and whose paper carries
         one. This is the failure a flat floor cannot see at all, and the case Rick asked for;
      3. type pushed off the sheet - what the first side-layout draft actually did, and what Rick
         found on paper."""
    out = []
    W = out.append
    pw, ph = int(round(PAGE_W_MM / 25.4 * dpi)), int(round(PAGE_H_MM / 25.4 * dpi))

    def page_with(rows):
        img = Image.new("RGB", (pw, ph), (255, 255, 255))
        paint_members_table(ImageDraw.Draw(img), dpi, rows, sum(n for _w, n, _g in rows), "selftest")
        return table_band_stats(np.asarray(img).astype(int), dpi)

    # ---- green: the thinnest and the fullest real county rosters, each on its own derived floor
    greens = {}
    for county in ("Juniata", "Cumberland"):
        rows = members_table(county)
        expect = table_band_expectation(rows, sum(n for _w, n, _g in rows), dpi)
        st = page_with(rows)
        assert_table_band(st, dict(no=2, cut=county), expect)
        greens[county] = st
        W("GREEN %s: %d rows -> printed band %d px, %d runs; roster synthesises %d px, floor %d "
          "- accepted with %.2fx headroom" % (county, len(rows), st["dark"], st["runs"],
                                              expect["dark"], expect["floor"],
                                              st["dark"] / max(expect["floor"], 1)))

    # ---- red 1: a blank band, which is what a page that failed to compose looks like
    st_blank = table_band_stats(np.asarray(Image.new("RGB", (pw, ph), (255, 255, 255))).astype(int),
                                dpi)
    expect_perry = table_band_expectation(members_table("Perry"), 19, dpi)
    try:
        assert_table_band(st_blank, dict(no=99, cut="Blank"), expect_perry)
        raise AssertionError("the band gate accepted a page with no table in it")
    except AssertionError as exc:
        assert "did not print" in str(exc) or "ink runs" in str(exc), \
            "the refusal was not the band gate speaking: %s" % exc
        W("RED blank: %d px on a page whose Perry roster expects %d px (floor %d) - refused: %s"
          % (st_blank["dark"], expect_perry["dark"], expect_perry["floor"],
             str(exc).splitlines()[0]))

    # ---- red 2: the page claims eleven townships and carries one. The old flat floor could not have
    # judged this page at all: 2430 px is below 4000 so it would have been refused, but refused with
    # the same message a CORRECT Juniata page gets, which is the actual defect - the flat floor could
    # not tell "sparse county, correct sheet" from "list failed to print". This floor can: the same
    # 2430 px is accepted on a page whose roster claims one row and refused on a page claiming eleven.
    claim = members_table("Perry")          # 11 rows, 19 members
    carry = members_table("Juniata")        # 1 row, 2 members
    expect11 = table_band_expectation(claim, 19, dpi)
    st1 = page_with(carry)
    try:
        assert_table_band(st1, dict(no=97, cut="Perry"), expect11)
        raise AssertionError("the band gate accepted a page claiming %d rows with %d rows on it"
                             % (len(claim), len(carry)))
    except AssertionError as exc:
        assert "did not print" in str(exc), "the refusal was not the ink floor: %s" % exc
        W("RED short page: claims %d rows (%s), paper carries %d rows = %d px, floor %d "
          "(%.0f%% of expected) - refused: %s"
          % (len(claim), expect11["dark"], len(carry), st1["dark"], expect11["floor"],
             100.0 * st1["dark"] / expect11["dark"], str(exc).splitlines()[0]))

    # ---- red 3: real glyphs where the first side-layout draft put them, past the trim
    off = Image.new("RGB", (pw, ph), (255, 255, 255))
    d2 = ImageDraw.Draw(off)
    paint_members_table(d2, dpi, members_table("Cumberland"), 146, "Cumberland")
    x0, y0, x1, y1 = [int(round(v)) for v in _frame_box(TABLE_RECT, dpi)]
    body = _load_font(FONT_REG, TABLE_PT, dpi)
    step = int(TABLE_ROW_STEP_MM / 25.4 * dpi)
    for i in range(6):
        d2.text((x0 + TABLE_COLS * mm_pt(TABLE_COL_MM, dpi)
                 + (TABLE_COLS - 1) * mm_pt(TABLE_COL_GUTTER_MM, dpi) + mm_pt(2.0, dpi),
                 y0 + int(0.30 * dpi) + i * step), "Off The Page %d" % i, font=body, fill="#1a1a1a",
                anchor="lt")
    st_off = table_band_stats(np.asarray(off).astype(int), dpi)
    try:
        assert_table_band(st_off, dict(no=98, cut="Cumberland"),
                          table_band_expectation(members_table("Cumberland"), 146, dpi))
        raise AssertionError("the page-edge gate accepted type that runs off the sheet")
    except AssertionError as exc:
        assert "trim" in str(exc) or "beyond the right edge" in str(exc), \
            "the refusal was not the page-edge gate speaking: %s" % exc
        W("RED off-page: last glyph %.2f mm on a %.2f mm page - refused: %s"
          % (st_off["right_mm"], st_off["page_right"], str(exc).splitlines()[0]))

    txt = "\n".join(out)
    print(txt)
    path = os.path.join(ROOT, "gis", "proof", "table_band_proof.txt")
    with open(path, "w") as fh:
        fh.write("Selftest of assert_table_band / table_band_expectation - regenerated by "
                 "gis/wp5_print.py --selftest-table-band\n\n" + txt + "\n")
    print("TABLE BAND SELFTEST OK (%d cases) -> %s" % (len(out), path))
    return 0


def _frame_box(frame, dpi):
    """(x0, y0, x1, y1) of a layout rect, in preview pixels."""
    s = dpi / 25.4
    return (frame.x() * s, frame.y() * s, (frame.x() + frame.width()) * s,
            (frame.y() + frame.height()) * s)


def _county_rings_px(project, county, ext, box, dpi):
    """The county polygon's rings, mapped into preview pixels by the same affine the map
    renderer uses. Returns (exterior, [holes]) as lists of (x, y) tuples."""
    c = get(project, COUNTY_LINES)
    feat = [f for f in c.getFeatures() if f["NAME"] == county]
    assert len(feat) == 1, "%s: %d county polygons" % (county, len(feat))
    g = QgsGeometry(feat[0].geometry())
    # QgsWkbTypes.Polygon, NOT QgsWkbTypes.PolygonType.Polygon: this binding has no
    # PolygonType member (AttributeError measured 2026-11-28 on the branch-B path - the
    # layout-era file carried that typo from a docstring; the check never ran there).
    assert int(g.type()) == int(Qgis.GeometryType.Polygon), \
        "%s is not polygonal (%s)" % (county, QgsWkbTypes.displayString(int(g.wkbType())))
    poly = shapely_transform(lambda x, y: Transformer.from_crs("EPSG:4269", "EPSG:3857",
                                                               always_xy=True).transform(x, y),
                             shapely_wkt.loads(g.asWkt()))
    # Cumberland IS A MULTIPOLYGON (measured: the TIGER feature comes back as several parts)\n    # - cause not chased, and it does not matter for a pixel mask. The layout-era 'one ring set only' assert would have died here too
    # if that code path had ever run. Rasterizing every part is the only honest option:
    # all rings go into the same PIL draw, outers fill, interiors punch, so a hole in one
    # part cannot punch a different part unless it genuinely sits inside it.
    parts = list(poly.geoms) if poly.geom_type == "MultiPolygon" else [poly]
    x0, y0, x1, y1 = box

    def ring(coords):
        return [((px - ext.xMinimum()) / ext.width() * (x1 - x0) + x0,
                 (ext.yMaximum() - py) / ext.height() * (y1 - y0) + y0) for px, py in coords]

    outers = [ring(p.exterior.coords) for p in parts]
    holes = [ring(h.coords) for p in parts for h in p.interiors]
    if len(parts) > 1:
        print("        note: %s is a MultiPolygon of %d parts" % (county, len(parts)))
    return outers, holes


def edge_gaps_mm(ink, h, w, dpi):
    """(top, bottom, left, right) distance in millimetres from the outermost ink pixel to
    the corresponding edge of the measured box."""
    ys, xs = np.nonzero(ink)
    assert len(ys) > 200, "only %d ink pixels in the frame - nothing to measure" % len(ys)
    mpp = 25.4 / dpi
    return (ys.min() * mpp, (h - 1 - ys.max()) * mpp, xs.min() * mpp, (w - 1 - xs.max()) * mpp)


def assert_margins(gaps, page_no):
    for gap, side in zip(gaps, ("top", "bottom", "left", "right")):
        assert gap >= MIN_EDGE_MM, \
            "page %d: geography ink is %.2f mm from the %s edge of the map frame " \
            "(needs %.1f mm) - the map reads as cut off" % (page_no, gap, side, MIN_EDGE_MM)


# A 2.6 mm marker is 15 px across at the 150 dpi this verifier rasterises at, so 30 px of
# connected area sits comfortably under a real marker and comfortably over a letter's stem.
DOT_MIN_AREA_PX = 30


# A marker is a filled disk, and a disk fills about three quarters of its own bounding box. A seam
# of antialiased pixels does not: it fills about a tenth. Area alone cannot separate them, because
# a seam is long - on the 2026-11-30 trial sheet the county-page marker-absence gate reported one
# "operator dot" on Cumberland that was 32 pixels of seam in a 14 x 25 px box, along a boundary
# inside the 6-10 class fill, where antialiasing plus the JPEG round trip (PIL writes the page
# raster as JPEG) drags blue down and pulls the chroma angle inside the marker band. Colour says
# "violet-ish"; only shape says "dot".
DOT_MIN_SOLIDITY = 0.55


# BRIEF 13, gate audit: the shading-presence test used to be a red-family rule,
#     pinkish = (r - g > 18) & (r - b > 8)
# which is not "is there choropleth ink", it is "is the choropleth ink RED". The class ramp
# is not red: the shipped renderer's six painted colours are #fbf66d (1), #ffbcb8 (2),
# #ff85be (3-5), #8e79f6 (6-10), #b05506 (11-20), #005284 (21+). Of those six the red rule
# can see class 2 and class 11-20 only. The four old county pages each happened to contain
# a pink-class township, so the gate looked fine for a month of shipping. Lancaster breaks it
# cleanly: its two members sit in class 1 (one operator each), so a CORRECTLY painted page
# was refused as "county page 7 shows only 0 px of shading" while carrying 42,929 px of
# yellow fill. Measured on the shipped nine-page sheet (print/scratch/ac13_ink_audit.py):
#     class 1 #fbf66d  r-g   5   r-b 142   invisible to the old rule
#     class 2 #ffbcb8  r-g  67   r-b  71   visible
#     class 3-5 #ff85be r-g 122  r-b  65   visible
#     class 6-10 #8e79f6 r-g 21  r-b -104  invisible (and it is BLUE-dominant, never will be)
#     class 11-20 #b05506 r-g 91 r-b 170   visible
#     class 21+ #005284  r-g -82 r-b -132  invisible
# and in the other direction the old rule fired on page 1's 250 operator dots, which are the
# same violet as class 6-10: page 1 measured 49,883 px of "shading" that was markers, and only
# passed its "no shading" assert because the rule could not see the colour it was checking.
# class_ink / class_regions are the colour-honest version. A printed fill is a GROUND grey plus
# a transparent class colour, so what identifies the class is the DIRECTION the pixel is pushed
# away from grey, not its distance to the pure hex: #fbf66d printed over this basemap measures
# #faf69d. cos >= 0.90 with a magnitude floor of 18 separates fill from antialiased grey type
# (grey type has magnitude near zero, so its direction is noise). The thresholds were set by
# measuring all nine pages, not tuned to pass, and selftest_class_ink paints each of the six
# classes over real basemap ground and requires all six to be counted - the red case is the old
# red-family rule run over the same swatches, which sees two of six.
# A shaded township is a REGION; a marker, a letter edge and a tile seam are not. The floor is
# set between the two populations measured on the shipped nine-page sheet, not guessed: the
# largest class-coloured blob on the OVERVIEW page - where there is no choropleth layer at all,
# and everything that matches is an operator dot or a chain of dots - is 4,753 px, and the
# smallest shaded township on a county page (Juniata's Delaware, the one row on that sheet) is
# 31,761 px. 12,000 px sits between them with 2.5x of room on both sides. It is a shape floor,
# not a threshold on how much a page should be shaded; that number is shading_expectation.
SHADING_REGION_MIN_PX = 12000


def class_hexes(project, cut_layer):
    """The six painted class colours as (label, (r, g, b)), read from the shipped renderer."""
    out = []
    for hx, label in class_key_rows(project, cut_layer):
        r, g, b = _hex(hx)
        out.append((label, np.array([r, g, b], float)))
    assert len(out) == 6, "expected six painted classes, got %d" % len(out)
    return out


def _class_dirs(class_hexes):
    """Unit vectors: the way each class pushes a pixel away from its own grey."""
    dirs = []
    for label, rgb in class_hexes:
        d = rgb - rgb.mean()
        n = float(np.linalg.norm(d))
        assert n > 1e-6, "class %s is grey and cannot be recognised" % label
        dirs.append((label, d / n))
    return dirs


def class_ink(inner, class_hexes, cos_min=0.90, mag_min=18.0):
    """Boolean mask of pixels whose colour is pushed away from grey in one of the six class
    directions. Independent of the ground the fill was painted over."""
    dev = inner - inner.mean(axis=2, keepdims=True)
    mag = np.linalg.norm(dev, axis=2)
    hit = np.zeros(mag.shape, bool)
    for _, d in _class_dirs(class_hexes):
        cos = (dev * d).sum(axis=2) / np.maximum(mag, 1e-9)
        hit |= (cos >= cos_min) & (mag >= mag_min)
    return hit


def class_regions(inner, class_hexes, min_area=SHADING_REGION_MIN_PX):
    """The class ink that lies in a region, not in a mark. Township fills are regions; operator
    dots, letter edges and tile seams are not. This is what lets the SAME predicate answer 'is
    the choropleth on the county page' and 'is the choropleth NOT on page 1'."""
    return SIZE.blobs(class_ink(inner, class_hexes), min_area=min_area)


def marker_blobs(arr, min_area=DOT_MIN_AREA_PX):
    """Violet ink that is shaped like a printed marker. The county pages must show none of these.

    Page 1's PRESENCE check deliberately keeps using the raw `SIZE.blobs`: 250 markers at 3.6 mm
    overlap into chains that are not disk-shaped, and a presence gate may be blunt in a way an
    absence gate may not."""
    out = []
    for b in SIZE.blobs(SIZE.dot_mask(arr), min_area=min_area):
        y0, y1, x0, x1 = b["bbox"]
        if b["area"] >= DOT_MIN_SOLIDITY * (y1 - y0 + 1) * (x1 - x0 + 1):
            out.append(b)
    return out


def selftest_marker_shape():
    """The shape filter, in both directions, from the measured failure.

    Seam control: the pixel values recorded off the Cumberland trial page where the gate cried wolf
    (a trail of ~(140, 118, 178) along a boundary in the violet class fill). Must trip the raw
    colour mask - or the control tests nothing - and must NOT be read as a marker.
    Marker control: a shipped 3.6 mm marker at the 150 dpi this verifier rasterises at, 21 px, must
    still be read as a marker by the shape filter. Without that second half the filter could reach
    zero by being blind, which is the failure this project has already paid for once."""
    im = Image.new("RGB", (120, 70), (142, 121, 246))          # the 6-10 class fill
    d = ImageDraw.Draw(im)
    for i, col in enumerate([(141, 119, 169), (140, 117, 187), (151, 133, 205), (135, 117, 181)]):
        d.line((8 + 6 * i, 62, 112, 8 + 6 * i), fill=col, width=1)
    seam = np.asarray(im).astype(int)
    raw = SIZE.blobs(SIZE.dot_mask(seam), min_area=DOT_MIN_AREA_PX)
    assert raw, "the antialiased-seam control tripped no colour mask at all, so it proves nothing " \
                "- re-measure the offending pixels off a county page and rebuild it"
    lost = marker_blobs(seam)
    assert not lost, "the shape filter read %d markers in a seam whose colours came off a real " \
                     "county page (areas %s)" % (len(lost), [b["area"] for b in lost])

    dot = Image.new("RGB", (60, 60), (0xF2, 0xF2, 0xF2))
    px = int(round(3.6 / 25.4 * 150))                          # 3.6 mm marker at 150 dpi = 21 px
    ImageDraw.Draw(dot).ellipse((20, 20, 20 + px, 20 + px), fill=(75, 46, 131))
    da = np.asarray(dot).astype(int)
    disk_blobs = SIZE.blobs(SIZE.dot_mask(da), min_area=DOT_MIN_AREA_PX)
    assert len(marker_blobs(da)) == 1, \
        "the shape filter cannot see a 3.6 mm marker drawn at 150 dpi (raw colour mask found %d " \
        "blobs there); the county-page 'no markers here' assert would then pass on a page full of " \
        "them" % len(disk_blobs)
    print("selftest: marker shape filter reads a 3.6 mm disk and refuses an antialiased seam "
          "(seam %d raw blobs -> %d markers, disk 1 -> 1)" % (len(raw), len(lost)))


def selftest_dots():
    """Both directions, before any page is allowed to report zero dots.

    Positive control: the marker colour, and the faintest shipped paint (a 45 % coarse pin over
    the 6-10 class fill), must be found.  The retired red-dominance mask reported 'marker ink 0'
    for a day and a half because it was aimed at a retired red dot while the shipped marker is
    violet; a gate that reads zero as safe has to be shown firing on the thing it looks for.
    Negative control: antialiased neutral type must give nothing.
    """
    im = Image.new("RGB", (420, 90), (0xF2, 0xF2, 0xF2))
    d = ImageDraw.Draw(im)
    d.ellipse((10, 20, 44, 54), fill=(75, 46, 131))                       # exact pin, full paint
    over = tuple(int(round(0.45 * a + 0.55 * b)) for a, b in
                 zip((75, 46, 131), (142, 121, 246)))                     # 45 % over the 6-10 fill
    d.ellipse((70, 14, 138, 82), fill=over)
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    d.text((170, 30), "Middlesex", font=f, fill=(70, 70, 70))
    arr = np.asarray(im).astype(int)
    got = SIZE.blobs(SIZE.dot_mask(arr), min_area=DOT_MIN_AREA_PX)
    assert len(got) == 2, "dot selftest found %d marks, expected 2 (exact pin + 45 %% coarse)" % len(got)
    # blobs come back in scan order, which here means the big coarse pin first: pick by
    # position, not by index, or the size assert silently measures the wrong control.
    exact = min(got, key=lambda b: b["bbox"][2])
    wide = exact["bbox"][3] - exact["bbox"][2] + 1
    assert abs(wide - 35) <= 7, "dot selftest measured the exact pin at %d px, expected ~35" % wide
    coarse = max(got, key=lambda b: b["bbox"][3])
    assert coarse["area"] > 3 * exact["area"], \
        "the 45 %% coarse pin measured %d px against the exact pin's %d px; the mask is not " \
        "seeing the faint paint as a marker" % (coarse["area"], exact["area"])
    print("selftest: dot mask finds a marker and the 45 %% coarse paint, ignores type (%d marks)"
          % len(got))


def selftest_margins():
    """The checker must have a failing case as well as a passing one, or it is decoration.
    Run before every verification."""
    h = w = int(11 * 150)                       # 11 in of page, 150 dpi
    flush = np.zeros((h, w), bool)
    flush[0, 100:1100] = True                   # ink touching the top edge: the defect
    g = edge_gaps_mm(flush, h, w, 150)
    assert g[0] == 0.0
    try:
        assert_margins(g, 99)
        raise AssertionError("selftest: a map flush against the frame PASSED the margin "
                             "check - the gate is decorative")
    except AssertionError as exc:
        assert "reads as cut off" in str(exc), str(exc)
    ok = np.zeros((h, w), bool)
    ok[15:20, 16:416] = True                    # 2.54 mm from the top, 2.71 mm from the left
    assert_margins(edge_gaps_mm(ok, h, w, 150), 99)
    print("selftest: margin gate rejects an ink-flush frame and accepts a 2.5 mm margin")


def geo_ink(arr, overview):
    """Pixels that belong to the geography: the county boundary (green) on every page, plus
    the operator dots on the OVERVIEW page. Deliberately excludes the basemap, which tiles the whole
    frame and would make any margin measurement read zero, and excludes type, which is
    grey and would be counted as ink by a loose box.

    `overview`, not a page number: since brief 13 the overview is page 1 because it is first, and a
    gate that asked "is this page 1?" would start counting operator dots on whichever county ended up
    first if the order ever changed."""
    g = _near(arr, BORDER_HEX, 40) & (arr[:, :, 1] - arr[:, :, 0] >= 25) \
        & (arr[:, :, 1] - arr[:, :, 2] >= 25)
    if overview:
        g |= _near(arr, DOT_HEX, 45) & (arr[:, :, 2] - arr[:, :, 1] >= 25)
    return g


def verify_pdf(project, pdf_path, dpi=150, sizes=True):
    """Rasterize the shipped PDF and measure it. Every number is printed; every claim is
    an assert. This is the only place the *printed* result is checked - --check proves
    the plan, not the ink."""
    selftest_margins()
    selftest_dots()
    selftest_marker_shape()
    selftest_table_band(dpi)
    selftest_sidecar()
    tmp = tempfile.mkdtemp(prefix="wp5_verify_pdf_")
    subprocess.run(["pdftoppm", "-png", "-r", str(dpi), pdf_path, os.path.join(tmp, "p")],
                   check=True)
    # ---- THE PAGE-COUNT GATE (brief 13 item 3; named here because Rick asked for it by name).
    # qa_map is not to be edited and does not open the PDF at all, so nothing outside this function
    # would notice a nine-page plan printing eight pages. Count the rasters pdftoppm actually wrote,
    # numerically (a lexical sort would put p-10 before p-2 the day the sheet reaches ten pages), and
    # refuse both a short sheet and a long one.
    specs = page_specs()
    produced = sorted(int(m) for m in
                      (re.match(r"p-(\d+)\.png$", f).group(1) for f in os.listdir(tmp)
                       if re.match(r"p-(\d+)\.png$", f)))
    assert produced == list(range(1, len(specs) + 1)), \
        ("PAGE COUNT: %s holds pages %s, the page plan is %d (%s). A page that did not render is a "
         "page nobody sees on screen, and a page added without the plan being updated means every "
         "gate after this one is measuring the wrong sheet.") % (
            os.path.relpath(pdf_path, ROOT), produced, len(specs),
            ", ".join(s["name"] for s in specs))
    print("PAGE COUNT OK: %s pages in the PDF, %d in the page plan (%s)"
          % (os.path.relpath(pdf_path, ROOT), len(specs), ", ".join(s["name"] for s in specs)))
    sidecar = {}
    if os.path.exists(EXTENTS_JSON):
        sidecar = read_sidecar(EXTENTS_JSON, specs, "--verify-pdf")
    tx = _transform(project)
    base = get(project, TOWNSHIP_LINES)
    line_rgb = _stroke_rgb(base)
    print("township outline stroke colour from the project: %s" % line_rgb)
    total = 0
    for spec in page_specs():
        png = os.path.join(tmp, "p-%d.png" % spec["no"])
        assert os.path.exists(png), "pdftoppm did not produce page %d (%s)" % (spec["no"], png)
        arr = np.asarray(Image.open(png).convert("RGB")).astype(int)
        want_w = PAGE_W_MM / 25.4 * dpi
        assert abs(arr.shape[1] - want_w) <= 3, \
            "page %d is %d px wide, expected %.0f at %d dpi" % (spec["no"], arr.shape[1],
                                                                want_w, dpi)
        frame = MAP_FRAME if spec["legend"] else MAP_FRAME_FULL
        x0, y0, x1, y1 = _frame_box(frame, dpi)
        inner = arr[int(y0):int(y1), int(x0):int(x1)]
        h, w = inner.shape[:2]
        # Which extent this page was painted with (sidecar wins if the export had to
        # fit-zoom; sanity-clamped to the plan so a stale sidecar cannot move the polygons).
        planned = page_extent(project, spec)
        ext = planned
        rec = sidecar.get(str(spec["no"]))
        if rec is not None:
            cand = QgsRectangle(*rec)
            assert abs(cand.width() - planned.width()) < 0.2 * planned.width() and \
                abs(cand.center().x() - planned.center().x()) < 0.2 * planned.width(), \
                "sidecar extent for page %d disagrees with the plan by >20%%" % spec["no"]
            ext = cand
            if abs(cand.width() - planned.width()) > 1 or abs(cand.height() - planned.height()) > 1:
                print("        extent from export sidecar (fit-ZOOMED from plan): %s" % ext.toString(0))
        county_mask = None
        if not is_overview(spec):
            county_mask = _county_pixel_mask(project, spec["cut"], ext, w, h, dpi)

        # A colour box alone is not enough near text: a tolerance of 40 around the border
        # green #1b5e20 also accepts mid-grey antialiased type (60,60,60 sits inside the
        # box), and the worker hit the same trap when a 90-tolerance 'maroon' test turned
        # out to be a letter. So the dominance rule is part of the definition: green ink
        # is green because it beats its own neighbours, not because it is near a number.
        green = _near(inner, BORDER_HEX, 40) & (inner[:, :, 1] - inner[:, :, 0] >= 25) \
            & (inner[:, :, 1] - inner[:, :, 2] >= 25)
        pinkish = (inner[:, :, 0] - inner[:, :, 1] > 18) & (inner[:, :, 0] - inner[:, :, 2] > 8)
        # BRIEF 13 gate audit. The class colours, read from the renderer of a county cut layer
        # (all eight share the key, which check() asserts), and the colour-honest shading mask
        # they define. `pinkish` stays in the log line below so a reviewer comparing this run
        # with an older one can see that the two are not the same measurement.
        class_hexes_ = class_hexes(project, get(project, spec["cut"] or COUNTIES_ALPHA[0]))
        shading = class_ink(inner, class_hexes_)
        # 'pinkish' stays only as the historical comparator in the log lines. It is deliberately
        # loose (presence of ANY red-family ink) and it also catches OSM residential pink #fde5e3
        # (r-g 24, r-b 26), which is why the containment gate once reported Perry page 4.99 %
        # 'stray' when the pink was Mifflin's residential tiles across the river. Its successor,
        # `fillish`, tightened the redness and fixed that - and inherited the worse bug: a redness
        # test cannot see three of the six classes. Both are replaced by `shading`, which asks each
        # pixel which way it left grey. The red-family numbers are still printed beside the new
        # ones, so the two measurements stay visible next to each other in the evidence.
        # Operator ink is decided by the chroma-direction mask that lives in wp5_render, and by
        # a size test on top of it - not by a tolerance box around the marker colour.  The box
        # was never right, it was only ever small: with type at its declared size, the
        # antialiased edge of a township name over the 6-10 violet fill lands inside a 45-box
        # around #4b2e83, and this gate reported "3 px of operator dot" on a sheet that has no
        # dots on it.  A marker is a round object at least a millimetre across; a letter edge is
        # a one-pixel filament.  Saying which one was found is what makes an absence claim mean
        # something - see selftest_dots, which runs before any page is judged.
        purple_blobs = SIZE.blobs(SIZE.dot_mask(inner), min_area=DOT_MIN_AREA_PX)
        purple = np.zeros(inner.shape[:2], dtype=bool)
        for b in purple_blobs:
            purple[b["bbox"][0]:b["bbox"][1] + 1, b["bbox"][2]:b["bbox"][3] + 1] = True

        # ---- (a) nothing may touch the frame: the geography's own ink must stop short.
        # On county pages 'the geography' is the FRAMED county: neighbour county borders
        # from '70 - County Lines' run off the frame by design (see _county_pixel_mask).
        if county_mask is None:
            ink = green | purple
        else:
            # OSM residential pink (#fde5e3) also satisfies the pinkish predicate, and
            # neighbour borders always cross a small window - so on a county page BOTH
            # channels are intersected with the framed county before measuring margins.
            # BRIEF 13 gate audit: the honest mask replaces `fillish` here for the same reason as
            # the presence gate - a county whose members all sit in class 1 has no RED ink at all,
            # so a red-family rule measures only its border. Measured on this sheet the margins are
            # identical either way (every county already touches its frame edge with green border
            # ink), but the ink that cannot go blind is the one to measure with.
            ink = (green | shading) & county_mask
        gaps = edge_gaps_mm(ink, h, w, dpi)
        assert_margins(gaps, spec["no"])

        # ---- (b) the colour of the dot and of the fill must be where they belong
        if is_overview(spec):
            assert len(purple_blobs) > 100, \
                "page 1 has %d dot-sized marks of operator ink; 250 operators are painted" % len(purple_blobs)
            # Shape, not colour, is what separates the overview from a county page here: the dots
            # are the same violet as class 6-10, so counting class-coloured ink on page 1 measures
            # 49,883 px of shading that is not shading, and the old red-family rule scored page 1
            # at 0 px for the same accidental reason. Regions are what actually differ, and
            # SHADING_REGION_MIN_PX sits between the two measured populations (largest overview
            # blob 4,753 px, smallest shaded township 31,761 px).
            regions = class_regions(inner, class_hexes_, SHADING_REGION_MIN_PX)
            assert not regions, \
                "page 1 has %d region(s) of choropleth-coloured ink, largest %s px; the overview " \
                "page must carry no shading. Class-coloured ink total %d px, of which red-family " \
                "%d px - the red rule cannot see classes 1, 6-10 or 21+ at all." % (
                    len(regions), [r["area"] for r in regions[:3]], int(shading.sum()),
                    int(pinkish.sum()))
        else:
            stray = marker_blobs(inner)
            assert not stray, \
                "county page %d has %d marker-shaped blobs of operator ink at %s (%d raw violet " \
                "blobs >= %d px were found; shape is what separates a printed marker from an " \
                "antialiased seam, see selftest_marker_shape)" % (
                    spec["no"], len(stray), [b["bbox"] for b in stray[:3]],
                    len(purple_blobs), DOT_MIN_AREA_PX)
            regions = class_regions(inner, class_hexes_, SHADING_REGION_MIN_PX)
            assert regions, \
                "county page %d (%s) shows NO shaded township: %d px of class-coloured ink, but " \
                "nothing reaches %d px in one region, so everything that matched is marker- or " \
                "type-sized. The roster says this page has members, so a fill is missing. (The old " \
                "red-family count for this page was %d px and could not see classes 1, 6-10 or " \
                "21+ at all.)" % (
                    spec["no"], spec["cut"], int(shading.sum()), SHADING_REGION_MIN_PX,
                    int(pinkish.sum()))
            # The township outlines are grey #6e6e6e, the same family as antialiased text
            # and as plenty of basemap road casing - so this count is a presence check,
            # not a proof. The proof is `--lines-control`, which renders one county page
            # with the layer and without it and counts the pixels that changed.
            lines = _near(inner, line_rgb, 25)        # township border ink
            assert lines.sum() > 1500, \
                "county page %d has %d px of township outline colour %s - the township " \
                "border lines are not printing" % (spec["no"], lines.sum(), line_rgb)

            # ---- (c) a county page must not shade the county next door
            outers, holes = _county_rings_px(project, spec["cut"], ext, (x0, y0, x1, y1), dpi)
            m = Image.new("L", (int(x1) - int(x0), h), 0)
            d = ImageDraw.Draw(m)
            for outer in outers:
                d.polygon([(px - x0, py - y0) for px, py in outer], fill=1)
            for hl in holes:
                d.polygon([(px - x0, py - y0) for px, py in hl], fill=0)
            inside = np.asarray(m).astype(bool)
            assert inside.sum() > 0.15 * w * h, \
                "page %d: the county covers only %.1f%% of the frame, extent is wrong" % (
                    spec["no"], 100.0 * inside.sum() / (w * h))
            # BRIEF 13 gate audit: containment uses the class mask, not `fillish`, for the same
            # reason - the old predicate could not see a yellow, violet or blue spill, and a fill
            # painted onto the neighbouring county is exactly the incident this gate exists for.
            # Measured on this sheet with the corrected mask: 0 stray px on all eight county pages.
            stray = int((shading & ~inside).sum())
            print("        FILL outside the %s polygon: %d px of %d class-coloured (%.2f%%); "
                  "the old loose-pink measure would have said %d of %d px (mostly basemap, and "
                  "blind to three classes)" % (
                      spec["cut"], stray, int(shading.sum()),
                      100.0 * stray / max(shading.sum(), 1),
                      int((pinkish & ~inside).sum()), int(pinkish.sum())))
            # BRIEF 13 item 9 / Rick's answer B: measure, report in px AND percent, change the rule
            # only with a number in front of him. The percent is kept because a sparse county's stray
            # is a different absolute size from Cumberland's; the px are kept because on a Juniata page
            # 1 % is about 200 px and the eye does not read percentages.
            assert stray <= 0.02 * int(shading.sum()), \
                "page %d: %d px (%.2f%%) of the %d px of FILL fall outside the %s polygon - the " \
                "county cut layer is drawing its neighbours (limit 2%%)" % (
                    spec["no"], stray, 100.0 * stray / max(shading.sum(), 1), int(shading.sum()),
                    spec["cut"])

        # ---- (d) the members table: type in the band on a county page, and nothing coloured.
        # Page 1 keeps its tall frame and its one-line key, so the band belongs to it and is not
        # checked here - only the pages that are supposed to carry a roster are.
        if spec["cut"]:
            band = arr[int(_frame_box(TABLE_RECT, dpi)[1]):int(_frame_box(TABLE_RECT, dpi)[3]),
                       int(_frame_box(TABLE_RECT, dpi)[0]):int(_frame_box(TABLE_RECT, dpi)[2])]
            tbs = table_band_stats(arr, dpi)
            prows = table_rows(project, spec["cut"])
            expect = table_band_expectation(prows, sum(n for _w, n, _g in prows), dpi)
            assert_table_band(tbs, spec, expect)
            bl = band.mean(axis=2)
            chroma = band.max(axis=2) - band.min(axis=2)
            coloured = int((chroma > 60).sum())
            assert coloured < 40, \
                "page %d: the table band has %d saturated px - map ink is bleeding into the table, "\
                "so the frame and the band overlap" % (spec["no"], coloured)
            # Both numbers on one line: what printed, and what this county's own roster was expected
            # to print. The printed count runs a few percent either side of the synthesis (the PDF is
            # a downsample of a 300 dpi raster, the synthesis is native), which is why the floor is a
            # fraction and not an equality.
            print("        table band: %d dark px, %d ink runs, %d saturated px "
                  "(%s roster: %d rows synthesised %d px, floor %d)"
                  % (int((bl < 120).sum()), tbs["runs"], coloured, spec["cut"], len(prows),
                     expect["dark"], expect["floor"]))

        print("page %d ink: county-line %d, shading %d class-coloured px in %d region(s) >= %d px "
              "(%d red-family px), dots %d marks, township-outline %s"
              % (spec["no"], int(green.sum()), int(shading.sum()),
                 len(class_regions(inner, class_hexes_, SHADING_REGION_MIN_PX)),
                 SHADING_REGION_MIN_PX, int(pinkish.sum()), len(purple_blobs),
                 "n/a" if is_overview(spec) else str(int(_near(inner, line_rgb, 30).sum()))))
        print("        frame margins mm: top %.2f bottom %.2f left %.2f right %.2f "
              "(min %.1f required)" % (gaps + (MIN_EDGE_MM,)))
        total += int(green.sum() + pinkish.sum() + purple.sum())
    if sizes:
        # The measurements that should have existed from the first day: type and markers at the
        # size the project declares.  See gis/print_size_gate.py for why.
        print("\n-- declared sizes, measured on the paper --")
        SIZE.check_sizes(SIZE.measure_sizes(project, pdf_path))
    print("VERIFY-PDF OK, %d ink pixels across %d pages" % (total, len(page_specs())))
    return 0


# ------------------------------------------------------------------------- structure
def check(project):
    """Structural verification without a render. Prints the per-page plan and asserts
    every fact the composition step will rely on. No QgsPrintLayout object is built
    anywhere: the layout engine is not in the shipping path, so the layout engine is
    not what gets checked."""
    selftest_margins()
    for path in (FONT_REG, FONT_BOLD):
        assert os.path.exists(path), "composition font missing: %s" % path
    assert_layer_names(project, why="--check")
    assert_page_order(page_specs())
    base = get(project, TOWNSHIP_LINES)
    assert base.featureCount() == 308, "township base has %d features, brief says 308" \
        % base.featureCount()
    print("township outline stroke colour: %s" % _stroke_rgb(base))
    s = EXPORT_DPI / 25.4
    pw, ph = int(round(PAGE_W_MM * s)), int(round(PAGE_H_MM * s))
    assert (pw, ph) == (5100, 3300), \
        "page raster %dx%d px is not 17x11 in at %d dpi - PIL will write the wrong media " \
        "box and the printer will rescale" % (pw, ph, EXPORT_DPI)
    for spec in specs_iter():
        ext = page_extent(project, spec)
        assert ext.width() > 0 and ext.height() > 0
        frame = MAP_FRAME if spec["legend"] else MAP_FRAME_FULL
        ar_err = abs(ext.width() / ext.height() - frame.width() / frame.height())
        assert ar_err < 0.01, "page %d extent aspect %.3f != frame %.3f" % (
            spec["no"], ext.width() / ext.height(), frame.width() / frame.height())
        ids = spec["layers"]
        assert not any(n == "99 - USGS Topo" for n in ids)
        fx, fy, fw, fh = frame_px(spec)
        assert fx + fw <= pw and fy + fh <= ph, \
            "page %d frame leaves the canvas" % spec["no"]
        if is_overview(spec):
            assert ids == ([OP_LABELS] if PAGE1_OP_LABELS else []) + [OP_DOTS, LAYERS["county_lines"]], \
                "page 1 layer list is %s: dots%s, county lines" % (
                    ids, " and callsigns" if PAGE1_OP_LABELS else " only")
            # The privacy check always reads the layer that carries the callsign text, whether or not
            # this page prints it: the same project feeds the screen map, and `51 - Operators` has no
            # labeling object at all since the split, so asking it would fail for the wrong reason.
            lab = get(project, OP_LABELS).labeling()
            assert lab is not None, "the callsign label layer has no labeling object at all"
            fld = lab.settings().fieldName
            assert _label_fields_ok(fld), \
                "page 1 label expression references more than CallSign + FirstName: %r" % fld
            assert BASEMAP not in ids
            assert TOWNSHIP_LINES not in ids, "township lines on the all-counties page"
            assert get(project, OP_DOTS).featureCount() == 250, \
                "operators layer is %d features, the printed counts say 250" % \
                get(project, OP_DOTS).featureCount()
        else:
            assert TOWNSHIP_LINES in ids, \
                "page %d has no township border lines (%s missing)" % (spec["no"], TOWNSHIP_LINES)
            assert TOWNSHIP_NAMES in ids, \
                "page %d has no township name layer (%s missing) - since LAYER_SPLIT_8 the "\
                "names are not on the outline layer, so a page that lists only 60 prints a "\
                "county with no words in it and every label gate passes vacuously" % (
                    spec["no"], TOWNSHIP_NAMES)
            assert OP_DOTS not in ids and OP_LABELS not in ids, \
                "operators on county page %d" % spec["no"]
            assert COUNTS_LAYER not in ids, \
                "page %d puts member counts back on the map as labels; Rick took them off on "\
                "2026-11-30 - the numbers belong in the table, not on the map" % spec["no"]
            # the band the table is drawn into must clear this page's map on whichever side it
            # lives, or the type lands on the geography and nothing else would notice
            if TABLE_LAYOUT == "side":
                assert TABLE_RECT.x() >= frame.x() + frame.width() + 0.05, \
                    "page %d: the table column (%.2f in) starts inside the map frame (ends %.2f in)" % (
                        spec["no"], TABLE_RECT.x(), frame.x() + frame.width())
            else:
                assert TABLE_RECT.y() >= frame.y() + frame.height() + 0.05, \
                    "page %d: the table band (%.2f in) starts inside the map frame (ends %.2f in)" % (
                        spec["no"], TABLE_RECT.y(), frame.y() + frame.height())
            assert TABLE_RECT.y() + TABLE_RECT.height() <= FOOTER_RECT.y(), \
                "page %d: the table band runs into the footer" % spec["no"]
            check_table_matches_map(project, spec["cut"], table_rows(project, spec["cut"]),
                                    "plan page %d" % spec["no"])
            cut = get(project, spec["cut"])
            assert cut.featureCount() == CUT_FEATURES[spec["cut"]], \
                "%s has %d features, brief says %d" % (spec["cut"], cut.featureCount(),
                                                       CUT_FEATURES[spec["cut"]])
            rows = class_key_rows(project, cut)
            assert len(rows) == 6, "class key has %d rows, must be exactly 6" % len(rows)
            zero_lbl = [rg.label() for rg in cut.renderer().ranges()
                        if rg.lowerValue() == 0 and rg.upperValue() == 0]
            assert len(zero_lbl) == 1 and zero_lbl[0] not in [t for _c, t in rows], \
                "zero class must not appear in the class key"
        assert spec["title"] and not spec["title"].startswith(" ")
        print("page %d | %s | %s" % (spec["no"], spec["name"], spec["title"]))
        print("        layers (top first): %s" % ids)
        print("        extent 3857: %.1f,%.1f .. %.1f,%.1f  (%.2f x %.2f km, ar %.2f, "
              "frame ar %.2f)"
              % (ext.xMinimum(), ext.yMinimum(), ext.xMaximum(), ext.yMaximum(),
                 ext.width() / 1000, ext.height() / 1000, ext.width() / ext.height(),
                 frame.width() / frame.height()))
        print("        page %.1f x %.1f in landscape (=%.0f x %.0f pt, %dx%d px @%d dpi)"
              % (PAGE_W_MM / IN2MM, PAGE_H_MM / IN2MM, PAGE_W_MM / 25.4 * 72,
                 PAGE_H_MM / 25.4 * 72, pw, ph, EXPORT_DPI))
    print("CHECK OK")
    return 0


# ---------------------------------------------------------------------------- export
def export_pdf(project, out_pdf, only_pages=None):
    """Render + compose every page in `page_specs()` - the overview and the eight counties in
    alphabetical order - as one PDF at exactly 300 dpi.
    `only_pages` exists for the tile-freeze calibration (--page1): a list of spec numbers to build, in
    that order. A PARTIAL export writes `.partial` sidecars and does not touch the shipped pair: a
    one-page run used to overwrite `page_extents.json` with a record of one page, which every later
    gate then read as the evidence for a nine-page sheet."""
    assert_layer_names(project, why="this export")
    provenance_stamp("before", out_pdf)
    os.makedirs(PRINT_DIR, exist_ok=True)
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="wp5_print_")
    pages, extents, nos = [], {}, []
    for spec in page_specs():
        if only_pages is not None and spec["no"] not in only_pages:
            continue
        png = os.path.join(tmpdir, "map_p%d.png" % spec["no"])   # unique per render
        img, ext, gaps = fit_raster(project, spec, png)
        extents[str(spec["no"])] = [ext.xMinimum(), ext.yMinimum(),
                                    ext.xMaximum(), ext.yMaximum()]
        nos.append(spec["no"])
        pages.append(compose_page(project, spec, img))
    assert pages, "no pages selected"
    specs = [s for s in page_specs() if only_pages is None or s["no"] in only_pages]
    partial = len(specs) != len(page_specs())
    suf = ".partial" if partial else ""
    epath = EXTENTS_JSON.replace(".json", suf + ".json")
    lpath = LABELS_JSON.replace(".json", suf + ".json")
    if partial:
        print("PARTIAL export (%s): sidecars go to %s / %s; the shipped pair is left alone"
              % (sorted(only_pages), os.path.relpath(epath, ROOT), os.path.relpath(lpath, ROOT)))
    pmd5 = file_md5(PROJECT)
    with open(epath, "w") as fh:
        json.dump(sidecar_payload(extents, specs, pmd5, partial), fh, indent=1)
    with open(lpath, "w") as fh:
        json.dump(sidecar_payload({k: v for k, v in PAGE_LABELS.items() if k in nos},
                                  specs, pmd5, partial), fh)
    assert_label_sidecars_agree(extents, PAGE_LABELS, nos)
    first, rest = pages[0], pages[1:]
    first.save(out_pdf, "PDF", save_all=True, append_images=rest, resolution=EXPORT_DPI)
    info = subprocess.run(["pdfinfo", out_pdf], capture_output=True, text=True).stdout
    n = [l for l in info.splitlines() if l.startswith("Pages:")]
    size = [l for l in info.splitlines() if l.startswith("Page size:")]
    printed_pages = int(n[0].split(":")[1]) if n and n[0].split(":")[1].strip().isdigit() else -1
    assert printed_pages == len(specs), \
        "wrote %d composed pages but pdfinfo reads %d in %s - the PDF does not contain the sheet the " \
        "plan asked for" % (len(specs), printed_pages, out_pdf)
    print("wrote %s (%d pages requested, %d in the file); pdfinfo: %s | %s | %.1f MB | project md5 %s"
          % (out_pdf, len(specs), printed_pages, n[0] if n else "?", size[0] if size else "?",
             os.path.getsize(out_pdf) / 1e6, pmd5))
    provenance_stamp("after", out_pdf)
    return out_pdf


def make_previews(pdf_path):
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    for f in os.listdir(PREVIEW_DIR):
        if f.startswith("page") and f.endswith(".png"):
            os.remove(os.path.join(PREVIEW_DIR, f))
        if f == "contact_sheet.png":
            os.remove(os.path.join(PREVIEW_DIR, f))
    subprocess.run(["pdftoppm", "-png", "-r", "60", pdf_path,
                    os.path.join(PREVIEW_DIR, "page")], check=True)
    # pdffonts on this PDF says 'doesn't use any fonts' and that is TRUE and FINE:
    # route (a) composes text as raster at 300 dpi. Left in the log as the proof that
    # nobody smuggled an unembedded font path back in.
    subprocess.run(["pdffonts", pdf_path], check=True)
    specs = page_specs()
    pngs = [os.path.join(PREVIEW_DIR, f) for f in os.listdir(PREVIEW_DIR)
            if f.startswith("page-") and f.endswith(".png")]
    # Numeric order, not lexical: pdftoppm zero-pads once a sheet passes nine pages (page-01.png), and
    # a lexical sort would put page-10 between page-1 and page-2 and rename the previews onto each other.
    pngs.sort(key=lambda p: int(re.search(r"page-(\d+)\.png$", p).group(1)))
    assert len(pngs) == len(specs), (
        "pdftoppm produced %d previews, the page plan is %d (%s). Nothing outside this file checks "
        "the page count any more (tools/qa_map.py never opens the PDF), so this assert is the gate." % (
            len(pngs), len(specs), ", ".join(s["name"] for s in specs)))
    # pdftoppm names page-1.png .. page-N.png; rename to the brief's page1.png
    for i, src in enumerate(pngs, start=1):
        dst = os.path.join(PREVIEW_DIR, "page%d.png" % i)
        if os.path.abspath(src) != os.path.abspath(dst):
            os.replace(src, dst)
    sheets = [Image.open(os.path.join(PREVIEW_DIR, "page%d.png" % i))
              for i in range(1, len(specs) + 1)]
    w = max(im.width for im in sheets)
    h = max(im.height for im in sheets)
    # BRIEF 13: three of these fives used to be literals, from the day the sheet was five pages long.
    # A nine-page contact sheet built from five fives is a contact sheet with four pages missing and a
    # reviewer would never know, so every count here now comes from the plan.
    sheet = Image.new("RGB", (w * len(sheets), h + 24), "black")
    for i, im in enumerate(sheets):
        sheet.paste(im, (i * w, 0))
    d = ImageDraw.Draw(sheet)
    for i in range(len(sheets)):
        d.text((i * w + 8, h + 4), "page %d" % (i + 1), fill="white")
    sheet.save(os.path.join(PREVIEW_DIR, "contact_sheet.png"))
    print("previews:", [os.path.join("print/preview", "page%d.png" % i)
                        for i in range(1, len(sheets) + 1)],
          "contact: print/preview/contact_sheet.png")


def lines_control(project, county="Cumberland", dpi=150):
    """The honest control for 'the township border lines are on the page': render one
    county page with the outline layer and once without it, and count the pixels that
    changed. A colour count on its own can be satisfied by antialiased text; a render
    that is unchanged when a layer is removed proves that layer was never being drawn."""
    spec = [s for s in page_specs() if s["cut"] == county]
    assert spec, "no county page for %s" % county
    spec = spec[0]
    shots = {}
    tmpdir = tempfile.mkdtemp(prefix="lines_ctrl_")
    for tag, drop in (("with", ()), ("without", (TOWNSHIP_LINES,))):
        img, _ext = render_map_raster(project, spec, os.path.join(tmpdir, tag + ".png"),
                                      dpi=dpi, drop_layers=drop)
        shots[tag] = np.asarray(img).astype(int)
    a, b = shots["with"], shots["without"]
    assert a.shape == b.shape, "control renders came back different sizes"
    diff = (np.abs(a - b).max(axis=-1) > 12)
    print("township-line control (%s): %d of %d pixels change when %s is removed (%.1f%%)"
          % (county, int(diff.sum()), diff.size, TOWNSHIP_LINES, 100.0 * diff.sum() / diff.size))
    assert diff.sum() > 20000, \
        ("removing %s changes only %d pixels - the layer is on the map but is not "
         "drawing anything, so 'township border lines present' would be a false claim"
         % (TOWNSHIP_LINES, int(diff.sum())))
    return 0


PRIV_LABEL_FIELDS = {"CallSign", "FirstName"}
_BANNED_RE = re.compile(
    r"\b(lastname|surname|email|e-?mail|phone|tel|street|st$|road|addr\w*|"
    r"fuzz\w*|lat|lon|lng|latitude|longitude|coords?)\b", re.I)


def _label_fields_ok(expr):
    """Rick ruled 2026-11-28 that paper keeps 'Callsign - FirstName' exactly as the
    screen shows it ("that's why I asked for it"), so the old callsign-only SCRUB is
    retired. What remains is a GUARD: the label expression may reference those two
    fields and nothing else. Quoted "Name" tokens are the only way a field enters a
    QgsExpression label string, so the check is: every quoted token is in the allowed
    set, and no banned word appears anywhere in the expression."""
    if not expr:
        return False
    toks = re.findall(r'"([^"]+)"', expr)
    if not toks or not set(toks) <= PRIV_LABEL_FIELDS:
        return False
    return _BANNED_RE.search(expr) is None


def privacy_scrub_operators(project):
    """Verify (never rewrite) the operators label expression on the print path.
    data/smra_coverage.qgz ships 'CallSign' || ' - ' || 'FirstName' and paper now
    matches screen by Rick's ruling; this gate exists so a future edit to
    OPERATOR_LABEL_EXPR (wp5_build.py) cannot silently start printing surnames,
    streets, emails, phones or raw coordinates on a sheet handed out at a meet.

    Since LAYER_SPLIT_9 that expression lives on `52 - Operator names`, which page 1 does not even
    carry under option E (dots only, Rick 2026-11-30). Checked anyway, on purpose: the same project
    file drives the screen map and the `--page1` scratch render, and a label that has quietly grown a
    surname while off-page is exactly the thing that would reach paper on the day somebody puts the
    names back."""
    lyr = get(project, OP_LABELS)
    assert lyr.labelsEnabled(), \
        "operators labeling vanished; the page-1 label decision was made blindly"
    fld = lyr.labeling().settings().fieldName
    assert _label_fields_ok(fld), \
        ("operators label expression escaped the allowed set {CallSign, FirstName}: "
         "%r - Rick's ruling is callsign + first name ONLY, nothing more" % fld)
    print("operators label verified for print (callsign + first name only): %r" % fld)


def selftest_keybox():
    """Prove the key band can refuse an orphan line, and that tonight's copy does not produce one.

    Rick's ruling is that a printed page carries no orphaned words, and `keybox_lines` is the gate for
    it. A gate nobody has seen refuse is a rumour, so both red cases are built the way the 11:35 sheet
    was built: copy that is one word too long for its band, so the last word lands alone. Red, green,
    and the measured millimetres.

    Note the shape of the constraint, because it decides which red cases are even expressible: the two
    sentences wrap independently, so a band cannot be made narrow enough to orphan the short pointer
    sentence without first wrapping the dot explanation - the orphan window for tonight's copy is empty
    (orphaning line 2 needs a band under 92.19 mm, keeping line 1 on one line needs over 217.49 mm).
    An orphan therefore arrives by REWORDING, not by the band shrinking, which is exactly what the two
    cases below simulate.
    """
    global PAGE1_POINTER_TEXT
    dpi = 300
    font = _load_font(FONT_REG, KEYBOX_PT, dpi)
    band = KEYBOX_RECT.width() / IN2MM * dpi
    lines = keybox_lines(font, band)
    print("green: the shipped copy lays out in %d line(s) in a %.2f mm band" %
          (len(lines), band * 25.4 / dpi))
    for i, ln in enumerate(lines):
        w = font.getlength(ln) * 25.4 / dpi
        assert len(ln.split()) >= 2 and w <= band * 25.4 / dpi
        print("  line %d  %7.2f mm  %6.2f mm of slack  %2d words" % (i + 1, w,
                                                                     band * 25.4 / dpi - w,
                                                                     len(ln.split())))
    assert len(lines) == 2, "expected one line per sentence, got %d" % len(lines)

    # red 1: a reworded pointer sentence one word too long for the band. Sized from the font, not
    # guessed: the band is set to the length of everything except the final word, so that word lands
    # alone and the gate has to be the thing that stops it.
    long_pointer = ("Township member counts, highest first, are listed under the class key on each of "
                    "the four county pages.")
    keep = PAGE1_POINTER_TEXT
    try:
        PAGE1_POINTER_TEXT = long_pointer
        words = long_pointer.split()
        narrow = font.getlength(" ".join(words[:-1]))
        assert font.getlength(long_pointer) > narrow, "fixture is not one word too long"
        try:
            keybox_lines(font, narrow)
        except AssertionError as exc:
            assert "orphan" in str(exc), \
                "refused for the wrong reason (%s) - the message is the interface" % exc
            print("red 1: a pointer sentence that overruns by the word %r is refused at %.2f mm" %
                  (words[-1], narrow * 25.4 / dpi))
        else:
            raise AssertionError("no refusal at %.2f mm: the orphan gate is dead" %
                                 (narrow * 25.4 / dpi))
    finally:
        PAGE1_POINTER_TEXT = keep

    # red 2: a one-word pointer sentence is refused outright, whatever the band
    keep = PAGE1_POINTER_TEXT
    try:
        PAGE1_POINTER_TEXT = "pages."
        try:
            keybox_lines(font, band)
        except AssertionError as exc:
            assert "orphan" in str(exc), "refused for the wrong reason (%s)" % exc
            print("red 2: a one-word sentence is refused even in the full %.2f mm band" %
                  (band * 25.4 / dpi))
        else:
            raise AssertionError("a single-word pointer sentence passed: the orphan gate is dead")
    finally:
        PAGE1_POINTER_TEXT = keep
    print("KEYBOX-SELFTEST OK - orphan gate alive on both red cases")
    return 0


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "--check"
    assert mode in ("--check", "--pdf", "--page1", "--verify-pdf", "--lines-control",
                    "--selftest-attribution", "--selftest-gate", "--selftest-table",
                    "--selftest-table-band", "--selftest-empty-county", "--selftest-sidecar",
                    "--selftest-class-ink", "--selftest-keybox"), \
        ("usage: wp5_print.py --check | --pdf [out.pdf] | --page1 [out.pdf] | "
         "--verify-pdf [pdf] | --lines-control [county] | --selftest-attribution | "
         "--selftest-table | --selftest-table-band | --selftest-empty-county | --selftest-sidecar | "
         "--selftest-class-ink | --selftest-keybox")
    if mode == "--selftest-keybox":
        # roster csv and fonts only, no project and no network: the band is built from the roster, so
        # the gate that keeps an orphan word off the paper has to fail on a machine with no .qgz on it
        rc = selftest_keybox()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--selftest-sidecar":
        # json and a file hash only: the gate that refuses a stale page-number-keyed record has to be
        # able to fail without QGIS, and its red cases are files, not renders
        rc = selftest_sidecar()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--selftest-attribution":
        # pure maths first, no QGIS: the red case has to be able to fail without a project on disk
        selftest_attribution()
        sys.argv = [sys.argv[0], "--selftest-gate"]
        mode = "--selftest-gate"
    if mode == "--selftest-gate":
        # falls through to the normal project read below, then runs the gate on synthetic labels
        pass
    if mode == "--selftest-table":
        # falls through to the normal project read below, then proves the table check can refuse
        pass
    app = QgsApplication([], False)
    app.initQgis()
    gpkg_readonly.protect_project_data(ROOT, why="print output only draws them")
    # AFTER initQgis: QgsNetworkAccessManager.instance() before a QCoreApplication
    # exists segfaults (measured, exit 139 with zero stdout).
    QgsNetworkAccessManager.instance().setRequestPreprocessor(_tile_preprocessor)
    if mode == "--selftest-table-band":
        # synthetic pages, no project and no network: the gate that stops a table running off the
        # sheet has to be able to fail on a machine with no data on it
        rc = selftest_table_band()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    project = QgsProject()
    assert project.read(PROJECT), "cannot read %s" % PROJECT
    assert project.crs().authid() == "EPSG:3857", "project CRS %s" % project.crs().authid()
    privacy_scrub_operators(project)
    if mode == "--selftest-gate":
        rc = selftest_gate(project)
        sys.stdout.flush()
        os._exit(rc)
    if mode == "--selftest-table":
        rc = selftest_table(project)
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--selftest-class-ink":
        # needs the project for the same reason the six swatches exist in it: the palette is read
        # from the shipped renderer, so the test cannot drift from what the map actually paints
        rc = selftest_class_ink(project)
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--selftest-empty-county":
        # needs the project: the red case is "an empty table over a map that shades something", and
        # only the real Juniata features can say what the map shades
        rc = selftest_empty_county(project)
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--verify-pdf":
        rc = verify_pdf(project, sys.argv[2] if len(sys.argv) > 2 else OUT_PDF)
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--lines-control":
        rc = lines_control(project, sys.argv[2] if len(sys.argv) > 2 else "Cumberland")
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--check":
        rc = check(project)
        # os._exit, same ruling as wp5_build: QGIS objects die in the wrong order
        # during normal interpreter teardown and segfault AFTER all output. Flush
        # first: buffered stdout is discarded by os._exit when piped.
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc)
    if mode == "--page1":
        out = sys.argv[2] if len(sys.argv) > 2 else \
            os.path.join(PREVIEW_DIR, "page1_branchB_test.pdf")
        export_pdf(project, out, only_pages=[1])
        assert os.path.getsize(out) > 100000, "page 1 PDF suspiciously small"
        print("PAGE1-DONE %s (no tiles: page 1 has no basemap by design)" % out)
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(0)
    out = sys.argv[2] if len(sys.argv) > 2 else OUT_PDF
    export_pdf(project, out)
    if tile_hits["n"] == 0:
        raise AssertionError(
            "ZERO basemap tile requests during export - the %d county pages would print a white "
            "rectangle and call it a basemap; check the network and re-run"
            % (N_PAGES_EXPECTED - 1))
    print("basemap tile requests seen: %d" % tile_hits["n"])
    make_previews(out)
    verify_pdf(project, out)
    print("PDF-DONE %s" % out)
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
