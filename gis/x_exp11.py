"""exp11: desaturate the BASEMAP instead of the ramp (lead's lever, 2026-11-28).

Class 2 of palette B vanishes into OSM's built-up pinks. Its colour cannot improve without
paying deutan, so take the competing chroma out of the ground instead. QGIS can do this on
an XYZ layer directly: QgsRasterPipe.hueSaturationFilter().setSaturation(0..200), 100 = no
change - so "desaturate toward its own greyscale by X %" is the same operation the map
would actually run.

Model: grey = 0.299R + 0.587G + 0.114B (gamma space, the same space the compositing model
in palette_red_lab uses); ground' = (1-f)·ground + f·grey.  The fill then composites over
the desaturated ground, which is what the reader sees.
"""
import palette_red_lab as P
import palette_vivid_lab as V

ALPHA = 0.65
B = ["#fbf66d", "#ffbcb8", "#ff85be", "#8e79f6", "#b05506", "#005284"]


def desat(rgb, f):
    g = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    return np_clip((1 - f) * rgb + f * g)


def np_clip(a):
    import numpy as np
    return np.clip(a, 0, 255)


FULL = P.build_backdrops()
TILE = [b for b in FULL if b["alias"][0].startswith("basemap_preview")]
NAMED = [("osm land", "#f2efe9"), ("osm woodland", "#add19e"), ("osm grass", "#c8facc"),
         ("osm park", "#d8f2c9"), ("osm cropland", "#e6f8c0"), ("residential", "#e892a2"),
         ("retail", "#f9d3da"), ("road orange", "#f9b29c"), ("road gold", "#fcd6a4"),
         ("water", "#aad3df"), ("sand", "#e8e0c8"), ("paper", P.PAPER)]
for nm, h in NAMED:
    TILE.append({"rgb": P.hexrgb(h), "alias": [nm]})
    TILE.append({"rgb": 0.75 * P.hexrgb(h) + 0.25 * 255, "alias": [nm + " @75%"]})


def tile_vanish(fills, grounds):
    vals = [min(P.de0000(P.over(P.hexrgb(s), b["rgb"], ALPHA), b["rgb"]) for b in grounds)
            for s in fills]
    return min(vals), vals


print("palette B at alpha 0.65, grounds desaturated toward their own greyscale")
print("  desat  vanish(all 23)  vanish(tile only)  worst class |    N   deut  prot  grey  zero")
for f in (0.0, 0.3, 0.5, 0.7):
    grounds = [dict(b, rgb=desat(b["rgb"], f)) for b in FULL]
    tg = [dict(b, rgb=desat(b["rgb"], f)) for b in TILE]
    V.GROUNDS = grounds
    r = V.profile(B, ALPHA, {})
    tv, vals = tile_vanish(B, tg)
    wc = P.CLASSES[min(range(6), key=lambda i: vals[i])]
    print("  %3d%%   %5.1f           %5.1f              %-6s | %4.1f %5.1f %5.1f %5.1f %5.1f"
          % (100 * f, r["invis"][0], tv, wc, r["adj"]["normal"][0], r["adj"]["deuteranopia"][0],
             r["adj"]["protanopia"][0], r["adj"]["greyscale"][0], r["zero"][0]))

V.GROUNDS = FULL
print("\nwhat desaturation costs the basemap itself: dE00 between the tile colours it uses "
      "to tell apart")
PAIRS = [("woodland", "#add19e", "grass", "#c8facc"), ("woodland", "#add19e", "cropland", "#e6f8c0"),
         ("grass", "#c8facc", "cropland", "#e6f8c0"), ("residential", "#e892a2", "retail", "#f9d3da"),
         ("residential", "#e892a2", "road orange", "#f9b29c"), ("water", "#aad3df", "land", "#f2efe9"),
         ("woodland", "#add19e", "residential", "#e892a2"), ("road gold", "#fcd6a4", "sand", "#e8e0c8")]
print("  pair                                  L* pair    desat  0%    30%    50%    70%")
for n1, h1, n2, h2 in PAIRS:
    a, b = P.hexrgb(h1), P.hexrgb(h2)
    row = [P.de0000(desat(a, f), desat(b, f)) for f in (0, 0.3, 0.5, 0.7)]
    lab = [round(P.lab(x)[0], 1) for x in (a, b)]
    print("  %-36s %-9s         %5.1f  %5.1f  %5.1f  %5.1f"
          % (n1 + " vs " + n2, str(lab), *row))

print("\nhow much of the ground's chroma is left (mean C* over the tile set)")
for f in (0, 0.3, 0.5, 0.7):
    cs = [(P.lab(desat(P.hexrgb(h), f))[1] ** 2
           + P.lab(desat(P.hexrgb(h), f))[2] ** 2) ** 0.5
          for _, h in NAMED if h != P.PAPER]
    print("  %3d%%  mean C* %.1f" % (100 * f, sum(cs) / len(cs)))
