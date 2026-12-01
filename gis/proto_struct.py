#!/usr/bin/env python3
"""proto_struct.py - throwaway verification harness for briefs/STRUCT_FIXES.md (t1n).

Proves each structural change by RE-READING a written .qgz: raw XML text first (the
artifact QGIS actually opens), then a fresh QgsProject read of the same file for the
values the GUI would apply. Never trusts an in-memory value the builder set.

Expectations are HARDCODED literals here; they are not read back from gis/wp5_build.py,
so a change to the builder cannot quietly move the goalposts.

Usage:  python3 gis/proto_struct.py /tmp/proto.qgz        # unmodified -> must be RED
        python3 gis/proto_struct.py /tmp/struct_test.qgz  # rebuilt     -> must be GREEN

Exit code: 0 all green, 1 something failed, 2 the file cannot be read.
"""
import os
import re
import subprocess
import sys
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

TARGET = sys.argv[1] if len(sys.argv) > 1 else "/tmp/struct_test.qgz"

# ---- hardcoded expectations (from the brief and from probes measured 2026-11-27) ----
DEEP_GREEN_RGB = "27,94,32"          # "#1b5e20" as QGIS writes colours
OLD_GREY_RGB = "64,64,64"            # "#404040"
ZERO_LABEL = "0 - no operators"
ZERO_FILL_RGB = "217,217,217"        # "#d9d9d9", the hatch ground, must SURVIVE
N_CHORO = 9                          # all-eight + 8 counties; 8 or 10 is wrong
RANGES_TOTAL = 63                    # 9 layers x 7 classes, render attr on every one
CUT_NAMES = ["All Eight", "Adams", "Cumberland", "Dauphin", "Franklin",
             "Juniata", "Lancaster", "Perry", "York"]
AOI_CENTRE = (-77.0, 40.2)           # x=lon, y=lat
# AOI centre in EPSG:3857, computed 2026-11-27 from projinfo/pyproj default operation
# (the operation QGIS applied before any pin). If a "fix" moves this point, it is wrong.
EXPECT_M = (-8571600.791082066, 4895048.440561676)

FAILS = []
NCHECKS = [0]


def check(name, ok, detail):
    NCHECKS[0] += 1
    print("  %-4s %s\n         %s" % ("PASS" if ok else "FAIL", name, detail))
    if not ok:
        FAILS.append(name)


