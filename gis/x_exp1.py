"""Scratch experiment 1: Dark2 as an ordinal ramp, and the lime dot."""
import numpy as np
import palette_red_lab as P

DARK2 = ["#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02", "#a6761d"]
D6 = DARK2[:6]
PAPER = P.hexrgb(P.PAPER)
WHITE = P.hexrgb("#ffffff")

print("== Dark2 swatches")
for h in DARK2:
    L, C, hu = P.lch(P.hexrgb(h))
    print("  %-9s L*%5.1f C*%5.1f h%6.1f" % (h, L, C, hu))

for alpha in (0.65, 0.40):
    print("\n== painted over paper at alpha %.2f" % alpha)
    for name, seq in (("canonical D6", D6),
                      ("sorted by painted L*", None)):
        s = seq or sorted(D6, key=lambda h: -P.lstar(P.over(P.hexrgb(h), PAPER, alpha)))
        painted = [P.over(P.hexrgb(h), PAPER, alpha) for h in s]
        Ls = [P.lstar(p) for p in painted]
        print("  %-20s %s" % ("L*: " + ("sorted" if seq is None else "canonical"),
                              " ".join("%.1f" % v for v in Ls)))
        print("     hexes      " + " ".join(P.tohex(p) for p in painted))
        steps = [Ls[i] - Ls[i + 1] for i in range(5)]
        print("     L* steps   " + " ".join("%+.1f" % v for v in steps) +
              "   monotone=%s  span %.1f" % (all(v > 0 for v in steps), Ls[0] - Ls[-1]))
        for v in P.VISIONS:
            vals = P.adjacent_de(painted, v)
            print("     %-12s " % v + " ".join("%5.1f" % x for x in vals) +
                  "   min %.1f" % min(vals))
        # vs zero grey and hatch
        zg = P.hexrgb(P.ZERO_FILL)
        print("     zero-grey  " + " ".join("%5.1f" % P.de0000(p, zg) for p in painted))

print("\n== lime dot candidates: vs white paper, vs pale grounds, vs Dark2 classes")
LIMES = ["#aeea00", "#c6ff00", "#99ff1a", "#7cb518", "#76ff03", "#a4e04a", "#558b2f"]
pale = {"white": "#ffffff", "paper": P.PAPER, "osm parkland?": "#d8f2c9",
        "osm grass": "#c8facc", "osm green urban": "#e0fce0", "woodland": "#add19e",
        "zero grey": P.ZERO_FILL, "land bg": "#f2efe9", "cream": "#f7f3e8"}
for h in LIMES:
    rgb = P.hexrgb(h)
    L, C, hu = P.lch(rgb)
    row = []
    for gname, gh in pale.items():
        row.append("%s %.1f/%.2f" % (gname, P.de0000(rgb, P.hexrgb(gh)),
                                     P.wcag_contrast(rgb, P.hexrgb(gh))))
    print("  %-9s L*%5.1f C*%5.1f h%5.1f  greyscale-dE-vs-white %.1f" %
          (h, L, C, hu, P.de0000(rgb, WHITE)))
    for r in row:
        print("        " + r)
    for v in ("deuteranopia", "protanopia"):
        s = P.simulate(rgb, v)
        print("        %-12s L*%5.1f C*%5.1f  dE-vs-white %.1f" %
              (v, P.lstar(s), np.hypot(*P.lab(s)[1:]), P.de0000(s, WHITE)))
