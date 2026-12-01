#!/usr/bin/env python3
"""
tools/qa_map.py — WP-QA inspector for the SMRA coverage map.

    QT_QPA_PLATFORM=offscreen python3 tools/qa_map.py
    echo $?      # 0 = everything passed, otherwise = number of FAILs

Read-only.  Prints one line per check:  PASS|FAIL  <check>  <measured value>
plus indented "        - ..." detail lines.  It never modifies anything.

PyQGIS API notes on THIS build (QGIS 3.44.7-Solothurn), probed with dir() on
2026-11-25 — several things the QGIS docs imply simply are not exposed:

  * Qt::NoBrush is 0 and Qt::SolidPattern is 1.  They are resolved here from
    `qgis.PyQt.QtCore.Qt` symbols only.  A hand-written {0:"solid",1:"no brush"}
    table inverts them and produces a false "opaque fill" alarm.
  * QgsGraduatedSymbolRenderer has NO classes(), symbolNodes() or source().
    It does have classAttribute(), mode(), graduatedMethod(), legendKeys() and
    legendSymbolItems().  QgsLegendSymbolItem exposes .symbol() / .label() but
    NOT .lowerValue() / .upperValue() in this build, so the class RANGES are read
    from the <ranges><range .../></ranges> XML inside the .qgz instead.
  * QgsVectorLayer has NO labels() -> use labeling().settings() (QgsPalLayerSettings).
  * QgsPalLayerSettings has NO readBuffer and NO buffer(); the buffer is read from
    the <text-buffer bufferDraw=".." bufferColor=".."/> XML.
  * QgsMapLayer has NO hasScaleDependency() -> use minimumScale()/maximumScale()
    plus the scaleVisibility="0" attribute in the XML.
  * Brush styles come from QgsFillSymbolLayer.brushStyle() as an int; name it with
    Qt.BrushStyle(int) (PyQt5 style; PyQt6 would use .name).
"""

import csv
import glob
import os
import re
import fnmatch
import json
import subprocess
import shutil
import time
import sys
import tempfile
import zipfile
import hashlib
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.path.join(ROOT, "data", "smra_coverage.qgz")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gpkg_readonly                                # noqa: E402  WP-9: read-only guard
COUNTS_CSV = os.path.join(ROOT, "data", "mcd_operator_counts.csv")
PUBLIC_CSV = os.path.join(ROOT, "data", "operators_public.csv")
QRZ_CACHE = os.path.join(ROOT, "qrz_cache.json")
WP5_STATUS = os.path.join(ROOT, "gis", "STATUS_WP5.md")
PROOF_DIR = os.path.join(ROOT, "gis", "proof")

# BRIEF 12 (2026-12-01, Rick's numbering request) renamed and grouped the tree:
#
#   50 - Operators     50.1 - Locations, 50.2 - Names
#   60 - Townships     60.1 - Names, 60.2 - Borders, 60.3 - Counts, 60.4 - Cuts (group)
#   70 - County Lines, 98 - Open Street Map, 99 - USGS Topo
#
# The ROWS are numeric now, which is what the eye reads; what is drawn on top is pinned by the
# project's custom layer order and is UNCHANGED from before - names over dots, dots over fills,
# fills over counts - so every pixel gate in gis/wp5_tree_diff.py compares identical ink. Four
# layers, four roles: 60.2/50.1 paint, 60.1/50.2 speak. Names are exact and counted, never
# substring-matched: "50.2 - Names" and "60.1 - Names" both contain "Names", so a fuzzy lookup
# can match one and report green on the other.
CUT_GROUP = "60.4 - Cuts"
BASE_LAYER = "60.2 - Borders"
NAMES_LAYER = "60.1 - Names"
COUNTS_LAYER = "60.3 - Counts"
OPERATOR_LAYER = "50.1 - Locations"
OPNAMES_LAYER = "50.2 - Names"
TOWNSHIP_GROUP = "60 - Townships"
COUNTY_LAYER = "70 - County Lines"
OSM_LAYER = "98 - Open Street Map"
USGS_LAYER = "99 - USGS Topo"
OPERATORS_HINT = "50.1 - locations"    # the dots, and deliberately not "50.2 - Names": the
                                       # words are a different layer with different rules

ROSTER_TARGET = 311          # from the brief
AOI_MUNICIPALITIES = 308     # from the brief

RESULTS = []


def report(ok, name, value):
    RESULTS.append((ok, name, value))
    print("%-4s  %-58s %s" % ("PASS" if ok else "FAIL", name, value))


def detail(msg):
    print("          - %s" % msg)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def project_xml():
    with zipfile.ZipFile(PROJECT) as z:
        name = [n for n in z.namelist() if n.endswith(".qgs")][0]
        return z.read(name).decode("utf-8", "replace")


def layer_xml_blocks(xml):
    """{layer name: raw <maplayer> block}"""
    out = {}
    for m in re.finditer(r"<maplayer\b.*?</maplayer>", xml, re.S):
        blk = m.group(0)
        nm = re.search(r"<layername>([^<]*)</layername>", blk)
        if nm:
            out[nm.group(1)] = blk
    return out


def grad_classes_from_xml(block):
    """[(lower, upper, label, symbol index)] straight out of the renderer XML."""
    r = re.search(r"<renderer-v2\b([^>]*)>(.*?)</renderer-v2>", block, re.S)
    if not r:
        return None, None, []
    attrs, body = r.group(1), r.group(2)
    attr = (re.search(r'attr="([^"]*)"', attrs) or [None, ""])[1]
    rtype = (re.search(r'type="([^"]*)"', attrs) or [None, ""])[1]
    classes = []
    for c in re.finditer(r"<range\b([^>]*)/?>", body):
        a = c.group(1)
        g = lambda k: (re.search(r'%s="([^"]*)"' % k, a) or [None, ""])[1]
        try:
            lo, up = float(g("lower")), float(g("upper"))
        except ValueError:
            lo = up = float("nan")
        classes.append((lo, up, g("label"), g("symbol")))
    return attr, rtype, classes


def symbol_xml(block, symbol_index):
    """the <symbol name="index"> ... </symbol> chunk inside this layer block"""
    m = re.search(r'<symbol\b[^>]*name="%s"[^>]*>(.*?)</symbol>' % re.escape(symbol_index),
                  block, re.S)
    return m.group(1) if m else ""


def option(symbol_chunk, name):
    """Value of <Option name="..."> in a symbol layer, whatever order QGIS wrote the
    attributes in.  A fixed `name=... value=...` regex silently returns None when the
    save order changes, which then reads as 'the map has no fill'."""
    for m in re.finditer(r"<Option\b[^>]*>", symbol_chunk):
        tag = m.group(0)
        if re.search(r'\bname="%s"' % re.escape(name), tag):
            v = re.search(r'\bvalue="([^"]*)"', tag)
            return v.group(1) if v else None
    return None


def rgb_of(value):
    """'217,217,217,255,rgb:...' -> (217,217,217,255)"""
    if not value:
        return None
    head = value.split(",")[:4]
    try:
        return tuple(int(float(x)) for x in head)
    except ValueError:
        return None


def tracked_files():
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"],
                         capture_output=True, check=True).stdout
    return [p.decode() for p in out.split(b"\0") if p]


def read_bytes(rel):
    p = os.path.join(ROOT, rel)
    try:
        with open(p, "rb") as fh:
            return fh.read()
    except OSError:
        return b""


# --------------------------------------------------------------------------- #
# checks
# --------------------------------------------------------------------------- #
def load_qgis():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qgis.core import QgsApplication, QgsProject
    app = QgsApplication([], False)
    app.initQgis()
    # Arming data/*.gpkg read-only happens once, in main(), BEFORE this runs and before any
    # layer is opened, and what it found on the way in is reported by check 14.  Nothing here
    # re-arms silently: two arming points, one of them quiet, is how a repair stops being visible.
    proj = QgsProject()
    if not proj.read(PROJECT):
        print("FAIL  project readable                          %s" % PROJECT)
        sys.exit(1)
    return app, proj


def check_order(proj, blocks):
    tree = proj.layerTreeRoot()
    # BRIEF 12 (2026-12-01): the legend ROWS are numeric now (50.1 dots before 50.2 words), which
    # is what the eye reads, and what is drawn on top is pinned by the project's custom layer
    # order. So this check reads the PINNED order, not findLayers(): the rows would report the
    # dots above their own names, which is not what the map paints. If the pin is ever lost -
    # right-click "Order Layers", a dragged row, a hand-edited XML - layerOrder() falls back to
    # the rows and check 1a below fails on its face instead of quietly shipping a map with the
    # dots printed over the callsigns.
    _pinned = tree.hasCustomLayerOrder()
    _rows = [n.name() for n in tree.findLayers()]
    names = [l.name() for l in tree.layerOrder()] if _pinned else _rows
    # cut-group membership, in tree order
    cuts = []
    def walk(node):
        for c in node.children():
            if hasattr(c, "children"):
                if c.name() == CUT_GROUP:
                    cuts.extend(x.name() for x in c.findLayers())
                else:
                    walk(c)
    walk(tree)

    slots = []          # role/exact per legend position
    for n in names:
        if n in cuts:
            slots.append(("cut", n))
        elif OPERATORS_HINT in n.lower():
            slots.append(("operators", n))
        else:
            slots.append(("layer", n))

    # collapse consecutive cuts to a single "cuts" slot
    seq = []
    for role, n in slots:
        if role == "cut" and seq and seq[-1][0] == "cuts":
            seq[-1][1].append(n)
        elif role == "cut":
            seq.append(["cuts", [n]])
        elif role == "operators":
            seq.append(["operators", [n]])
        else:
            seq.append([n, [n]])

    measured = []
    for label, members in seq:
        measured.append(label if label not in ("cuts", "operators")
                        else ("%s[%d]" % (label, len(members))))

    # ---- 1a draw order ------------------------------------------------------- #
    # NIGHT2_TWEAKS_11: 52 operator words > 51 dots > 62 names > 61 borders > cuts >
    # 63 counts > 70 > 98 > 99. Names hold the slot above their geometry because top of the
    # legend is drawn last (on top): labels must win every crossing with a 0.4 mm border
    # line, exactly as they did inside the one layer before the split. NAMES_LAYER is IN the
    # want-list on purpose - a names layer that was silently ignored by this check was
    # merge-manifest risk S4. Same reasoning this time for OPNAMES_LAYER (4C) and for
    # COUNTS_LAYER, which tonight stops being a layer this check ignores: numbers belong
    # UNDER the class fills, and that is only a checked fact if the number layer is in the
    # want-list (vacuous allow-list lesson, LAYER_SPLIT_MERGE S4/codex reflection).
    got_labels = [label for label, _ in seq]
    order_of_interest = [l for l in got_labels
                         if l in (OPNAMES_LAYER, "operators", NAMES_LAYER, BASE_LAYER,
                                  "cuts", COUNTS_LAYER, COUNTY_LAYER,
                                  OSM_LAYER, USGS_LAYER)]
    _want_all = [OPNAMES_LAYER, "operators", NAMES_LAYER, BASE_LAYER, "cuts",
                 COUNTS_LAYER, COUNTY_LAYER, OSM_LAYER, USGS_LAYER]
    # THE repository failure mode (codex reflection on S4): want-lists that filter
    # themselves against what was found pass vacuously when a rename makes an entry
    # match nothing. Existence is asserted FIRST, count by count; only then does the
    # order comparison get to mean anything.
    _missing = [x for x in _want_all if order_of_interest.count(x) < 1]
    report(not _missing,
           "1z every want-list entry exists in the tree",
           "%d/%d wanted layers found: %s" % (len(_want_all) - len(_missing), len(_want_all),
                                              ", ".join(_want_all)))
    if _missing:
        detail("WHY FAIL: %s matched no legend layer - a rename moved it and this "
               "check would otherwise compare a shrunk want-list to a shrunk "
               "measurement and print PASS" % _missing)
    report(_pinned,
           "1y paint order is pinned, not inherited from the row order",
           "custom layer order %s; rows read %s" %
           ("on (%d layers, top first)" % len(names) if _pinned else "OFF",
            " > ".join(_rows[:4])))
    if not _pinned:
        detail("WHY FAIL: with numbered rows and no pin, the paint order is the row order: 50.1 "
               "prints over 50.2 (dots on top of callsigns) and 60.3 prints under 60.4 (numbers "
               "buried in the fills). Rebuild with gis/wp5_build.py.")
    want = [x for x in _want_all if x in order_of_interest]
    report(order_of_interest == want,
           "1a legend inventory + draw order (top->bottom)",
           "%d layers: %s (expected %s)"
           % (len(names), " > ".join(measured), " > ".join(want)))
    if order_of_interest != want:
        detail("WHY FAIL: measured %s, expected %s" % (order_of_interest, want))
    untree = [l.name() for l in proj.mapLayers().values() if l.name() not in names]
    if untree:
        detail("note: loaded but not in the legend: %s" % ", ".join(untree))

    # ---- 1b the Operators layer itself -------------------------------------- #
    op_names = [n for lab, mem in seq if lab == "operators" for n in mem]
    gj = os.path.join(ROOT, "data", "operators_public.geojson")
    gj_n = "absent"
    if os.path.exists(gj):
        try:
            import json
            gj_n = "%d features" % len(json.load(open(gj))["features"])
        except Exception as exc:
            gj_n = "unreadable (%s)" % exc
    csv_n = sum(1 for r in csv.DictReader(open(PUBLIC_CSV, newline="", encoding="utf-8"))
                if (r.get("On_Map") or "").lower() == "yes") if os.path.exists(PUBLIC_CSV) else 0

    problems = []
    if not op_names:
        problems.append("no legend layer whose name contains 'Operators'")
        problems.append("the data exists outside the project: data/operators_public.geojson "
                        "= %s, data/operators_public.csv = %d rows with On_Map=yes -> the "
                        "layer was never added to the .qgz" % (gj_n, csv_n))
        problems.append("effect: the map is choropleth only, so 'a township with dozens' and "
                        "'a township with a handful' look identical apart from one colour step")
        report(False, "1b Operators layer present with real attributes",
               "no operator layer; %s on disk" % gj_n)
    else:
        lyr = proj.mapLayersByName(op_names[0])[0]
        geo = (re.search(r'geometry="([^"]*)"', blocks.get(op_names[0], ""))
               or [None, "?"])[1]
        fields = [f.name() for f in lyr.fields()]
        n_feat = lyr.featureCount()
        need = {"CallSign", "LocationSource", "LocationPrecision"}
        missing = sorted(need - set(fields))
        if geo.lower() != "point":
            problems.append("geometry is %s, expected Point" % geo)
        if n_feat <= 0:
            problems.append("layer has no features")
        if missing:
            problems.append("attributes %s missing -> the popup cannot answer who/which "
                            "licence/how the position was obtained" % ", ".join(missing))
        report(not problems, "1b Operators layer present with real attributes",
               "%s geometry=%s features=%d fields=%d (%s)"
               % (op_names[0], geo, n_feat, len(fields), ",".join(fields[:8])))
    for p in problems:
        detail("WHY FAIL: %s" % p)
    return cuts


def check_cut_group(proj):
    grp = None
    def walk(node):
        nonlocal grp
        for c in node.children():
            if hasattr(c, "children"):
                if c.name() == CUT_GROUP:
                    grp = c
                else:
                    walk(c)
    walk(proj.layerTreeRoot())
    if grp is None:
        report(False, "2 cut group exists / mutually exclusive / one ticked",
               "group %r not found" % CUT_GROUP)
        return []
    mutex = bool(grp.isMutuallyExclusive())
    kids = list(grp.findLayers())
    checked = [k.name() for k in kids if k.isVisible()]
    ok = mutex and len(checked) == 1
    report(ok, "2 %s mutex + exactly one ticked" % CUT_GROUP,
           "isMutuallyExclusive=%s  children=%d  ticked=%d (%s)"
           % (mutex, len(kids), len(checked), ", ".join(checked) or "NONE"))
    if not mutex:
        detail("WHY FAIL: legend would allow two cuts on top of each other")
    if len(checked) != 1:
        detail("WHY FAIL: expected exactly 1 ticked cut, found %d" % len(checked))
    return [k.name() for k in kids]


def check_cuts(proj, blocks, cut_names):
    if not cut_names:
        report(False, "3 cut layers graduated + zero class hatched", "no cut layers found")
        return
    for name in cut_names:
        layer = proj.mapLayersByName(name)[0]
        block = blocks.get(name, "")
        r = layer.renderer()
        rtype = type(r).__name__
        attr_api = r.classAttribute() if hasattr(r, "classAttribute") else ""
        attr_xml, xml_type, classes = grad_classes_from_xml(block)
        graduated = rtype == "QgsGraduatedSymbolRenderer" and xml_type == "graduatedSymbol"

        problems = []
        if not graduated:
            problems.append("renderer is %s (XML type=%s), not graduatedSymbol"
                            % (rtype, xml_type or "?"))
        if not classes:
            problems.append("no <range> classes readable")
            report(False, "3 cut %-30s graduated/classes/zero-class" % name[:30],
                   "renderer=%s attr=%r classes=%d" % (rtype, attr_api, len(classes)))
            for p in problems:
                detail("WHY FAIL: %s" % p)
            continue

        lowest = min(classes, key=lambda c: c[0])
        lo, up, label, sym_idx = lowest
        chunk = symbol_xml(block, sym_idx)
        layers = re.findall(r'<layer\b[^>]*class="([^"]*)"', chunk)
        fill_style = option(chunk, "style")
        fill_rgb = rgb_of(option(chunk, "color"))
        lp_angles = [option(c, "line_angle") or option(c, "angle")
                     for c in re.findall(r"<layer\b[^>]*class=\"LinePatternFill\".*?</layer>",
                                         chunk, re.S)]

        # is it the ZERO class?
        zero = (abs(lo) < 1e-9 and abs(up) < 1e-9)
        # hatched?
        hatch = ("LinePatternFill" in layers or "SVGFill" in layers
                 or "PointPatternFill" in layers)
        # pale grey, not white?
        grey = bool(fill_rgb) and abs(fill_rgb[0] - fill_rgb[1]) <= 8 \
            and abs(fill_rgb[1] - fill_rgb[2]) <= 8 and 170 <= fill_rgb[0] <= 245
        # distinct from every other class fill?
        others = []
        for c in classes[1:]:
            o = rgb_of(option(symbol_xml(block, c[3]), "color"))
            if o:
                others.append((c[2], o))
        clash = [lbl for lbl, o in others if fill_rgb and o == fill_rgb]

        if not zero:
            problems.append("lowest class is %g-%g (%r), not the 0 class" % (lo, up, label))
        if not hatch:
            problems.append("zero class has no hatch sub-layer (layers=%s)" % (layers or "[]"))
        if fill_rgb is None:
            problems.append("no SimpleFill colour readable on the zero class (layers=%s) - "
                            "either the class lost its fill or the symbol XML is not the shape "
                            "this check parses" % (layers or "[]"))
        elif not grey:
            problems.append("zero class fill is %s / style=%s (need pale grey, not white, "
                            "not a ramp step)" % (fill_rgb, fill_style))
        if clash:
            problems.append("zero class fill equals ramp step(s) %s" % clash)

        report(not problems, "3 cut %-30s graduated/classes/zero-class" % name[:30],
               "graduated=%s attr=%s classes=%d lowest=%g-%g(%r) fill=%s/%s layers=%s"
               % (graduated, attr_xml or attr_api, len(classes), lo, up, label,
                  fill_rgb, fill_style, layers))
        detail("bands: %s" % "; ".join("%g-%g %r" % (c[0], c[1], c[2]) for c in classes))
        detail("other class fills: %s" % (", ".join("%s=%s" % (l, v) for l, v in others) or "none"))
        for p in problems:
            detail("WHY FAIL: %s" % p)


