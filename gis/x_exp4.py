"""exp4: a palette that leaves green OUT, so the dot can be the green Rick asked for."""
import numpy as np
import palette_red_lab as P
import dot_color_lab as D
import palette_vivid_lab as V

PAPER = P.hexrgb(P.PAPER)
G = P.build_backdrops()
BASE_ONLY = [b for b in G if b["alias"][0].startswith("basemap_preview")] + \
            [dict(b, alias=["paper"]) for b in []]
NAMED_GREEN = [("osm woodland", "#add19e"), ("osm grass", "#c8facc"), ("osm park", "#d8f2c9"),
               ("osm cropland", "#e6f8c0"), ("land background", "#f2efe9"),
               ("urban residential", "#e892a2"), ("road orange", "#f9b29c"),
               ("water", "#aad3df"), ("white", "#ffffff"), ("paper", P.PAPER),
               ("zero grey", P.ZERO_FILL)]
WASH = [(nm + " @75%", P.tohex(0.75 * np.array(P.hexrgb(h)) + 0.25 * 255))
        for nm, h in NAMED_GREEN]
PALE = NAMED_GREEN + WASH
DOTS = [("fluorescent lime", "#aeea00"), ("electric lime", "#c6ff00"), ("lime 100", "#99ff1a"),
        ("lime 500", "#7cb518"), ("kelly", "#4ca64c"), ("olive", "#6b8e23"),
        ("forest", "#33691e"), ("violet shipped", "#4b2e83"), ("red retired", "#b2182b")]
OPS = D.real_surrounds()

PALS = {
    "warm->cool span30": ["#eee960", "#ffba84", "#ff918d", "#ff65ae", "#826ce9", "#0770ae"],
    "warm->cool span40": ["#fbf66d", "#ffbf8c", "#ff8b87", "#f458a1", "#6c58d3", "#005284"],
}
for nm, Ls in (("span30", [92, 86, 80, 74, 68, 62]), ("span40", [95, 87, 79, 71, 63, 55])):
    for hn, hues in (("greenfree 70", [70, 35, 8, 340, 295, 250]),
                     ("greenfree 55", [55, 25, 355, 320, 285, 250]),
                     ("no-green wide", [75, 35, 5, 345, 300, 255])):
        f, ach = V.ladder(Ls, hues, 45.0, 0.65)
        PALS["%s / %s" % (nm, hn)] = f

print("=" * 122)
print("PALETTES (alpha 0.65)")
print("=" * 122)
for nm, f in PALS.items():
    r = V.profile(f, 0.65, {})
    print("\n  %-24s obj %5.1f mono=%s" % (nm, V.objective(r), r["monotone"]))
    print("     fills " + " ".join(f))
    print("     L*    " + " ".join("%6.1f" % v for v in r["paper_L"]) +
          "  C* " + " ".join("%5.1f" % v for v in r["paper_C"]) +
          "  h " + " ".join("%4.0f" % v for v in r["paper_h"]))
    print("     adj N %.1f D %.1f P %.1f G %.1f | step %.1f span %.1f | zero %.1f | "
          "vanish %.1f (%s) | nonadj %.1f"
          % (r["adj"]["normal"][0], r["adj"]["deuteranopia"][0], r["adj"]["protanopia"][0],
             r["adj"]["greyscale"][0], r["min_lstep"], r["span"], r["zero"][0],
             r["invis"][0], r["invis"][1] + " " + r["invis"][2], r["nonadj"][0]))
    bi = [b for b in BASE_ONLY]
    iv = P.de0000 if False else None
    worst = min((P.de0000(P.over(P.hexrgb(s), b["rgb"], 0.65), b["rgb"]), P.CLASSES[i],
                 b["alias"][0]) for i, s in enumerate(f) for b in bi)
    print("     vanish on TILE ONLY %.1f (%s on %s)" % worst[:3])

print("\n" + "=" * 122)
print("DOT x PALETTE: worst CIEDE2000 of the dot against the palette, the tile, and reality")
print("=" * 122)
for pn, f in PALS.items():
    sur = D.real_painted(OPS, f, 0.65) + [{"rgb": o["tile"], "name": "tile", "kind": "basemap"}
                                          for o in OPS]
    painted = [P.over(P.hexrgb(s), PAPER, 0.65) for s in f]
    print("\n  %s  %s" % (pn, " ".join(f)))
    print("     %-18s %6s | pal cls | real | tile refs (worst 3)          | grey vs white"
          % ("dot", "L*"))
    for dn, dh in DOTS:
        d = P.hexrgb(dh)
        pal = min(P.de0000(d, p) for p in painted)
        real = min(P.de0000(d, s["rgb"]) for s in sur)
        refs = sorted(((P.de0000(d, P.hexrgb(h)), nm) for nm, h in PALE), key=lambda t: t[0])[:3]
        gw = P.de0000(P.simulate(d, "greyscale"), P.simulate(P.hexrgb("#ffffff"), "greyscale"))
        cr = P.wcag_contrast(d, P.hexrgb("#ffffff"))
        print("     %-18s %6.1f | %7.1f | %4.1f | %s | %5.1f  CR %.2f"
              % (dn, P.lstar(d), pal, real,
                 "  ".join("%s %.1f" % (n, v) for v, n in refs), gw, cr))
