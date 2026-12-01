"""exp5: the dot shortlist against the map's own inks, its opacity tiers, and its casing."""
import numpy as np
import palette_red_lab as P
import dot_color_lab as D
import palette_vivid_lab as V

PAL = ["#eee960", "#ffba84", "#ff918d", "#ff65ae", "#826ce9", "#0770ae"]   # span30 warm->cool
ALPHA = 0.65
DOTS = [("fluorescent lime", "#aeea00"), ("lime 500", "#7cb518"), ("kelly", "#4ca64c"),
        ("olive", "#6b8e23"), ("forest", "#33691e"), ("violet shipped", "#4b2e83")]
INKS = [("county border #1b5e20", "#1b5e20"), ("township outline", P.TOWNSHIP_OUTLINE),
        ("township label", "#1a1a1a"), ("operator label", "#000000"),
        ("zero hatch", P.ZERO_HATCH), ("zero fill", P.ZERO_FILL),
        ("paper", P.PAPER), ("white buffer", "#ffffff")]
OPS = D.real_surrounds()
SUR = D.real_painted(OPS, PAL, ALPHA) + [{"rgb": o["tile"], "name": o["who"], "kind": "basemap"}
                                         for o in OPS]
TIERS = [("exact pin 100%", 1.0, "2.0 mm"), ("ZIP centroid 70%", 0.70, "3.0 mm"),
         ("coarse pin 45%", 0.45, "3.8 mm")]

print("dot vs the map's own inks, and vs its own three opacity tiers")
print("(the tiers matter: a translucent dot is the dot colour pulled toward whatever it sits on)\n")
for nm, h in DOTS:
    d = P.hexrgb(h)
    inks = sorted((P.de0000(d, P.hexrgb(x)), t) for t, x in INKS)[:3]
    print("  %-17s %-9s  inks: %s" % (nm, h, "   ".join("%s %.1f" % (t, v) for v, t in inks)))
    for tn, a, size in TIERS:
        vals = []
        for s in SUR:
            comp = a * d + (1.0 - a) * s["rgb"]
            vals.append((P.de0000(comp, s["rgb"]), s["name"]))
        vals.sort()
        print("      %-16s %s  worst %.1f (%s)   p5 %.1f"
              % (tn, size, vals[0][0], vals[0][1], np.percentile([v[0] for v in vals], 5)))
    for cn, ch in (("white casing", "#ffffff"), ("dark casing", "#1a1a1a")):
        ring = P.hexrgb(ch)
        r = min((P.de0000(ring, s["rgb"]), s["name"]) for s in SUR)
        dot = min((P.de0000(d, s["rgb"]), s["name"]) for s in SUR)
        print("      casing %-12s ring worst %.1f (%s)  dot worst %.1f  silhouette %.1f"
              % (cn, r[0], r[1], dot[0], min(r[0], dot[0])))
