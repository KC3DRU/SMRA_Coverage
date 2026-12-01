"""exp8: finalists, full profile, including the non-adjacent question the
adjacency-only objective hides."""
import numpy as np
import palette_red_lab as P
import dot_color_lab as D
import palette_vivid_lab as V

G = P.build_backdrops()
ALPHA = 0.65
OPS = D.real_surrounds()
DOTS = [("kelly", "#4ca64c"), ("lime 500", "#7cb518"), ("violet shipped", "#4b2e83")]
CAND = [
    ("A warm->cool", [105, 65, 25, 350, 300, 250]),
    ("B interleaved", [105, 25, 350, 300, 65, 250]),
    ("C interleaved alt", [105, 350, 25, 300, 65, 250]),
    ("D red today", None),
]
for nm, hues in CAND:
    f = P.RAMP_SHIP_B if hues is None else V.ladder([95, 87, 79, 71, 63, 55], hues, 45.0, ALPHA)[0]
    r = V.profile(f, ALPHA, {})
    print("=" * 118)
    print("%s   fills %s" % (nm, " ".join(f)))
    print("   L*    " + " ".join("%6.1f" % v for v in r["paper_L"]) +
          "   C* " + " ".join("%5.1f" % v for v in r["paper_C"]) +
          "   h " + " ".join("%4.0f" % v for v in r["paper_h"]))
    print("   adjacent: N %.1f (%s)  D %.1f (%s)  P %.1f (%s)  grey %.1f (%s)"
          % (r["adj"]["normal"][0], r["adj"]["normal"][1], r["adj"]["deuteranopia"][0],
             r["adj"]["deuteranopia"][1], r["adj"]["protanopia"][0], r["adj"]["protanopia"][1],
             r["adj"]["greyscale"][0], r["adj"]["greyscale"][1]))
    print("   EVERY pair (|i-j|>=2): %.1f (%s on %s)   <- what a reader comparing two "
          "non-neighbouring townships sees" % (r["nonadj"][0], r["nonadj"][1], r["nonadj"][2] if len(r["nonadj"]) > 2 else "-"))
    print("   zero class %.1f (%s)   vanishes %.1f (%s on %s)"
          % (r["zero"][0], r["zero"][1], r["invis"][0], r["invis"][1], r["invis"][2]))
    print("   label: text CR %.2f  buffer CR %.2f | county border %.1f (%s) | "
          "min L* step %.1f  span %.1f"
          % (r["text_cr"], r["buffer_cr"], r["border"][0], r["border"][1], r["min_lstep"], r["span"]))
    sur = D.real_painted(OPS, f, ALPHA) + [{"rgb": o["tile"], "name": o["who"], "kind": "basemap"}
                                           for o in OPS]
    painted = [P.over(P.hexrgb(s), P.hexrgb(P.PAPER), ALPHA) for s in f]
    for dn, dh in DOTS:
        d = P.hexrgb(dh)
        tiers = []
        for a in (1.0, 0.70, 0.45):
            tiers.append(min(P.de0000(a * d + (1 - a) * s["rgb"], s["rgb"]) for s in sur))
        print("      dot %-14s vs palette classes %5.1f | real worst %5.1f | tiers "
              "100/70/45%%: %.1f %.1f %.1f"
              % (dn, min(P.de0000(d, p) for p in painted), min(P.de0000(d, s["rgb"]) for s in sur),
                 tiers[0], tiers[1], tiers[2]))