def main():
    try:
        zf = zipfile.ZipFile(TARGET)
        qgs_name = [n for n in zf.namelist() if n.endswith(".qgs")][0]
        xml = zf.read(qgs_name).decode("utf-8")
    except Exception as exc:
        print("cannot read %s: %r" % (TARGET, exc))
        return 2
    print("verifying %s (%d bytes of .qgs XML)" % (TARGET, len(xml)))

    def block_of(layer_name):
        i = xml.find("<layername>%s</layername>" % layer_name)
        if i < 0:
            return None
        s = xml.rfind("<maplayer", 0, i)
        e = xml.find("</maplayer>", i)
        return xml[s:e]

    print("\n[1] county border colour")
    cty = block_of("70 - County Lines") or ""
    check("1a border is deep green #1b5e20",
          DEEP_GREEN_RGB in cty and OLD_GREY_RGB not in cty,
          "'%s' in county block: %s | old grey '%s' still there: %s"
          % (DEEP_GREEN_RGB, DEEP_GREEN_RGB in cty, OLD_GREY_RGB, OLD_GREY_RGB in cty))
    # ORDER-AGNOSTIC on purpose (measured 2026-11-27): QGIS serialises <Option> attributes
    # in a hash-dependent ORDER that varies between builds - struct_test wrote
    # name="outline_style" ... value="dash", ramp_b wrote value="dash" ... name=... . A
    # literal 'name" value="' grep fails on identical content.
    def opt(name, val, blob):
        # ANY tag with this name may carry the value: the county block holds several
        # symbols (green dashed 0.86 border among them), first match must not decide.
        return any('name="%s"' % name in t and 'value="%s"' % val in t
                   for t in re.findall(r"<Option[^>]*>", blob))
    check("1b dash pattern + 0.86 mm width kept",
          opt("outline_style", "dash", cty) and opt("outline_width", "0.86", cty),
          "dash: %s | 0.86: %s" % (opt("outline_style", "dash", cty),
                                   opt("outline_width", "0.86", cty)))

    print("\n[2] zero class render state")
    total_false = xml.count('render="false"')
    total_ranges = len(re.findall(r"<range[^>]*render=", xml))
    choropleth = [n for n in CUT_NAMES if block_of(n)]
    per_layer = {}
    for n in choropleth:
        b = block_of(n)
        falses = re.findall(r'<range[^>]*render="false"[^>]*/?>', b)
        zero_false = [r for r in falses if 'label="%s"' % ZERO_LABEL in r]
        per_layer[n] = (len(falses), len(zero_false),
                        "LinePatternFill" in b, ZERO_FILL_RGB in b)
    n_false_layers = sum(1 for v in per_layer.values() if v[0] == 1 and v[1] == 1)
    check("2a render=\"false\" appears exactly %d times (= %d choropleth layers)"
          % (N_CHORO, N_CHORO), total_false == N_CHORO,
          "found %d (render=\"true\": %d, total ranges: %d expected %d)"
          % (total_false, xml.count('render="true"'), total_ranges, RANGES_TOTAL))
    check("2b choropleth layer count is exactly %d" % N_CHORO, len(choropleth) == N_CHORO,
          "found %d of %s" % (len(choropleth), CUT_NAMES))
    check("2c per layer: exactly ONE range off, and it is '%s'" % ZERO_LABEL,
          n_false_layers == N_CHORO,
          "%d/%d layers ok; per-layer (off, zero-off): %s"
          % (n_false_layers, N_CHORO, {k: v[:2] for k, v in per_layer.items()}))
    hatch_ok = all(v[2] and v[3] for v in per_layer.values())
    check("2d hatched zero SYMBOL survives unchanged (toggleable back on)",
          hatch_ok and len(per_layer) == N_CHORO,
          "LinePatternFill+%s in every zero class: %s" % (ZERO_FILL_RGB, hatch_ok))

    print("\n[3] basemap defaults")
    osm_blk = block_of("98 - Open Street Map") or ""
    usgs_blk = block_of("99 - USGS Topo") or ""
    osm_op = re.findall(r'<rasterrenderer[^>]*opacity="([^"]*)"', osm_blk)
    usgs_op = re.findall(r'<rasterrenderer[^>]*opacity="([^"]*)"', usgs_blk)
    check("3a OSM raster renderer opacity persisted as 0.75 in the XML",
          osm_op == ["0.75"], "opacity attribute(s) in OSM block: %s" % osm_op)
    check("3b USGS Topo stays fully opaque", usgs_op == ["1"],
          "opacity attribute(s) in USGS block: %s" % usgs_op)

    def tree_checked(name):
        m = re.search(r'<layer-tree-layer [^>]*name="%s"[^>]*>' % re.escape(name), xml)
        return re.search(r'checked="([^"]+)"', m.group(0)).group(1) if m else None
    check("3c legend tick: OSM Qt::Checked, USGS Qt::Unchecked",
          tree_checked("98 - Open Street Map") == "Qt::Checked"
          and tree_checked("99 - USGS Topo") == "Qt::Unchecked",
          "OSM %r / USGS %r" % (tree_checked("98 - Open Street Map"),
                                tree_checked("99 - USGS Topo")))

    print("\n[4] cut layer names")
    names = re.findall(r"<layername>([^<]+)</layername>", xml)
    missing = [n for n in CUT_NAMES if names.count(n) != 1]
    check("4a the 9 plain names exist exactly once", not missing,
          "missing/dup: %s | all layer names: %s" % (missing, names))
    check("4b old names are gone ('cut B', 'all eight counties')",
          "cut B" not in xml and "all eight counties" not in xml,
          "'cut B' present: %s | 'all eight counties' present: %s"
          % ("cut B" in xml, "all eight counties" in xml))
    check("4c untouched neighbours keep their names",
          "60 - Townships | base" in names and "70 - County Lines" in names
          and "60 - Townships | cuts (tick one)" in xml,
          "base/county-lines/cut-group present: %s"
          % ["60 - Townships | base" in names, "70 - County Lines" in names,
             "60 - Townships | cuts (tick one)" in xml])

    print("\n[6] project CRS + pinned transform")
    pcs = re.findall(r"<projectCrs>.*?</projectCrs>", xml, re.S)
    pcs_ok = (len(pcs) == 1 and "<authid>EPSG:3857</authid>" in pcs[0])
    check("6a exactly one <projectCrs>, authid EPSG:3857", pcs_ok,
          "projectCrs blocks: %d, EPSG:3857 in it: %s"
          % (len(pcs), bool(pcs) and "<authid>EPSG:3857</authid>" in pcs[0]))
    tctx = re.findall(r"<transformContext>.*?</transformContext>", xml, re.S)
    ops = re.findall(r"<srcDest [^>]*>", tctx[0]) if tctx else []
    op_str = None
    if ops:
        m = re.search(r'coordinateOp="([^"]*)"', ops[0])
        op_str = m.group(1) if m else None
    pinned_ok = (len(tctx) == 1 and len(ops) == 1 and op_str
                 and "+proj=pipeline" in op_str and "+proj=webmerc" in op_str
                 and "axisswap" not in op_str
                 and 'allowFallback="0"' in ops[0])
    check("6b transformContext has exactly one non-empty operation, no axisswap",
          bool(pinned_ok),
          "transformContext blocks: %d, srcDest children: %d, op: %r"
          % (len(tctx), len(ops), (op_str or "")[:140]))

    # projinfo CLI (PROJ itself, a third voice): the 4269->3857 pair IS ballpark (that is
    # what made QGIS prompt); 4326->3857 is not, so pinning only the first pair is enough.
    def projinfo_ballpark(src, dst):
        out = subprocess.run(["projinfo", "-s", src, "-t", dst],
                             capture_output=True, text=True).stdout
        return "has ballpark transformation" in out
    b4269, b4326 = projinfo_ballpark("EPSG:4269", "EPSG:3857"), \
        projinfo_ballpark("EPSG:4326", "EPSG:3857")
    check("6c ballpark only where we pinned", b4269 and not b4326,
          "4269->3857 ballpark: %s | 4326->3857 ballpark: %s" % (b4269, b4326))

    # ---- reloaded-project leg: what QGIS will actually apply when Rick opens the file ----
    from pyproj.transformer import Transformer
    from qgis.core import (QgsApplication, QgsProject, QgsCoordinateReferenceSystem,
                           QgsCoordinateTransform, QgsPointXY)
    app = QgsApplication([], False)
    app.initQgis()
    project = QgsProject.instance()
    ok_read = project.read(TARGET)
    print("\n[re] QgsProject.read: %s; reloaded values:" % ok_read)
    lyr = [l for l in project.mapLayers().values() if l.name() == "98 - Open Street Map"]
    re_op = lyr[0].renderer().opacity() if lyr else None
    check("3d reloaded OSM renderer opacity == 0.75",
          re_op is not None and abs(re_op - 0.75) < 1e-9, "opacity: %r" % re_op)
    node = project.layerTreeRoot().findLayer("98 - Open Street Map") or None
    def vis(name):
        ids = [l.id() for l in project.mapLayers().values() if l.name() == name]
        n = project.layerTreeRoot().findLayer(ids[0]) if ids else None
        return n.isVisible() if n else None
    check("3e reloaded legend: OSM visible, USGS not",
          vis("98 - Open Street Map") is True and vis("99 - USGS Topo") is False,
          "OSM %r USGS %r" % (vis("98 - Open Street Map"), vis("99 - USGS Topo")))
    cops = project.transformContext().coordinateOperations()
    pinned = [v for k, v in cops.items() if k == ("EPSG:4269", "EPSG:3857")]
    check("6d reloaded transformContext carries a NON-EMPTY pinned operation",
          len(pinned) == 1 and pinned[0].strip() != "",
          "coordinateOperations: %s" % {k: (v[:60] + "..." if len(v) > 60 else v)
                                        for k, v in cops.items()})

    # 6c proof: three ways to the AOI centre, expectation HARDCODED above.
    legs = {}
    if pinned and pinned[0].strip():
        t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4269"),
                                   QgsCoordinateReferenceSystem("EPSG:3857"),
                                   project.transformContext())
        p = t.transform(QgsPointXY(*AOI_CENTRE))
        legs["qgis pinned context"] = (p.x(), p.y())
    if op_str:
        legs["pipeline-from-XML via pyproj"] = Transformer.from_pipeline(op_str).transform(
            AOI_CENTRE[0], AOI_CENTRE[1])
    legs["PROJ plain default (pyproj)"] = Transformer.from_crs(
        "EPSG:4269", "EPSG:3857", always_xy=True).transform(*AOI_CENTRE)
    devs = []
    for who, (x, y) in legs.items():
        d = max(abs(x - EXPECT_M[0]), abs(y - EXPECT_M[1]))
        devs.append(d)
        print("         %-32s %.9f %.9f  dev %.3e m" % (who, x, y, d))
    check("6e all legs land on the hardcoded AOI-centre point (< 1e-6 m)",
          len(legs) == 3 and max(devs) < 1e-6,
          "max deviation: %.3e m over %d legs" % (max(devs) if devs else -1, len(legs)))

    app.exitQgis()

    print("\n%s  (%d checks, %d failed)"
          % ("ALL GREEN" if not FAILS else "RED: " + "; ".join(FAILS),
             NCHECKS[0], len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
