"""exp10: is B's vanish floor real, or is it my ground set eating itself?

GROUNDS is sampled from all_layers_aoi.png, which is painted with the CURRENT red ramp, so
a salmon class "vanishing into" a pink pixel there is partly circular. Re-measure the same
candidates over tile-only grounds (basemap_preview samples, raw and at the shipped 75 %).
"""
import palette_red_lab as P
import dot_color_lab as D
import palette_vivid_lab as V

ALPHA = 0.65
HUES = [105, 25, 349, 300, 65, 249]
TILE = [b for b in P.build_backdrops() if b["alias"][0].startswith("basemap_preview")]
NAMED = [("osm land", "#f2efe9"), ("osm woodland", "#add19e"), ("osm grass", "#c8facc"),
         ("osm park", "#d8f2c9"), ("osm cropland", "#e6f8c0"), ("residential", "#e892a2"),
         ("retail", "#f9d3da"), ("road orange", "#f9b29c"), ("road gold", "#fcd6a4"),
         ("water", "#aad3df"), ("sand", "#e8e0c8"), ("paper", P.PAPER)]
for nm, h in NAMED:
    TILE.append({"rgb": P.hexrgb(h), "alias": [nm], "share": 0.0})
    TILE.append({"rgb": 0.75 * P.hexrgb(h) + 0.25 * 255, "alias": [nm + " @75%"], "share": 0.0})

CAND = {
    "B (recommended, top 95)": ["#fbf66d", "#ffbcb8", "#ff85be", "#8e79f6", "#b05506", "#005284"],
    "B-deep 88/50 C45": ["#dcd850", "#ff9590", "#fc60ab", "#7661dd", "#8e4303", "#003c62"],
    "B-deep 84/52 C55": ["#c9c821", "#ff847f", "#ff4fa8", "#725cf3", "#924605", "#02446e"],
    "B-paleC55 90/55": ["#e4e239", "#ffa4a0", "#ff70b7", "#8670ed", "#ab5103", "#055180"],
}
print("candidate        full-set vanish          tile-only vanish            "
      "  per class, tile only (1 / 2 / 3-5 / 6-10 / 11-20 / 21+)")
for nm, f in CAND.items():
    r = V.profile(f, ALPHA, {})
    per = r["invis_per_class"]
    tvals = []
    for i, s in enumerate(f):
        w = min((P.de0000(P.over(P.hexrgb(s), b["rgb"], ALPHA), b["rgb"]), b["alias"][0])
                for b in TILE)
        tvals.append(w[0])
    tv = min(tvals)
    tw = [b for b, v in zip(P.CLASSES, tvals) if v == tv][0]
    print("%-19s %5.1f (%s on %s)  %5.1f (%s)  %s"
          % (nm, r["invis"][0], r["invis"][1], r["invis"][2], tv, tw,
             "  ".join("%4.1f" % v for v in tvals)))

print("\nsweep: highest vanishes (tile-only) you can buy, and what it costs elsewhere")
print("  variant              tilevan fullvan    N   deut  prot  grey  step  zero")
out = []
for top in (95, 92, 90, 88, 86):
    for bot in (55, 52, 50):
        step = (top - bot) / 5.0
        Ls = [top - i * step for i in range(6)]
        for C in (45.0, 55.0):
            f, ach = V.ladder(Ls, HUES, C, ALPHA)
            if max(abs(a - t) for a, t in zip(ach, Ls)) > 1.5:
                continue
            r = V.profile(f, ALPHA, {})
            if not r["monotone"]:
                continue
            tv = min(min(P.de0000(P.over(P.hexrgb(s), b["rgb"], ALPHA), b["rgb"]) for b in TILE)
                     for s in f)
            out.append((tv, "top %d bot %d C%d" % (top, bot, int(C)), r))
out.sort(reverse=True)
for tv, name, r in out[:10]:
    print("  %-20s  %5.1f   %5.1f  %4.1f %5.1f %5.1f %5.1f %5.1f %5.1f"
          % (name, tv, r["invis"][0], r["adj"]["normal"][0], r["adj"]["deuteranopia"][0],
             r["adj"]["protanopia"][0], r["adj"]["greyscale"][0], r["min_lstep"], r["zero"][0]))
