"""exp12: (a) does QGIS actually desaturate an RGB raster, (b) what does it look like.

(a) loads a real OSM tile as a raster layer, renders it through
    QgsRasterPipe.hueSaturationFilter() at saturation 100 (no change) and 30, and measures
    the chroma that comes out.  If this fails, the lever is theoretical and the numbers in
    exp11 are decorative.
(b) models the same transform on basemap_preview.png - the shipped basemap composite at its
    shipped 0.75 OSM opacity - so Rick sees the ground the map actually has, not a swatch.
    Model, not a render: the arithmetic is the one in exp11.
"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PIL import Image, ImageDraw
from qgis.PyQt.QtCore import QSize
from qgis.core import (QgsApplication, QgsRasterLayer, QgsMapSettings,
                       QgsMapRendererSequentialJob, QgsRasterPipe)
import palette_red_lab as P

TILE = "/tmp/tile_geo.tif"   # proof/tile_osm.png with a georeference bolted on
PREVIEW = "proof/basemap_preview.png"
OUT = "/tmp/pv_desat_model.png"
B = ["#fbf66d", "#ffbcb8", "#ff85be", "#8e79f6", "#b05506", "#005284"]
ALPHA = 0.65


def chroma_mean(arr):
    lab = P.lab_arr(arr.reshape(-1, 3).astype(float))
    c = np.hypot(lab[:, 1], lab[:, 2])
    return float(c.mean())


def render(tilepath, sat):
    rl = QgsRasterLayer(tilepath, "tile")
    assert rl.isValid(), "tile did not load"
    pipe = rl.pipe()
    hsf = pipe.hueSaturationFilter()
    assert hsf is not None, "no hue/saturation item on an RGB raster pipe"
    hsf.setSaturation(sat)          # the pipe belongs to the layer; no setPipe in 3.44
    st = QgsMapSettings()
    st.setLayers([rl])
    st.setExtent(rl.extent())
    st.setOutputSize(QSize(512, 512))
    st.setOutputDpi(96)
    job = QgsMapRendererSequentialJob(st)
    job.start()
    job.waitForFinished()
    img = job.renderedImage()
    ptr = img.bits().asarray(img.sizeInBytes())
    nch = img.byteCount() // (img.height() * img.width())
    a = np.frombuffer(bytes(ptr), dtype=np.uint8).reshape(img.height(), img.width(), nch)
    return a[:, :, :3].copy(), nch


app = QgsApplication([], False)
app.initQgis()
base, nch = render(TILE, 100)
mild, _ = render(TILE, 50)
deep, _ = render(TILE, 30)
print("QGIS hueSaturationFilter on a real OSM tile RGB raster (channels=%d):" % nch)
for tag, a in (("saturation 100 (as shipped)", base), ("saturation 50", mild),
               ("saturation 30", deep)):
    print("   %-28s mean chroma C* %.1f   mean L* %.1f" % (tag, chroma_mean(a),
                                                           float(P.lab_arr(a.reshape(-1, 3).astype(float))[:, 0].mean())))
import sys; sys.stdout.flush(); os._exit(0) if False else None


def desat_arr(a, f):
    g = (0.299 * a[:, :, 0] + 0.587 * a[:, :, 1] + 0.114 * a[:, :, 2])[:, :, None]
    return np.clip((1 - f) * a + f * g, 0, 255).astype(np.uint8)


prev = np.array(Image.open(PREVIEW).convert("RGB"))
# where is a town? the panel with the most OSM residential pink
res = P.hexrgb("#e892a2")
d = np.abs(prev.astype(int) - res).sum(axis=2)
mask = d < 40
cols = mask.sum(axis=0)
rows = mask.sum(axis=1)
cx = int(np.argmax(np.convolve(cols, np.ones(120), "same")))
cy = int(np.argmax(np.convolve(rows, np.ones(120), "same")))
w, h = 380, 260
x0 = max(0, min(prev.shape[1] - w, cx - w // 2))
y0 = max(0, min(prev.shape[0] - h, cy - h // 2))
print("\nmodel crop origin (%d,%d) with %d residential-pink pixels in the window"
      % (x0, y0, int(mask[y0:y0 + h, x0:x0 + w].sum())))

panels = []
for f in (0.0, 0.3, 0.5, 0.7):
    g = desat_arr(prev[y0:y0 + h, x0:x0 + w], f)
    strip = np.zeros((46, w, 3), dtype=np.uint8)
    seg = w // 6
    for i, hexv in enumerate(B):
        fill = P.hexrgb(hexv)
        # what a township of that class looks like, painted on this ground
        comp = P.over(fill, g[60:106, i * seg:(i + 1) * seg].astype(float), ALPHA)
        strip[0:46, i * seg:(i + 1) * seg] = np.tile(
            comp.reshape(-1, 3).mean(axis=0), (46, seg, 1)).astype(np.uint8)
    panel = np.vstack([g, strip])
    panels.append(panel)
    print("   desat %2d%%  panel mean chroma %.1f  class-2 vs its own ground dE00 %.1f"
          % (100 * f, chroma_mean(panel),
             min(P.de0000(P.over(P.hexrgb(B[1]), g[y, x].astype(float), ALPHA),
                          g[y, x].astype(float))
                 for y in range(0, h, 7) for x in range(0, w, 7))))

big = Image.new("RGB", (w * 2 + 30, panels[0].shape[0] * 2 + 60), (255, 255, 255))
for i, p in enumerate(panels):
    big.paste(Image.fromarray(p), ((i % 2) * (w + 10), (i // 2) * (p.shape[0] + 30)))
dr = ImageDraw.Draw(big)
for i, f in enumerate((0, 30, 50, 70)):
    dr.text(((i % 2) * (w + 10) + 4, (i // 2) * (panels[0].shape[0] + 30) + panels[0].shape[0] + 6),
            "basemap desaturated %d%%   |   palette B classes painted over it" % f, fill=(0, 0, 0))
big.save(OUT)
print("\nwrote %s  (%dx%d)" % (OUT, big.width, big.height))
