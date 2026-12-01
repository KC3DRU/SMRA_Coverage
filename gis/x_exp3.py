"""Scratch experiment 3: big-swing distinct-hue ladders, both alphas, full gate table."""
import numpy as np
import palette_red_lab as P

PAPER = P.hexrgb(P.PAPER)
GROUNDS = P.build_backdrops()
RAMP_B = ["#f1b6ba", "#f094a1", "#dc788e", "#bd627d", "#98506b", "#713e55"]
RAMP_A = ["#f6b4be", "#ef879d", "#d16180", "#a74163", "#772444", "#440923"]


def rung(L, h, C, alpha, ground=PAPER):
    c = float(C)
    while True:
        pint = P.lab_to_srgb(L, c, h)
        f = (pint - (1.0 - alpha) * ground) / alpha
        if f.min() >= 0.0 or c <= 1.0:
            break
        c *= 0.94
    return np.clip(f, 0.0, 255.0), c


def ladder_fills(Ls, hues, C, alpha):
    out, chroma = [], []
    for L, h in zip(Ls, hues):
        f, c = rung(L, h, C, alpha)
        out.append(P.tohex(f))
        chroma.append(c)
    return out, chroma


def full(fills, alpha, label):
    w = dict(label=label, mono=True)
    for k in ("normal", "deuteranopia", "protanopia", "greyscale"):
        w[k] = 99.0
    w.update(lstep=99, span=99, zero=99, invis=99, nonadj=99)
    w["invis_where"] = w["worst_ground"] = ""
    for bd in GROUNDS:
        g = bd["rgb"]
        painted = [P.over(P.hexrgb(s), g, alpha) for s in fills]
        Ls = [P.lstar(p) for p in painted]
        st = [Ls[i] - Ls[i + 1] for i in range(5)]
        if any(s <= 0 for s in st):
            w["mono"] = False
        if min(st) < w["lstep"]:
            w["lstep"], w["worst_ground"] = min(st), bd["alias"][0]
        w["span"] = min(w["span"], Ls[0] - Ls[-1])
        for k in ("normal", "deuteranopia", "protanopia", "greyscale"):
            w[k] = min(w[k], min(P.adjacent_de(painted, k)))
        for i, p in enumerate(painted):
            d0 = P.de0000(p, P.hexrgb(P.ZERO_FILL))
            if d0 < w["zero"]:
                w["zero"], w["zero_where"] = d0, "%s over %s" % (P.CLASSES[i], bd["alias"][0])
            di = P.de0000(p, g)
            if di < w["invis"]:
                w["invis"], w["invis_where"] = di, "%s over %s" % (P.CLASSES[i], bd["alias"][0])
            for j in range(i + 2, 6):
                w["nonadj"] = min(w["nonadj"], P.de0000(p, painted[j]))
    # paper-only numbers = what the legend key shows
    p0 = [P.over(P.hexrgb(s), PAPER, alpha) for s in fills]
    w["paper_normal"] = min(P.adjacent_de(p0, "normal"))
    w["paper_Ls"] = [round(P.lstar(p), 1) for p in p0]
    w["paper_c"] = [round(P.lch(p)[1], 1) for p in p0]
    w["paper_h"] = [round(P.lch(p)[2]) for p in p0]
    return w


def row(w):
    print("  %-22s mono=%-5s step %4.1f span %4.1f | adj: N %5.1f (paper %5.1f) D %5.1f "
          "P %5.1f G %5.1f | zero %5.1f invis %5.1f nonadj %5.1f"
          % (w["label"], w["mono"], w["lstep"], w["span"], w["normal"], w["paper_normal"],
             w["deuteranopia"], w["protanopia"], w["greyscale"], w["zero"], w["invis"],
             w["nonadj"]))


LADS = {
    "span30 step6": [92, 86, 80, 74, 68, 62],
    "span40 step8": [95, 87, 79, 71, 63, 55],
    "span44 step8.8": [96, 87.2, 78.4, 69.6, 60.8, 52],
}
HUESEQ = {
    "warm->cool 55": [95, 45, 12, 335, 285, 230],
    "warm->cool 65": [100, 45, 10, 330, 275, 210],
    "cool->warm": [230, 275, 330, 10, 45, 100],
    "gold-anchored": [105, 60, 25, 350, 300, 250],
    "dark2 order": [85, 125, 168, 205, 290, 350],
}
for alpha in (0.65, 0.40):
    print("\n===== alpha %.2f" % alpha)
    row(full(RAMP_B if alpha == 0.65 else RAMP_A, alpha, "SHIPPED red"))
    for lname, Ls in LADS.items():
        for hname, hues in HUESEQ.items():
            for C in (55.0, 40.0):
                f, chroma = ladder_fills(Ls, hues, C, alpha)
                w = full(f, alpha, "%s|%s|C%d" % (lname, hname, C))
                row(w)
                if w["mono"] and w["greyscale"] >= 4.0 and w["zero"] >= 12:
                    print("      fills   " + " ".join(f))
                    print("      painted " + " ".join(P.tohex(P.over(P.hexrgb(x), PAPER, alpha))
                                                      for x in f))
                    print("      L*      " + " ".join("%5.1f" % v for v in w["paper_Ls"]) +
                          "   C* " + " ".join("%4.1f" % v for v in w["paper_c"]) +
                          "   h  " + " ".join("%4d" % v for v in w["paper_h"]))
                    print("      zero@ %s ; invis@ %s ; worst-ground lstep@ %s"
                          % (w.get("zero_where"), w["invis_where"], w["worst_ground"]))
