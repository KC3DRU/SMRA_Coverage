#!/usr/bin/env python3
"""Collision cost of LABELS_PLUS3 (+3 pt on operator/township/county labels).

One small basemap-free render of the eight-county view (no XYZ layers, so a
SEQUENTIAL job is legal here - the tile-blankness rule only binds when tiles join).
For each label size set we ask PAL, through the job's labeling results, how many
labels it actually placed, and from the placed label bounding boxes we compute
pairwise overlap area (the clutter Rick pays for with bigger type).

Run: QT_QPA_PLATFORM=offscreen python3 -u gis/proto_label_collision.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np  # noqa: E402
import gpkg_readonly  # noqa: E402

from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.core import (QgsApplication, QgsProject, QgsMapSettings,  # noqa: E402
                       QgsMapRendererSequentialJob, QgsCoordinateReferenceSystem,
                       QgsCoordinateTransform, QgsVectorLayerSimpleLabeling)

PROJ = sys.argv[1] if len(sys.argv) > 1 else "/tmp/vivid_test.qgz"
NEW = {"Operators": 11.0, "60 - Townships | base": 12.0, "70 - County Lines": 17.0}
OLD = {"Operators": 8.0, "60 - Townships | base": 9.0, "70 - County Lines": 14.0}
NAMES = ("Operators", "60 - Townships | base", "All Eight", "70 - County Lines")


def set_size(lyr, pt):
    lab = lyr.labeling()
    assert lab is not None, "%s has no labeling" % lyr.name()
    s = lab.settings()
    fmt = s.format()
    fmt.setSize(pt)
    s.setFormat(fmt)
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(s))
    back = lyr.labeling().settings().format().size()
    assert abs(back - pt) < 1e-6, "size patch silent no-op on %s" % lyr.name()


def overlap_stats(boxes):
    """Pairwise bbox overlap area in px^2, summed, and count of overlapping pairs.
    O(n^2) at n<=450 is fine here."""
    b = np.array(boxes, dtype=float)  # x0, y0, x1, y1
    tot_pairs, tot_area = 0, 0.0
    for i in range(len(b)):
        if i + 1 == len(b):
            break
        o = (np.minimum(b[i, 2], b[i + 1:, 2]) - np.maximum(b[i, 0], b[i + 1:, 0]))
        v = (np.minimum(b[i, 3], b[i + 1:, 3]) - np.maximum(b[i, 1], b[i + 1:, 1]))
        m = (o > 0) & (v > 0)
        tot_pairs += int(m.sum())
        tot_area += float((o[m] * v[m]).sum())
    return tot_pairs, tot_area


def run(project, sizes, tag):
    for n, pt in sizes.items():
        set_size(project.mapLayersByName(n)[0], pt)
    st = QgsMapSettings()
    layers = [project.mapLayersByName(n)[0] for n in NAMES]
    st.setLayers(layers)  # THIS binding wants QgsMapLayer objects, not id strings
    src = project.mapLayersByName("All Eight")[0]
    tr = QgsCoordinateTransform(src.crs(), QgsCoordinateReferenceSystem("EPSG:3857"),
                                QgsProject.instance().transformContext())
    st.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    ext = tr.transformBoundingBox(src.extent())
    st.setExtent(ext)
    st.setOutputSize(QSize(1600, 1000))
    st.setOutputDpi(96)
    job = QgsMapRendererSequentialJob(st)
    job.start()
    job.waitForFinished()
    assert not job.renderedImage().isNull(), "%s: null image" % tag
    res = job.takeLabelingResults()
    al = res.allLabels()
    run.mpp = (ext.width() / 1600.0, ext.height() / 1000.0)
    print("%s: allLabels=%d (sample attrs: %s)" % (tag, len(al),
          [a for a in dir(al[0]) if not a.startswith("_")][:20] if al else "none"))
    return al


def per_layer(al, project):
    # attribute is layerID (capital ID) - layerId raises AttributeError (measured)
    idname = {project.mapLayersByName(n)[0].id(): n for n in NAMES}
    out = {}
    for L in al:
        nm = idname.get(L.layerID(), "?") if callable(getattr(L, "layerID", None)) \
            else idname.get(L.layerID, "?")
        out.setdefault(nm, []).append(L)
    return out


def boxes_of(labels):
    # QgsLabelPosition.labelRect is a QRectF in DEVICE (pixel) coordinates (3.x semantics:
    # map settings are handed device coords; verify by checking the union of boxes fits
    # the 1600x1000 output, asserted below - a map-coords misread would give absurd values)
    out = []
    for L in labels:
        r = L.labelRect
        r = r() if callable(r) else r
        if hasattr(r, "xMinimum"):        # binding hands back a QgsRectangle
            out.append((r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()))
        else:                              # or QRectF
            out.append((r.x(), r.y(), r.x() + r.width(), r.y() + r.height()))
    return out


def main():
    app = QgsApplication([], False)
    app.initQgis()
    gpkg_readonly.protect_project_data(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        why="label collision probe only draws")
    p = QgsProject()
    assert p.read(PROJ), PROJ

    report = {}
    for tag, sizes in (("OLD 8/9/14", OLD), ("NEW 11/12/17", NEW)):
        al = run(p, sizes, tag)
        per = per_layer(al, p)
        report[tag] = {}
        for name in NAMES:
            labels = per.get(name, [])
            placed = [L for L in labels if not L.isUnplaced]
            unplaced = len(labels) - len(placed)
            if placed:
                bx = boxes_of(placed)
                # sanity: labelRects must live in the 1600x1000 DEVICE frame
                xs = [c for b in bx for c in (b[0], b[2])]
                ys = [c for b in bx for c in (b[1], b[3])]
                # labelRect comes back in MAP coordinates (EPSG:3857 metres), NOT device px
                # (measured: values ~ -8.6e6). Sanity: boxes sit inside the render extent.
                assert -8.8e6 <= min(xs) and max(xs) <= -8.3e6, (
                    "%s %s: labelRects off-continent: %g..%g" % (tag, name, min(xs), max(xs)))
                mpp_x, mpp_y = run.mpp
                pairs, area_m2 = overlap_stats(bx)
                area = area_m2 / (mpp_x * mpp_y)   # -> px^2 at 1600x1000
            else:
                pairs, area = 0, 0.0
            print("  %-22s candidates=%3d placed=%3d unplaced=%3d overlapping_pairs=%4d "
                  "overlap_area=%.0f px2" % (name, len(labels), len(placed), unplaced,
                                             pairs, area))
            report[tag][name] = (len(placed), pairs, area)
        print()
    print("DELTA new-vs-old:")
    for name in ("Operators", "60 - Townships | base", "70 - County Lines"):
        o, n = report["OLD 8/9/14"][name], report["NEW 11/12/17"][name]
        print("  %-22s placed %+d   overlap pairs %+d   overlap area %+d px2 (%.2f%% of "
              "canvas each)" % (name, n[0] - o[0], n[1] - o[1], n[2] - o[2],
                                100.0 * n[2] / (1600 * 1000)))
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
