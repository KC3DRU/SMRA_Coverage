#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PALETTE_VIVID lab: can six DISTINCT hues also be a monotonic density ramp, and what
colour is left for the dots?

    python3 gis/palette_vivid_lab.py            # the whole report
    python3 gis/palette_vivid_lab.py --selftest # only the checker gate (fast)

Rick's ruling (2026-11-28): the classes are too similar, try something like ColorBrewer
Dark2 or a primary/secondary mix, and put the operator dots in a colour that is NOT in the
palette, "perhaps a vibrant fluorescent lime green".

Everything here is measurement.  Nothing in this file writes a project file; t23 implements
from gis/STATUS_PALETTE_VIVID.md.

Two things are re-used rather than re-invented:
  gis/palette_red_lab.py  - CIEDE2000, CVD matrices, gamma-space compositing, the 23 real
                            basemap grounds sampled out of gis/proof/*.png.
  gis/dot_color_lab.py    - the real dot surrounds (what is actually under each of the 250
                            pins), the render script's census tolerance box.

Ramp/opacity coupling (established in RAMP-SHIP and re-verified here): a fill hex is only
correct at the alpha it was solved for, so every candidate is re-derived at each alpha
instead of being re-measured.
"""

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import palette_red_lab as P        # noqa: E402
import dot_color_lab as D          # noqa: E402

PAPER = P.hexrgb(P.PAPER)
WHITE = P.hexrgb("#ffffff")
ZERO = P.hexrgb(P.ZERO_FILL)
HATCH = P.hexrgb(P.ZERO_HATCH)
ALPHAS = (0.65, 0.40)
DOT_TODAY = "#4b2e83"
DOT_RETIRED = "#b2182b"
BORDER_TODAY = P.COUNTY_BORDER_GREEN_A            # #1b5e20
INKS = {"township label": "#1a1a1a", "operator label": "#000000",
        "township outline": P.TOWNSHIP_OUTLINE, "zero hatch": P.ZERO_HATCH}

# Ramps that exist in the project or in ColorBrewer, i.e. picked rather than built.
RAMP_RED_65 = ["#f1b6ba", "#f094a1", "#dc788e", "#bd627d", "#98506b", "#713e55"]
RAMP_RED_40 = ["#f6b4be", "#ef879d", "#d16180", "#a74163", "#772444", "#440923"]
DARK2 = ["#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02"]


# --------------------------------------------------------------------- construction
def rung(L, hue, chroma, alpha, ground=PAPER):
    """Fill hex whose PAINTED colour over `ground` sits at L*(L), hue, chroma.

    Designed in painted space because every gate in this brief is about what the reader
    sees; the fill hex is only the means.  Chroma is pulled toward neutral until the fill
    is a colour an 8-bit printer can mix (a clamped channel is not the colour measured).
    """
    c = float(chroma)
    while True:
        painted = P.lab_to_srgb(L, c, hue)
        f = (painted - (1.0 - alpha) * np.asarray(ground, float)) / alpha
        if f.min() >= 0.0 or c <= 1.0:
            break
        c *= 0.94
    return np.clip(f, 0.0, 255.0), c


def ladder(Ls, hues, chroma, alpha, ground=PAPER):
    fills, achieved = [], []
    for L, h in zip(Ls, hues):
        f, c = rung(L, h, chroma, alpha, ground)
        fills.append(P.tohex(f))
        achieved.append(P.lstar(P.over(f, ground, alpha)))
    return fills, achieved


# --------------------------------------------------------------------- checkers
# Each one carries a passing case and a failing case; --selftest runs them all.  A
# checker with only a passing case is a decoration, and this project has been bitten by
# two of those this week.
def ck_monotone(fills, alpha, grounds):
    """(monotone, min L* step, span) as painted, WORST over the grounds."""
    mono, worst_step, worst_span, where = True, 99.0, 99.0, ""
    for bd in grounds:
        Ls = [P.lstar(P.over(P.hexrgb(s), bd["rgb"], alpha)) for s in fills]
        steps = [Ls[i] - Ls[i + 1] for i in range(len(Ls) - 1)]
        if any(s <= 0 for s in steps):
            mono = False
        if min(steps) < worst_step:
            worst_step, where = min(steps), bd["alias"][0]
        worst_span = min(worst_span, Ls[0] - Ls[-1])
    return {"monotone": mono, "min_lstep": worst_step, "span": worst_span, "where": where}


def ck_adjacent(fills, alpha, grounds):
    """Worst CIEDE2000 between neighbouring classes, per vision, over the grounds."""
    out = {}
    for v in P.VISIONS:
        best = (99.0, "", "")
        for bd in grounds:
            painted = [P.over(P.hexrgb(s), bd["rgb"], alpha) for s in fills]
            vals = P.adjacent_de(painted, v)
            i = int(np.argmin(vals))
            if vals[i] < best[0]:
                best = (vals[i], P.PAIRS[i], bd["alias"][0])
        out[v] = best
    return out


def ck_zero(fills, alpha, grounds):
    """Distance from every positive class to the zero class as it is drawn (grey + hatch).

    The zero layer ships unchecked, but the legend still paints the grey, and Rick reads
    the legend first.
    """
    worst = (99.0, "", "")
    for bd in grounds:
        for i, s in enumerate(fills):
            p = P.over(P.hexrgb(s), bd["rgb"], alpha)
            for ref, nm in ((ZERO, "grey"), (HATCH, "hatch")):
                d = P.de0000(p, ref)
                if d < worst[0]:
                    worst = (d, "%s vs zero %s" % (P.CLASSES[i], nm), bd["alias"][0])
    return worst


def ck_invisible(fills, alpha, grounds):
    """Does a shaded township read as shaded at all on each ground?

    A class fill composited onto a ground of its own colour is a class that is not on the
    map.  This is the measurement that says whether a hue family may be used at all on a
    basemap that is 41 % green.
    """
    worst = (99.0, "", "")
    per_class = []
    for i, s in enumerate(fills):
        best = (99.0, "")
        for bd in grounds:
            g = bd["rgb"]
            d = P.de0000(P.over(P.hexrgb(s), g, alpha), g)
            if d < best[0]:
                best = (d, bd["alias"][0])
        per_class.append(best)
        if best[0] < worst[0]:
            worst = (best[0], P.CLASSES[i], best[1])
    return worst, per_class


def ck_nonadjacent(fills, alpha, grounds):
    """Worst pair that is NOT neighbours - the reader compares class 1 with class 4 too."""
    worst = (99.0, "")
    for bd in grounds:
        painted = [P.over(P.hexrgb(s), bd["rgb"], alpha) for s in fills]
        for i in range(len(painted)):
            for j in range(i + 2, len(painted)):
                d = P.de0000(painted[i], painted[j])
                if d < worst[0]:
                    worst = (d, "%s|%s over %s" % (P.CLASSES[i], P.CLASSES[j], bd["alias"][0]))
    return worst


def ck_labels(fills, alpha, grounds):
    """White-buffer contrast over each class: what keeps 9 pt #1a1a1a readable."""
    rows = P.label_legibility(fills, grounds)
    return min(r["buffer_cr"] for r in rows), min(r["text_cr"] for r in rows)


def ck_vs_ink(color, others, vision="normal"):
    """Worst CIEDE2000 from one opaque ink (a dot, a border) to a list of them."""
    c = P.simulate(P.hexrgb(color), vision)
    return min((P.de0000(c, P.simulate(P.hexrgb(h), vision)), nm) for nm, h in others)


def ck_paper(color):
    """The dot's own visibility floor: against the paper and the palest map surfaces."""
    refs = [("white", "#ffffff"), ("paper", P.PAPER), ("zero grey", P.ZERO_FILL),
            ("osm parkland", "#d8f2c9"), ("osm grass", "#c8facc"),
            ("osm woodland", "#add19e"), ("land background", "#f2efe9")]
    out = []
    for nm, h in refs:
        d = P.de0000(P.hexrgb(color), P.hexrgb(h))
        dg = P.de0000(P.simulate(P.hexrgb(color), "greyscale"),
                      P.simulate(P.hexrgb(h), "greyscale"))
        out.append((nm, d, dg, P.wcag_contrast(P.hexrgb(color), P.hexrgb(h))))
    return out


def ck_census(color, base_signal=None):
    """gis/wp5_render.py's dot census: what its tolerance box would count as a dot.

    basemap_preview.png has no dots in it, so every hit there is a false positive.
    """
    wide_b, ppm_b, tight_b = D.mask_hits(color, "basemap_preview.png")
    wide_a, ppm_a, tight_a = D.mask_hits(color, "all_layers_aoi.png")
    ref = base_signal if base_signal else 5610          # today's red dot, all_layers_aoi
    return {"basemap_false_px": wide_b, "basemap_false_pct_of_dot": 100.0 * wide_b / ref,
            "filled_px_vs_red": wide_a / float(ref), "tight_px": tight_b + tight_a}


def ck_cvd_collapse(color):
    """How much of a colour survives each colour vision deficiency, as chroma."""
    out = {}
    for v in P.VISIONS:
        s = P.simulate(P.hexrgb(color), v)
        out[v] = (P.lstar(s), float(np.hypot(*P.lab(s)[1:])))
    return out


# --------------------------------------------------------------------- checker gate
def selftest(verbose=True):
    """Every checker gets one case it must pass and one it must catch."""
    ok = True
    grounds = P.build_backdrops()
    good, _ = ladder([95, 87, 79, 71, 63, 55], [105, 63, 25, 350, 300, 250], 45.0, 0.65)

    def check(name, good_val, bad_val, verdict, fmt="%.1f"):
        """One value the checker produces, one rule, one case each way.

        `verdict` is what the report uses to call a number acceptable.  The check is only
        worth running if a known-good input satisfies it AND a known-bad input does not.
        """
        nonlocal ok
        g, b = verdict(good_val), verdict(bad_val)
        fine = g and not b
        if not fine:
            ok = False
        if verbose:
            print("   %-20s good %8s -> %-5s   bad %8s -> %-5s   %s"
                  % (name, fmt % good_val, "ok" if g else "FLAG",
                     fmt % bad_val, "ok" if b else "FLAG", "OK" if fine else "*** BROKEN ***"))
        return fine

    check("monotone L*",
          ck_monotone(good, 0.65, grounds)["monotone"],
          ck_monotone(DARK2, 0.65, grounds)["monotone"],
          lambda v: v is True, fmt="%s")
    check("adjacent dE00",
          ck_adjacent(good, 0.65, grounds)["normal"][0],
          ck_adjacent(["#888888"] * 6, 0.65, grounds)["normal"][0],
          lambda v: v >= 8.0)
    z_fill = P.tohex(np.clip((ZERO - 0.35 * PAPER) / 0.65, 0, 255))   # paints AS the zero grey
    check("zero-class gap",
          ck_zero(good, 0.65, grounds)[0],
          ck_zero([z_fill] + good[1:], 0.65, grounds)[0],
          lambda v: v >= 12.0)
    check("class vanishes",
          ck_invisible(good, 0.65, grounds)[0][0],
          ck_invisible(["#add19e"] + good[1:], 0.65, grounds)[0][0],
          lambda v: v >= 1.0)
    check("non-adjacent pairs",
          ck_nonadjacent(good, 0.65, grounds)[0],
          ck_nonadjacent([good[0], good[1], good[0], good[1], good[2], good[3]],
                         0.65, grounds)[0],
          lambda v: v >= 10.0)
    check("dot vs pale ground",
          min(r[1] for r in ck_paper(DOT_TODAY)),
          min(r[1] for r in ck_paper("#ffffff")),
          lambda v: v >= 12.0)
    # The census metric is the frame with the map on it: a dot colour the render script can
    # only count by also counting map ink is a dot count nobody can trust.
    check("dot census noise",
          ck_census(DOT_TODAY)["filled_px_vs_red"],
          ck_census("#1a1a1a")["filled_px_vs_red"],
          lambda v: v <= 1.5)
    # The colour-vision maths itself.  Take the Dark2 pair that is closest in greyscale: it
    # must be unmistakable in normal colour and nearly identical without it.  If the pair
    # stops collapsing, simulate() has been broken and every colour-blindness number below
    # is fiction; if it stops being distinct, the metric has been broken the other way.
    def grey_closest(ramp):
        best = (99.0, None, None)
        for i in range(len(ramp)):
            for j in range(i + 1, len(ramp)):
                g = P.de0000(P.simulate(P.hexrgb(ramp[i]), "greyscale"),
                             P.simulate(P.hexrgb(ramp[j]), "greyscale"))
                if g < best[0]:
                    best = (g, ramp[i], ramp[j])
        n = P.de0000(P.hexrgb(best[1]), P.hexrgb(best[2]))
        return n, best[0], best[1], best[2]

    nrm, gry, ca, cb = grey_closest(DARK2)
    GREY_PAIR = (ca, cb)
    check("CVD/grey transform", nrm, gry, lambda v: v >= 12.0)
    # compositing sanity: painting a fill at alpha then re-measuring must round-trip
    f, _ = rung(70.0, 300.0, 40.0, 0.65)
    rt = abs(P.lstar(P.over(f, PAPER, 0.65)) - 70.0)
    if verbose:
        print("   %-22s rung L* round trip %.2f (want < 0.5)" % ("compositing", rt))
    ok = ok and rt < 0.5
    if verbose:
        print("   greyscale-closest Dark2 pair %s / %s: %.1f normal, %.1f without colour"
              % (GREY_PAIR[0], GREY_PAIR[1], nrm, gry))
        print("   checker gate: %s" % ("ALL CHECKERS HAVE BOTH CASES" if ok else "BROKEN"))
    return ok


# --------------------------------------------------------------------- candidates
# Ladders in PAINTED L* over the paper the legend is printed on.
LADDERS = {
    "span30": [92.0, 86.0, 80.0, 74.0, 68.0, 62.0],
    "span40": [95.0, 87.0, 79.0, 71.0, 63.0, 55.0],
}
HUESEQS = {
    "warm->cool": [105, 63, 25, 350, 300, 250],     # gold, orange, red, rose, purple, blue
    "warm->teal": [100, 47, 11, 335, 285, 231],     # same idea, cool end ends on teal
    "dark2 hues": [85, 125, 168, 205, 290, 350],    # Dark2's own hue wheel, forced ordinal
    "cool->warm": [250, 300, 350, 25, 63, 105],     # inverted: pale blue, dark gold
}


def candidates():
    """name -> {alpha: hexes}.  Built ramps are re-derived at each alpha; picked ramps are
    used as they are, which is exactly how they fail."""
    out = {
        "today red @shipped": {0.65: list(RAMP_RED_65), 0.40: list(RAMP_RED_40)},
        "dark2 as drawn": {a: list(DARK2) for a in ALPHAS},
    }
    dark = sorted(DARK2, key=lambda h: -P.lstar(P.over(P.hexrgb(h), PAPER, 0.65)))
    out["dark2 sorted by L*"] = {a: list(dark) for a in ALPHAS}
    for lname, Ls in LADDERS.items():
        for hname, hues in HUESEQS.items():
            for C in (45.0, 55.0):
                name = "%s / %s / C%d" % (lname, hname, C)
                out[name] = {}
                for a in ALPHAS:
                    f, ach = ladder(Ls, hues, C, a)
                    if max(abs(x - y) for x, y in zip(ach, Ls)) > 1.5:
                        continue        # the paper will not paint that ladder at this alpha
                    out[name][a] = f
    return out


def profile(fills, alpha, dots):
    """Everything the brief asks for, worst case over the 23 real grounds."""
    r = {}
    r.update(ck_monotone(fills, alpha, GROUNDS))
    adj = ck_adjacent(fills, alpha, GROUNDS)
    r["adj"] = adj
    r["zero"] = ck_zero(fills, alpha, GROUNDS)
    r["invis"], r["invis_per_class"] = ck_invisible(fills, alpha, GROUNDS)
    r["nonadj"] = ck_nonadjacent(fills, alpha, GROUNDS)
    r["buffer_cr"], r["text_cr"] = ck_labels(fills, alpha, GROUNDS)
    painted = [P.over(P.hexrgb(s), PAPER, alpha) for s in fills]
    r["paper_L"] = [P.lstar(p) for p in painted]
    r["paper_C"] = [P.lch(p)[1] for p in painted]
    r["paper_h"] = [P.lch(p)[2] for p in painted]
    for dn, dc in dots.items():
        r["dot_" + dn] = min(P.de0000(P.hexrgb(dc), p) for p in painted)
    # border and ink collisions: the border is opaque, the classes are painted, so the class
    # side of this comparison has to be taken over the grounds too
    worst_b, where_b = 99.0, ""
    for bd in GROUNDS:
        for i, s in enumerate(fills):
            d = P.de0000(P.hexrgb(BORDER_TODAY), P.over(P.hexrgb(s), bd["rgb"], alpha))
            if d < worst_b:
                worst_b, where_b = d, "%s over %s" % (P.CLASSES[i], bd["alias"][0])
    for k, v in dots.items():
        d = P.de0000(P.hexrgb(BORDER_TODAY), P.hexrgb(v))
        if d < worst_b:
            worst_b, where_b = d, "dot " + k
    r["border"] = (worst_b, where_b)
    r["inks"] = ck_vs_ink(BORDER_TODAY, list(INKS.items()))
    return r


def objective(r):
    """The ranking rule, stated so the reader can disagree with it.

    A class must survive the worst of: colour-blind neighbours, greyscale neighbours, the
    zero grey, and vanishing into a basemap colour.  Normal-vision separation is not in
    the score - it is the thing Rick is asking for and every distinct-hue candidate has it;
    what decides between them is whether they still work for the other 8 % of men.
    """
    return min(r["adj"]["deuteranopia"][0], r["adj"]["protanopia"][0],
               r["adj"]["greyscale"][0], r["zero"][0] - 6.0, r["invis"][0] - 3.0)


GROUNDS = P.build_backdrops()


def report_table(dots, alpha):
    cands = candidates()
    rows = []
    for name, per_alpha in cands.items():
        if alpha not in per_alpha:
            print("   %-34s not derivable at alpha %.2f (ladder out of gamut)"
                  % (name, alpha))
            continue
        r = profile(per_alpha[alpha], alpha, dots)
        rows.append((objective(r), name, per_alpha[alpha], r))
    rows.sort(key=lambda t: -t[0])
    print("\n" + "=" * 118)
    print("CANDIDATES AT ALPHA %.2f, worst case over %d real basemap grounds" %
          (alpha, len(GROUNDS)))
    print("=" * 118)
    for score, name, hexes, r in rows:
        print("\n  %-34s objective %5.1f  monotone=%s" % (name, score, r["monotone"]))
        print("     fills    " + " ".join(hexes))
        print("     L*       " + " ".join("%6.1f" % v for v in r["paper_L"]) +
              "   span %.1f  min step %.1f (%s)"
              % (r["span"], r["min_lstep"], r["where"]))
        print("     C*       " + " ".join("%6.1f" % v for v in r["paper_C"]))
        print("     hue      " + " ".join("%6.0f" % v for v in r["paper_h"]))
        print("     adjacent dE00: " + "  ".join(
            "%s %.1f (%s on %s)" % (v[:4], r["adj"][v][0], r["adj"][v][1], r["adj"][v][2])
            for v in P.VISIONS))
        print("     zero class %.1f (%s / %s)   vanishes %.1f (%s / %s)   non-adjacent %.1f (%s)"
              % (r["zero"][0], r["zero"][1], r["zero"][2], r["invis"][0], r["invis"][1],
                 r["invis"][2], r["nonadj"][0], r["nonadj"][1]))
        print("     label buffer CR %.2f (text CR %.2f)   county border now %.1f (%s)   "
              "border vs inks %.1f (%s)"
              % (r["buffer_cr"], r["text_cr"], r["border"][0], r["border"][1],
                 r["inks"][0], r["inks"][1]))
        for dn, dc in dots.items():
            print("     dot %-14s worst over classes %.1f" % (dn, r["dot_" + dn]))
    return rows


# --------------------------------------------------------------------- dot section
LIMES = [("fluorescent lime", "#aeea00"), ("electric lime", "#c6ff00"),
         ("lime 100", "#99ff1a"), ("lime 500", "#7cb518"),
         ("olive fallback", "#6b8e23"), ("forest fallback", "#33691e")]
BORDER_CANDS = [("today deep green", "#1b5e20"), ("near black", "#212121"),
                ("slate", "#37474f"), ("charcoal blue", "#263238"),
                ("walnut", "#5d4037"), ("grey 70", "#616161"),
                ("deep violet (dot)", DOT_TODAY)]


def report_dots(fills65, alpha, ops, grounds_dot):
    print("\n" + "=" * 118)
    print("DOTS: is fluorescent lime visible on THIS map?  palette = %s" % fills65)
    print("=" * 118)
    sur = D.real_painted(ops, fills65, alpha) + [
        {"rgb": o["tile"], "name": "bare tile " + o["who"], "kind": "basemap"} for o in ops]
    print("\n  %-18s %-9s %6s %6s | worst on a real dot surround | vs paper | census" %
          ("dot", "hex", "L*", "C*"))
    cands = LIMES + [("violet shipped", DOT_TODAY), ("red retired", DOT_RETIRED)]
    for nm, h in cands:
        L, C, hu = P.lch(P.hexrgb(h))
        worst = min(P.de0000(P.hexrgb(h), s["rgb"]) for s in sur)
        where = min(sur, key=lambda s: P.de0000(P.hexrgb(h), s["rgb"]))["name"]
        p = ck_paper(h)
        wp = min(p, key=lambda r: r[1])
        cen = ck_census(h)
        cvd = ck_cvd_collapse(h)
        print("  %-18s %-9s %6.1f %6.1f h%3.0f  %.1f (%s)" %
              (nm, h, L, C, hu, worst, where))
        print("      vs pale: " + "  ".join("%s %.1f/%.2f" % (n, d, cr) for n, d, _, cr in p[:4]))
        print("      greyscale vs white %.1f | deut chroma %.1f prot chroma %.1f | "
              "census false %d px (%.1f%% of the red dot's pixels), %.2fx in the filled frame"
              % (ck_paper(h)[0][2], cvd["deuteranopia"][1], cvd["protanopia"][1],
                 cen["basemap_false_px"], cen["basemap_false_pct_of_dot"],
                 cen["filled_px_vs_red"]))
        ring = min(P.de0000(WHITE, s["rgb"]) for s in sur)
        print("      white casing vs the same surrounds: %.1f  -> silhouette min(dot,ring) %.1f"
              % (ring, min(worst, ring)))
    print("\n  lime family vs the palette itself (painted over paper, CIEDE2000):")
    painted = [P.over(P.hexrgb(s), PAPER, alpha) for s in fills65]
    for nm, h in LIMES:
        row = ["%.1f" % P.de0000(P.hexrgb(h), p) for p in painted]
        print("     %-18s " % nm + " ".join("%5s" % v for v in row) +
              "   min %.1f at class %s" % (min(float(v) for v in row),
                                           P.CLASSES[int(np.argmin(
                                               [P.de0000(P.hexrgb(h), p) for p in painted]))]))


def report_borders(fills65, dot, alpha):
    print("\n" + "=" * 118)
    print("COUNTY BORDER against the palette, the dot, and the map's own inks")
    print("=" * 118)
    painted = [P.over(P.hexrgb(s), PAPER, alpha) for s in fills65]
    for nm, h in BORDER_CANDS:
        dcls = [P.de0000(P.hexrgb(h), p) for p in painted]
        ddot = P.de0000(P.hexrgb(h), P.hexrgb(dot))
        dinks = ck_vs_ink(h, list(INKS.items()))
        print("  %-20s worst vs classes %5.1f (%s)  vs dot %5.1f  worst vs inks %5.1f (%s)"
              % (nm, min(dcls), P.CLASSES[int(np.argmin(dcls))], ddot, dinks[0], dinks[1]))


def main():
    if "--selftest" in sys.argv:
        sys.exit(0 if selftest() else 1)
    print("checker gate first (a broken checker invalidates every number below)")
    if not selftest(verbose=False):
        print("*** checker gate FAILED, refusing to report ***")
        sys.exit(1)
    print("   checker gate OK\n")
    ops = D.real_surrounds()
    grounds_dot = D.basemap_grounds()
    dots = {"lime #aeea00": "#aeea00", "violet shipped": DOT_TODAY}
    rows40 = report_table(dots, 0.40)
    rows65 = report_table(dots, 0.65)
    best65 = rows65[0][2]
    report_dots(best65, 0.65, ops, grounds_dot)
    report_borders(best65, "#aeea00", 0.65)
    print("\n  grounds used: " + ", ".join(
        "%s %s" % (o["alias"][0], P.tohex(o["rgb"])) for o in GROUNDS))


# ---------------------------------------------------------------- recommendation
# Solved at the alpha stated; the pair ships together (hexes + opacity).
FINALISTS = {
    "B sun->sea interleaved (recommended)": {
        "alpha": 0.65,
        "fills": ["#fbf66d", "#ffbcb8", "#ff85be", "#8e79f6", "#b05506", "#005284"],
        "hues": [105, 25, 349, 300, 65, 249],
        "ladder": [95, 87, 79, 71, 63, 55],
    },
    "A warm->cool (smoother, weaker deutan)": {
        "alpha": 0.65,
        "fills": ["#fbf66d", "#ffc08a", "#ff8b87", "#f458a1", "#6c58d3", "#005284"],
        "hues": [105, 65, 25, 350, 300, 249],
        "ladder": [95, 87, 79, 71, 63, 55],
    },
    "B-deep 88/52 (tested for the pale-end follow-up; costs deutan)": {
        "alpha": 0.65,
        "fills": ["#dbd931", "#ff9792", "#ff60af", "#7962fa", "#994802", "#02446e"],
        "hues": [105, 25, 349, 300, 65, 249],
        "ladder": [88, 80.8, 73.6, 66.4, 59.2, 52],
        "note": "vanish 6.1 vs B's 4.7, but deutan 5.2 vs B's 7.3 - not shipped",
    },
    "B' best derivable at 0.40 (not recommended)": {
        "alpha": 0.40,
        "fills": ["#ebe405", "#ff9089", "#ff4ba6", "#6541ff", "#5f2a02", "#000d17"],
        "hues": [105, 25, 349, 300, 65, 249],
        "ladder": [92, 86, 80, 74, 68, 62],
    },
}
DOTS_FINAL = {
    "recommended, vivid green": "#4ca64c",
    "brightest shippable green": "#7cb518",
    "Rick's fluorescent lime (fails: CR 1.44 on white, 6.6 at the 45% tier)": "#aeea00",
    "shipped violet (beats every green, not in palette B)": "#4b2e83",
}
CASING_PROPOSAL = {"width_mm": 0.35, "color": "#1a1a1a",
                   "why": "a white ring is 2.5 dE00 from pale surrounds; dark ring 21.1"}
BORDER_PROPOSAL = {"color": "#1b5e20", "keep": True,
                   "why": "palette B holds no green; 27.5 from every class, 26.4 from #4ca64c"}


def report_finalists():
    for nm, c in FINALISTS.items():
        r = profile(c["fills"], c["alpha"], {})
        print("%-42s a%.2f  N %.1f D %.1f P %.1f G %.1f  step %.1f  zero %.1f  vanish %.1f"
              % (nm, c["alpha"], r["adj"]["normal"][0], r["adj"]["deuteranopia"][0],
                 r["adj"]["protanopia"][0], r["adj"]["greyscale"][0], r["min_lstep"],
                 r["zero"][0], r["invis"][0]))


if __name__ == "__main__":
    main()