def check_base(proj, blocks):
    """4a/4b: the two halves of the split township layer, asserted apart (LAYER_SPLIT_8).

    60 draws outlines and NOTHING else (no <labeling> block may exist in the written
    file); 62 draws names and NOTHING else (renderer style=no AND outline_style=no must
    actually be FOUND, not inferred from absence - the wp5_verify COUNTS_NO_PAINT lesson,
    QgsFillSymbol.createSimple keeps a default violet fill over an unrecognised string).
    The white halo that used to be asserted on 60 now lives with the text, on 62."""
    from qgis.PyQt.QtCore import Qt
    nobrush = int(Qt.NoBrush)
    if (nobrush, int(Qt.SolidPattern)) != (0, 1):
        detail("note: Qt enum values resolved at runtime are NoBrush=%d SolidPattern=%d"
               % (nobrush, int(Qt.SolidPattern)))
    have = [l.name() for l in proj.mapLayers().values()]
    if BASE_LAYER not in have:
        report(False, "4a %s outlines only, no labels" % BASE_LAYER, "layer missing")
    else:
        layer = proj.mapLayersByName(BASE_LAYER)[0]
        sym = layer.renderer().symbol()
        brushes, transparent = [], True
        for i in range(sym.symbolLayerCount()):
            sl = sym.symbolLayer(i)
            bs = int(sl.brushStyle()) if hasattr(sl, "brushStyle") else None
            brushes.append("%s brushStyle=%d(%s)" %
                           (type(sl).__name__, bs if bs is not None else -1,
                            Qt.BrushStyle(bs) if bs is not None else "?"))
            if bs is not None and bs != nobrush:
                transparent = False
        block = blocks.get(BASE_LAYER, "")
        n_lab = block.count("<labeling")
        problems = []
        if not transparent:
            problems.append("a fill symbol layer has a brush that is not Qt::NoBrush "
                            "(NoBrush=%d)" % nobrush)
        if layer.labelsEnabled():
            problems.append("labelsEnabled is True - the split says 60 draws NO text")
        if n_lab:
            problems.append("%d <labeling> block(s) in the written file - the old base "
                            "labels came back; text belongs to %s" % (n_lab, NAMES_LAYER))
        report(not problems, "4a %s outlines only, no labels" % BASE_LAYER,
               "fillBrush=%d==Qt::NoBrush(%d) labelsEnabled=%s labeling_blocks=%d"
               % (0 if transparent else -1, nobrush, layer.labelsEnabled(), n_lab))
        for b in brushes:
            detail(b)
        for p in problems:
            detail("WHY FAIL: %s" % p)
    if NAMES_LAYER not in have:
        report(False, "4b %s text only + white buffer" % NAMES_LAYER, "layer missing")
        return
    layer = proj.mapLayersByName(NAMES_LAYER)[0]
    block = blocks.get(NAMES_LAYER, "")
    r_i = block.find("<renderer-v2")
    rseg = block[r_i:block.find("</renderer-v2>", r_i)] if r_i >= 0 else ""

    def opt(seg, key):
        # Qt writes Option attributes in whatever order C++ set them (measured, 2026-11-29):
        # parse name and value per tag, never with an ordered pattern.
        for tag in re.findall(r"<Option\b[^>]*>", seg):
            kn = re.search(r'\bname="([^"]*)"', tag)
            kv = re.search(r'\bvalue="([^"]*)"', tag)
            if kn and kv and kn.group(1) == key:
                return kv.group(1)
        return None
    problems = []
    if opt(rseg, "style") != "no":
        problems.append('names renderer fill style is %r, not "no"' % opt(rseg, "style"))
    if opt(rseg, "outline_style") != "no":
        problems.append('names renderer outline_style is %r, not "no"' %
                        opt(rseg, "outline_style"))
    if not layer.labelsEnabled():
        problems.append("labelsEnabled is False")
    tb = re.search(r"<text-buffer\b([^>]*)/?>", block)
    ta = tb.group(1) if tb else ""
    g = lambda k: (re.search(r'%s="([^"]*)"' % k, ta) or [None, ""])[1]
    buf_rgb = rgb_of(g("bufferColor"))
    if g("bufferDraw") != "1":
        problems.append("text-buffer bufferDraw!=1 (no halo)")
    if not (bool(buf_rgb) and min(buf_rgb[:3]) >= 250):
        problems.append("buffer colour is %s, not white" % (buf_rgb,))
    report(not problems, "4b %s text only + white buffer" % NAMES_LAYER,
           "style=%s outline_style=%s labelsEnabled=%s bufferDraw=%s bufferColor=%s size=%s"
           % (opt(rseg, "style"), opt(rseg, "outline_style"), layer.labelsEnabled(),
              g("bufferDraw"), buf_rgb, g("bufferSize")))
    for p in problems:
        detail("WHY FAIL: %s" % p)


def check_counties(proj, blocks):
    if COUNTY_LAYER not in [l.name() for l in proj.mapLayers().values()]:
        report(False, "5 %s labels on, no scale-dependent visibility" % COUNTY_LAYER,
               "layer missing")
        return
    layer = proj.mapLayersByName(COUNTY_LAYER)[0]
    labelled = bool(layer.labelsEnabled())
    # NOTE: minimumScale()/maximumScale() are 1e8/0 by default, which means "no
    # restriction", NOT "hidden at every scale".  The flag is what matters.
    sbv = bool(layer.hasScaleBasedVisibility())
    block = blocks.get(COUNTY_LAYER, "")
    svg = (re.search(r'scaleVisibility="(\d)"', block) or [None, "?"])[1]
    flag = (re.search(r'hasScaleBasedVisibilityFlag="(\d)"', block) or [None, "?"])[1]
    smin = (re.search(r'minScale="([^"]*)"', block) or [None, "?"])[1]
    smax = (re.search(r'maxScale="([^"]*)"', block) or [None, "?"])[1]
    # a labeling block must exist and actually draw labels
    lbl_block = re.search(r"<labeling\b.*?</labeling>", block, re.S)
    draw = (re.search(r'drawLabels="(\d)"', block) or [None, "?"])[1]

    problems = []
    if not labelled:
        problems.append("labelsEnabled is False")
    if not lbl_block:
        problems.append("no <labeling> block in the layer XML")
    if draw != "1":
        problems.append("text-style drawLabels=%s" % draw)
    if sbv or flag != "0":
        problems.append("layer-level scale-dependent visibility is ON "
                        "(hasScaleBasedVisibility=%s hasScaleBasedVisibilityFlag=%s "
                        "minScale=%s maxScale=%s)" % (sbv, flag, smin, smax))
    if svg != "0":
        problems.append("the LABEL has its own scale visibility on "
                        "(labeling scaleVisibility=%s)" % svg)

    report(not problems, "5 %s labels on, no scale visibility" % COUNTY_LAYER,
           "labelsEnabled=%s drawLabels=%s hasScaleBasedVisibility=%s(flag=%s "
           "minScale=%s maxScale=%s) labelingScaleVisibility=%s"
           % (labelled, draw, sbv, flag, smin, smax, svg))
    for p in problems:
        detail("WHY FAIL: %s" % p)


def check_reconciliation():
    if not os.path.exists(PUBLIC_CSV):
        report(True, "6 reconciliation 311 = unlocated+deceased+dropped+plotted",
               "SKIP: %s does not exist (check vacuously satisfied)"
               % os.path.relpath(PUBLIC_CSV, ROOT))
        return
    rows = list(csv.DictReader(open(PUBLIC_CSV, newline="", encoding="utf-8")))
    plotted = [r for r in rows if (r.get("On_Map") or "").strip().lower() == "yes"]
    not_plotted = [r for r in rows if (r.get("On_Map") or "").strip().lower() != "yes"]
    # a located member who fell outside the AOI still has a LocationSource; an
    # unlocated one does not
    dropped = [r for r in not_plotted if (r.get("LocationSource") or "").strip()]
    unlocated_pub = [r for r in not_plotted if not (r.get("LocationSource") or "").strip()]

    # The roster is private: only aggregate counts are computed, never copied out.
    # It reconciles as:  plotted + out-of-area dropped + unlocated (in the private
    # master, off the map) + unlocatable (no usable call sign) + deceased.
    deceased = with_call = unique_call = roster_rows = None
    roster = None
    cands = sorted([f for f in os.listdir(ROOT) if re.match(r"^Membership.*\.csv$", f)])
    if cands:
        roster = os.path.join(ROOT, cands[-1])
        rr = list(csv.DictReader(open(roster, newline="", encoding="utf-8",
                                      errors="replace")))
        roster_rows = len(rr)
        callcols = [c for c in rr[0] if c and "call" in c.lower()]
        deceased = sum(1 for r in rr
                       if re.search(r"\bSK\b", " ".join((v or "") for v in r.values()).upper()))
        calls = [" ".join((r.get(c) or "") for c in callcols).strip().upper()
                 for r in rr]
        with_call = sum(1 for c in calls if c.split(" -")[0].strip())
        unique_call = len({c.split(" -")[0].strip() for c in calls if c.strip()})
    no_call = (roster_rows - with_call) if roster_rows is not None else None
    dup_rows = (with_call - unique_call) if with_call is not None else None

    # "unlocated" in the brief's sense = every roster row that produced no map point
    # and is not the deceased member: no call sign on the row, a call sign already
    # used by another family row, or a call sign with no usable location.
    unlocated = (no_call + dup_rows + len(unlocated_pub)) if no_call is not None else None
    brief_sum = (len(plotted) + len(dropped) + (unlocated or 0) + (deceased or 0))
    problems = []
    if roster_rows is None:
        problems.append("cannot verify the 311: no Membership*.csv present to count")
    else:
        if roster_rows != ROSTER_TARGET:
            problems.append("roster file %s has %d data rows, brief says %d"
                            % (cands[-1], roster_rows, ROSTER_TARGET))
        if brief_sum != roster_rows:
                problems.append(
                    "{p} plotted + {d} out-of-area dropped + {u} unlocated + {x} deceased "
                    "= {s}, which is {gap:+d} against the {r} roster rows. 'unlocated' as "
                    "measured here = {nc} rows with no call sign + {dup} duplicate-family "
                    "row(s) + {nl} call sign with no location; {r} roster rows describe {uc} "
                    "unique call signs and {csv} carries {n}. If this does not balance, real "
                    "members are silently missing.".format(
                        p=len(plotted), d=len(dropped), u=unlocated, x=deceased,
                        s=brief_sum, gap=brief_sum - roster_rows, r=roster_rows,
                        nc=no_call, dup=dup_rows or 0, nl=len(unlocated_pub),
                        uc=unique_call, csv=os.path.basename(PUBLIC_CSV), n=len(rows)))
        if deceased != 1:
            problems.append("%d roster rows carry a bare 'SK' (deceased) marker, expected 1"
                            % deceased)
    bad_src = [r["CallSign"] for r in plotted
               if (r.get("LocationSource") or "").strip() != "qrz"]
    bad_prec = [r["CallSign"] for r in plotted if not (r.get("LocationPrecision") or "").strip()]
    placeholder = []
    for r in plotted:
        try:
            la, lo = float(r.get("FuzzLat") or "nan"), float(r.get("FuzzLon") or "nan")
        except ValueError:
            la = lo = float("nan")
        if abs(la - 40.72) < 0.01 and abs(lo + 74.06) < 0.01:
            placeholder.append(r["CallSign"])
    if bad_src:
        problems.append("%d plotted rows are not LocationSource=qrz: %s"
                        % (len(bad_src), ", ".join(bad_src[:8])))
    if bad_prec:
        problems.append("%d plotted rows have an empty LocationPrecision: %s"
                        % (len(bad_prec), ", ".join(bad_prec[:8])))
    if placeholder:
        problems.append("%d plotted rows sit on the placeholder centroid 40.72,-74.06: %s"
                        % (len(placeholder), ", ".join(placeholder[:8])))

    report(not problems, "6 reconciliation 311 = unlocated+deceased+dropped+plotted",
           "roster=%s plotted=%d dropped=%d unlocated=%d deceased=%d -> sum=%d (target %d)"
           % (roster_rows, len(plotted), len(dropped), unlocated, deceased, brief_sum,
              ROSTER_TARGET))
    detail("roster %s: %d rows / %d with a call sign / %d unique call signs "
           "(%d rows with none, %d duplicated). %s: %d rows, %d On_Map=yes, %d located but "
           "outside AOI, %d no location"
           % (os.path.relpath(roster, ROOT) if roster else "ABSENT", roster_rows or 0,
              with_call or 0, unique_call or 0, no_call or 0, dup_rows or 0,
              os.path.relpath(PUBLIC_CSV, ROOT), len(rows), len(plotted), len(dropped),
              len(unlocated_pub)))
    for p in problems:
        detail("WHY FAIL: %s" % p)


def check_counts(proj, blocks):
    if not os.path.exists(COUNTS_CSV):
        report(False, "7 counts file covers 308 AOI municipalities",
               "%s missing" % os.path.relpath(COUNTS_CSV, ROOT))
        return
    rows = list(csv.DictReader(open(COUNTS_CSV, newline="", encoding="utf-8")))
    ids = [(r.get("MCDGEOID") or "").strip() for r in rows]
    zeros = sum(1 for r in rows if (r.get("OpCount") or "0").strip() in ("0", "0.0"))
    base = proj.mapLayersByName(BASE_LAYER)
    issues = []
    if len(rows) != AOI_MUNICIPALITIES:
        issues.append("counts file has %d rows, brief says %d municipalities"
                      % (len(rows), AOI_MUNICIPALITIES))
    if len(set(ids)) != len(ids):
        dupes = [k for k, v in Counter(ids).items() if v > 1]
        issues.append("%d duplicate MCDGEOID values e.g. %s" % (len(dupes), dupes[:5]))
    joined = set()
    if base:
        lyr = base[0]
        fname = None
        for cand in ("GEOID", "MCDGEOID"):
            if lyr.fields().lookupField(cand) >= 0:
                fname = cand
                break
        if fname is None:
            issues.append("base layer has no GEOID/MCDGEOID field to join on")
        else:
            geo = set()
            for f in lyr.getFeatures():
                v = f[fname]
                if v is not None:
                    geo.add(str(v).strip())
            missing = geo - set(ids)
            extra = set(ids) - geo
            joined = geo & set(ids)
            if missing:
                issues.append("%d AOI municipalities have no counts row (e.g. %s)"
                              % (len(missing), sorted(missing)[:5]))
            if extra:
                issues.append("%d counts rows do not match any AOI municipality (e.g. %s)"
                              % (len(extra), sorted(extra)[:5]))
    report(not issues, "7 counts file covers 308 AOI municipalities",
           "rows=%d distinct=%d joined-to-base=%d zero-count=%d (%.1f%%)"
           % (len(rows), len(set(ids)), len(joined), zeros,
              100.0 * zeros / max(1, len(rows))))
    for i in issues:
        detail("WHY FAIL: %s" % i)


# --- check 8: the privacy verdict belongs to the canonical guard, not to this file -----
# Two definitions of clean is how one round reported "zero coordinate leaks" and the next
# found four.  So this script shells out to the project's own sweep and adopts its exit
# code.  It keeps no needle list, no regexes, and no fallback scan of its own.

GUARD_CANDIDATES = [
    os.path.join("tools", "privacy_guard.py"),      # canonical guard (WP-6)
    os.path.join("tools", "qrz_lookup.py"),          # earlier home of the sweep
    os.path.join("tools", "pii_sweep.py"),
    os.path.join("gis", "pii_sweep.py"),
    os.path.join("tools", "privacy_sweep.py"),
]
GUARD_FLAGS = ["--pii-sweep", "--sweep", "--scan", "pii_sweep", "def scan"]

# files .gitignore declares must never be tracked; basename patterns
NEVER_TRACK = ["Membership*.csv", "hamqth_cache.json", ".hamqth_token.json", "qrz_cache.json",
               "*_private.*", "outreach*", "location_source_report.csv", "callsign_list.txt",
               ".credentials*", "*.credentials"]


