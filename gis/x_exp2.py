"""Scratch experiment 2: can six distinct hues ALSO have monotonic lightness?

Designs the ramp in PAINTED space (what the reader sees over the paper the legend is
painted on), then inverts to a fill hex at an explicit alpha.
"""
import itertools
import numpy as np
import palette_red_lab as P

PAPER = P.hexrgb(P.PAPER)
GROUNDS = P.build_backdrops()


def fills_from_ladder(Ls, hues, Cs, alpha, ground=PAPER):
    """Fill hexes whose painted colours over `ground` sit on the L* ladder."""
    fills, painted, ok = [], [], True
    for L, h, C in zip(Ls, hues, Cs):
        c = float(C)
        while True:
            pint = P.lab_to_srgb(L, c, h)
            f = (pint - (1.0 - alpha) * ground) / alpha
            if f.min() >= 0.0 or c <= 1.0:
                break
            c *= 0.94
        f = np.clip(f, 0.0, 255.0)
        got = P.over(f, ground, alpha)
        # A rung the paper will not paint is not a rung: a fill channel that had to be
        # clamped means the reader sees a different lightness than the ladder promised.
        if abs(P.lstar(got) - L) > 1.5:
            ok = False
        fills.append(P.tohex(f))
        painted.append(got)
    return fills, painted, ok


def profile(fills, alpha, label=""):
    """Worst case over the real basemap grounds."""
    out = {}
    for key, fn in ():
        pass
    worst = {"normal": 99, "deuteranopia": 99, "protanopia": 99, "greyscale": 99,
             "lstep": 99, "span": 99, "mono": True, "zero": 99, "invis": 99,
             "pair_nonadj": 99}
    for bd in GROUNDS:
        g = bd["rgb"]
        painted = [P.over(P.hexrgb(s), g, alpha) for s in fills]
        Ls = [P.lstar(p) for p in painted]
        steps = [Ls[i] - Ls[i + 1] for i in range(len(Ls) - 1)]
        if any(s <= 0 for s in steps):
            worst["mono"] = False
        worst["lstep"] = min(worst["lstep"], min(steps))
        worst["span"] = min(worst["span"], Ls[0] - Ls[-1])
        for v in ("normal", "deuteranopia", "protanopia", "greyscale"):
            worst[v] = min(worst[v], min(P.adjacent_de(painted, v)))
        for i in range(len(painted)):
            worst["zero"] = min(worst["zero"],
                                P.de0000(painted[i], P.hexrgb(P.ZERO_FILL)))
            # does the shaded area read as shaded at all on this ground?
            worst["invis"] = min(worst["invis"], P.de0000(painted[i], g))
            for j in range(i + 2, len(painted)):
                worst["pair_nonadj"] = min(worst["pair_nonadj"],
                                           P.de0000(painted[i], painted[j]))
    worst["label"] = label
    return worst


def show(w, alpha):
    print("  %-26s mono=%-5s lstep %5.1f span %5.1f | adj dE00  norm %5.1f deut %5.1f "
          "prot %5.1f grey %5.1f | zero %5.1f invis %5.1f nonadj %5.1f"
          % (w["label"], w["mono"], w["lstep"], w["span"], w["normal"], w["deuteranopia"],
             w["protanopia"], w["greyscale"], w["zero"], w["invis"], w["pair_nonadj"]))


LAD = {
    "step6 span30": [92, 86, 80, 74, 68, 62],
    "step6b top95": [95, 89, 83, 77, 71, 65],
    "step5 span25": [90, 85, 80, 75, 70, 65],
    "step7 span35": [95, 88, 81, 74, 67, 60],
}
HUESETS = {
    "prim+sec wheel": [88, 55, 22, 350, 312, 262],
    "warm->cool": [95, 60, 28, 355, 320, 280],
    "no-green": [52, 30, 12, 340, 305, 265],
    "cool->warm": [262, 300, 340, 25, 55, 90],
    "cb-dark2-ish": [85, 125, 165, 355, 297, 55],
}
for alpha in (0.65, 0.40):
    print("\n===== alpha %.2f" % alpha)
    for lname, Ls in LAD.items():
        for hname, hues in HUESETS.items():
            for Cm in (45.0, 35.0):
                Cs = [Cm] * 6
                f, painted, ok = fills_from_ladder(Ls, hues, Cs, alpha)
                if not ok:
                    continue
                w = profile(f, alpha, "%s / %s / C%d" % (lname, hname, Cm))
                show(w, alpha)
                print("      fills  " + " ".join(f))

print("\n===== hue assignment search at alpha 0.65, ladder step6 span30 (92..62)")
Ls = LAD["step6 span30"]
# Pool of candidate rung hues.  Every ordered 6-subset of 14 is 4004 sequences, and
# each is cheap-screened over the paper ground alone before the full worst-over-grounds
# profile runs on the survivors.  The screen is deterministic and the order is fixed.
HUES = [95, 75, 60, 50, 40, 25, 10, 350, 335, 315, 295, 275, 250, 165]


def screen(fills, alpha):
    """Paper-ground-only version of profile(), for the search."""
    painted = [P.over(P.hexrgb(s), PAPER, alpha) for s in fills]
    Ls = [P.lstar(p) for p in painted]
    steps = [Ls[i] - Ls[i + 1] for i in range(len(Ls) - 1)]
    if any(s <= 0 for s in steps):
        return None
    vals = [min(P.adjacent_de(painted, v)) for v in
            ("normal", "deuteranopia", "protanopia", "greyscale")]
    zero = min(P.de0000(p, P.hexrgb(P.ZERO_FILL)) for p in painted)
    invis = min(P.de0000(p, PAPER) for p in painted)
    return min(min(vals), zero - 6.0, invis - 6.0), vals, zero, invis


cands = []
n = 0
for combo in itertools.combinations(HUES, 6):
    for seq in (list(combo), list(combo)[::-1]):
        n += 1
        f, painted, ok = fills_from_ladder(Ls, seq, [40.0] * 6, 0.65)
        if not ok:
            continue
        s = screen(f, 0.65)
        if s is None:
            continue
        cands.append((s[0], seq, s))
cands.sort(key=lambda t: -t[0])
print("   screened %d ordered hue sequences; %d in gamut AND monotone over paper"
      % (n, len(cands)))
for sc, seq, s in cands[:12]:
    f, painted, ok = fills_from_ladder(Ls, seq, [40.0] * 6, 0.65)
    w = profile(f, 0.65, str(seq))
    print("   screen %.1f (n %.1f d %.1f p %.1f g %.1f zero %.1f)" %
          (sc, s[1][0], s[1][1], s[1][2], s[1][3], s[2]))
    show(w, 0.65)
    print("      fills " + " ".join(f))
