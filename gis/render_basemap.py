#!/usr/bin/env python3
"""WP-2 proof renderer: opens data/basemap_smra_6co.qgz and renders the SMRA AOI
to gis/proof/basemap_preview.png (1600x1000) with QgsMapRendererSequentialJob.

Run:  QT_QPA_PLATFORM=offscreen python3 gis/render_basemap.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsProject, QgsMapSettings,
                       QgsMapRendererSequentialJob, QgsRectangle,
                       QgsCoordinateReferenceSystem)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.path.join(ROOT, "data", "basemap_smra_6co.qgz")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gpkg_readonly                                # noqa: E402  WP-9: read-only guard
OUTDIR = os.path.join(ROOT, "gis", "proof")
OUT = os.path.join(OUTDIR, "basemap_preview.png")

# SMRA AOI, lon/lat -78.35..-76.10 / 39.70..40.85, reprojected to EPSG:3857
AOI_3857 = (-8721882.103653, 4822442.387443, -8471413.249368, 4990241.810616)
WIDTH, HEIGHT = 1600, 1000


def main() -> int:
    app = QgsApplication([], False)
    app.initQgis()

    gpkg_readonly.protect_project_data(ROOT, why="render_basemap only draws them")

    project = QgsProject()
    if not project.read(PROJECT):
        print("FAILED to read project: %s" % PROJECT, file=sys.stderr)
        return 2

    layers = list(project.mapLayers().values())
    print("project crs: %s" % project.crs().authid())
    for layer in layers:
        print("  layer %-24r valid=%s provider=%s crs=%s"
              % (layer.name(), layer.isValid(), layer.providerType(), layer.crs().authid()))

    # QgsMapSettings.setLayers() stores layers top-first (index 0 is drawn on top),
    # which matches the project layer tree order read from the .qgz.
    tree_top_first = [node.layer() for node in project.layerTreeRoot().findLayers()
                      if node.layer() is not None] or layers
    print("render order (top first): %s" % [l.name() for l in tree_top_first])
    settings = QgsMapSettings()
    settings.setLayers(list(tree_top_first))
    settings.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    settings.setExtent(QgsRectangle(*AOI_3857))
    settings.setOutputSize(QSize(WIDTH, HEIGHT))
    settings.setOutputDpi(96)
    settings.setBackgroundColor(QColor(221, 221, 221))
    settings.setFlag(QgsMapSettings.Antialiasing, True)

    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    image = job.renderedImage()
    if image.isNull():
        print("FAILED: renderer returned a null image", file=sys.stderr)
        return 3

    os.makedirs(OUTDIR, exist_ok=True)
    if not image.save(OUT, "PNG"):
        print("FAILED to write %s" % OUT, file=sys.stderr)
        return 4

    # blank-image sanity check: count distinct colours across a grid of samples
    sampled = image.convertToFormat(4)  # Format_RGB32
    colors = set()
    for y in range(0, sampled.height(), 25):
        for x in range(0, sampled.width(), 25):
            colors.add(sampled.pixelColor(x, y).name())
    print("distinct sampled colours: %d (%s -> %s)"
          % (len(colors), "IMAGERY" if len(colors) > 20 else "LIKELY BLANK/GREY",
             "ok" if len(colors) > 20 else "blank"))

    print("%s  %dx%d  %d bytes" % (OUT, image.width(), image.height(), os.path.getsize(OUT)))
    sys.stdout.flush()
    # QGIS 3.44 aborts in exitQgis() ("pure virtual method called") once network tile
    # jobs are alive; exit hard after the file is flushed instead.
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