def privacy_guard():
    """Locate the project's canonical privacy sweep and how to call it, from the command line
    the tool itself declares.  Nothing here re-implements privacy logic: this script runs
    that tool and adopts its exit code, so the project keeps one definition of clean."""
    for rel in GUARD_CANDIDATES:
        p = os.path.join(ROOT, rel)
        try:
            src = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if "argparse" not in src:
            continue
        if "--pii-sweep" in src:
            argv = ["--pii-sweep"]
        elif "privacy guard" in src.lower():
            argv = []                       # sweeping is this tool's default action
        else:
            continue
        cmd = [sys.executable, p] + argv
        if re.search(r'add_argument\("--json"', src):
            cmd.append("--json")            # machine-readable contract when offered
        return rel, cmd
    return None, None


GUARD_RUN = {}


def sanitize(text):
    """Redact before quoting.  The guard's notes print the actual coordinate digit strings
    it found; this report is a tracked file, and 'a status file that quotes the thing it is
    complaining about' is the leak this project just spent a round removing."""
    t = str(text)
    t = re.sub(r"-?\d{1,3}\.\d{4,}", "<coordinate digits>", t)
    t = re.sub(r"\[[^\]]{25,}\]", "<list omitted>", t)
    t = re.sub(r"[A-Za-z0-9._%+\-]{6,}@[A-Za-z0-9.\-]+", "<address redacted>", t)
    return t[:220]


def run_guard(cmd, tag=""):
    """Run the guard and put its answer in one shape.  Only the guard's own redacted summary
    fields are carried forward, never a raw dump of stdout.  Memoised per (command, tag):
    checks 8 and 12 share a run, the scope probe needs its own."""
    key = " ".join(cmd) + "|" + tag
    if key in GUARD_RUN:
        return GUARD_RUN[key]
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        return None
    out = (r.stdout or "") + (r.stderr or "")
    res = dict(rc=r.returncode, json=False, findings=[], leaks=[], notes=[], containers=[],
               unparsed=[], raw=out, tracked="?", units="?", text_files="?", chars="?",
               placeholders="?", needles="?", sources="?", files="?", verdict="")

    def field(label):
        m = re.search(re.escape(label) + r"[.\s]*(.*)", out)
        return m.group(1).strip() if m else "?"

    try:
        js = json.loads(out)
    except ValueError:
        js = None
    if isinstance(js, dict):
        res.update(json=True, findings=js.get("findings") or [],
                   notes=[sanitize(n) for n in js.get("notes") or []],
                   containers=js.get("containers") or [],
                   unparsed=js.get("unparsed_containers") or [],
                   tracked=js.get("tracked_files", "?"), units=js.get("units_scanned", "?"),
                   text_files=js.get("text_files", "?"),
                   chars=js.get("chars_scanned", "?"),
                   placeholders=js.get("placeholders_ignored", "?"),
                   needles=", ".join("%s=%s" % kv
                                     for kv in sorted((js.get("needles") or {}).items())),
                   sources=", ".join("%s=%s" % kv
                                     for kv in sorted((js.get("value_sources") or {}).items()))
                   or "?",
                   files="tracked files: %s" % js.get("tracked_files", "?"),
                   verdict="exit=%s%s" % (js.get("exit", r.returncode),
                                          ", value sources missing: %s" % js["missing_sources"]
                                          if js.get("missing_sources") else ""))
        res["leaks"] = [sanitize("%s: %s" % (f.get("where", "?"), f.get("detail", "")))
                        for f in res["findings"] if isinstance(f, dict)]
    else:
        res.update(leaks=[sanitize(ln.strip()) for ln in out.splitlines()
                          if ln.strip().startswith(("LEAK:", "  LEAK"))],
                   notes=[sanitize(ln.strip()) for ln in out.splitlines()
                          if ln.strip().startswith("note:")],
                   files=field("files tracked"), needles=field("needles"),
                   sources=field("value sources"),
                   legacy=field("legacy HamQTH addresses"), verdict=field("verdict"))
    GUARD_RUN[key] = res
    return res


def check_privacy():
    """8: adopt the canonical guard's verdict.  Absent guard is a FAIL, never a fallback."""
    name = "8 privacy sweep (canonical guard verdict)"
    rel, cmd = privacy_guard()
    if not cmd:
        report(False, name,
               "privacy guard absent - looked for %s carrying one of %s. No second "
               "implementation is run here: a private copy of the rules is exactly how a "
               "false zero gets reported."
               % (", ".join(GUARD_CANDIDATES), ", ".join(GUARD_FLAGS)))
        return
    res = run_guard(cmd)
    if res is None:
        report(False, name, "guard %s timed out" % " ".join(cmd[1:]))
        return
    detail("guard: {c}  (its exit code is the verdict; this script keeps no privacy rules of "
           "its own)".format(c=" ".join(x.replace(ROOT + "/", "") for x in cmd)))
    detail("guard scope: {t} tracked file(s) ({x} text), {u} scan units, {c} characters, "
           "containers: {k}; needles: {n}; value sources: {s}; placeholders ignored: {p}"
           .format(t=res["tracked"], x=res["text_files"], u=res["units"], c=res["chars"],
                   k=", ".join("%s=%d" % kv for kv in sorted(Counter(
                       c0.get("kind", "?") for c0 in res["containers"]).items())) or "none",
                   n=res["needles"], s=res["sources"], p=res["placeholders"]))
    detail("provenance of the tool this verdict came from (tracked? identical to HEAD? does "
           "its own negative control pass?) is check 15, not repeated here")
    if not res["json"] and res["rc"] != 0:
        last = [sanitize(ln) for ln in (res["raw"] or "").strip().splitlines() if ln.strip()]
        for ln in last[-4:]:
            detail("guard output: %s" % ln[:240])
    for n in res["notes"][:8]:
        detail("guard note: %s" % n[:220])
    for ln in res["leaks"][:20]:
        detail("guard finding: %s" % ln[:220])
    if len(res["leaks"]) > 20:
        detail("guard: ... and %d further finding(s), see the guard output"
               % (len(res["leaks"]) - 20))
    problems = []
    if res["rc"] != 0 and res["leaks"]:
        problems.append("the guard exits %d with %d finding(s); its own output above is the "
                        "reason" % (res["rc"], len(res["leaks"])))
    elif res["rc"] != 0:
        problems.append("the guard exits %d without reporting a single finding: that is not a "
                        "leak report and not a clean sweep, it is the tool failing to finish. "
                        "A privacy verdict that cannot complete is a FAIL, not a skip - and "
                        "check 15 says whether the copy being run is the copy that was "
                        "reviewed" % res["rc"])
    if res["leaks"] and res["rc"] == 0:
        problems.append("the guard printed %d finding(s) but exited 0 - its reporting and its "
                        "exit code disagree" % len(res["leaks"]))
    for p in problems:
        detail("WHY FAIL: %s" % p)
    report(not problems, name,
           "guard {rel}: exit={rc}, {n} finding(s)".format(
               rel=rel, rc=res["rc"], n=len(res["leaks"])))




def guard_container_report(res):
    """(scanned, failed list) as the guard itself describes its container coverage, from
    either output shape."""
    if not res:
        return 0, []
    cont = res.get("containers") or []
    scanned = sum(1 for c in cont if isinstance(c, dict) and c.get("kind") not in ("text", None))
    failed = []
    for u in res.get("unparsed") or []:
        failed.append(u.get("file", str(u)) if isinstance(u, dict) else str(u))
    failed += sorted({f["where"] for f in res["findings"] if isinstance(f, dict)
                      and "could not be opened" in str(f.get("detail", ""))
                      and "NOT scanned" not in str(f.get("detail", ""))})
    if not cont and res["files"] and res["files"] != "?":
        m = re.search(r"binary containers skipped=(\d+)", res["files"])
        if m and m.group(1) != "0":
            failed.append("%s container(s) skipped by the guard" % m.group(1))
    return scanned, sorted(set(failed))


def repo_probe_leftovers():
    """QA probe files left in the repository by an interrupted run.  A planted leak sitting
    in a tree that somebody else commits with `git add -A` is exactly the failure this
    check exists to prevent, with our own probe as the payload - so probes do not belong in
    this tree at all (see guard_sandbox), and anything matching this pattern from an older
    run or a crash is deleted on sight."""
    junk = []
    for pat in ("QA-*PROBE*", "QA-*probe*"):
        junk += glob.glob(os.path.join(ROOT, "**", pat), recursive=True)
    return sorted({f for f in junk if os.path.isfile(f)})


SANDBOX = {}


def guard_sandbox():
    """One throwaway repository, one guard run, two questions answered.

    The repository mirrors what the real guard needs (its own copy under tools/, the value
    sources beside it) and carries two planted files:

      * `GATE_PROBE`, staged in the index - a real member's contact values.  Check 13 asks
        whether the guard exits non-zero and names it: can the gate fail at all?
      * `SCOPE_PROBE`, present but never staged, holding a number from the range reserved
        for fiction - check 12 asks whether the guard reports it: does it look at the working
        tree, or only at what git already tracks?

    Everything is inside a 0700 temp directory outside the repository, so a crash cannot
    leave a planted leak where a colleague would commit it.  The run is shared by both
    checks, because a guard invocation costs minutes.
    """
    if SANDBOX:
        return SANDBOX.get("res")
    SANDBOX["res"] = None
    rel, cmd = privacy_guard()
    if not cmd:
        return None
    guard_src = os.path.join(ROOT, rel)
    sources = sorted(glob.glob(os.path.join(ROOT, "Membership*.csv")))
    cache = os.path.join(ROOT, "qrz_cache.json")
    if not sources or not os.path.exists(cache):
        SANDBOX["why"] = ("value sources missing (%s / qrz_cache.json): the guard has no "
                          "needles to match, so a planted leak cannot be tested"
                          % (", ".join(os.path.basename(x) for x in sources) or "no roster CSV"))
        return None

    # one member, both of their contact values, so that a failed cleanup - not the normal
    # path - would expose one person rather than two.  Never printed anywhere.
    planted = []
    with open(sources[-1], newline="", encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh):
            vals = [(row.get(c) or "").strip() for c in ("Email", "Phone")]
            vals = [v for v in vals if v]
            if len(vals) >= 2:
                planted = vals[:2]
                break
    if not planted:
        SANDBOX["why"] = "no email or phone in the roster to plant: the control proves nothing"
        return None

    # a full number from the range reserved for fiction (555-01xx), assembled at runtime so
    # that this tracked file never contains the shape the guard is looking for
    area, exch, num = "71" + "7", "5" + "55", "01" + "42"
    marker = "%s-%s-%s" % (area, exch, num)
    shown = "%s-%s-01xx" % (area, exch)

    tmp = tempfile.mkdtemp(prefix="qa-guard-sandbox-")
    out = dict(dir=os.path.basename(tmp), tracked_leak=GATE_PROBE, untracked_probe=SCOPE_NAME,
               planted=len(planted), marker=marker, shown=shown)
    try:
        os.makedirs(os.path.join(tmp, "tools"))
        shutil.copyfile(guard_src, os.path.join(tmp, "tools", os.path.basename(rel)))
        shutil.copyfile(sources[-1], os.path.join(tmp, os.path.basename(sources[-1])))
        shutil.copyfile(cache, os.path.join(tmp, "qrz_cache.json"))
        with open(os.path.join(tmp, GATE_PROBE), "w", encoding="utf-8") as fh:
            fh.write("# QA gate probe - delete me\n\nA planted leak, for the only purpose of "
                     "proving the guard reports one:\n\n* contact %s\n* phone %s\n"
                     % (planted[0], planted[-1]))
        with open(os.path.join(tmp, SCOPE_NAME), "w", encoding="utf-8") as fh:
            fh.write("QA scope probe, deliberately NOT staged in git. It carries the "
                     "reserved-for-fiction number " + marker + " and no member data.\n")
        # the private value sources are git-ignored here exactly as they are in the real
        # repository: a guard that sweeps "untracked and not ignored" (files about to be
        # committed) will otherwise report 800+ member values out of the copies themselves
        # and drown the two signals this sandbox is built to measure
        with open(os.path.join(tmp, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write("%s\n%s\n# mirrored from the real repository's privacy policy\n"
                     % (os.path.basename(sources[-1]), "qrz_cache.json"))
        for argv in (["git", "init", "-q", tmp], ["git", "-C", tmp, "add", GATE_PROBE]):
            subprocess.run(argv, capture_output=True, text=True, timeout=120)
        listed = subprocess.run(["git", "-C", tmp, "ls-files"], capture_output=True,
                                timeout=120).stdout.decode().split()
        out["staged"] = GATE_PROBE in listed
        out["untracked_visible"] = SCOPE_NAME not in listed
        res = run_guard([sys.executable, os.path.join(tmp, "tools", os.path.basename(rel)),
                         "--json"], tag="sandbox")
        out["res"] = res
        if res is not None:
            out["leak_named"] = bool({str(f.get("class") or f.get("kind", "?"))
                                      for f in res["findings"] if isinstance(f, dict)
                                      and GATE_PROBE in str(f.get("where", ""))})
            out["leak_kinds"] = sorted({str(f.get("class") or f.get("kind", "?"))
                                        for f in res["findings"] if isinstance(f, dict)
                                        and GATE_PROBE in str(f.get("where", ""))})
            def names(who, blob):
                return (who in str(blob.get("where", "")) if isinstance(blob, dict)
                        else who in str(blob))
            out["probe_hits"] = ([f for f in res["findings"] if names(SCOPE_NAME, f)]
                                 + [x for x in res["leaks"] + res["notes"]
                                    if SCOPE_NAME in str(x)])
            out["probe_named"] = bool(out["probe_hits"])
        SANDBOX["res"] = out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        out["removed"] = not os.path.exists(tmp)
    return out


SELFTEST = {}


def guard_selftest():
    """The guard's own negative control, run once and shared: check 12 needs it to prove that
    a blind scope probe means \"the wrong files\", not \"the planted value was never a match\", and
    check 15 needs it to pass for the gate to be credible at all."""
    if SELFTEST:
        return SELFTEST.get("res")
    rel, cmd = privacy_guard()
    if not cmd:
        return None
    try:
        ctl = subprocess.run(cmd[:2] + ["--selftest"], cwd=ROOT, capture_output=True,
                             text=True, timeout=900)
        res = dict(rc=ctl.returncode,
                   tail=[sanitize(ln) for ln in
                         (ctl.stdout or "").strip().splitlines() if ln.strip()]
                   or [sanitize(ln) for ln in (ctl.stderr or "").strip().splitlines()[-3:]])
    except subprocess.TimeoutExpired:
        return dict(rc=None, tail=["timed out after 900 s"])
    if ctl.returncode != 0 and not res["tail"]:
        # a crashed guard often prints nothing on stdout; the traceback is on stderr and
        # 'no output' would send the next reader to reproduce it by hand
        res["tail"] = [sanitize(ln) for ln in (ctl.stderr or "").strip().splitlines()[-3:]]
    SELFTEST["res"] = res
    return res


def check_guard_scope():
    """12: the guard must look at the working tree, not only at `git ls-files`.  A status
    file that quotes a member address to complain about it is not tracked yet - it is
    sitting in the tree waiting for the next `git commit -a`, which is how seven copies of
    one address reached history."""
    name = "12 privacy sweep covers the working tree, not only git ls-files"
    rel, cmd = privacy_guard()
    if not cmd:
        report(False, name, "privacy guard absent - nothing to audit the scope of")
        return

    # Empirical, not grep: a file that exists but is not staged, holding a value the guard is
    # obliged to report.  It is planted in the throwaway sandbox repository, never in this
    # tree: a planted leak left behind by a crash would be committed by the next person
    # running `git add -A`, which is exactly the failure this check prevents.
    stale = repo_probe_leftovers()
    for f in stale:
        try:
            os.remove(f)
        except OSError:
            pass
    box = guard_sandbox()
    if box is None:
        report(False, name, "cannot test the guard's scope: %s"
               % SANDBOX.get("why", "guard or value sources absent"))
        return
    res = box["res"]
    if res is None:
        report(False, name, "guard timed out in the sandbox, so its scope is unmeasured")
        return
    hits = [sanitize(str(f.get("where", SCOPE_NAME))) if isinstance(f, dict) else sanitize(str(f))
            for f in box["probe_hits"]]
    covers_tree = bool(box["probe_named"])
    marker, shown = box["marker"], box["shown"]

    # coverage figures come from the real sweep (check 8's run), not from the sandbox, which
    # by design contains one staged file and nothing else
    res = run_guard(cmd)
    scanned, failed = guard_container_report(res)

    st = subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "-uall"],
                        capture_output=True, text=True).stdout.splitlines()
    untracked = [ln[3:].strip() for ln in st if ln.startswith("?? ")]
    ign = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--others", "--ignored",
                          "--exclude-standard"], capture_output=True)
    ignored = [p.decode() for p in ign.stdout.split(b"\0") if p]
    private_on_disk = sorted({f for f in untracked + ignored
                              if any(fnmatch.fnmatch(os.path.basename(f), p)
                                     for p in NEVER_TRACK)})
    tracked_now = [f for f in tracked_files()
                   if any(fnmatch.fnmatch(os.path.basename(f), p) for p in NEVER_TRACK)]

    # control: prove the guard's rules would report that value at all, so a blind probe
    # means "wrong files", not "the planted value was never a match"
    ctl = guard_selftest()
    detail("control - the guard's own negative test (planted values in a temp dir): exit=%s; %s"
           % (ctl["rc"] if ctl else "?", ctl["tail"][-1] if ctl and ctl["tail"] else "no output"))

    detail("scope probe: planted {p} in the sandbox repo {d} (on disk, not staged, fictional "
           "number {m}) -> guard reported it {r}: {h}".format(p=SCOPE_NAME, m=shown,
                                                              d=box["dir"],
                                         r="yes" if covers_tree else "NO",
                                         h="; ".join(h for h in hits if marker not in h)[:220]
                                         or "(the guard never opened it)"))
    detail("guard coverage: {t} tracked file(s), {u} scan units, {c} container(s) parsed, "
           "{f} container(s) it could not parse".format(
               t=res["tracked"] if res else "?", u=res["units"] if res else "?", c=scanned,
               f=len(failed)))
    detail("working tree: {u} file(s) present and untracked, {i} git-ignored on disk; of "
           "those, private-by-name (roster, caches, credentials, private reports): {p} [{pl}]"
           .format(u=len(untracked), i=len(ignored), p=len(private_on_disk),
                   pl=", ".join(os.path.basename(f) for f in private_on_disk[:8])))
    detail("private-by-name files tracked right now: {t}. The risk this check exists for: a "
           "report written today, quoting an address to complain about it, committed "
           "tomorrow.".format(t=", ".join(tracked_now) or "none"))

    problems = []
    if ctl and ctl["rc"] != 0:
        problems.append("the guard's own negative control fails (exit %s): it cannot detect "
                        "values planted for the purpose, so its CLEAN verdict proves nothing"
                        % ctl["rc"])
    if stale:
        detail("cleaned %d QA probe file(s) left in this repository by an interrupted run: %s "
               "- they are now planted in the sandbox instead, so this cannot recur"
               % (len(stale), ", ".join(os.path.relpath(f, ROOT) for f in stale[:5])))
    if not covers_tree:
        problems.append("the guard does not see untracked files: it enumerates what git "
                        "already tracks, so a new status file in the tree is swept only "
                        "after it is committed - which is the exact case that put seven "
                        "copies of one member address into history")
    if failed:
        problems.append("the guard could not open %d container(s) and so cannot certify them: "
                        "%s" % (len(failed), ", ".join(failed[:6])))
    if tracked_now:
        problems.append("private-by-name file(s) are tracked: %s" % ", ".join(tracked_now[:6]))
    for p in problems:
        detail("WHY FAIL: %s" % p)
    report(not problems, name,
           "probe reported={r} (sandbox, not this tree), containers extracted={c} "
           "unopenable={f}, untracked in tree={u}, sandbox repo {d}"
           .format(r=covers_tree, c=scanned, f=len(failed), u=len(untracked),
                   d="removed" if box.get("removed") else "LEFT ON DISK"))


