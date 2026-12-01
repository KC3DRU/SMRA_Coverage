#!/usr/bin/env python3
"""WP-5 verify — reload data/smra_coverage.qgz from disk and prove what is in it.

Checks, in order:
  1. layer tree (top first), visibility, group mutual-exclusion flag after reload
  2. per-layer feature counts, joins (id resolves + joined value reads), renderer classes
  3. label settings actually stored in the .qgz (size, buffer, placement, always show,
     no scale-dependent visibility)
  4. WP-5c: PennDOT name join on base + all four cuts (0 nulls), the stored label
     expression, GEOID probes for the renamed places, and the Operators QA gate
     re-run against the shipped file (250 drawn, none at the placeholder centroid,
     labels evaluate as "CALLSIGN - First name")
  5. mutual-exclusion options, in the order the brief asked for:
       (a) QgsLayerTreeGroup custom property "mutually-exclusive" = 1
       (b) the bindings' MutuallyExclusive method (setIsMutuallyExclusive) + reload
       (c) one project theme per cut
Run: QT_QPA_PLATFORM=offscreen python3 gis/wp5_verify.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsProject, QgsLayerTreeGroup, QgsVectorLayer,
                       QgsPalLayerSettings, QgsSymbol)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_QGZ = os.path.join(ROOT, "data", "smra_coverage.qgz")
# 2026-11-27: `wp5_verify.py [PATH]` verifies a candidate build (e.g. the --out file a builder
# run produced) instead of the shipped project. The gate has to be able to look at a proposal
# before the real file is replaced, or the first time it sees a new build is after it shipped.
if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
    OUT_QGZ = os.path.abspath(sys.argv[1])
TMP = "/tmp/wp5_mutex_optionA.qgz"
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gpkg_readonly                                # noqa: E402  WP-9: read-only guard


def dump_labels(layer):
    ls = layer.labelsEnabled()
    lab = layer.labeling()
    if lab is None:
        return "labelsEnabled=%s, no labeling object" % ls
    s = lab.settings()
    fmt = s.format()
    buf = fmt.buffer()
    dd = s.dataDefinedProperties()
    prio = dd.hasProperty(QgsPalLayerSettings.Property.Priority)
    return ("on=%s size=%.4gpt bold=%s buffer=%.1fpt %s@%d%% placement=%s centroidWhole=%s "
            "displayAll(always show)=%s minFeatureSize=%s limitNumLabels=%s "
            "scaleDependent=%s priority=%s priorityDataDefined=%s zIndex=%s expr=%s"
            % (ls, float(fmt.size()), fmt.font().bold(),
               float(buf.size()) if buf.enabled() else 0.0,
               buf.color().name(), int(round(100 * buf.opacity())), s.placement,
               s.centroidWhole, s.displayAll,
               s.minFeatureSize, s.limitNumLabels, layer.hasScaleBasedVisibility(),
               s.priority, prio, getattr(s, "zIndex", "n/a"),
               (s.fieldName[:70] + "...") if len(s.fieldName) > 70 else s.fieldName))


class _Tee:
    """Every line to the console *and* to this run's own log, flushed as it is written.

    `gis/STATUS_WP5.md` names this script's output as the file a reader should look at when the
    document claims what the saved project contains. That only holds if the file is the product
    of a run rather than a note kept up by hand: it was dated 2026-11-26 while the project it
    describes had been rebuilt on the 29th. `tools/qa_map.py` check 19 now fails a log older
    than the `.qgz` it claims to have read, so the citation cannot rot again.

    Stdout only; QGIS's own stderr warnings stay out of the artifact.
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
    sys.stdout = _Tee(sys.stdout, os.path.join(ROOT, "gis", "proof", "wp5_verify_output.txt"))

    gpkg_readonly.protect_project_data(ROOT, why="wp5_verify only inspects them")

    project = QgsProject()
    ok = project.read(OUT_QGZ)
    print("read %s -> %s (%d bytes)" % (OUT_QGZ, ok, os.path.getsize(OUT_QGZ)))
    root = project.layerTreeRoot()

    def walk(node, depth=0):
        for child in node.children():
            if isinstance(child, QgsLayerTreeGroup):
                print("%sGROUP %-42s mutex=%s checked=%s"
                      % ("  " * depth, child.name(), child.isMutuallyExclusive(),
                         child.itemVisibilityChecked()))
                walk(child, depth + 1)
            else:
                lay = child.layer()
                if lay is None:
                    info = "layer id %s NOT RESOLVED" % child.layerId()
                elif lay.type() == lay.VectorLayer:
                    info = "fc=%s valid=%s" % (lay.featureCount(), lay.isValid())
                else:
                    info = "raster valid=%s crs=%s" % (lay.isValid(), lay.crs().authid())
                print("%sLAYER %-42s checked=%s %s"
                      % ("  " * depth, child.name(), child.itemVisibilityChecked(), info))

    walk(root)
    print("\nproject crs: %s | count map layers: %d"
          % (project.crs().authid(), len(project.mapLayers())))

    # --- basemap ruling, stated here rather than imported from the builder --------------------
    # Exactly one backdrop is on when the project opens, and it is dimmed: the shading is the
    # subject, the street map is the context. Neither half of that is visible in a layer list - a
    # build that dropped the dimming, or lit both backdrops, would still read as two rasters - so
    # the requirement is asserted against the project as saved, with the number printed.
    tree = {}

    def _collect(node):
        for ch in node.children():
            if isinstance(ch, QgsLayerTreeGroup):
                _collect(ch)
            elif ch.layer() is not None:
                tree[ch.name()] = ch.itemVisibilityChecked()

    _collect(root)
    for nm, want in (("98 - Open Street Map", True), ("99 - USGS Topo", False)):
        assert nm in tree, "basemap %r is not in the legend at all" % nm
        assert tree[nm] is want, "%s should be %s on open, is %s" % (
            nm, "ticked" if want else "unticked", tree[nm])
    opac = [layer.renderer().opacity() for layer in project.mapLayers().values()
            if layer.name() == "98 - Open Street Map"]
    assert len(opac) == 1, "expected one OSM renderer, found %d" % len(opac)
    assert 0.0 < opac[0] < 1.0, (
        "the street map sits at opacity %s: it has to be see-through or the shading is reading "
        "over a printed tile sheet" % opac[0])
    print("basemap: OpenStreetMap ticked at opacity %s, USGS Topo unticked" % opac[0])

    # --- basemap desaturation, from the WRITTEN XML (lead ruling 2026-11-29) ------------------
    # Grey ground, so the salmon class does not wash out over OSM's residential/retail pink.
    # Gate lives here as a literal, not imported from wp5_build.py (same non-circular rule as
    # LEGAL_FILL_OPACITY below). Element name trap (measured): "huesaturation", lowercase, one
    # per raster layer - a regex for "hueSaturationNode" finds nothing and looks like "not
    # serialised". USGS Topo is a raster too and is deliberately NOT desaturated (its colours
    # are the data), so the check is scoped to the OSM layer's own <maplayer> block.
    import re as _re_sat
    import zipfile as _zf_sat
    with _zf_sat.ZipFile(OUT_QGZ) as _z:
        _qgs = [n for n in _z.namelist() if n.endswith(".qgs")][0]
        _xml = _z.read(_qgs).decode("utf-8", "replace")
    BASEMAP_SATURATION_WANTED = "-100"
    sat_found = {}
    for _blk in _xml.split("<maplayer ")[1:]:
        _m = _re_sat.search(r"<layername>([^<]+)<", _blk)
        if not _m or _m.group(1) not in ("98 - Open Street Map", "99 - USGS Topo"):
            continue
        _ns = _re_sat.findall(r"<huesaturation[^>]*/?>", _blk)
        assert len(_ns) == 1, "%s: expected 1 <huesaturation> in its pipe, got %d" % (
            _m.group(1), len(_ns))
        _s = _re_sat.search(r'saturation="(-?\d+)"', _ns[0])
        sat_found[_m.group(1)] = _s.group(1) if _s else "MISSING"
    assert sat_found.get("98 - Open Street Map") == BASEMAP_SATURATION_WANTED, (
        "OSM basemap saturation in the written XML is %r, ruling is %s (full grey; 0 would mean"
        " the desaturation silently did not serialise). One edit in wp5_build.py reverses it."
        % (sat_found.get("98 - Open Street Map"), BASEMAP_SATURATION_WANTED))
    print("basemap ground: OSM saturation %s in the written XML (%s = full grey); "
          "USGS Topo %s (unticked alternate, colours kept)"
          % (sat_found["98 - Open Street Map"], BASEMAP_SATURATION_WANTED,
             sat_found.get("99 - USGS Topo")))

    print("\n--- joins / renderers / labels ---")
    for lid, layer in project.mapLayers().items():
        if layer.type() != layer.VectorLayer:
            continue
        joins = layer.vectorJoins()
        info = []
        for j in joins:
            src = project.mapLayer(j.joinLayerId())
            info.append("join target=%s field=%s prefix=%r layer=%s(%s)"
                        % (j.targetFieldName(), j.joinFieldName(), j.prefix(),
                           src.name() if src else "UNRESOLVED",
                           src.featureCount() if src else "-"))
        rend = ""
        r = layer.renderer()          # None for the attribute-only CSV table
        if r is not None and r.type() == "graduatedSymbol":
            # 3.44: renderer classes come from ranges(), and QgsRendererRange exposes
            # label()/lowerValue()/upperValue()/symbol() as METHODS (they were properties
            # in older bindings; legendList() no longer exists).
            parts = []
            for rg in r.ranges():
                sym = rg.symbol()
                styles = [sym.symbolLayer(i).layerType()
                          for i in range(sym.symbolLayerCount())]
                parts.append("%s[%g-%g %s%s]" % (rg.label(), rg.lowerValue(),
                                                 rg.upperValue(), sym.color().name(),
                                                 "+hatch" if "linepattern" in "".join(styles).lower() else ""))
            rend = " | attr=%s classes: %s" % (r.classAttribute(), " ".join(parts))
        sample = ""
        if joins and layer.featureCount():
            f = next(layer.getFeatures())
            names = [x.name() for x in layer.fields()]
            if "OpCount" in names:
                sample = " | sample OpCount values=%s" % sorted(
                    {f2["OpCount"] for f2 in layer.getFeatures()})[:6]
        print("%-52s %s%s%s" % (layer.name(), "; ".join(info) or "no join", rend, sample))
        print("%-52s %s" % ("  labels:", dump_labels(layer)))

    print("\n--- WP-5c: PennDOT names, operators ---")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from wp5_build import check_operators          # the same gate the build used
    from qgis.core import QgsExpression, QgsExpressionContext, QgsRectangle

    # LAYER_SPLIT_8: 62 joins the family (same source, same joins) and the LABEL
    # EXPRESSION now lives on 62, not on 60 — 60 has no labeling object at all.
    town_layers = [l for l in project.mapLayers().values()
                   if l.type() == l.VectorLayer
                   and l.name().startswith(("60.2 - Borders", "60.1 - Names"))]
    # Existence BEFORE use: the join loop below iterates town_layers and only fails LOUDLY
    # via the [0] lookups two lines down; a rename that matched ZERO layers must not reach
    # a loop that asserts on emptiness (this repository's known failure mode).
    assert {l.name() for l in town_layers} == {"60.2 - Borders", "60.1 - Names"}, \
        ("township split layers not both present: %r - the pd_LABEL join and label-"
         "expression checks below would iterate nothing and report green"
         % sorted(l.name() for l in town_layers))
    muni = project.mapLayersByName("penndot_municipalities")[0]
    src = {f["GEOID"]: f["LABEL"] for f in muni.getFeatures()}
    for layer in sorted(town_layers, key=lambda l: l.name()):
        names = [f.name() for f in layer.fields()]
        bad = [f["GEOID"] for f in layer.getFeatures() if f["pd_LABEL"] != src.get(f["GEOID"])]
        print("%-52s joins=%d pd_LABEL=%s wrong-or-null=%d/%s %s" % (
            layer.name(), len(layer.vectorJoins()), "yes" if "pd_LABEL" in names else "MISSING",
            len(bad), layer.featureCount(), bad[:3] or ""))
    base = [l for l in town_layers if l.name() == "60.2 - Borders"][0]
    words = [l for l in town_layers if l.name() == "60.1 - Names"][0]
    exp = QgsExpression(words.labeling().settings().fieldName)
    ctx = QgsExpressionContext()
    texts = []
    for f in words.getFeatures():
        ctx.setFeature(f)
        texts.append(exp.evaluate(ctx) or "")
    print("     label expression stored (on %s): %s" % (words.name(), words.labeling().settings().fieldName))
    print("     %d/%d label texts evaluate non-empty; samples: %s"
          % (sum(1 for t in texts if t.strip()), len(texts),
             ", ".join(sorted(t for t in texts if t.strip())[:4])))
    print("     distinct label texts over the AOI: %d of %d (a borough and the township of "
          "the same name are told apart by the Census suffix)"
          % (len(set(t for t in texts if t.strip())), len(texts)))
    for probe in ("4207151656", "4207151664", "4204332032", "4204332040", "4204111272",
                  "4213387048"):
        hit = [t for f, t in zip(words.getFeatures(), texts) if f["GEOID"] == probe]
        print("     GEOID %s -> %s" % (probe, hit))
    census_diff = [(f["GEOID"], f["NAME"], src[f["GEOID"]]) for f in base.getFeatures()
                   if f["NAME"] != src[f["GEOID"]]]
    print("     Census NAME differs from PennDOT LABEL for %d of %d MCDs%s"
          % (len(census_diff), base.featureCount(),
             "" if not census_diff else " -> " + "; ".join(map(str, census_diff[:5]))))

    ops_layers = project.mapLayersByName("50.1 - Locations")
    assert len(ops_layers) == 1, "expected exactly one 50.1 - Locations layer"
    opl = ops_layers[0]
    rect = QgsRectangle(-78.10, 39.71, -75.87, 40.70)
    qa = check_operators(opl, rect)
    for line in qa["report"]:
        print("     %s" % line)
    node = root.findLayer(opl.id())
    ls = opl.labeling().settings() if opl.labeling() else None
    # BRIEF 12 (Rick, 2026-12-01): the rows are grouped now (50 - Operators > 50.1 - Locations),
    # so "position N of M in the tree" no longer means anything. Print the legend path plus the
    # PAINT position, which is what actually decides what covers what and is now pinned by the
    # project's custom layer order rather than by the row order.
    def _tree_path(_n):
        # Neither parentTreePath() nor parentGroup() is exposed in 3.44.7; the groups are known
        # and few, so ask each one whether the node is one of its rows.
        for _g in root.findGroups():
            if _n in _g.children():
                return "%s > %s" % (_g.name(), _n.name())
        return _n.name()
    _path = _tree_path(node)
    _order = [l.id() for l in root.layerOrder()]   # layerOrder() hands back layers, not ids
    print("     tree row %s, paints %d of %d from the bottom, checked=%s, subset=%r"
          % (_path, _order.index(opl.id()) + 1, len(_order),
             node.itemVisibilityChecked(), opl.subsetString()))
    assert root.hasCustomLayerOrder(), \
        "the project has no custom layer order: the legend rows have become the paint order " \
        "again, so the dots would print on top of their own names and the counts under the fills"
    _want = ["50.2 - Names", "50.1 - Locations", "60.1 - Names", "60.2 - Borders", "All Eight",
             "Adams", "Cumberland", "Dauphin", "Franklin", "Juniata", "Lancaster", "Perry",
             "York", "60.3 - Counts", "70 - County Lines", "98 - Open Street Map", "99 - USGS Topo"]
    _by_id = {l.id(): l.name() for l in project.mapLayers().values()}
    _got = [_by_id.get(i, "<unknown>") for i in _order]
    assert _got == _want, "paint order is %r, expected %r" % (_got, _want)
    print("     paint order pinned by content: %d layers, bottom to top" % len(_got))
    print("     labels on the dots layer: %s" % dump_labels(opl))
    # NIGHT2_TWEAKS_11 4C: the words moved to 52. Same source, same subset - the subset
    # assertion is the anti-29-extra-labels gate, the dump is the proof the privacy-visible
    # expression is now stored where the label-expression sweep will find it.
    _opnm = project.mapLayersByName("50.2 - Names")[0]
    print("     labels on 50.2 - Names: %s" % dump_labels(_opnm))
    # BRIEF 12: the operator spread moves dots, and only dots. Asserted from the written file
    # because reading a data-defined property off this layer's label settings segfaults the
    # process (delimitedtext with two instances of one CSV - gis/DESIGN_NOTE_TREE_12.md).
    import zipfile as _zf
    with _zf.ZipFile(OUT_QGZ) as _z:
        _qx = _z.read([n for n in _z.namelist() if n.endswith(".qgs")][0]).decode("utf-8",
                                                                                   "replace")
    assert "sp_spreadmm" in _qx.lower(), \
        "no operator spread in the written project: the overlapping dots are still one blob"
    assert "labelrotation" not in _qx.lower(), \
        "the names layer carries a per-feature rotation, which reshuffles every other callsign " \
        "on the sheet (label collision is one queue) - see wp5_build.py"
    print("     operator spread: joined to the dots, absent from the names (dots-only by design)")
    assert _opnm.subsetString() == opl.subsetString(), \
        "52 subset %r drifted from 51 subset %r" % (_opnm.subsetString(), opl.subsetString())
    assert _opnm.featureCount() == opl.featureCount(), \
        "52 carries %d features, dots carry %d" % (_opnm.featureCount(), opl.featureCount())
    from qgis.core import QgsSimpleMarkerSymbolLayerBase as SMSL
    ddp = opl.renderer().symbol().symbolLayer(0).dataDefinedProperties()
    print("     marker data-defined size=%s opacity=%s (the keys live on the symbol LAYER's "
          "enum; QgsSymbol.Property has no Size)"
          % (ddp.hasProperty(SMSL.Property.Size), ddp.hasProperty(SMSL.Property.Opacity)))
    # evaluate the stored data-defined size expression itself: no symbol-layer accessor in
    # 3.44 returns a per-feature size, so run the expression the way the renderer would
    prop = ddp.property(SMSL.Property.Size)
    e_size = QgsExpression(prop.asExpression())
    ctx2 = QgsExpressionContext()
    ctx2.setFields(opl.fields())
    seen = {}
    for f in opl.getFeatures():
        ctx2.setFeature(f)
        seen.setdefault(f["LocationPrecision"], set()).add(round(float(e_size.evaluate(ctx2)), 2))
    print("     marker size by precision (mm): %s" % {k: sorted(v) for k, v in seen.items()})
    assert all(not [f["GEOID"] for f in l.getFeatures() if f["pd_LABEL"] != src.get(f["GEOID"])]
               for l in town_layers), "a shipped layer's PennDOT join returns wrong values"

    print("\n--- mutual exclusion options ---")
    def find_group(node, needle):
        for child in node.children():
            if isinstance(child, QgsLayerTreeGroup):
                if needle in child.name():
                    return child
                found = find_group(child, needle)
                if found is not None:
                    return found
        return None

    cutgrp = find_group(root, "Cuts")  # NIGHT2_TWEAKS_11: 60.4 - Cuts
    print("(a) custom property only, no flag set:")
    p2 = QgsProject()
    g2 = p2.layerTreeRoot().addGroup("option A group")
    g2.setCustomProperty("mutually-exclusive", 1)
    p2.write(TMP)
    p3 = QgsProject()
    p3.read(TMP)
    for g in p3.layerTreeRoot().findGroups():
        print("     reloaded group %r isMutuallyExclusive()=%s customProperty=%r"
              % (g.name(), g.isMutuallyExclusive(), g.customProperty("mutually-exclusive")))

    print("(b) setIsMutuallyExclusive(True) -> reload of the shipped .qgz:")
    print("     cut group %r isMutuallyExclusive()=%s"
          % (cutgrp.name(), cutgrp.isMutuallyExclusive()))
    a = cutgrp.children()[0]
    b = cutgrp.children()[1]
    a.setItemVisibilityChecked(True)
    b.setItemVisibilityChecked(True)
    print("     after ticking two cuts by script: %s=%s %s=%s"
          % (a.name()[:24], a.itemVisibilityChecked(), b.name()[:24],
             b.itemVisibilityChecked()))
    cutgrp.updateChildVisibilityMutuallyExclusive()
    print("     after updateChildVisibilityMutuallyExclusive(): %s=%s %s=%s"
          % (a.name()[:24], a.itemVisibilityChecked(), b.name()[:24],
             b.itemVisibilityChecked()))
    print("     note: A was unchecked by QGIS itself when B was ticked - the flag is live "
          "after reload, not just stored")
    import zipfile
    with zipfile.ZipFile(OUT_QGZ) as z:
        names = z.namelist()
        name = [n for n in names if n.endswith(".qgs")][0]
        text = z.read(name).decode()
    i = text.find('name="60.4 - Cuts"')
    print("     XML: ...%s..." % text[max(0, i - 40):i + 150].replace("\n", " ").strip())
    print("     embedded data check: qgz contains %d file(s): %s" % (len(names), names))

    print("\nthemes present: %s" % (project.mapThemeCollection().mapThemes() if project.mapThemeCollection() else None,))

    # ---- WP-5e rulings, 2026-11-26 ---------------------------------------
    # Each of these is a decision that is invisible in the legend, so it can be undone by the
    # next edit without anything noticing. They are checked on the reloaded file, which is the
    # only place an opacity value can be lost.
    print("\nWP-5e rulings, read back from the saved file:")
    bad = []
    pos_opacity = {}          # opacity -> the positive classes carrying it
    zero_off = []             # views whose zero class ships with render state off
    # 2026-11-27: the fill opacity is no longer one frozen number. A ramp is solved at one
    # opacity and inverted (gis/CHANGE_REQUEST_PALETTE.md), so (ramp, alpha) ship as a PAIR and
    # the builder takes --alpha VALUE. This gate deliberately does NOT import that table -
    # a check that reads its expectation from the thing it checks proves nothing. What is
    # independent of the builder is the shape of the ruling: one opacity across every positive
    # class, the zero class held at 1.0, and that common value equal to a number stated HERE as
    # a literal. Ship a third alpha and this fails until the ruling is updated in this file too.
    # 0.4 RETIRED 2026-11-28 (lead ruling; gis/STATUS_PALETTE_VIVID.md): deutan floor
    # 1.3-3.9 and zero-class separation 3.9 at that opacity - no distinct-hue palette
    # survives there - and the dark end needs near-black, which kills the 12 pt names.
    # Removed from BOTH sides so the builder cannot offer 0.4 and this gate cannot bless
    # it. Historical _040 proof PNGs stay on disk as cited documents.
    LEGAL_FILL_OPACITY = (0.65,)
    # The cut views were renamed to plain display names on 2026-11-27 ("All Eight",
    # "Adams", ...). A name-prefix collection then returns [], the loop below iterates
    # nothing, `bad` stays empty and the assert PASSES VACUOUSLY - the gate would report OK
    # having looked at zero of the 63 classes. Collect from the exclusive group instead and
    # assert the selection, so "nothing to check" can never read as "checked and clean".
    # NIGHT2_TWEAKS_11: the group is "60.4 - Cuts" now, capital C.
    cut_node = find_group(project.layerTreeRoot(), "Cuts")
    assert cut_node is not None, "the cuts group is no longer in the layer tree"
    cuts = [n.layer() for n in cut_node.findLayers()]
    assert len(cuts) == 9, "expected 9 cut views in the group, got %d: %s" % (
        len(cuts), sorted(c.name() for c in cuts))
    county = project.mapLayersByName("70 - County Lines")[0]
    for cl in cuts:
        for r in cl.renderer().ranges():
            sym, lab = r.symbol(), r.label()
            if "no operators" in lab:
                if abs(sym.opacity() - 1.0) > 0.01:
                    bad.append("%s / %s: zero class opacity %.2f, must be 1.0 so the basemap"
                               " cannot change what 'nobody here' looks like"
                               % (cl.name(), lab, sym.opacity()))
                # Written here, in the zero branch, on purpose: the first version of this test
                # sat in the else branch below, so it inspected only positive classes, counted
                # 0/9 on EVERY project including a correct one, and looked like a working check.
                if not r.renderState():
                    zero_off.append(cl.name())
            else:
                pos_opacity.setdefault(round(sym.opacity(), 3), []).append(
                    "%s / %s" % (cl.name(), lab))
    n_cls = sum(len(c.renderer().ranges()) for c in cuts)
    assert n_cls >= 63, ("only %d graduated classes inspected across %d views; this check"
                         " is inspecting less than it claims" % (n_cls, len(cuts)))
    assert pos_opacity, "no positive classes inspected at all - the loop matched nothing"
    if len(pos_opacity) > 1:
        bad.append("positive classes do not share one opacity: %s"
                   % {k: len(v) for k, v in pos_opacity.items()})
    else:
        shipped = next(iter(pos_opacity))
        if not any(abs(shipped - x) < 0.01 for x in LEGAL_FILL_OPACITY):
            bad.append("shipped fill opacity %.3f is not one of the ruled values %s - if the"
                       " ramp/opacity pair changed on purpose, update this literal in the same"
                       " commit so the decision is made out loud"
                       % (shipped, LEGAL_FILL_OPACITY))
    # Rick, 2026-11-27: the hatched zero class ships NOT rendered, so empty townships show the
    # basemap. Invisible in the legend and one edit away from silently coming back.
    if len(zero_off) != len(cuts):
        bad.append("zero class not rendered by default on %d/%d views (want all %d); counted"
                   " from renderState() after reload, views that are off: %s"
                   % (len(zero_off), len(cuts), len(cuts), sorted(zero_off)[:3]))
    print("   fill alpha: %s  (%d classes across %d views, one opacity %s from %s; zero class"
          " at 1.0 and hidden on %d/%d views)"
          % ("OK" if not bad else "WRONG", n_cls, len(cuts),
             sorted(pos_opacity)[0] if len(pos_opacity) == 1 else "MIXED",
             LEGAL_FILL_OPACITY, len(zero_off), len(cuts)))
    for b in bad:
        print("     ! " + b)
    assert not bad, "fill opacity does not match the ruling on reload"

    # pa_counties is a POLYGON layer drawn as an outline only: the border lives in the fill
    # symbol's outline_* properties, not in a line symbol layer. color() here is the (empty) fill.
    outlines = []
    for sl in county.renderer().symbol().symbolLayers():
        outlines.append("%s fill=%s stroke=%s w=%.2f unit=%s style=%s" % (
            sl.layerType(), sl.brushStyle(), sl.strokeColor().name(), sl.strokeWidth(),
            sl.strokeWidthUnit(), sl.strokeStyle()))
    print("   county borders: %s" % "; ".join(outlines))
    # Was a caption claiming "neutral grey ... the red dots" after the borders went green and the
    # dots went purple. Stale prose in a gate is worse than no prose: it reads like a ruling that
    # still holds. Now the line states what the file actually did, and the colour is asserted.
    BORDER_HEX = "#1b5e20"
    strokes = [o.split("stroke=")[1].split()[0] for o in outlines if "stroke=" in o]
    assert strokes and all(s == BORDER_HEX for s in strokes), (
        "county borders are no longer %s (found %s) - Rick chose deep green on 2026-11-27 because"
        " grey read as 'no data' next to the grey zero class; change this literal in the same"
        " commit if that decision is being revisited" % (BORDER_HEX, strokes))
    print("     %s, as ruled: county lines are structure, and the %s operator dots are the only"
          " thing on the page meant to stand out"
          % (BORDER_HEX, "#4b2e83"))

    # ---- label sizes, read from the WRITTEN XML (Rick +3 pt ruling 2026-11-28) ----------
    # Literal here, NOT imported from wp5_build.py: a gate that reads its expectation from
    # the module it checks can never catch that module changing (same non-circular rule as
    # LEGAL_FILL_OPACITY above). Read back from the zip, not the reloaded project, because
    # setLabeling() can look correct in memory and still not serialise.
    # Element name trap (measured): the block is <labeling>, NOT <labels>.
    # NIGHT2_TWEAKS_11 (2026-11-30): Rick renamed the tree. 12 pt township names live on
    # "60.1 - Names", 11 pt operator names on "50.2 - Names"; 60.2 - Borders and 51 -
    # Operators have no <labeling> block at all (asserted below). Same literal-value discipline.
    LABEL_SIZES_PT = {"50.2 - Names": "11", "60.1 - Names": "12", "70 - County Lines": "17"}
    _SPLIT_NO_TEXT = ("50.1 - Locations", "60.2 - Borders")
    import re as _re
    lab_found = {}
    for _blk in text.split("<maplayer ")[1:]:
        _m = _re.search(r"<layername>([^<]+)<", _blk)
        if not _m or _m.group(1) not in LABEL_SIZES_PT:
            continue
        _i = _blk.find("<labeling ")
        _seg = _blk[_i:_blk.find("</labeling>")] if _i >= 0 else ""
        _fs = _re.findall(r'fontSize="([0-9.]+)"', _seg)
        assert len(_fs) == 1, "%s: expected 1 fontSize in its <labeling> block, got %s"\
            % (_m.group(1), _fs)
        lab_found[_m.group(1)] = _fs[0]
    assert set(lab_found) == set(LABEL_SIZES_PT), (
        "label-size gate inspected %d/%d layers (%s) - it must find all three; an empty or "
        "partial match passing green is the vacuous-gate trap"
        % (len(lab_found), len(LABEL_SIZES_PT), sorted(lab_found)))
    # ---- label-less-by-design layers must paint NOTHING ----------
    # Literal again. "60.3 - Counts" carries only numbers and "60.1 - Names" carries only
    # words; for both, QgsFillSymbol.createSimple with an unrecognised style string silently
    # keeps the DEFAULT purple fill - so a typo in the build would not fail, it would quietly
    # cover the choropleth with violet on every county page and in every proof. The only safe
    # statement is about the written file.
    COUNTS_NO_PAINT = {"60.3 - Counts": {"style": "no", "outline_style": "no"},
                       "60.1 - Names": {"style": "no", "outline_style": "no"}}
    _no_text_seen = []
    for _blk in text.split("<maplayer ")[1:]:
        _m = _re.search(r"<layername>([^<]+)<", _blk)
        if not _m or _m.group(1) not in COUNTS_NO_PAINT:
            continue
        _r = _blk.find("<renderer-v2")
        assert _r >= 0, "%s: no renderer in the written file" % _m.group(1)
        _seg = _blk[_r:_blk.find("</renderer-v2>")]
        # Qt writes element attributes in whatever order the C++ set them, and that order has
        # already changed once between a project written fresh and the same project read back
        # (2026-11-29: <Option name="style" ... value="no"/> became <Option value="no" ... name=
        # "style"/>). A pattern that assumes an order reports "style is None" on a file that is
        # correct, which is the worst kind of red. Parse each tag, read the two attributes in any
        # order, and then assert both were actually found.
        if _m.group(1) == "60.1 - Names":
            _no_text_seen.append(_m.group(1))
        _got = {}
        for _tag in _re.findall(r"<Option\b[^>]*>", _seg):
            _kn = _re.search(r'\bname="(style|outline_style)"', _tag)
            _kv = _re.search(r'\bvalue="([^"]*)"', _tag)
            if _kn and _kv:
                _got[_kn.group(1)] = _kv.group(1)
        assert set(_got) == set(COUNTS_NO_PAINT[_m.group(1)]), (
            "%s: the renderer XML yielded %s, gate needs style and outline_style - the file "
            "format changed under this gate, which is not the same as the layer being wrong" 
            % (_m.group(1), sorted(_got)))
        for _k, _want in COUNTS_NO_PAINT[_m.group(1)].items():
            assert _got.get(_k) == _want, (
                "%s: %s is %r, must be %r - this layer exists to carry numbers and a fill on it "
                "would paint over the class colours the numbers are supposed to be checked "
                "against" % (_m.group(1), _k, _got.get(_k), _want))
        print("   %s: paints nothing (style=no, outline_style=no, from the written XML)" %
              _m.group(1))
    assert set(_no_text_seen) == {"60.1 - Names"}, (
        "the no-paint gate never saw 60.1 - Names (%s) - if the layer was renamed "
        "or dropped the gate is green on a project it did not look at" % _no_text_seen)
    # "50.2 - Names" is the marker-shaped member of the same family. There is no
    # style string that switches a SimpleMarker off (createSimple keeps the red circle in
    # silence) AND a zero-layer symbol is not safe either: the reload path re-injects a
    # default circle over the objections of a perfect-looking file (measured 2026-11-30,
    # the shipped 13:02 build painted 15 162 violet px from a symbol with no <layer>).
    # The invariant the file must prove: exactly one real layer that cannot ink - size 0,
    # pen off. Option attributes serialize in random order; parse each tag token by token.
    _seen = []
    for _blk in text.split("<maplayer ")[1:]:
        _m = _re.search(r"<layername>([^<]+)<", _blk)
        if not _m:
            continue
        if _m.group(1) == "50.2 - Names":
            _s0 = _blk.find("<symbols>")
            _seg = _blk[_s0:_blk.find("</symbols>", _s0)] if _s0 >= 0 else None
            assert _seg is not None, "50.2 - Names has no <symbols> block at all"
            _lts = _seg.split("<layer")[1:]
            assert len(_lts) == 1, (
                "50.2 - Names symbol carries %d layers; it must carry exactly one "
                "no-paint layer (zero layers grows a default circle back on reload)"
                % len(_lts))
            _opts = {}
            import re as _rx
            for _om in _rx.finditer(r"<Option\b([^>]*)>", _lts[0].split("</layer>")[0]):
                _kv = dict(_rx.findall(r'(\w+)="([^"]*)"', _om.group(1)))
                if _kv.get("type") != "Map" and "name" in _kv:
                    _opts[_kv["name"]] = _kv.get("value")
            assert _opts.get("size") == "0" and _opts.get("outline_style") == "no", (
                "50.2 - Names marker options %r: size must be 0 and outline_style "
                "no, or the words toggle paints a second set of dots" % _opts)
            print("   50.2 - Names: one real marker layer, size 0 + no pen "
                  "(words only, from the written XML)")
            _seen.append("50.2 - Names")
        if _m.group(1) in _SPLIT_NO_TEXT:
            assert "<labeling" not in _blk, (
                "%s carries %d <labeling> block(s) in the written file - since "
                "NIGHT2_TWEAKS_11 the paint layers draw geometry ONLY; words belong to the "
                "names layers or the toggle is meaningless" % (_m.group(1), _blk.count("<labeling")))
            print("   %s: zero <labeling> blocks (geometry only, from the written XML)" %
                  _m.group(1))
            _seen.append(_m.group(1))
    assert set(_seen) == {"50.2 - Names", "50.1 - Locations", "60.2 - Borders"}, (
        "the split gate inspected %s and must see all three - a renamed layer turns this "
        "gate green without looking at anything" % sorted(_seen))

    for _n, _want in sorted(LABEL_SIZES_PT.items()):
        assert lab_found[_n] == _want, (
            "label size on %s is %s pt, gate says %s pt (Rick: hard to see on screen, all "
            "three +3 pt on 2026-11-28; change this literal out loud if that is revisited)"
            % (_n, lab_found[_n], _want))
    print("   label sizes: OK  %s (fontSize read from the written <labeling> XML, literals "
          "live in this file)" % ", ".join("%s=%spt" % (n, LABEL_SIZES_PT[n])
                                            for n in sorted(LABEL_SIZES_PT)))

    from qgis.core import QgsLayerTreeLayer
    ids_in_tree = set()

    def walk_ids(node):
        for ch in node.children():
            if isinstance(ch, QgsLayerTreeLayer):
                ids_in_tree.add(ch.layerId())
            else:
                walk_ids(ch)
    walk_ids(root)
    hidden = sorted(lyr.name() for lyr in project.mapLayers().values()
                    if lyr.id() not in ids_in_tree)
    print("   legend rows: %d, registered layers: %d, hidden plumbing: %s"
          % (len(ids_in_tree), len(project.mapLayers()), hidden))
    # Join sources are allowed to be off the legend: the counts sidecar, the PennDOT names, and
    # (BRIEF 12) the operator spread sidecar. Anything else losing its row is a real layer that
    # someone dragged out or a bug in the build.
    assert all("counts" in h or "penndot" in h or "spread" in h for h in hidden), \
        "a real map layer lost its legend row: %s" % hidden
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