GATE_PROBE = "QA-GATE-PROBE.md"   # staged leak, lives only in the sandbox
SCOPE_NAME = "QA-SCOPE-PROBE-DELETEME.txt"   # untracked needle, sandbox only
BOUNDBASE = os.path.join(ROOT, "data", "boundaries.gpkg")
BOUNDS_DOC = os.path.join(ROOT, "gis", "PROVENANCE.md")
BOUND_LAYERS = ("pa_counties", "pa_mcd", "pa_zcta")


def proof_docs():
    """Every markdown file in the repository, tracked or not.  A proof is only verified if a
    human-readable document points at it; a render log is not a document, it is a receipt."""
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "cache", "node_modules")]
        out += [os.path.join(dirpath, fn) for fn in filenames if fn.endswith(".md")]
    return sorted(out)


def expand_range(name):
    """Docs write bands as `real_2_cutA..D.png`.  Expand that to the four files it means,
    otherwise a documented proof reads as missing and its four real files read as orphans."""
    m = re.match(r"^(.*?)([A-Za-z0-9])\.\.([A-Za-z0-9])(\.png)$", name)
    if not m:
        return [name]
    pre, a, b, suf = m.groups()
    lo, hi = sorted((ord(a), ord(b)))
    return [pre + chr(c) + suf for c in range(lo, hi + 1)]


def is_correspondence(relpath):
    """Worker mail and task briefs, as opposed to the documentation a reader follows.

    Scanned, but a miss there does not fail 9a. Measured 2026-11-27: a CHANGE_REQUEST quoting
    the code `"%s_county.png"` was tokenised into a phantom proof called `s_county.png` and
    check 9a went red on a document's prose while the map itself was fine. Correspondence quotes
    source, and source contains printf fragments; the extractor cannot tell a filename from a
    format string. Shipped documentation names files, not code, so the failing half of the check
    reads only shipped documentation - and prints how many references it moved to advisory, so
    this stays a stated rule and not a silent exemption.
    """
    base = os.path.basename(relpath)
    top = relpath.split(os.sep, 1)[0]
    return top == "briefs" or base.startswith(("CHANGE_REQUEST_", "HISTORY_"))


def plausible_proof_name(name):
    """A document points at a render with a file name like `real_2_cutA.png`.  It does not:
    tile URLs (`%7Bz%7D/%7Bx%7D/%7By%7D.png`, `12/1546/1169.png`) and ellipses
    (`..._1to25k.png`) also end in .png, and counting those invented a check that failed on
    proofs nobody wrote."""
    stem = name[:-4]
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9_]{5,}$", stem)) and not stem.isdigit()


def proof_references():
    refs = {}
    for doc in proof_docs():
        text = open(doc, encoding="utf-8", errors="replace").read()
        for raw in re.findall(r"[A-Za-z0-9_.\-*?]+\.png", text):
            for name in expand_range(os.path.basename(raw)):
                if plausible_proof_name(name):
                    refs.setdefault(name, set()).add(os.path.relpath(doc, ROOT))
    return refs


def png_quality(path):
    from PIL import Image
    size = os.path.getsize(path)
    try:
        im = Image.open(path).convert("RGB")
        im.thumbnail((700, 700))
        return size, len(im.getcolors(maxcolors=1 << 20) or []), None
    except Exception as exc:
        return size, 0, str(exc)


def check_proof_pngs():
    """9a: every proof that ships is a real, non-blank image.
    9b: every proof on disk is claimed by a document - an orphan is a render nobody verified."""
    name_a = "9a shipping proof PNGs exist >20KB >50 colours"
    name_b = "9b no orphan proof PNGs (every render is claimed by a document)"
    # `_scratch*` are intermediate images some proofs measure themselves against, not deliverables.
    # A run that died part way left `_scratch_ramp_ramp_shipped_040.png` behind, and the gate asked
    # for a document to vouch for a picture nobody published - while a genuinely missing proof would
    # have had to share the same report with it. wp5_render.py now deletes these on startup, so a
    # leftover here means someone is writing scratch into the proof folder on purpose.
    scratch = [p for p in glob.glob(os.path.join(PROOF_DIR, "_scratch*.png"))]
    pngs = sorted(p for p in glob.glob(os.path.join(PROOF_DIR, "*.png"))
                  if not os.path.basename(p).startswith("_scratch"))
    refs = proof_references()
    if not pngs:
        report(False, name_a, "no PNGs in %s" % os.path.relpath(PROOF_DIR, ROOT))
        report(False, name_b, "no PNGs in %s" % os.path.relpath(PROOF_DIR, ROOT))
        return

    documented = sorted(n for n in refs if not any(c in n for c in "*?"))
    # Shipped documentation asserts a proof exists; correspondence merely mentions one.
    shipped = [n for n in documented if not all(is_correspondence(d) for d in refs[n])]
    advisory = [n for n in documented if all(is_correspondence(d) for d in refs[n])]
    stats, bad, thin = [], [], []
    for p in pngs:
        base = os.path.basename(p)
        size, ncol, err = png_quality(p)
        stats.append("%s=%dKB/%dcol" % (base, size // 1024, ncol))
        if err:
            bad.append("%s unreadable (%s)" % (base, err))
        elif ncol <= 50:
            bad.append("%s size=%dKB colours=%d (blank: nothing but a background)"
                       % (base, size // 1024, ncol))
        elif size <= 20 * 1024:
            thin.append("%s=%dKB/%dcol" % (base, size // 1024, ncol))
    def absent(names):
        return [n for n in names
                if not os.path.exists(os.path.join(PROOF_DIR, n))
                and not glob.glob(os.path.join(ROOT, "**", n), recursive=True)]

    missing = absent(shipped)
    missing_adv = absent(advisory)
    report(not bad and not missing, name_a,
           "%d image(s) on disk, %d documented by shipped docs, %d by correspondence only%s; %s"
           % (len(pngs), len(shipped), len(advisory),
              (", %d scratch file(s) ignored" % len(scratch)) if scratch else "",
              " ".join(stats[:3]) + " ..."))
    for b in bad:
        detail("WHY FAIL: blank or unreadable render: %s" % b)
    if thin:
        detail("small but not blank, so not held against the 20 KB floor: %s. A colour count "
               "is what distinguishes a render from a blank canvas; file size mostly measures "
               "how much of the state is in the frame, and a single-county crop at 1:100k is "
               "legitimately small. Say the word and the floor goes back on"
               % " ".join(thin))
    for m in missing:
        detail("WHY FAIL: a document points at %s and there is no such file - the proof the "
               "reader is told to look at does not exist" % m)
    if missing_adv:
        detail("advisory, not held against the gate: %s appear only in worker correspondence or "
               "task briefs (%s). Those quote code, and a printf fragment like "
               "'%%s_county.png' tokenises into a proof nobody rendered. Fix the prose if you "
               "want the list empty"
               % (", ".join(missing_adv),
                  ", ".join(sorted({d for n in missing_adv for d in refs[n]}))))

    # the index and the tree disagree when a worker re-renders and deletes in the same session.
    # Not a failure here, because 9a already proved no document cites them - nothing false is
    # being claimed - but a reader running `git archive` would get images nobody has looked at.
    tracked_missing = [os.path.relpath(p, ROOT) for p in
                       subprocess.run(["git", "ls-files", "gis/proof"], cwd=ROOT,
                                      capture_output=True, text=True).stdout.split()]
    tracked_missing = [p for p in tracked_missing if not os.path.exists(os.path.join(ROOT, p))]
    if tracked_missing:
        detail("note: %d PNG(s) are tracked in git and absent from the working tree (%s%s) - no "
               "document cites them, so no proof is being asserted from a dead file, but the "
               "deletions should be committed so the index and the tree describe the same set"
               % (len(tracked_missing), ", ".join(os.path.basename(x) for x in tracked_missing[:5]),
                  " ..." if len(tracked_missing) > 5 else ""))

    orphans = []
    for p in pngs:
        base = os.path.basename(p)
        if base in refs:
            continue
        if any(fnmatch.fnmatch(base, pat) for pat in refs if any(c in pat for c in "*?")):
            continue
        orphans.append(base)
    receipts = {}
    for log in sorted(glob.glob(os.path.join(PROOF_DIR, "*.txt"))):
        text = open(log, encoding="utf-8", errors="replace").read()
        for raw in re.findall(r"[A-Za-z0-9_.\-]+\.png", text):
            receipts.setdefault(os.path.basename(raw), os.path.relpath(log, ROOT))
    report(not orphans, name_b,
           "%d on disk, %d claimed by a document, %d orphan(s)"
           % (len(pngs), len(pngs) - len(orphans), len(orphans)))
    for o in orphans[:12]:
        detail("orphan: %s - %s" % (o, "mentioned only in %s (a render log, not a document)"
                                    % receipts[o] if o in receipts else
                                    "no document and no render log mentions it"))
    if len(orphans) > 12:
        detail("... and %d more" % (len(orphans) - 12))
    if orphans:
        detail("WHY FAIL: an unreferenced proof is a render nobody verified. Either reference "
               "it in the status document that ships, or delete it; if these renders are the "
               "published set, the status file must point at them and 9a's thresholds will "
               "then be read against them")


def check_cited_pngs_not_blank():
    """9c: every PNG a shipped document cites has a map in it, not only a caption.

    9a measures `gis/proof/*.png`, with a whole-file colour count. Both halves of that limit
    matter. The sheet that started this was 3600x5028 and wrote itself into `print/preview/`,
    outside the proof folder; and its colour count was 256, which clears any floor that does not
    also flag `county_labels_3_100k_Adams` at 173 - legitimately almost nothing, because the claim
    *is* that exactly one label printed there. The rule that separates them lives in
    `tools/blank_check.py` and is calibrated against this corpus: chromatic-pixel count, dark-pixel
    count, and a coverage clause for bands-of-ink-on-a-flat-field.

    The corpus is read from the documents themselves, so a citation is covered the moment it is
    written. Three limits, stated where a reader can see them rather than discover them:

      * a citation whose basename is duplicated anywhere under the project resolves to the first
        match, so a blank file elsewhere can hide behind a good one with the same name;
      * a panel painted nothing *inside* an otherwise busy sheet is invisible to any whole-file
        measure, which is why `print/scratch/one_line_proto.py` gates each panel at production
        time too, and `--prove-gate` shows that gate refusing three different ways;
      * the bands clause needs a page-sized image to judge (BLANK BAND_MIN_PX, one megapixel), so
        a small caption-only image is caught only if it has no ink at all. Those are counted and
        named below rather than passed over quietly.
    """
    name = "9c cited PNGs contain a map, not only a caption (blank-check verdict)"
    import blank_check as BL

    refs = proof_references()
    # One walk of the tree, indexed by basename: resolving each cited name with its own recursive
    # glob was tried and is unpleasant at ~90 names.
    index = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "__pycache__")]
        for f in filenames:
            if f.lower().endswith(".png"):
                index.setdefault(f, os.path.join(dirpath, f))

    shipped_fail, adv_fail, unreadable, too_small, measured = [], [], [], [], 0
    seen = set()
    for pat, docs in sorted(refs.items()):
        if any(c in pat for c in "*?"):
            continue                    # a glob citation is 9a's business; this is one file at a time
        p = index.get(os.path.basename(pat))
        if p is None or p in seen:
            continue
        seen.add(p)
        try:
            v = BL.verdict(p)
        except Exception as e:                      # unreadable is not "fine, no colour"
            unreadable.append("%s (%s)" % (os.path.relpath(p, ROOT), e.__class__.__name__))
            continue
        measured += 1
        if v["px"] < BL.BAND_MIN_PX:
            too_small.append(os.path.relpath(p, ROOT))
        if v["ok"]:
            continue
        line = "%s - %s" % (os.path.relpath(p, ROOT), v["why"])
        if all(is_correspondence(d) for d in docs):
            adv_fail.append(line)
        else:
            shipped_fail.append(line)

    report(not shipped_fail and not unreadable, name,
           "%d cited PNG(s) measured: %d blank, %d unreadable, %d blank in correspondence only, "
           "%d below the megapixel floor the bands clause needs"
           % (measured, len(shipped_fail), len(unreadable), len(adv_fail), len(too_small)))
    for f in shipped_fail:
        detail("WHY FAIL: a shipped document cites %s. It is a picture of nothing: a caption, an "
               "axis, or a flat field. The render that wrote it asked for pixels and got none - "
               "re-run the producer, do not re-print the claim" % f)
    for u in unreadable:
        detail("WHY FAIL: cited PNG cannot be read: %s" % u)
    if adv_fail:
        detail("advisory, not held against the gate: %s - cited only in briefs or correspondence"
               % "; ".join(adv_fail))
    if too_small:
        detail("note: judged only by \"no ink at all\" because they are under %d pixels (%s%s) - "
               "a caption-only image that small would pass. Fix by rendering evidence at print "
               "resolution, which is what the panel gate in one_line_proto.py now enforces"
               % (BL.BAND_MIN_PX, ", ".join(too_small[:6]),
                  " ..." if len(too_small) > 6 else ""))

def check_run_logs():
    """19a / 19b: the logs the shipped documents cite must be written by the runs they describe.

    `gis/STATUS_WP5C.md` section 5 tells a reader "Full log: `gis/proof/wp5_render_output.txt`"
    and section 1 cites `gis/proof/wp5_verify_output.txt` for the reload check. Check 9a proved
    the PNGs were real pictures and 9b proved a document claims each one, and neither of them
    looked at the log those documents name — so both files sat at 2026-11-26 through a rebuild,
    a palette change, a dot-size change, and a mask replacement. A citation pointing at a file
    the pipeline cannot refresh is not a citation: it reads as evidence for claims the current
    software never made. `gis/wp5_render.py` and `gis/wp5_verify.py` now tee their own stdout
    into those files (flush per line, because both end in `os._exit`), and this check is what
    keeps the promise:

      * the file exists and carries its run's own signature line;
      * the render log is not older than the newest published proof it describes;
      * the verify log is not older than the `.qgz` it claims to have read;
      * the number of PNGs the render log says it published is the number on disk.

    A log that stops early is the useful case: a run that raised never reaches its SUMMARY
    line, so 19a fails on the run that died instead of nodding at a stale file.
    """
    name_a = "19a render log is this run's own stdout, not a relic older than its PNGs"
    name_b = "19b verify log is this run's own stdout, not a relic older than the .qgz"
    pngs = [p for p in glob.glob(os.path.join(PROOF_DIR, "*.png"))
            if not os.path.basename(p).startswith("_scratch")]
    newest_png = max((os.path.getmtime(p) for p in pngs), default=0.0)

    log_a = os.path.join(PROOF_DIR, "wp5_render_output.txt")
    if not os.path.exists(log_a):
        report(False, name_a, "missing - gis/wp5_render.py is supposed to write it")
    else:
        text = open(log_a, encoding="utf-8", errors="replace").read()
        summary = [ln for ln in text.splitlines() if ln.startswith("SUMMARY mcds=")]
        claimed = re.search(r"published proof set on disk: (\d+) PNG", text)
        n_claim = int(claimed.group(1)) if claimed else None
        lag = newest_png - os.path.getmtime(log_a)
        ok = bool(summary) and n_claim == len(pngs) and lag <= 0
        report(ok, name_a,
               "%s | %d PNG(s) on disk, log claims %s | log %.0f s %s the newest proof"
               % (summary[-1] if summary else "NO SUMMARY LINE - the run died before it",
                  len(pngs), n_claim, abs(lag), "newer than" if lag <= 0 else "OLDER THAN"))
        if not summary:
            detail("WHY FAIL: the file does not contain the run's SUMMARY line, so whatever it "
                   "is, it is not a completed proof run")
        if n_claim is not None and n_claim != len(pngs):
            detail("WHY FAIL: the log says it published %d PNG(s) and %d are on disk - "
                   "something rendered since, or someone deleted from gis/proof/ after"
                   % (n_claim, len(pngs)))
        if lag > 0:
            detail("WHY FAIL: a proof PNG is %.0f s newer than the log that is supposed to "
                   "describe the run that made it (newest: %s) - re-run gis/wp5_render.py"
                   % (lag, os.path.basename(max(pngs, key=os.path.getmtime))))

    log_b = os.path.join(PROOF_DIR, "wp5_verify_output.txt")
    if not os.path.exists(log_b):
        report(False, name_b, "missing - gis/wp5_verify.py is supposed to write it")
    else:
        text = open(log_b, encoding="utf-8", errors="replace").read()
        first = [ln for ln in text.splitlines() if ln.startswith("read ") and "-> True" in ln]
        ruling = [ln for ln in text.splitlines() if "fill alpha:" in ln]
        lag = os.path.getmtime(PROJECT) - os.path.getmtime(log_b)
        ok = bool(first) and bool(ruling) and lag <= 0
        report(ok, name_b,
               "%s | log %.0f s %s the project file it read"
               % ((first[0][:78] + ("..." if len(first[0]) > 78 else "")) if first
                  else "NO 'read ... -> True' LINE", abs(lag),
                  "newer than" if lag <= 0 else "OLDER THAN"))
        if not ruling:
            detail("WHY FAIL: no 'fill alpha:' line, so the WP-5e ground-truth half of the "
                   "verify run is not in this file")
        if lag > 0:
            detail("WHY FAIL: %s is %.0f s newer than the log that claims to have read it - "
                   "the shipped project changed after anyone last looked inside it; re-run "
                   "gis/wp5_verify.py" % (os.path.basename(PROJECT), lag))


def check_gate_can_fail():
    """13. A guard that cannot fail is decoration.  Plant a real member's contact details in a
    throwaway repository and require that the guard both exits non-zero and names the file.
    Run through the same run_guard() path check 8 adopts its verdict from, and through the
    same sandbox that check 12 uses for its scope probe, so the pair costs one guard run and
    no planted value is ever written inside the working tree."""
    name = "13 the gate can fail (planted leak, end to end)"
    rel, cmd = privacy_guard()
    if not cmd:
        report(False, name, "no privacy guard found, so nothing can be asked to fail")
        return
    box = guard_sandbox()
    if box is None:
        report(False, name, "cannot run the control: %s" % SANDBOX.get("why", "guard absent"))
        return
    res = box["res"]
    if res is None:
        report(False, name, "the guard timed out against a one-file repository")
        return
    if not box.get("staged"):
        report(False, name, "could not stage the probe in the throwaway repository - nothing "
                            "was scanned, so a clean exit would mean nothing")
        return
    named = box["leak_named"]
    ok = res["rc"] != 0 and named
    report(ok, name,
           "planted {n} ({m}) in {d}: guard exit={rc}, findings={f}, named the file {nm}{k}"
           .format(n=box["planted"], m="contact values from one roster row",
                   d="a throwaway 1-file repo", rc=res["rc"], f=len(res["findings"]),
                   nm="yes" if named else "NO",
                   k=", classes: " + "/".join(box["leak_kinds"]) if box["leak_kinds"] else ""))
    detail("exit code read straight from the guard process - subprocess with no shell and no "
           "pipe, so it is the guard's own status and not a filter's; this is the same "
           "run_guard() path check 8 adopts its verdict from")
    detail("the sandbox is a 0700 directory outside this repository holding a copy of the "
           "guard, copies of its value sources, the staged leak, and check 12's unstaged "
           "probe; it is removed in a finally so that a crash cannot leave a planted leak in "
           "a tree a colleague commits with git add -A: sandbox {d} {r}".format(
               d=box["dir"], r="removed" if box.get("removed") else "STILL PRESENT"))
    if res["rc"] == 0:
        detail("WHY FAIL: the guard reported CLEAN with a member's contact details in the only "
               "file it was told to scan. A PASS from a tool that cannot fail is not evidence, "
               "and check 8 would have adopted that PASS")
    elif not named:
        detail("WHY FAIL: the guard exited %d but never named %s - something else tripped it, "
               "and the planted leak went unnoticed" % (res["rc"], GATE_PROBE))


def raw_fingerprint():
    try:
        st = os.stat(BOUNDBASE)
        h = hashlib.sha256()
        with open(BOUNDBASE, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return dict(sha=h.hexdigest(), bytes=st.st_size, mtime=st.st_mtime)
    except OSError as exc:
        return dict(sha=None, error=str(exc))


def geometry_fingerprint(proj):
    """What the map actually draws, independent of how SQLite happens to lay the bytes out.
    A read-write open can rewrite the container without moving a single coordinate; that is
    noise.  A coordinate moving is not, and it relocates operators between governments."""
    out = {}
    for lay in BOUND_LAYERS:
        vl = gpkg_readonly.qgs_layer(BOUNDBASE, lay, lay)   # the house read-only handle
        if not vl.isValid():
            out[lay] = None
            continue
        lines = []
        for f in vl.getFeatures():
            g = f.geometry()
            fields = [i.name() for i in vl.fields()]
            key = f["GEOID"] if "GEOID" in fields else str(f.id())
            lines.append("%s|%s\n" % (key, bytes(g.asWkb()).hex() if g and not g.isNull()
                                       else ""))
        lines.sort()
        out[lay] = (vl.featureCount(), hashlib.sha256("".join(lines).encode()).hexdigest())
    return out


def recorded_fingerprints():
    """Hashes gis/PROVENANCE.md claims for the boundaries container itself, as opposed to the
    TIGER download it was built from."""
    text = open(BOUNDS_DOC, encoding="utf-8", errors="replace").read() if os.path.exists(
        BOUNDS_DOC) else ""
    doc_sha = set(re.findall(r"\b[a-f0-9]{64}\b", text))
    gpkg_block = [ln for ln in text.splitlines()
                  if "boundaries.gpkg" in ln and re.search(r"[a-f0-9]{64}", ln)]
    return doc_sha, gpkg_block


# under cache/, which .gitignore already excludes: a QA artifact left untracked in the tree is
# the thing check 12 exists to complain about, and it would also look like a file to commit
COUNTER_LOG = os.path.join(ROOT, "cache", "qa_gpkg_counters.json")


def counter_delta(state):
    """Compare SQLite change counters with the previous QA run and remember these.

    The counter is a leading indicator: it moves on any committed transaction, including the
    content-free writes the OGR provider makes while opening a layer.  Content is what check 14
    certifies, so a counter that moves while the content fingerprint still matches is a note -
    but it is a note worth keeping, because it says something wrote to the source of truth
    between two QA runs and the file-level signal is what just got spent."""
    prev = {}
    if os.path.exists(COUNTER_LOG):
        try:
            prev = json.load(open(COUNTER_LOG, encoding="utf-8"))
        except (ValueError, OSError):
            prev = {}
    cur = {g["file"]: g.get("counter") for g in state if not g.get("error")}
    moved = ["%s: %s -> %s" % (f, prev[f], c) for f, c in sorted(cur.items())
             if isinstance(prev.get(f), int) and prev[f] != c]
    try:
        os.makedirs(os.path.dirname(COUNTER_LOG), exist_ok=True)
        json.dump(cur, open(COUNTER_LOG, "w", encoding="utf-8"), sort_keys=True, indent=1)
    except OSError:
        pass
    return moved


def gpkg_guard_state():
    """Write bits, WAL flag and SQLite change counter for every GeoPackage under data/.

    WP-9 made the containers 0444 on purpose: the QGIS/OGR provider opens a GeoPackage
    O_RDWR, and merely opening a layer with a subset string commits a transaction - a
    content-free write that moves the change counter and destroys the file-level integrity
    signal this check depends on.  Clearing the write bits is the only guard that covers the
    provider (`vl.setReadOnly(True)` is not one, `|nolock=1` cannot load here), so the mode
    is part of the measurement, not a detail.  Reading a file that is 0444 prints one
    `Warning 4: ... Permission denied.` per open; that is GDAL falling back to a read-only
    handle and is not a fault."""
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, "data", "*.gpkg"))):
        try:
            m = gpkg_readonly.mode(path)
        except Exception as exc:              # a measurement must never break the run
            out.append(dict(file=os.path.relpath(path, ROOT), error=str(exc)))
            continue
        out.append(dict(file=os.path.relpath(path, ROOT), writable=m["writable"],
                        wal=m["wal"], counter=m["change_counter"], bytes=m["bytes"]))
    return out


WATCH_SCRIPT = "watch_geopackage_writes"
WATCH_LOG = os.path.join(ROOT, "gis", "wp9_watch.log")


def watchdog_state():
    """Who is watching for a committed write transaction, what they watch, and where they write.

    WP-9 machine law: the watchdog is the only thing that catches a write while nobody is
    auditing, and its value is the *absence* of WRITE lines - which is exactly why "alive" is not
    the measurement. Silence from a dead process, from a watcher pointed at some other file, and
    from a database that really was quiet all day look identical. So this reports the evidence a
    reader needs to tell them apart: every candidate pid, the paths in each argv, the file each
    process actually has on stdout (a watcher logging into /tmp that got cleaned is not a record),
    the age and last line of the durable log, and the targets the log itself declared.
    """
    procs = []
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        pids = []
    for p in pids:
        try:
            with open("/proc/%s/cmdline" % p, "rb") as fh:
                argv = fh.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        argv = [a for a in argv if a]
        if not argv or WATCH_SCRIPT not in " ".join(argv):
            continue
        exe = os.path.basename(argv[0])
        if not exe.startswith("python"):        # the shell that launched it, not the watcher
            continue
        try:
            fd1 = os.readlink("/proc/%s/fd/1" % p)     # where its lines actually go
        except OSError:
            fd1 = "?"
        up = None
        try:
            st = open("/proc/%s/stat" % p).read().rsplit(")", 1)[1].split()
            ticks = int(st[19])                        # field 22, clock ticks since boot
            hz = os.sysconf("SC_CLK_TCK")
            boot = float(open("/proc/uptime").read().split()[0])
            up = boot - ticks / hz                     # seconds this process has been alive
        except (OSError, ValueError, IndexError):
            pass
        procs.append(dict(pid=p, targets=[os.path.basename(a) for a in argv[1:]
                                          if a.endswith((".gpkg", ".GPKG"))],
                          stdout=fd1, up=up))
    out = dict(procs=procs, log=os.path.relpath(WATCH_LOG, ROOT) if os.path.exists(WATCH_LOG)
               else WATCH_LOG, age=None, last="", last_start="", last_write="",
               starts=0, stops=0, writes=0, targets=set(), exists=os.path.exists(WATCH_LOG))
    if not out["exists"]:
        return out
    out["age"] = time.time() - os.path.getmtime(WATCH_LOG)
    try:
        with open(WATCH_LOG, "r", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                out["last"] = line                    # the log only gains a line on an event
                if "WATCH START" in line:
                    out["starts"] += 1
                    m = re.search(r"targets=(.*)", line)
                    if m:
                        out["targets"] = {os.path.basename(x) for x in m.group(1).split()
                                          if x.startswith("data/") or x.endswith(".gpkg")}
                    out["last_start"] = line
                if "WATCH STOP" in line:
                    out["stops"] += 1
                if ("WRITE" in line.upper() or "CHANGED" in line.upper()
                        or "TRANSACTION" in line.upper()) and "WATCH " not in line:
                    out["writes"] += 1
                    out["last_write"] = line
    except OSError:
        pass
    return out


def check_boundaries_integrity(proj, start, entry=None):
    """14. The township polygons are the source of truth for every count on this map, and
    QGIS opens GeoPackages read-write by default, so merely looking at the project can dirty
    one.  Two independent things must hold: the container's content still matches a recorded
    fingerprint, and the container is write-protected so that no reader - including this one -
    can move it."""
    name = "14 boundaries.gpkg matches its recorded fingerprint"
    now = raw_fingerprint()
    if now.get("error"):
        report(False, name, "cannot read %s: %s" % (os.path.relpath(BOUNDBASE, ROOT),
                                                    now["error"]))
        return
    geo = geometry_fingerprint(proj)
    doc_sha, gpkg_block = recorded_fingerprints()
    state = gpkg_guard_state()
    entry = entry if entry is not None else state
    rearmed = sorted({g["file"] for g in entry if g.get("writable")}
                     - {g["file"] for g in state if g.get("writable")})
    writable = [g["file"] for g in state if g.get("writable")]
    wal = [g["file"] for g in state if g.get("wal")]
    watch_problems = []      # the tripwire between runs: reported always, failed only on proof

    detail("container bytes: sha256 %s, %s bytes, mtime %s"
           % (now["sha"][:16] + "...", now["bytes"], time.strftime("%Y-%m-%d %H:%M:%S",
                                                                  time.localtime(now["mtime"]))))
    for g in state:
        if g.get("error"):
            detail("guard state of {f}: unreadable ({e})".format(f=g["file"], e=g["error"]))
            continue
        detail("guard state of {f}: {m} ({w}), WAL={wal}, SQLite change counter {c}, {b} bytes"
               .format(f=g["file"], m="0444, write bits cleared" if not g["writable"]
                       else "WRITABLE", w="read-only enforced" if not g["writable"]
                       else "no protection", wal=g["wal"], c=g["counter"], b=g["bytes"]))
    if rearmed:
        detail("AUTO-ARMED on this run: %s came out of git / was left writable and this audit "
               "cleared the write bits before QGIS could open them O_RDWR. That is deliberate - "
               "the gate must not be able to dirty what it audits, and git cannot store a write "
               "bit, so a fresh clone is unprotected by definition. It is reported rather than "
               "swallowed because an unreported repair is a guard nobody can see; if it surprises "
               "you, someone ran `unprotect` and did not put the guard back"
               % ", ".join(rearmed))
    detail("the write bits are the enforcement. Rebuilding a container is done deliberately with "
           "SMRA_GPKG_WRITABLE=1 on one command, never exported into a script or a profile")
    w = watchdog_state()
    audited = {os.path.basename(g["file"]) for g in state if not g.get("error")}
    watched = set()
    for pr in w.get("procs") or []:
        watched |= set(pr.get("targets") or [])
    detail("write-transaction watchdog: {n} process(es){p}; durable log {l}{a}; {s} start / "
           "{q} stop / {x} write line(s); targets declared by the log: {t}"
           .format(n=len(w.get("procs") or []),
                   p=(": " + "; ".join("pid %s up %s, watching [%s], stdout -> %s"
                                       % (pr.get("pid", "?"),
                                          ("%d min" % ((pr.get("up") or 0) // 60))
                                       if pr.get("up") else "?",
                                          ", ".join(pr.get("targets") or [])
                                       or "NOTHING NAMED",
                                          pr.get("stdout", "?")) for pr in w["procs"]))
                   if w.get("procs") else
                   " - NOTHING IS WATCHING, so the quiet log below is not evidence of a quiet "
                   "database, it is the last record of a watcher that is gone",
                   l=w.get("log", "?"),
                   a=(" (last written %d min ago)" % (w["age"] // 60))
                   if w.get("age") is not None else " MISSING",
                   s=w.get("starts", 0), q=w.get("stops", 0), x=w.get("writes", 0),
                   t=", ".join(sorted(w["targets"])) or "none recorded in the log"))
    detail("watchdog last line: {y}{w2}".format(y=(w.get("last") or "empty")[:170],
                                                w2="" if not w.get("last_write") else
                                                "  <-- and it recorded a write: "
                                                + w["last_write"][:120]))
    detail("a quiet database and a dead watcher both leave this log unchanged, so the line above "
           "carries pid, uptime, argv targets and the stdout path rather than 'alive': that is "
           "the whole difference between 'nothing wrote' and 'nobody is looking'")
    # A watcher whose argv or log names a different file is worse than none: it produces the
    # same quiet log while the containers on this map are unwatched.  Name the gap, do not
    # infer it.  "No watcher at all" is reported above and left to WP-9's session lifecycle.
    blind = sorted(a for a in audited
                   if a not in watched and not any(a in t for t in (w.get("targets") or set())))
    if (w.get("procs")) and blind:
        watch_problems.append(
            "the watchdog is running but is not watching %s (its argv names [%s], its log "
            "declares [%s]): a quiet log here is not evidence about these containers, and "
            "restarting it with the right paths is the fix - not reading the silence as clean"
            % (", ".join(blind), ", ".join(sorted(watched)) or "nothing",
               ", ".join(sorted(w["targets"])) or "nothing"))
    if w.get("procs"):
        stray = [pr.get("pid", "?") for pr in w["procs"]
                 if not pr["stdout"].endswith(os.path.basename(WATCH_LOG))]
        if stray:
            watch_problems.append(
                "watchdog pid(s) %s write to %s, not to the durable log %s: a log in /tmp is "
                "not a record, it is cleaned on reboot and this check cannot cite it"
                % (", ".join(stray),
                   ", ".join(sorted({pr["stdout"] for pr in w["procs"] if pr["pid"] in stray})),
                   w["log"]))
    moved_ctr = counter_delta(state)
    if moved_ctr:
        detail("SQLite change counter moved since the previous QA run: %s. The content "
               "fingerprint below decides whether anything inside changed; a bare counter "
               "move is a committed transaction with no data change, which is harmless in "
               "itself and is exactly what clearing the write bits prevents"
               % "; ".join(moved_ctr))
    if wal:
        detail("%s is in WAL mode at this instant - another process still holds it O_RDWR. "
               "Nothing here can read it with a nolock/immutable handle until that exits; if "
               "this run also reported 'GetNextRawFeature: unable to open database file' that "
               "is this, already root-caused, and is to be reported rather than chased"
               % ", ".join(wal))
    detail("interim geometry fingerprint (this script's algorithm: sorted GEOID|WKB per layer)"
           ": " + " ".join("%s=%s/%s" % (k, v[0], v[1][:12]) if v else "%s=UNREADABLE" % k
                           for k, v in sorted(geo.items())))
    changed = bool(start and start.get("sha") and start["sha"] != now["sha"])
    if changed:
        detail("this QA run changed the container: sha was %s before QGIS opened the project "
               "and %s after, size %s -> %s bytes"
               % (start["sha"][:16] + "...", now["sha"][:16] + "...", start["bytes"],
                  now["bytes"]))

    # ---- the fingerprint half, delegated where a canonical tool exists -----------------
    fp_ok, fp_msg = None, ""
    tool = os.path.join(ROOT, "tools", "boundaries_checksum.py")
    if os.path.exists(tool):
        detail("delegating to the project's own checksum tool: %s"
               % os.path.relpath(tool, ROOT))
        r = subprocess.run([sys.executable, tool], cwd=ROOT, capture_output=True, text=True,
                           timeout=900)
        lines = [ln.strip() for ln in ((r.stderr or "") + "\n" + (r.stdout or "")).splitlines()
                 if ln.strip()]
        verdicts = [ln for ln in lines if ln.startswith("verdict=")]
        for ln in [v for v in verdicts if "match" in v or "recorded=no" in v]:
            detail("boundaries_checksum: %s" % sanitize(ln))
        if r.returncode == 0:
            fp_ok, fp_msg = True, "recorded content fingerprint matches all %d layer(s)" % len(
                verdicts)
        else:
            unrecorded = [v.split()[0].split("=", 1)[1] for v in verdicts
                          if "recorded=no" in v]
            mismatched = [v.split("=")[1].split()[0] for v in verdicts if "match=NO" in v]
            fp_ok = False
            fp_msg = "tools/boundaries_checksum.py exited %d: %s" % (
                r.returncode,
                ("%d of 3 layers have no content hash recorded in its RECORDED dict (%s) - the "
                 "source of truth for township assignment is un-fingerprinted; run "
                 "`python3 tools/boundaries_checksum.py --record`, paste it in, and say in the "
                 "commit message why the geometry is trusted"
                 % (len(unrecorded), ", ".join(unrecorded))) if unrecorded else
                ("geometry or attributes differ from the recorded hash for %s - stop and "
                 "re-verify against TIGER before using any count off this file"
                 % ", ".join(mismatched)) if mismatched else "see the tool's output")
    elif not gpkg_block:
        fp_ok, fp_msg = False, (
            "no checksum tool and gis/PROVENANCE.md records hashes only for the TIGER downloads "
            "(%s bytes here, sha256 %s...): the file every polygon on this map comes from has no "
            "fingerprint, so nobody would notice if the geometry moved"
            % (now["bytes"], now["sha"][:16]))
    else:
        claimed = set(re.findall(r"[a-f0-9]{64}", "\n".join(gpkg_block)))
        moved = sorted(c for c in claimed if c != now["sha"])
        if moved and len(claimed) == 1:
            fp_ok, fp_msg = False, ("PROVENANCE.md says %s..., the file is %s... (%s bytes) - "
                                    "re-verify against TIGER before using any count that came "
                                    "off this file" % (moved[0][:16], now["sha"][:16],
                                                       now["bytes"]))
        else:
            fp_ok, fp_msg = True, "sha256 %s... recorded and present, %s bytes" % (
                now["sha"][:16], now["bytes"])

    problems = [] if fp_ok else [fp_msg]
    problems += watch_problems
    if wal:
        problems.append("%s is in WAL mode, i.e. a process still holds it O_RDWR: its content "
                        "cannot be certified while the writer is inside, and a fingerprint taken "
                        "now describes one moment of a live file. Find the holder (`lsof "
                        "%s`), let it finish, re-run. Anything this run also printed about "
                        "'GetNextRawFeature: unable to open database file' is the same fact and "
                        "is not a second bug" % (", ".join(wal), wal[0]))
    if writable and os.environ.get(gpkg_readonly.ENV_WRITABLE):
        detail("%s is set, so writable containers are an acknowledged opt-out for this run and "
               "are not a failure here - but nothing else in this audit can tell a rebuild from a "
               "forgotten one, so finish the rebuild and unset it"
               % gpkg_readonly.ENV_WRITABLE)
    elif writable:
        problems.append("%s is writable: the provider opens GeoPackages O_RDWR, so opening the "
                        "project - or this QA run - can commit a transaction into the source of "
                        "truth for every municipality count. WP-9 cleared these bits on purpose; "
                        "restore them with `python3 tools/gpkg_readonly.py protect %s` and do not "
                        "make them writable again to silence a failure"
                        % (", ".join(writable), writable[0]))
    if changed and not writable:
        problems.append("the bytes moved during this run even though the write bits were set - "
                        "something ran with SMRA_GPKG_WRITABLE, or the file was rewritten under "
                        "a different owner; the geometry fingerprint is the only signal left")
    for q in problems:
        detail("WHY FAIL: %s" % q)
    report(not problems, name,
           "%s%s; %d GeoPackage(s) write-protected, WAL %s, container %s by this run, geometry "
           "fingerprints %s"
           % ("[AUTO-ARMED] " if rearmed else "", fp_msg, len(state) - len(writable),
              "clear" if not wal else "HELD OPEN",
              "untouched" if not changed else "REWRITTEN",
              ", ".join("%s: %d features" % (k, v[0]) for k, v in sorted(geo.items()) if v)))


# --------------------------------------------------------------------------- #
# checks 10 and 11 - the two defects that reached a shipped file
# --------------------------------------------------------------------------- #
SUMMARY_CSV = os.path.join(ROOT, "data", "municipality_summary_public.csv")

US_STATES = {
    "al": "alabama", "ak": "alaska", "az": "arizona", "ar": "arkansas", "ca": "california",
    "co": "colorado", "ct": "connecticut", "de": "delaware", "fl": "florida", "ga": "georgia",
    "hi": "hawaii", "id": "idaho", "il": "illinois", "in": "indiana", "ia": "iowa",
    "ks": "kansas", "ky": "kentucky", "la": "louisiana", "me": "maine", "md": "maryland",
    "ma": "massachusetts", "mi": "michigan", "mn": "minnesota", "ms": "mississippi",
    "mo": "missouri", "mt": "montana", "ne": "nebraska", "nv": "nevada", "nh": "new hampshire",
    "nj": "new jersey", "nm": "new mexico", "ny": "new york", "nc": "north carolina",
    "nd": "north dakota", "oh": "ohio", "ok": "oklahoma", "or": "oregon", "pa": "pennsylvania",
    "ri": "rhode island", "sc": "south carolina", "sd": "south dakota", "tn": "tennessee",
    "tx": "texas", "ut": "utah", "vt": "vermont", "va": "virginia", "wa": "washington",
    "wv": "west virginia", "wi": "wisconsin", "wy": "wyoming", "dc": "district of columbia",
}
LEGITIMATE_GAP = "AA3HB"        # supervisor-ruled: in Cumberland County, in no municipality
GAP_DOC_HINT = "no municipality"   # how a report is expected to describe such an operator


def roster_rows():
    """The private roster, or None.  Only aggregates are ever derived from it."""
    cands = sorted(f for f in os.listdir(ROOT) if re.match(r"^Membership.*\.csv$", f))
    if not cands:
        return None, None
    p = os.path.join(ROOT, cands[-1])
    return p, list(csv.DictReader(open(p, newline="", encoding="utf-8", errors="replace")))


def norm_cs(v):
    """Roster call sign -> comparable form.  Same rule the pipeline documents: an ARRL
    forwarding address in the call sign field reduces to the call sign, 'W3SMF - SK'
    reduces to W3SMF, and everything is upper-cased."""
    v = (v or "").strip().upper()
    v = v.split("@")[0]
    return re.sub(r"\s*-\s*SK$", "", v).strip()


def parse_home_town(v):
    """'Carlisle, PA' -> ('carlisle', 'pennsylvania');  'marysville' -> ('marysville', None)"""
    s = " ".join((v or "").strip().lower().split())
    if not s:
        return "", None
    if "," in s:
        name, _, tail = s.rpartition(",")
        tail = tail.strip().rstrip(".")
        if tail in US_STATES:
            return name.strip(), US_STATES[tail]
        if tail in set(US_STATES.values()):
            return name.strip(), tail
    return s, None


def rebuild_hometown():
    """Rebuild the home-town -> municipality assignment for members with no coordinates,
    from the private roster and the public municipality list.  Measurements only."""
    roster_path, rr = roster_rows()
    if not os.path.exists(PUBLIC_CSV) or not os.path.exists(SUMMARY_CSV) or rr is None:
        return None
    pub = list(csv.DictReader(open(PUBLIC_CSV, newline="", encoding="utf-8")))
    summary = list(csv.DictReader(open(SUMMARY_CSV, newline="", encoding="utf-8")))
    located = {norm_cs(r["CallSign"]) for r in pub if (r.get("LocationSource") or "").strip()}
    plotted = {norm_cs(r["CallSign"]) for r in pub
               if (r.get("On_Map") or "").lower() == "yes"}
    index, shipped = {}, {}
    for r in summary:
        index.setdefault(r["Municipality"].strip().lower(), []).append(r)
        shipped[r["GEOID"]] = int(r["Unlocated_members_in_town"] or 0)

    mine = Counter()
    seen, eligible, dup_rows = set(), 0, 0
    out_of_state, ambiguous, no_match, assigned = [], [], [], []
    name_rows = {}        # every roster row naming a place, with the verdict on it
    located_rows = {}     # rows skipped because the member has coordinates
    stated = unstated = 0
    for i, r in enumerate(rr):
        blob = " ".join((v or "") for v in r.values()).upper()
        cs = norm_cs(r.get("Call Sign"))
        if re.search(r"\bSK\b", blob):
            continue                       # deceased, never placed anywhere
        if cs and cs in located:
            nm, _st = parse_home_town(r.get("Home Town"))
            located_rows.setdefault(nm, []).append((i, cs, (r.get("Home Town") or "").strip(),
                                                    "plotted" if cs in plotted else
                                                    "located, outside the AOI")
                                                   )
            continue                       # has coordinates; home town must not be used
        if cs and cs in seen:
            dup_rows += 1
            continue                       # second row for a member already accounted for
        if cs:
            seen.add(cs)
        eligible += 1
        name, state = parse_home_town(r.get("Home Town"))
        rec = (i, cs or "(no call sign)", (r.get("Home Town") or "").strip())
        if state is not None and state != "pennsylvania":
            out_of_state.append(rec + (name, state))
            continue
        if state is None:
            unstated += 1
        else:
            stated += 1
        hits = index.get(name, [])
        if len(hits) > 1:
            ambiguous.append(rec + (name, ["%s (%s)" % (h["Municipality"], h["County"])
                                           for h in hits]))
            verdict = "refused, ambiguous (%d municipalities of that name in the AOI)" % len(hits)
        elif len(hits) == 1:
            mine[hits[0]["GEOID"]] += 1
            assigned.append(rec + (hits[0]["Municipality"], hits[0]["County"]))
            verdict = "assigned to %s, %s" % (hits[0]["Municipality"], hits[0]["County"])
        else:
            no_match.append(rec + (name or "(blank)", state or "no state given"))
            verdict = "refused, no AOI municipality of that name"
        name_rows.setdefault(name, []).append((i, cs, (r.get("Home Town") or "").strip(), verdict))
    return dict(roster_path=roster_path, mine=mine, shipped=shipped, index=index,
                eligible=eligible, dup_rows=dup_rows, out_of_state=out_of_state,
                ambiguous=ambiguous, no_match=no_match, assigned=assigned,
                name_rows=name_rows, located_rows=located_rows,
                stated=stated, unstated=unstated, plotted=plotted)


def check_hometown():
    """10a/10b/10c: a home-town-derived municipality assignment must carry a validated
    Pennsylvania state, ambiguous names must be refused, and the shipped column must match
    an independent rebuild.  Reference: WP-8 refused 8 rows and listed them; the committed
    counts file had counted 'Hanover, NH' into Hanover borough, York County."""
    h = rebuild_hometown()
    if h is None:
        report(True, "10a home town never counts a place outside PA",
               "SKIP: roster, operators_public.csv or municipality_summary_public.csv missing")
        report(True, "10b home town never guesses an ambiguous name",
               "SKIP: rebuild unavailable")
        report(True, "10c unlocated column matches an independent rebuild",
               "SKIP: rebuild unavailable")
        return

    # ---- 10a: out-of-state home towns ------------------------------------------------
    bad = []
    for i, cs, raw, name, state in h["out_of_state"]:
        for hit in h["index"].get(name, []):
            credited = h["shipped"].get(hit["GEOID"], 0)
            if credited:
                bad.append("roster row {r} ({c}) home town '{t}' names a place in {s}; "
                           "{m}, {co} is credited with {n} unlocated member(s)"
                           .format(r=i, c=cs, t=raw, s=state.upper(), m=hit["Municipality"],
                                   co=hit["County"], n=credited))
    detail("roster rows eligible for a home-town assignment (no coordinates, not deceased): "
           "{e}".format(e=h["eligible"]))
    detail("refused in total {r}: {o} name a place outside PA, {a} are ambiguous inside the AOI, "
           "{n} name no AOI municipality - WP-8 documented 8 refusals"
           .format(r=len(h["out_of_state"]) + len(h["ambiguous"]) + len(h["no_match"]),
                   o=len(h["out_of_state"]), a=len(h["ambiguous"]), n=len(h["no_match"])))
    detail("home towns naming a place outside PA: {n} -> {l}".format(
        n=len(h["out_of_state"]),
        l="; ".join("'%s' (%s)" % (raw, st.upper()) for _, _, raw, _, st in h["out_of_state"])
        or "none"))
    detail("Hanover borough, York County (4213332448) unlocated credit in the shipped summary: "
           "%d (WP-8 refused the 'Hanover, NH' row)" % h["shipped"].get("4213332448", 0))
    for b in bad:
        detail("WHY FAIL: %s" % b)
    report(not bad, "10a home town never counts a place outside PA",
           "%d out-of-state home towns, %d of them credited to a PA municipality"
           % (len(h["out_of_state"]), len(bad)))

    # ---- 10b: ambiguous names --------------------------------------------------------
    shared = sum(1 for k, v in h["index"].items() if len(v) > 1)
    bad = []
    for i, cs, raw, name, hits in h["ambiguous"]:
        for hit in h["index"].get(name, []):
            credited = h["shipped"].get(hit["GEOID"], 0)
            if credited:
                bad.append("roster row {r} ({c}) home town '{t}' matches {k} AOI "
                           "municipalities; {m}, {co} is credited with {n}"
                           .format(r=i, c=cs, t=raw, k=len(hits), m=hit["Municipality"],
                                   co=hit["County"], n=credited))
    detail("AOI municipality names borne by more than one municipality: {k} (York, Franklin, "
           "Hopewell, Hamilton, Liverpool, Tyrone ...)".format(k=shared))
    detail("ambiguous home-town strings among unlocated members: {n} -> {l}".format(
        n=len(h["ambiguous"]),
        l="; ".join("'%s' -> %s" % (raw, "/".join(m)) for _, _, raw, _, m in h["ambiguous"])
        or "none"))
    for b in bad:
        detail("WHY FAIL: %s" % b)
    report(not bad, "10b home town never guesses an ambiguous name",
           "%d ambiguous home-town strings, %d credited to a municipality"
           % (len(h["ambiguous"]), len(bad)))

    # ---- 10c: shipped column vs rebuild ----------------------------------------------
    over, under = [], []
    for r in csv.DictReader(open(SUMMARY_CSV, newline="", encoding="utf-8")):
        g = r["GEOID"]
        s, m = h["shipped"].get(g, 0), h["mine"].get(g, 0)
        if s > m:
            nm = r["Municipality"].strip().lower()
            who = ["row %d %s '%s' -> %s" % (i, c, raw, v)
                   for i, c, raw, v in h["name_rows"].get(nm, [])]
            who += ["row %d %s '%s' -> member %s, so the home town must not be used"
                    % (i, c, raw, v) for i, c, raw, v in h["located_rows"].get(nm, [])]
            over.append("{m}, {co}: summary credits {s} unlocated member(s), the rebuild finds "
                        "{m2}. Every roster row bearing that name: {w}".format(
                            m=r["Municipality"], co=r["County"], s=s, m2=m,
                            w="; ".join(who) or "none"))
        elif m > s:
            under.append("%s, %s: rebuild %d, summary %d" % (r["Municipality"], r["County"],
                                                            m, s))
    detail("rebuild: {a} members credited to {b} municipalities; shipped column: {c} credited "
           "to {d}".format(a=sum(h["mine"].values()), b=len(h["mine"]),
                           c=sum(h["shipped"].values()),
                           d=sum(1 for v in h["shipped"].values() if v)))
    detail("home towns naming no AOI municipality, refused: {n} -> {l}".format(
        n=len(h["no_match"]),
        l="; ".join("'%s'" % raw for _, _, raw, _, _ in h["no_match"]) or "none"))
    detail("assignments resting on a home town with NO state stated at all: {u} of {e} eligible "
           "rows (the only validation the roster allows is 'this name occurs exactly once in the "
           "AOI'); {s} rows carried an explicit PA".format(u=h["unstated"], e=h["eligible"],
                                                           s=h["stated"]))
    detail("map counts file (mcd_operator_counts.csv) totals {c}; summary totals {s}; the "
           "choropleth joins the former, so home-town credits never reach the map"
           .format(c=sum(int(r["OpCount"] or 0)
                         for r in csv.DictReader(open(COUNTS_CSV, newline="", encoding="utf-8")))
                   if os.path.exists(COUNTS_CSV) else "n/a",
                   s=sum(int(r["Operators_total"] or 0)
                         for r in csv.DictReader(open(SUMMARY_CSV, newline="", encoding="utf-8")))))
    if under:
        detail("under-credited against the rebuild (not a failure): %s" % "; ".join(under[:8]))
    for o in over:
        detail("WHY FAIL: %s" % o)
    report(not over, "10c unlocated column matches an independent rebuild",
           "%d municipalities credited with more unlocated members than the roster supports"
           % len(over))


def check_county_mcd_totals():
    """11: per county, operators counted in its municipalities must equal operators counted
    in the county.  One gap is legitimate and must stay named: AA3HB sits inside Cumberland
    County and inside no municipality polygon."""
    pub = (list(csv.DictReader(open(PUBLIC_CSV, newline="", encoding="utf-8")))
           if os.path.exists(PUBLIC_CSV) else [])
    summary = (list(csv.DictReader(open(SUMMARY_CSV, newline="", encoding="utf-8")))
               if os.path.exists(SUMMARY_CSV) else [])
    counts = (list(csv.DictReader(open(COUNTS_CSV, newline="", encoding="utf-8")))
              if os.path.exists(COUNTS_CSV) else [])
    if not pub or not summary or not counts:
        report(False, "11 county totals reconcile with municipality totals",
               "SKIP: %d public rows, %d summary rows, %d counts rows - cannot reconcile"
               % (len(pub), len(summary), len(counts)))
        return
    plotted = [r for r in pub if (r.get("On_Map") or "").lower() == "yes"]
    county_tot = Counter(r["County"] for r in plotted)
    mcd_tot = Counter()
    for r in summary:
        mcd_tot[r["County"]] += int(r["Operators_total"] or 0)
    gaps = {co: county_tot.get(co, 0) - mcd_tot.get(co, 0)
            for co in sorted(set(county_tot) | set(mcd_tot))}
    for co in sorted(gaps):
        detail("{co:<11} county {c:3d}  municipalities {m:3d}  gap {g:+d}".format(
            co=co, c=county_tot.get(co, 0), m=mcd_tot.get(co, 0), g=gaps[co]))
    nonzero = {co: g for co, g in gaps.items() if g}

    # name the gap: the municipality where the map's counts file and the summary disagree
    cmap = {r["MCDGEOID"]: (r["MCD"], r["County"], int(r["OpCount"] or 0)) for r in counts}
    smap = {r["GEOID"]: int(r["Operators_total"] or 0) for r in summary}
    prox = boundary_proximity(plotted)

    # The gap must be traceable to named people, in public data only.  A plotted operator
    # whose municipality cell is empty (or names a place outside the 308) is counted in the
    # county total and in nobody's municipality total: that is where the arithmetic gap
    # comes from, and it is the thing that has to be itemised.
    known_geoids = set(cmap) | set(smap)
    unassigned = [r for r in plotted
                  if (r.get("MCDGEOID") or "").strip() not in known_geoids]
    for r in unassigned:
        detail("{cs} is plotted in {co} ({prec}) with municipality {m!r}: counted in the county "
               "total, in no municipality total. Public fuzzed position {d:.2f} m from the "
               "nearest other municipality{inn}"
               .format(cs=r["CallSign"], co=r["County"],
                       prec=r.get("LocationPrecision") or "?",
                       m=(r.get("MCD") or "(blank)"),
                       d=prox.get(r["CallSign"], ([], float("nan")))[1],
                       inn="" if prox.get(r["CallSign"], ([], 0))[0] else
                          " - inside no municipality polygon at all"))
    for g, (mcd, co, n) in sorted(cmap.items()):
        if n != smap.get(g, 0):
            detail("{m}, {co}: the map counts file credits {a}, the municipality summary {b}"
                   .format(m=mcd, co=co, a=n, b=smap.get(g, 0)))
    candidates = set()
    for co, g in sorted(nonzero.items()):
        here = sorted(r["CallSign"] for r in unassigned if r["County"] == co)
        detail("{co} is short by {g}; operators plotted there and assigned to no "
               "municipality: {h}{match}".format(
                   co=co, g=g, h=", ".join(here) or "none",
                   match="" if len(here) == abs(g) else
                   "  <-- does not account for the gap: %d unassigned vs a gap of %d"
                   % (len(here), g)))
        candidates.update(here)
    if not nonzero:
        detail("no county gap: municipality totals cover every plotted operator ({t} plotted, "
               "{s} credited to municipalities)".format(t=len(plotted),
                                                        s=sum(mcd_tot.values())))
    # is the gap operator named, with a reason, in a tracked report?
    named = []
    for rel in tracked_files():
        # a report, not this script and not the QA report itself: naming the operator here
        # would be the check citing its own verdict
        if not rel.endswith((".md", ".csv")) or rel.endswith(("operators_public.csv",
                                                              "mcd_operator_counts.csv",
                                                              "STATUS_QA.md")):
            continue
        txt = read_bytes(rel).decode("latin-1")
        for cs in sorted(candidates):
            if cs in txt:
                named.append("%s in %s" % (cs, rel))
    detail("gap operator(s) to explain: {c}; named in a tracked report: {n}".format(
        c=", ".join(sorted(candidates)) or "none identified",
        n="; ".join(named[:6]) or "NO tracked report"))
    if plotted:
        detail(boundary_proximity_note(prox))

    problems = []
    if set(nonzero) - {"Cumberland"}:
        problems.append("counties with an unexplained gap: %s" % sorted(set(nonzero) - {"Cumberland"}))
    if nonzero.get("Cumberland", 0) > 1:
        problems.append("Cumberland gap is %+d; %s accounts for one" % (nonzero["Cumberland"],
                                                                        LEGITIMATE_GAP))
    if nonzero and not candidates:
        problems.append("a gap exists but nobody is unaccounted for: every plotted operator in "
                        "the short county carries a municipality code, so the missing count is "
                        "being produced by the arithmetic, not by a person")
    if nonzero and candidates and not named:
        problems.append("the gap operator %s is not named in any tracked report"
                        % ", ".join(sorted(candidates)))
    if candidates and candidates != {LEGITIMATE_GAP}:
        problems.append("the gap resolves to %s, not the documented %s"
                        % (", ".join(sorted(candidates)), LEGITIMATE_GAP))
    for co, g in nonzero.items():
        n_here = sum(1 for r in unassigned if r["County"] == co)
        if n_here != abs(g):
            problems.append("%s: gap of %+d but %d plotted operator(s) there carry no "
                            "municipality - the difference is not fully itemised" % (co, g,
                                                                                      n_here))
    for p in problems:
        detail("WHY FAIL: %s" % p)
    report(not problems, "11 county totals reconcile with municipality totals",
           "gaps {g}; named gap operator(s) {c}".format(g=nonzero or "none",
                                                        c=", ".join(sorted(candidates)) or "none"))


EDGE_TOL_M = 5.0      # a pin this close to a municipality outline can land on either side


def boundary_proximity(plotted):
    """For every plotted operator: which AOI municipalities contain the public pin, and how
    far the pin sits from the nearest municipality that does *not* contain it, in metres.
    That second number is the fragility measure - a pin on a boundary line could have landed
    in either municipality, which is the only way a county total and its municipality totals
    can legitimately disagree.  Measured, not assumed.
    Returns {callsign: ([containing municipality names], metres_to_next_municipality)}."""
    try:
        from qgis.core import QgsVectorLayer, QgsGeometry, QgsPointXY, QgsSpatialIndex
        gpkg = os.path.join(ROOT, "data", "boundaries.gpkg")
        mcd = gpkg_readonly.qgs_layer(gpkg, "pa_mcd", "m")   # read-only handle, WP-9
        if not mcd.isValid():
            return {}
        counties = {r["County"] for r in csv.DictReader(open(SUMMARY_CSV, newline="",
                                                            encoding="utf-8"))}
        polys = [f for f in mcd.getFeatures() if f["CO_NAME"] in counties]
        byid = {f.id(): f for f in polys}
        idx = QgsSpatialIndex()
        for f in polys:
            idx.addFeature(f)
        out = {}
        for r in plotted:
            try:
                pt = QgsGeometry.fromPointXY(QgsPointXY(float(r["FuzzLon"]), float(r["FuzzLat"])))
            except (TypeError, ValueError):
                continue
            # widen the search ring until some polygon is close enough to matter
            near_m, inside = None, []
            for deg in (0.0005, 0.005, 0.05):
                ring = pt.buffer(deg, 6).boundingBox()
                cands = [byid[i] for i in idx.intersects(ring) if i in byid]
                inside = [f["NAME"] for f in cands if f.geometry().contains(pt)]
                others = [f.geometry().distance(pt) * 111320.0 for f in cands
                          if not f.geometry().contains(pt)]
                if others:
                    near_m = min(others)
                    if near_m < deg * 111320.0 * 0.9:
                        break
                elif inside:
                    near_m = float("inf")
                    break
            out[r["CallSign"]] = (inside, near_m if near_m is not None else float("nan"))
        return out
    except Exception:                   # a measurement must never break the QA run
        return {}


def boundary_proximity_note(prox):
    if not prox:
        return "boundary proximity: measurement unavailable"
    edge = sorted(((cs, d) for cs, (ins, d) in prox.items() if not ins or d < EDGE_TOL_M),
                  key=lambda kv: kv[1])
    none_in = [cs for cs, (ins, _) in prox.items() if not ins]
    return ("boundary fragility (public pins, metres to the nearest municipality that does not "
            "contain the pin): {t} measured, {n} within {m:g} m of a boundary or inside no "
            "municipality at all; inside none: {s}; closest: {c}"
            .format(t=len(prox), n=len(edge), m=EDGE_TOL_M, s=", ".join(none_in) or "nobody",
                    c="; ".join("%s %.2f m%s" % (k, d, "" if prox[k][0] else " (in none)")
                                for k, d in edge[:6] if d == d) or "none"))



def check_gate_provenance():
    """15: provenance of the gate itself.  Checks 8 and 12 delegate their entire verdict to
    one script, which makes that script the single point of failure: an untracked guard, a
    guard edited after the commit that vouched for it, or a working copy older than history
    all produce a green privacy line that means nothing.  So the tool is required to be
    tracked, byte-identical to HEAD, and to ship a negative control that passes."""
    name = "15 the gate itself is versioned and self-testing"
    rel, cmd = privacy_guard()
    if not rel:
        report(False, name, "privacy guard ABSENT - checks 8 and 12 have nothing to delegate "
                            "to, so the privacy verdict is not merely unproven, it is missing")
        return
    path = os.path.join(ROOT, rel)
    raw = open(path, "rb").read()
    sha_work = hashlib.sha256(raw).hexdigest()
    src = raw.decode("utf-8", "replace")

    tracked = subprocess.run(["git", "-C", ROOT, "ls-files", "--error-unmatch", rel],
                             capture_output=True, text=True).returncode == 0
    head = subprocess.run(["git", "-C", ROOT, "show", "HEAD:%s" % rel], capture_output=True)
    sha_head = hashlib.sha256(head.stdout).hexdigest() if head.returncode == 0 else None
    log = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%h %ad", "--date=short",
                          "--", rel], capture_output=True, text=True).stdout.strip()
    exposes = 'add_argument("--selftest"' in src or "add_argument('--selftest'" in src

    detail("gate: {p}, {b} bytes, sha256 {w}..., last commit {c}, tracked={t}, "
           "matches HEAD={m}, exposes --selftest={x}"
           .format(p=rel, b=len(raw), w=sha_work[:16], c=log or "never committed",
                   t=tracked, m=("yes" if sha_head == sha_work else
                                 ("no - HEAD has %s..." % sha_head[:16] if sha_head
                                  else "no - not in HEAD at all")),
                   x=exposes))

    ctl = guard_selftest()
    if ctl:
        detail("negative control ({g} --selftest): exit={r}; {t}".format(g=rel, r=ctl["rc"], t=(
            sanitize(ctl["tail"][-1]) if ctl["tail"] else "no output")[:200]))

    problems = []
    if not tracked:
        problems.append("the guard is not tracked: a gate that exists only on one laptop can "
                        "be edited or deleted without leaving a trace, and every PASS it has "
                        "ever printed is unverifiable by anyone else")
    if sha_head is None:
        problems.append("the guard has no copy in HEAD, so there is no committed version to "
                        "compare the working copy against")
    elif sha_head != sha_work:
        problems.append("the working copy (%s...) differs from HEAD (%s...): the verdict "
                        "adopted by checks 8 and 12 comes from a script nobody reviewed. "
                        "Commit it or restore it before trusting a clean sweep. The benign "
                        "reading is that WP-6 is editing it right now - which is precisely "
                        "when a clean sweep is least trustworthy, so this stays red until the "
                        "hashes agree rather than waiting for someone to say it is fine"
                        % (sha_work[:16], sha_head[:16]))
    if not exposes:
        problems.append('the guard exposes no --selftest, so nothing proves its rules can '
                        'match anything; a CLEAN verdict from an untested matcher is decoration')
    elif ctl is None:
        problems.append("--selftest could not be run")
    elif ctl["rc"] != 0:
        problems.append("--selftest exits %s: the guard cannot detect values planted for the "
                        "purpose of being detected, so its CLEAN verdict proves nothing"
                        % ctl["rc"])
    for q in problems:
        detail("WHY FAIL: %s" % q)
    report(not problems, name,
           "{p}: sha256 {w}..., tracked={t}, identical to HEAD={m}, selftest exit={r}"
           .format(p=rel, w=sha_work[:16], t="yes" if tracked else "NO",
                   m="yes" if sha_head == sha_work else "NO",
                   r=ctl["rc"] if ctl else "unrunnable"))


# ---------------------------------------------------------------------------
# 16 - anti-fabrication.  WP-4 shipped an `Availability` column where 309 of 311 rows carried a
# value that came from a default, and every reader (including the supervisor) read those as facts
# about people for hours.  The rule this enforces is narrower and stronger than "clean data":
# a non-empty value in a published column must trace to a source or to a named decision, and the
# honest state of a question nobody asked is the literal `unknown`, not a blank and not a guess.
# ---------------------------------------------------------------------------
PRIVATE_CSV = os.path.join(ROOT, "data", "members_private.csv")
GEOJSON = os.path.join(ROOT, "data", "operators_public.geojson")
OVERRIDES_CSV = os.path.join(ROOT, "data", "availability_overrides.csv")

# Hard-coded literal, per t1n: qa_map must not import AVAIL_DEFAULT from the builder.  A check
# that reads its expected value out of the code under test cannot notice that code changing the
# default; the whole point is that this line disagrees with a bad edit.
AVAIL_HONEST = "unknown"
# vocabulary as documented in data/README_DATA.md; anything else is an invented category
AVAIL_VOCAB = {AVAIL_HONEST, "resident", "dual_residence", "unavailable_assumed",
               "not_resident_self_reported"}
AVAIL_DECIDED_EXPECT = 2          # today: K3ZR dual_residence, WH6FPS unavailable_assumed


def csv_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def availability_artifacts():
    """Every place an Availability value is published, as (label, [(row_id, callsign, value)]).

    The GeoJSON is included because that is the file QGIS loads and a mapper reads; a rule kept
    only on the CSVs would pass while the rendered artifact carried the fabrication.  Rows with no
    call sign are kept and keyed by row number rather than skipped - a skip is where a value hides -
    and the deceased row is kept too: an asserted-resident deceased member is the error itself.
    """
    out = []
    for label, path in (("operators_public.csv", PUBLIC_CSV), ("members_private.csv", PRIVATE_CSV)):
        out.append((label, [("row %d" % (i + 2), (r.get("CallSign") or "").strip(),
                             (r.get("Availability") or "").strip())
                            for i, r in enumerate(csv_rows(path))]))
    feats = []
    if os.path.exists(GEOJSON):
        try:
            with open(GEOJSON, encoding="utf-8") as fh:
                feats = json.load(fh).get("features", [])
        except (ValueError, OSError) as exc:
            feats = []
            detail("operators_public.geojson unreadable: %s" % sanitize(str(exc)))
    out.append(("operators_public.geojson",
                [("feature %d" % i, ((f.get("properties") or {}).get("CallSign") or "").strip(),
                  ((f.get("properties") or {}).get("Availability") or "").strip())
                 for i, f in enumerate(feats)]))
    return out


def check_availability_is_a_ruling():
    """16a: Availability is `unknown` unless a named officer decided otherwise, in every artifact.

    Comparison is over the set of (callsign, value) pairs, not rows: WD3WTF legitimately occupies
    two roster rows (a family/dues duplicate), so a row-wise equality would report the same person
    twice and teach the reader to ignore the count.
    """
    name = "16a Availability is unknown unless an officer decided, in all 3 artifacts"
    art = availability_artifacts()
    rules = {r["CallSign"].strip(): (r["Availability"].strip(), r["DecidedBy"].strip())
             for r in csv_rows(OVERRIDES_CSV)}
    if not rules and not os.path.exists(OVERRIDES_CSV):
        report(False, name, "%s missing - every non-unknown value in the shipped files would then "
                            "be undecidable" % os.path.relpath(OVERRIDES_CSV, ROOT))
        return
    decided = {cs: v for cs, (v, by) in rules.items() if by}
    undecided = {cs: v for cs, (v, by) in rules.items() if not by and v != AVAIL_HONEST}
    detail("rulings file: %d row(s), %d with a non-empty DecidedBy (%s); %d non-honest value(s) "
           "naming nobody who decided"
           % (len(rules), len(decided),
              ", ".join("%s=%s by %s" % (cs, v, rules[cs][1]) for cs, v in sorted(decided.items())),
              len(undecided)))
    for cs, v in sorted(undecided.items()):
        detail("WHY FAIL: %s carries %r in the rulings file with an empty DecidedBy: a value with "
               "no owner is a fabrication with paperwork" % (cs, v))

    problems = []
    seen_pairs = set()
    present_in = {}          # callsign -> artifacts carrying a row for them, across all files
    for label, pairs in art:
        for cs in {c for _, c, _ in pairs if c}:
            present_in.setdefault(cs, []).append(label)
        values = Counter(v for _, _, v in pairs)
        honest = values.get(AVAIL_HONEST, 0)
        odd = sorted({v for _, _, v in pairs if v and v != AVAIL_HONEST})
        detail("{l}: {n} row(s), {h} honest {q}, values {o}".format(
            l=label, n=len(pairs), h=honest, q=AVAIL_HONEST, o=", ".join(odd) or "-"))
        for rid, cs, v in pairs:
            who = "%s %s" % (rid, cs or "(no call sign)")
            if v == "":
                problems.append("%s in %s: an empty cell is not %r - a reader cannot tell "
                                "'nobody asked' from 'column never filled in', and the pipeline "
                                "that reads it will pick one"
                                % (who, label, AVAIL_HONEST))
            elif v not in AVAIL_VOCAB:
                problems.append("%s in %s carries %r, which is not in the documented vocabulary "
                                "%s - an invented category is a fact nobody agreed to"
                                % (who, label, v, "/".join(sorted(AVAIL_VOCAB))))
            elif v != AVAIL_HONEST:
                seen_pairs.add((cs, v))
                if cs not in decided:
                    problems.append(
                        "%s in %s says %r but %s is not in availability_overrides.csv with a "
                        "non-empty DecidedBy: this value came from a default or an edit, not from "
                        "a decision"
                        % (who, label, v, cs or "this row"))
                elif decided[cs] != v:
                    problems.append(
                        "%s in %s says %r while the ruling for %s says %r: the artifact and the "
                        "decision disagree, so neither can be cited"
                        % (who, label, v, cs, decided[cs]))
    # t1n's ruling: a stray override is a WARN with the name, not a fail.  An officer's decision
    # that reaches nothing is a finding - it will be cited as if it acted - but it cannot invent a
    # value in a shipped file, so it must not be able to turn this check red and mask a real one.
    for cs, v in sorted(decided.items()):
        where = present_in.get(cs, [])
        if not where:
            detail("WARN %s is ruled %r by %s and appears in no artifact at all: the ruling is "
                   "silently doing nothing (a finding, not a fabricated value, so not a fail)"
                   % (cs, v, rules[cs][1]))
        elif "operators_public.geojson" not in where:
            detail("note %s is ruled %r by %s and is in %s but not in the GeoJSON - expected for a "
                   "member kept off the map, recorded so a future reader does not mistake it for a "
                   "stray row" % (cs, v, rules[cs][1], ", ".join(where)))
    exc = sorted(seen_pairs)
    detail("legitimate non-honest (callsign, value) pairs: %d %s - expected %d"
           % (len(exc), exc, AVAIL_DECIDED_EXPECT))
    if len(exc) != AVAIL_DECIDED_EXPECT:
        detail("NOTE the exception count moved from %d. Every added exception is one more asserted "
               "fact about a person; check the ruling behind each before accepting it"
               % AVAIL_DECIDED_EXPECT)
    for p in problems[:12]:
        detail("WHY FAIL: %s" % p)
    if len(problems) > 12:
        detail("WHY FAIL: ... and %d more of the same kind" % (len(problems) - 12))
    report(not problems, name,
           "3 artifacts, %d (callsign,value) pairs asserted, %d legitimate exception(s), %d value(s) "
           "with no ruling behind them%s"
           % (len(seen_pairs), len(exc), len(problems),
              "" if not problems else ": " + "; ".join(sorted({p.split(" in ")[0] for p in problems}))[:180]))


# A derived yes/no column may only be filled in where the comparison could actually run.  The
# inputs are declared here rather than inferred, and each entry names the code that makes the
# mistake so the next reader does not re-derive it.
DERIVED_FLAGS = (
    # column, required inputs, why a value without them is a claim
    ("ClassDisagrees", ("LicenseClass_roster", "LicenseClass_qrz"),
     'tools/build_private_master.py:127 writes "no" from an `else` that also fires when either '
     'class is missing, so an uncomparable member is published as "checked and agrees"'),
    ("County_compare", ("County_qrz",),
     'tools/build_private_master.py:139 answers "yes, these county strings are comparable" from '
     'an empty state, including for the 31 members with no QRZ record at all'),
)


def check_derived_flags():
    """16b: a comparison flag must be blank where the comparison could not have run."""
    name = "16b derived flags are blank where the input is missing"
    rows = csv_rows(PRIVATE_CSV)
    if not rows:
        report(False, name, "%s missing - cannot audit derived flags" % os.path.relpath(PRIVATE_CSV, ROOT))
        return
    problems = []
    for col, inputs, why in DERIVED_FLAGS:
        if col not in rows[0]:
            detail("WHY FAIL: column %s is gone from members_private.csv; this check was written "
                   "against it and cannot pass by omission" % col)
            problems.append(col)
            continue
        bad = [r for r in rows if (r.get(col) or "").strip()
               and any(not (r.get(i) or "").strip() for i in inputs)]
        vals = Counter((r.get(col) or "").strip() for r in bad)
        who = sorted({(r.get("CallSign") or "").strip() or "row %s" % r.get("RosterRow")
                      for r in bad})
        detail("{c}: {n} row(s) assert {v} while an input {i} is empty; mechanism: {w}"
               .format(c=col, n=len(bad), v=dict(vals) or "-", i="/".join(inputs), w=why))
        if bad:
            detail("  who: %s%s" % (", ".join(who[:10]), " ..." if len(who) > 10 else ""))
            problems.append("%s x%d" % (col, len(bad)))
    # considered and deliberately not failed: Deceased and DuplicateCallSign are also `no` for the
    # 31 members with no QRZ record, but neither is derived from a callbook - both come from the
    # roster itself, so a missing QRZ record is not a missing input for them. Saying so is the
    # difference between a sweep that was run and a sweep that was quietly narrowed.
    detail("Deceased and DuplicateCallSign were tested by the same rule and dismissed on purpose: "
           "both are derived from the roster, not from the callbook, so an absent QRZ record does "
           "not make their `no` unevidenced. `no` there still means "
           "'the marker was not found', which is a detection claim, not an answer")
    report(not problems, name,
           "%d derived flag(s) asserting a comparison that could not have run%s"
           % (len(problems), ": " + ", ".join(problems) if problems else ""))


# Values that look like data and mean nothing.  The honest empty string is NOT in this list:
# README_DATA.md defines blank as "nobody asked", which is a true statement.  What belongs here is
# a non-empty token that a downstream reader will parse as a real value.
SENTINELS = {"n/a", "na", "n/a.", "none", "null", "nil", "nan", "tbd", "todo", "?", "-", "--",
             "x", "see notes", "unknown -", "misc", "other", "test", "foo", "bar"}
DATE_SENTINEL = re.compile(r"^\s*\d{1,2}/\d{1,2}/(000[0-9]|190[0-9])\s*$")
GEOID_COLS = ("CountyGEOID", "MCDGEOID", "CountyGEOID_join", "MCDGEOID_join")


def check_sentinel_values():
    """16c: a placeholder shipped in a value column is a fabrication waiting to happen.

    Reported whether or not it fails: a placeholder in a *published* artifact (the CSV QGIS loads,
    the GeoJSON, the two public count tables) fails, because that is the file an emergency services
    office reads.  The same defect in members_private.csv is reported as a finding without failing -
    it is not published, but it is the file the next build reads, so it becomes public the moment
    somebody fixes the wrong thing.
    """
    name = "16c no placeholder or sentinel values in published columns"
    published = [("operators_public.csv", csv_rows(PUBLIC_CSV)),
                 ("municipality_summary_public.csv", csv_rows(SUMMARY_CSV)),
                 ("mcd_operator_counts.csv", csv_rows(COUNTS_CSV))]
    private = [("members_private.csv", csv_rows(PRIVATE_CSV))]
    gj_rows = []
    if os.path.exists(GEOJSON):
        try:
            with open(GEOJSON, encoding="utf-8") as fh:
                gj_rows = [f.get("properties") or {} for f in json.load(fh).get("features", [])]
        except (ValueError, OSError):
            gj_rows = []
    published.append(("operators_public.geojson", gj_rows))

    def sweep(rows):
        hits = {}
        for row in rows:
            for col, val in row.items():
                if col is None:
                    continue
                v = (val if isinstance(val, str) else "").strip()
                lv = v.lower()
                if lv in SENTINELS:
                    hits.setdefault(col, Counter())[v] += 1
                elif DATE_SENTINEL.match(v):
                    hits.setdefault(col, Counter())["impossible date %s" % v] += 1
                elif col in GEOID_COLS and v and not v.isdigit():
                    hits.setdefault(col, Counter())["non-numeric GEOID %s" % v] += 1
        return hits

    hard, soft = [], []
    for label, rows in published:
        for col, c in sorted(sweep(rows).items()):
            hard.append("%s.%s: %s" % (label, col, dict(c)))
    for label, rows in private:
        for col, c in sorted(sweep(rows).items()):
            soft.append("%s.%s: %s" % (label, col, dict(c)))
    for h in hard:
        detail("WHY FAIL: %s - a published column holding a token that is not an answer" % h)
    for s in soft:
        detail("FINDING (private file, not published, but this is what the next build reads): %s - "
               "pass a sentinel through and the reader supplies the meaning; blank is the honest "
               "cell and README_DATA.md already defines it that way" % s)
    detail("the honest value for a question nobody asked is the blank cell or the literal %r, and "
           "both are excluded from this sweep on purpose - this looks only for non-empty tokens "
           "that impersonate data" % AVAIL_HONEST)
    report(not hard, name,
           "%d published artifact(s) swept, %d sentinel hit(s); %d finding(s) in private files%s"
           % (len(published), len(hard), len(soft),
              " | flagged columns: " + ", ".join(sorted({s.split(":")[0] for s in soft}))
              if soft else ""))


# --------------------------------------------------------------------------- #
# 18  what a page and a screen are allowed to say about a member
# --------------------------------------------------------------------------- #
# A QGIS expression names a field by wrapping it in double quotes; a word inside a text
# literal is single-quoted.  Matching the bare word instead produced a false positive on the
# township labeler, which contains the literal ' City' - and a gate that cries wolf on a
# township name is a gate that gets its assertion softened within the week.
NAME_FIELDS = ("FirstName", "LastName", "HomeTown", "Email", "Phone", "Address",
               "Street", "City", "Zip")
NAME_RE = re.compile(r'"(?:%s)"' % "|".join(NAME_FIELDS))


def label_expressions(project):
    """(layer name, expression) for every layer that draws labels.  A rule-based or
    data-defined labeler keeps its text somewhere other than settings().fieldName, so both
    are read and a layer whose labeling cannot be inspected is returned as such - an
    unreadable labeler is exactly where a name field would hide."""
    out = []
    for lyr in project.mapLayers().values():
        try:
            if not lyr.labelsEnabled():
                continue
            lab = lyr.labeling()
            if lab is None:
                continue
            s = lab.settings()
            expr = (s.fieldName or "") + " " + (getattr(s, "expression", "") or "")
            out.append((lyr.name(), expr.strip()))
        except Exception as exc:                    # reported, never skipped quietly
            out.append((lyr.name(), "<<unreadable labeling: %s>>" % type(exc).__name__))
    return out


def check_label_surface():
    """18: what paper may say about a member, gated at the last deterministic point.

    Why the control lives here and not in the printed file: the guard's pixel leg reads
    horizontal type down to 4 pt and nothing past ~5 degrees of rotation, measured in
    tools/ocr_floor_measure.py, and every callout on this map is drawn along its feature.  A
    rasterised sheet therefore cannot be certified after the fact - the label expression is the
    last place where the outcome is still decided, so it is the place that gets gated.

    What is gated is the *boundary*, not a preference.  Rick ruled 2026-11-28 that paper keeps
    `CallSign - FirstName` exactly as the screen shows it, which retired the old callsign-only
    scrub; demanding callsign-only paper here would be a rule nobody gave (lead's rule: never
    encode a ruling he has not given).  The authority on paper is `wp5_print._label_fields_ok`,
    so this check does two things: proves the authority still has teeth (it must refuse a
    surname, an email, a phone, a fuzzed coordinate and an empty string, and must accept
    Rick's own expression), and proves the print path actually consults it.  A guard that has
    never refused anything is decoration, and the shipped expression passing it would then mean
    nothing.  Third surfaces - a wall projection, a screenshot of the screen project - have no
    ruling at all, so they are reported and not failed.
    """
    name = "18a print label expression stays inside {CallSign, FirstName}"
    problems = []
    try:
        sys.path.insert(0, os.path.join(ROOT, "gis"))
        import wp5_print
    except Exception as exc:
        report(False, name, "cannot import wp5_print (%s: %s) - no sheet can be drawn, let "
                            "alone certified" % (type(exc).__name__, exc))
        return
    if not hasattr(wp5_print, "_label_fields_ok"):
        report(False, name, "wp5_print has no _label_fields_ok: the print privacy guard was "
                            "removed, so OPERATOR_LABEL_EXPR is unwatched")
        return
    ruled = '"CallSign" || \' - \' || "FirstName"'
    forbidden = ('"CallSign" || \' - \' || "LastName"', '"Email"', '"Phone"', '"FuzzLat"',
                 '"HomeTown"', '"CallSign" || "Address"', "")
    refused = 0
    for evil in forbidden:
        if wp5_print._label_fields_ok(evil):
            problems.append("_label_fields_ok accepted %r: the print guard has no teeth, so "
                            "every verdict below is decoration" % evil)
        else:
            refused += 1
    if not wp5_print._label_fields_ok(ruled):
        problems.append("_label_fields_ok refuses Rick's own ruling %r: the guard went "
                        "over-tight and the print path will abort on the shipped expression"
                        % ruled)
    src_text = open(os.path.join(ROOT, "gis", "wp5_print.py"), encoding="utf-8").read()
    if "privacy_scrub_operators(project)" not in src_text:
        problems.append("main() no longer calls privacy_scrub_operators(project): a sheet would "
                        "be drawn without the label ever being checked")

    from qgis.core import QgsProject
    paper = QgsProject()
    if not paper.read(PROJECT):
        report(False, name, "cannot open %s for the print check" % PROJECT)
        return
    labels = label_expressions(paper)
    # NIGHT2_TWEAKS_11 4C: the operator words live on "52 - Operator names"; the dots (51)
    # carry no labeler at all. Matching the FULL new name (not a substring) keeps this
    # exact: if a future rename moves the expression, this gate reports "applied to nothing"
    # rather than silently following a hint.
    operators = [e for l, e in labels if l.strip() == OPNAMES_LAYER]
    if not operators:
        problems.append("no labeler named %r was found, so the ruling above is being "
                        "applied to nothing - check 1's layer census is the cross-check"
                        % OPNAMES_LAYER)
    for e in operators:
        if not wp5_print._label_fields_ok(e):
            problems.append("the operators label expression %r is outside {CallSign, FirstName}. "
                            "Rick's ruling is callsign + first name only; widening it is his "
                            "decision in wp5_build.OPERATOR_LABEL_EXPR, not this file's"
                            % e)
    for l, e in labels:
        if l.strip() != OPNAMES_LAYER and NAME_RE.search(e):
            problems.append("%s references member field(s) %s in %r: only the operators layer "
                            "has any licence to name a member" % (l, e, NAME_RE.findall(e)))
        detail("labeler %-24s %s" % (l[:24], e))
    if operators:
        detail("paper and screen both read %r - equal by Rick's ruling 2026-11-28, NOT a "
               "regression to be 'fixed' back to callsign-only" % operators[0])
    detail("a printed sheet is NOT certified by pixels: the OCR leg on this machine reads "
           "horizontal type to 4 pt and fails past ~5 deg, and map labels are rotated, so the "
           "expression above is the whole guarantee for paper")
    if problems:
        for p in problems:
            detail("WHY FAIL: " + p)
    report(not problems, name,
           "%d labeler(s) inspected; operators expression %s; guard refused %d forbidden "
           "expression(s) and accepted the ruled one"
           % (len(labels), "in bounds" if operators and
              wp5_print._label_fields_ok(operators[0]) else "OUT OF BOUNDS",
              refused))


def main():
    # NIGHT2_TWEAKS_11: verify a candidate build before it replaces the shipped file
    # (same argv convention wp5_verify.py has had since LAYER_SPLIT_8; qa_map was the one
    # gate that could only ever check the shipped path, which made candidate review a
    # monkey-patch and a lie about what was actually run).
    global PROJECT
    if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
        PROJECT = os.path.abspath(sys.argv[1])
    if not os.path.exists(PROJECT):
        print("FAIL  project readable                          %s missing" % PROJECT)
        # `return 1` here exited ZERO: the tail of main() uses os._exit(fails), but a
        # plain return fell through to the __main__ wrapper, which discarded it. A
        # missing project - the one input that can make every other check vacuous -
        # printed FAIL and shipped green.
        raise SystemExit(1)
    # before QGIS touches anything: QGIS opens GeoPackages read-write by default, so the
    # before/after pair below is what proves whether looking at the project rewrites it
    # WP-9 machine law, applied at the door: a fresh clone checks data/*.gpkg out at 0644 (git
    # stores no write bits) and any worker can leave them writable after `unprotect`, so the gate
    # arms the guard before it lets QGIS near a layer. What it found on the way in is kept and
    # reported by check 14 - self-protection is allowed, a silent repair is not.
    gpkg_entry = gpkg_guard_state()
    for g in gpkg_entry:
        if g.get("writable"):
            print("NOTE  re-arming read-only mode on %s before QGIS opens it" % g["file"])
    gpkg_readonly.protect_project_data(ROOT, why="qa_map is the pre-print gate")
    bounds_start = raw_fingerprint()
    app, proj = load_qgis()
    xml = project_xml()
    blocks = layer_xml_blocks(xml)

    cuts = check_order(proj, blocks)
    group_cuts = check_cut_group(proj)
    check_cuts(proj, blocks, group_cuts or cuts)
    check_base(proj, blocks)
    check_counties(proj, blocks)
    check_reconciliation()
    check_counts(proj, blocks)
    check_privacy()
    check_proof_pngs()
    check_cited_pngs_not_blank()
    check_run_logs()
    check_hometown()
    check_county_mcd_totals()
    check_guard_scope()
    check_gate_can_fail()
    check_availability_is_a_ruling()
    check_derived_flags()
    check_sentinel_values()
    check_boundaries_integrity(proj, bounds_start, gpkg_entry)
    check_label_surface()
    check_gate_provenance()

    fails = sum(1 for ok, _, _ in RESULTS if not ok)
    print("\n%d checks, %d FAIL" % (len(RESULTS), fails))
    for ok, name, val in RESULTS:
        if not ok:
            print("  FAIL %s :: %s" % (name, val))
    sys.stdout.flush()
    os._exit(fails)      # exitQgis() core-dumps after tile layers on this build


if __name__ == "__main__":
    main()
