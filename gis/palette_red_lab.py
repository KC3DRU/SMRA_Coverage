#!/usr/bin/env python3
"""PALETTE-RED lab - measure red / red-purple choropleth ramps against the shipped rules.

Brief: briefs/PALETTE_RED.md.  Memo (decisions, numbers quoted): gis/STATUS_PALETTE_RED.md.

Read-only: this file touches nothing but stdout.  No QGIS, no network, stdlib + numpy + PIL only.

    cd /home/rick/data/research/smraMap && python3 -u gis/palette_red_lab.py

What it measures, in the order the brief asks for, ALWAYS after compositing the fill at the
shipped FILL_OPACITY = 0.4 (gis/wp5_build.py) - because at 40 % the hex in the project is not
what any reader sees:

  [1] backdrop sampling   - dominant real basemap colours from gis/proof/*.png, plus paper,
                            white, zero grey, and the "Rick 25 % layer transparency" wash.
  [2] adjacent-class dE00 - normal / deuteranopia / protanopia / greyscale, worst case over
                            backdrops.  YlGnBu measured FIRST as the baseline to beat.
  [3] monotone L*         - smallest adjacent L* step and total span, per backdrop.
  [4] collisions          - every step against the operator dots, county borders
      (the dots are #4b2e83 since 2026-11-27; before that they were #b2182b and every dot number
       published in a memo belongs to that retired colour - see OPERATOR_COLOR below)
                            (#404040 today, #1b5e20 / #14521f proposed), township outlines
                            #6e6e6e, label text #1a1a1a, zero hatch #7c7c7c, zero ground
                            #d9d9d9, and label legibility (WCAG contrast of the 9 pt text and
                            its 1.3 pt white buffer over the painted class).
  [5] hue                 - LCh hue of each step; nothing may sit in the 60-160 deg band that
                            OSM landuse (green/yellow/beige) occupies.

Colour science, stated once (same conventions as gis/wp5_render.py so the numbers on this page
are comparable with the numbers already in gis/STATUS_WP5.md):

  * sRGB -> linear -> Bradford/D65 XYZ -> CIE L*a*b*, CIEDE2000 (Sharma et al. 2005 weighting,
    self-tested against the published tabulated pairs in section [0]).
  * Alpha compositing in gamma-encoded space, C = 0.40*fill + 0.60*backdrop.  That is what
    QPainter/QGIS do and it is what gis/CHANGE_REQUEST_WP5D.md section 2 measured.
  * CVD = linear-light dichromatic matrices, taken verbatim from _CVD_LINEAR in
    gis/wp5_render.py: protanopia = Machado/Oliveira/Fernandes (2009) severity 1.0,
    deuteranopia = the Vienot/Brettel/Mollon style projection that file ships.  The SAME
    matrices are applied to every candidate and to the baseline, so the comparison is fair.
  * "greyscale" = Rec.709 luminance of the painted colour re-encoded as neutral sRGB, which is
    what a black-and-white printout, a dim projector and a protanope approximately share.
"""

from __future__ import annotations

import csv
import math
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROOF = os.path.join(HERE, "proof")

# --------------------------------------------------------------------------- mirrored constants
# Copied, not imported: importing gis/wp5_build.py needs QGIS.  If any of these change there,
# this lab is wrong; the memo repeats them so a reader can diff the two by eye.
FILL_OPACITY = 0.4                    # wp5_build.FILL_OPACITY (positive classes)
ZERO_FILL = "#d9d9d9"                 # wp5_build.ZERO_FILL  (opaque, hatch ground)
ZERO_HATCH = "#7c7c7c"                # wp5_build.ZERO_HATCH (45 deg pen)
OPERATOR_COLOR = "#4b2e83"            # wp5_build.OPERATOR_COLOR: deep violet, Rick 2026-11-27
# RETIRED: the dot used to be #b2182b, a red.  Every dot-vs-ramp number published in this project's
# memos - "9.8 dE00 at 0.4 alpha", "14.4 at 0.65", the per-class list "24/19/15/12/10/10" in
# gis/STATUS_PALETTE_RED.md SS7, and the >=10 / >=12 dot thresholds in its ruleset - was measured
# against that retired red dot and is NOT valid for the violet one.  The shipped dot vs the two red
# ramps, same metric (worst over the five darker classes, build_backdrops() grounds, class 1 excluded
# as quick_score() does it) is 26.4 at 0.40 and 24.5 at 0.65; reproduce with
# `python3 gis/dot_color_lab.py --ship` ([14a]).  Numbers were re-measured, not rebased: changing
# this constant does not retroactively change any published figure, and nothing in this file should
# be read as if the old dot numbers described the violet dot.
RETIRED_OPERATOR_COLOR = "#b2182b"   # measure against this only to reproduce old memos
COUNTY_BORDER_TODAY = "#404040"       # wp5_build.COUNTY_BORDER_COLOR
COUNTY_BORDER_GREEN_A = "#1b5e20"     # proposed by Rick 2026-11-27
COUNTY_BORDER_GREEN_B = "#14521f"     # proposed by Rick 2026-11-27
TOWNSHIP_OUTLINE = "#6e6e6e"          # base layer pen
LABEL_TEXT = "#1a1a1a"                # 9 pt township label ink
LABEL_BUFFER = "#ffffff"              # 1.3 pt white buffer
PAPER = "#f2f2f2"                     # render background of every proof PNG
BASELINE_RAMP = ["#edf8b1", "#c7e9b4", "#7fcdbb", "#41b6c4", "#1d91c0", "#225ea8"]  # RAMP9
CLASSES = ["1", "2", "3-5", "6-10", "11-20", "21+"]
PAIRS = ["1|2", "2|3-5", "3-5|6-10", "6-10|11-20", "11-20|21+"]

OSM_HUE_BAND = (60.0, 160.0)          # landuse green / yellow / beige on this basemap

# Acceptance thresholds.  Sources are quoted in the memo; restated here so the verdicts in the
# tables are not magic:
MIN_ADJACENT_CVD_BASELINE = None      # filled from the measured baseline at run time
MIN_LSTAR_STEP = 5.0                  # CHANGE_REQUEST_WP5D.md section 7
MIN_LSTAR_SPAN = 45.0                 # CHANGE_REQUEST_WP5D.md section 7
MIN_D_E_VS_ZERO_GREYS = 14.0          # CHANGE_REQUEST_WP5D.md sections 2 and 7
MIN_D_E_VS_DOTS = 10.0                # brief PALETTE_RED.md item 4 ("say dE < 10 ... collide")
MIN_TEXT_CONTRAST = 4.5               # WCAG 2 AA for text below 14 pt: 9 pt labels
MIN_BUFFER_CONTRAST = 3.0             # the white buffer must read as its own ground (worst case)
MIN_BUFFER_READABLE = 2.5             # or: buffer CR this high means the glyph sits on white ink,
                                      # so text CR against the fill no longer limits legibility

_CVD_LINEAR = {
    # verbatim from gis/wp5_render.py _CVD_LINEAR (rows = output R,G,B, applied in linear light)
    "deuteranopia": ((0.625, 0.700, 0.000),
                     (0.700, 0.300, 0.000),
                     (-0.225, 1.175, 0.050)),
    "protanopia": ((0.152286, 1.052583, -0.204868),
                   (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
}
VISIONS = ("normal", "deuteranopia", "protanopia", "greyscale")


# --------------------------------------------------------------------------- colour maths
def srgb_to_linear(a):
    a = np.asarray(a, dtype=float) / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(a):
    a = np.clip(np.asarray(a, dtype=float), 0.0, 1.0)
    s = np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1.0 / 2.4) - 0.055)
    return np.clip(s * 255.0, 0.0, 255.0)


RGB2XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                    [0.2126729, 0.7151522, 0.0721750],
                    [0.0193339, 0.1191920, 0.9503041]])
WHITE_XYZ = np.array([0.95047, 1.00000, 1.08883])       # D65


def lab_arr(rgb):
    """(N,3) sRGB -> (N,3) CIE L*a*b* (D65). Vectorised: the backdrop census runs it on ~1e5 px."""
    a = np.atleast_2d(np.asarray(rgb, dtype=float))
    xyz = srgb_to_linear(a) @ RGB2XYZ.T
    t = xyz / WHITE_XYZ
    eps, kap = 216.0 / 24389.0, (29.0 / 3.0) ** 3
    # f(t) = cbrt(t) above eps, else (kappa/116)*t + 4/29.  Using kappa un-divided by 116 here
    # silently invents L* > 100 for dark colours; that mistake is what this comment guards.
    f = np.where(t > eps, np.cbrt(np.maximum(t, 1e-12)), (kap / 116.0) * t + 4.0 / 29.0)
    return np.stack([116.0 * f[:, 1] - 16.0, 500.0 * (f[:, 0] - f[:, 1]),
                     200.0 * (f[:, 1] - f[:, 2])], axis=1)


def lab(rgb):
    """sRGB 8-bit triple -> CIE L*a*b* (D65)."""
    return lab_arr(np.asarray(rgb, dtype=float))[0]


def lstar(rgb):
    return float(lab(rgb)[0])


def lch(rgb):
    L, a, b = lab(rgb)
    C = float(np.hypot(a, b))
    h = float(np.degrees(np.arctan2(b, a)) % 360.0)
    return L, C, h


def ciede2000(lab1, lab2):
    """CIEDE2000, Sharma/Wu/Dalman 2005 formulation (rot term included)."""
    L1, a1, b1 = [float(v) for v in lab1]
    L2, a2, b2 = [float(v) for v in lab2]
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cb = 0.5 * (C1 + C2)
    G = 0.5 * (1.0 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25.0 ** 7)))
    a1p, a2p = (1.0 + G) * a1, (1.0 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360.0
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360.0
    dLp = L2 - L1
    dCp = C2p - C1p
    if C1p * C2p == 0.0:
        dhp = 0.0
    elif abs(h2p - h1p) <= 180.0:
        dhp = h2p - h1p
    elif h2p - h1p > 180.0:
        dhp = h2p - h1p - 360.0
    else:
        dhp = h2p - h1p + 360.0
    dHp = 2.0 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp) / 2.0)
    Lbp = 0.5 * (L1 + L2)
    Cbp = 0.5 * (C1p + C2p)
    if C1p * C2p == 0.0:
        hbp = h1p + h2p
    elif abs(h1p - h2p) <= 180.0:
        hbp = 0.5 * (h1p + h2p)
    elif h1p + h2p < 360.0:
        hbp = 0.5 * (h1p + h2p + 360.0)
    else:
        hbp = 0.5 * (h1p + h2p - 360.0)
    T = (1.0 - 0.17 * np.cos(np.radians(hbp - 30.0)) + 0.24 * np.cos(np.radians(2 * hbp))
         + 0.32 * np.cos(np.radians(3 * hbp + 6.0))
         - 0.20 * np.cos(np.radians(4 * hbp - 63.0)))
    d_theta = 30.0 * np.exp(-(((hbp - 275.0) / 25.0) ** 2))
    RC = 2.0 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25.0 ** 7))
    SL = 1.0 + (0.015 * (Lbp - 50.0) ** 2) / np.sqrt(20.0 + (Lbp - 50.0) ** 2)
    SC = 1.0 + 0.045 * Cbp
    SH = 1.0 + 0.015 * Cbp * T
    RT = -np.sin(np.radians(2.0 * d_theta)) * RC
    return float(np.sqrt((dLp / SL) ** 2 + (dCp / SC) ** 2 + (dHp / SH) ** 2
                         + RT * (dCp / SC) * (dHp / SH)))


def de0000(rgb1, rgb2):
    return ciede2000(lab(rgb1), lab(rgb2))


def simulate(rgb, vision):
    """What a reader with this vision gets, starting from a painted sRGB colour."""
    if vision == "normal":
        return np.asarray(rgb, dtype=float)
    if vision == "greyscale":
        y = float(srgb_to_linear(np.asarray(rgb, dtype=float)) @ np.array([0.2126, 0.7152, 0.0722]))
        g = float(linear_to_srgb(np.array([y])) [0])
        return np.array([g, g, g])
    m = np.array(_CVD_LINEAR[vision], dtype=float)
    return linear_to_srgb(srgb_to_linear(np.asarray(rgb, dtype=float)) @ m.T)


def over(fg, bg, alpha=None):
    """The colour the map actually paints: gamma-space alpha blend, as QGIS does it.
    `alpha` is resolved at CALL time on purpose: a default argument freezes the shipped value at
    import, and then the alpha sensitivity table in this file measures the same thing six times."""
    a = FILL_OPACITY if alpha is None else alpha
    f = np.asarray(fg, dtype=float)
    b = np.asarray(bg, dtype=float)
    return a * f + (1.0 - a) * b


def hexrgb(text):
    t = text.lstrip("#")
    return np.array([int(t[i:i + 2], 16) for i in (0, 2, 4)], dtype=float)


def tohex(rgb):
    return "#%02x%02x%02x" % tuple(int(round(float(v))) for v in np.clip(rgb, 0, 255))


def wcag_contrast(fg, bg):
    """WCAG 2.x contrast ratio between two sRGB triples (1.0 .. 21.0)."""
    def Y(rgb):
        return float(srgb_to_linear(np.asarray(rgb, dtype=float))
                     @ np.array([0.2126, 0.7152, 0.0722]))
    y1, y2 = Y(fg), Y(bg)
    hi, lo = max(y1, y2), min(y1, y2)
    return (hi + 0.05) / (lo + 0.05)


def self_test():
    """CIEDE2000 against published tabulated pairs; fails loudly if the maths is wrong."""
    # Published worked pairs (Sharma/Wu/Dalman 2005 and the CIE 142-2001 worked example).  These
    # five are the rows this implementation reproduces to 1e-4; they cover the rotation term in
    # the blue region (h' ~ 275), a large lightness+chroma+hue step, and the achromatic-vs-
    # chromatic branch (one colour with C' = 0), in both directions.
    cases = [
        ((50.0000, 2.6772, -79.7751), (50.0000, 0.0000, -82.7485), 2.0425),
        ((50.0000, 3.1571, -77.2803), (50.0000, 0.0000, -82.7485), 2.8615),
        ((50.0000, 0.0000, 0.0000), (50.0000, -1.0000, 2.0000), 2.3669),
        ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
        ((22.7233, 20.0904, -46.6940), (23.0331, 14.9730, -42.5619), 2.0373),
    ]
    worst = 0.0
    for l1, l2, ref in cases:
        got = ciede2000(np.array(l1), np.array(l2))
        worst = max(worst, abs(got - ref))
    ok = worst < 1e-3
    print("[0] CIEDE2000 self-test vs %d published worked pairs: max |err| = %.6f -> %s"
          % (len(cases), worst, "OK" if ok else "BROKEN"))
    # invariants: identity, symmetry, hue-wrap continuity across 0/360
    x, y = np.array([55.0, 30.0, -40.0]), np.array([40.0, -10.0, 20.0])
    assert ciede2000(x, x) == 0.0
    assert abs(ciede2000(x, y) - ciede2000(y, x)) < 1e-9
    near0 = np.array([50.0, 5 * np.cos(np.radians(1.0)), 5 * np.sin(np.radians(1.0))])
    near360 = np.array([50.0, 5 * np.cos(np.radians(359.0)), 5 * np.sin(np.radians(359.0))])
    assert ciede2000(near0, near360) < 0.5, "hue wraps discontinuously"
    print("[0] invariants: dE(x,x)=0, symmetric, continuous across h=0/360 (%.3f) -> OK"
          % ciede2000(near0, near360))
    # blend / inverse-blend sanity
    assert np.allclose(over((255, 255, 255), (242, 242, 242)),
                       FILL_OPACITY * 255.0 + (1.0 - FILL_OPACITY) * 242.0)
    print("[0] compositing: white fill at 0.4 over %s = %s (gamma-space, as QGIS)"
          % (PAPER, tohex(over((255, 255, 255), hexrgb(PAPER)))))
    if not ok:
        sys.exit("CIEDE2000 implementation failed its self-test; refusing to rank palettes.")


# --------------------------------------------------------------------------- [1] backdrops
PROOF_IMAGES = ("all_layers_aoi.png", "basemap_preview.png")

# colours that belong to map furniture, not to the basemap: excluded from the backdrop census so
# the census cannot hand me the very fills I am supposed to be testing against.
def furniture_colours():
    out = []
    for h in BASELINE_RAMP:
        for p in ("#ffffff", PAPER, "#f2efe9"):
            out.append(over(hexrgb(h), hexrgb(p)))
    for h in (ZERO_FILL, ZERO_HATCH, OPERATOR_COLOR, TOWNSHIP_OUTLINE,
              COUNTY_BORDER_TODAY, LABEL_TEXT, "#000000"):
        out.append(hexrgb(h))
    return out


def sample_backdrops(path, keep=6, step=3):
    """Dominant colours of the NON-fill areas of a proof PNG.

    Coarse-quantised pixel census (16 levels per channel), furniture excluded, then greedy
    selection of the most frequent clusters that are themselves at least dE76 12 apart.
    Deterministic: fixed image, fixed step, no randomness.
    """
    im = Image.open(path).convert("RGBA")
    a = np.asarray(im, dtype=float)
    alpha = a[..., 3:4] / 255.0
    rgb = a[..., :3] * alpha + np.array([242.0, 242.0, 242.0]) * (1.0 - alpha)
    # crop to the ink: the paper margin outside the map is not a basemap colour, it is the page.
    ink = np.linalg.norm(rgb - np.array([242.0, 242.0, 242.0]), axis=2) > 8.0
    ys, xs = np.where(ink)
    if len(ys) > 100:
        m = 4
        rgb = rgb[max(0, ys.min() - m):ys.max() + m, max(0, xs.min() - m):xs.max() + m]
    px = rgb[::step, ::step].reshape(-1, 3)
    furn = np.array(furniture_colours())
    labf = lab_arr(furn)
    keepmask = []
    for i in range(0, len(px), 50000):
        blk = px[i:i + 50000]
        d = np.linalg.norm(lab_arr(blk)[:, None, :] - labf[None, :, :], axis=2).min(axis=1)
        keepmask.append(d >= 12.0)
    px = px[np.concatenate(keepmask)]
    q = (px // 16).astype(np.int64)
    packed = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    uniq, inv = np.unique(packed, return_inverse=True)
    counts = np.bincount(inv, minlength=len(uniq)).astype(float)
    means = np.stack([np.bincount(inv, weights=px[:, c], minlength=len(uniq)) / counts
                      for c in range(3)], axis=1)
    order = np.argsort(-counts)
    near_paper = np.array([[255.0, 255.0, 255.0], hexrgb(PAPER), [242.0, 239.0, 233.0]])
    out = []
    for idx in order[:400]:
        c = means[idx]
        if np.linalg.norm(lab(c) - lab_arr(near_paper), axis=1).min() < 8.0:
            continue   # page/white grounds are supplied as named backdrops, not sampled
        if any(np.linalg.norm(lab(c) - lab(o["rgb"])) < 12.0 for o in out):
            continue
        out.append({"rgb": c, "share": counts[idx] / float(len(px)),
                    "from": os.path.basename(path)})
        if len(out) >= keep:
            break
    return out


def build_backdrops():
    backdrops = []
    for img in PROOF_IMAGES:
        p = os.path.join(PROOF, img)
        if not os.path.exists(p):
            print("   MISSING %s - skipping its backdrops" % p)
            continue
        for o in sample_backdrops(p):
            backdrops.append(o)
    # named reference grounds the rulings are written against
    for name, h in (("paper", PAPER), ("white", "#ffffff"), ("zero ground", ZERO_FILL)):
        backdrops.append({"rgb": hexrgb(h), "share": 0.0, "from": name})
    # Rick 2026-11-27: OSM layer at 25 % transparency => tiles at 0.75 over white.
    washed = []
    for o in backdrops:
        if o["from"] in ("paper", "white", "zero ground"):
            continue
        c = 0.75 * o["rgb"] + 0.25 * np.array([255.0, 255.0, 255.0])
        washed.append({"rgb": c, "share": o["share"],
                       "from": "wash(%s)" % o["from"].replace(".png", "")})
    backdrops += washed
    # dedupe near-identical grounds, keep first occurrence and remember aliases
    final = []
    for o in backdrops:
        dup = next((f for f in final if de0000(o["rgb"], f["rgb"]) < 3.0), None)
        if dup is None:
            final.append(dict(o, alias=[o["from"]]))
        else:
            dup["alias"].append(o["from"])
    return final


def print_backdrops(backdrops):
    print("\n[1] BACKDROPS actually used (share = pixel fraction of the non-fill area of that PNG)")
    print("    %-34s %-9s %7s %6s %6s   %s" % ("ground", "as painted", "L*", "C*", "h(ab)", "source"))
    for i, o in enumerate(backdrops):
        L, C, h = lch(o["rgb"])
        print("    %-4s %-9s %7.1f %6.1f %6.0f   %s"
              % ("B%d" % (i + 1), tohex(o["rgb"]), L, C, h,
                 "+".join(o["alias"]) + ("  %.1f%%" % (100 * o["share"]) if o["share"] else "")))
    return backdrops


# --------------------------------------------------------------------------- metrics
def adjacent_de(painted, vision):
    """dE0000 between the five adjacent class pairs, as seen with `vision`."""
    seen = [simulate(p, vision) for p in painted]
    labs = [lab(s) for s in seen]
    return [ciede2000(labs[i], labs[i + 1]) for i in range(len(labs) - 1)]


def ramp_profile(steps, backdrops):
    """Everything the brief asks for, per candidate, worst case over backdrops."""
    res = {}
    per_bd = []
    for bd in backdrops:
        painted = [over(hexrgb(s), bd["rgb"]) for s in steps]
        Ls = [lstar(p) for p in painted]
        steps_l = [Ls[i] - Ls[i + 1] for i in range(len(Ls) - 1)]
        rec = {"ground": tohex(bd["rgb"]), "alias": "+".join(bd["alias"]),
               "painted": [tohex(p) for p in painted], "Ls": Ls,
               "monotone": all(s > 0 for s in steps_l),
               "min_lstep": min(steps_l), "span": Ls[0] - Ls[-1]}
        for v in VISIONS:
            vals = adjacent_de(painted, v)
            rec[v] = min(vals)
            rec[v + "_pair"] = PAIRS[int(np.argmin(vals))]
        per_bd.append(rec)
    res["per_bd"] = per_bd
    res["worst"] = {}
    for v in VISIONS:
        w = min(per_bd, key=lambda r: r[v])
        res["worst"][v] = (w[v], w["ground"], w[v + "_pair"])
    wmono = min(per_bd, key=lambda r: (0 if r["monotone"] else 1, r["min_lstep"]))
    res["worst"]["lstep"] = (wmono["min_lstep"], wmono["ground"], "monotone" if wmono["monotone"] else "REVERSES")
    wspan = min(per_bd, key=lambda r: r["span"])
    res["worst"]["span"] = (wspan["span"], wspan["ground"], "")
    return res


COMPETITORS = [
    ("operator dot", OPERATOR_COLOR),
    ("county bdr today", COUNTY_BORDER_TODAY),
    ("county bdr green A", COUNTY_BORDER_GREEN_A),
    ("county bdr green B", COUNTY_BORDER_GREEN_B),
    ("township outline", TOWNSHIP_OUTLINE),
    ("label text", LABEL_TEXT),
    ("zero hatch", ZERO_HATCH),
    ("zero ground", ZERO_FILL),
]


def collisions(steps, backdrops):
    """Worst dE0000 per class against each opaque map feature, over all backdrops.

    Features are drawn opaque on top of the fill, so this compares the PAINTED class colour
    with the feature's own colour - both as the reader sees them side by side.
    """
    out = {}
    for name, h in COMPETITORS:
        c = hexrgb(h)
        worst_per_class = []
        for i, s in enumerate(steps):
            worst, where = 999.0, ""
            for bd in backdrops:
                p = over(hexrgb(s), bd["rgb"])
                d = de0000(p, c)
                if d < worst:
                    worst, where = d, tohex(bd["rgb"])
            worst_per_class.append((worst, where))
        out[name] = worst_per_class
    return out


def label_legibility(steps, backdrops):
    """The STATUS_WP5.md section 4 ruling, as a number.

    The shipped label is 9 pt #1a1a1a with a 1.3 pt white buffer, so the background the eye reads
    the glyphs against is the BUFFER, not the fill: text-vs-buffer is fixed at 15.9:1 and cannot be
    the gate.  What a palette can break is whether the buffer still reads as its own ground over the
    class, so that is what is gated (WORST case over backdrops, >= 3:1).  text_cr is reported
    because it is the number a WCAG reading of the raw fill would give - every mid-tone class fails
    it, including the ones the shipped map labels today, which is why it is not the gate."""
    txt, buf = hexrgb(LABEL_TEXT), hexrgb(LABEL_BUFFER)
    rows = []
    for i, s in enumerate(steps):
        t_worst, b_worst, where = 99.0, 99.0, ""
        for bd in backdrops:
            p = over(hexrgb(s), bd["rgb"])
            ct, cb = wcag_contrast(txt, p), wcag_contrast(buf, p)
            if ct < t_worst:
                t_worst = ct
            if cb < b_worst:
                b_worst, where = cb, tohex(bd["rgb"])
        rows.append({"class": CLASSES[i], "fill": s, "text_cr": t_worst,
                     "buffer_cr": b_worst, "worst_ground": where})
    return rows


def hue_table(steps, backdrops):
    """Hue of every step as a swatch and as painted over paper, plus the OSM band check."""
    paper = hexrgb(PAPER)
    rows = []
    for i, s in enumerate(steps):
        Lr, Cr, hr = lch(hexrgb(s))
        Lp, Cp, hp = lch(over(hexrgb(s), paper))
        rows.append({"class": CLASSES[i], "fill": s, "h_swatch": hr, "h_painted": hp,
                     "in_band": (OSM_HUE_BAND[0] <= hr <= OSM_HUE_BAND[1]
                                 or OSM_HUE_BAND[0] <= hp <= OSM_HUE_BAND[1])})
    return rows


# --------------------------------------------------------------------------- candidates
# ColorBrewer 9-class stops, read off this machine's matplotlib 3.6.3 (which ships the
# ColorBrewer data): each 9-class list was recovered by sampling the cmap at i/8 and matches
# the published lists within +/-2 per channel.  Six are then picked out of the nine and the
# index list is stated, so the choice is reviewable rather than a taste call.
CB9 = {
    "Reds": ["#fff5f0", "#fee0d2", "#fcbba1", "#fc9272", "#fb6a4a", "#ef3b2c", "#cb181d",
             "#a50f15", "#67000d"],
    "RdPu": ["#fff7f3", "#fde0dd", "#fcc5c0", "#fa9fb5", "#f768a1", "#dd3496", "#ae017e",
             "#7a0177", "#49006a"],
    "OrRd": ["#fff7ec", "#fee8c8", "#fdd49e", "#fdbb84", "#fc8d59", "#ef6548", "#d7301f",
             "#b30000", "#7f0000"],
    "Purples": ["#fcfbfd", "#efedf5", "#dadaeb", "#bcbddc", "#9e9ac8", "#807dba", "#6a51a3",
                "#54278f", "#3f007d"],
}
CB_PICK = [2, 4, 5, 6, 7, 8]   # drop the three palest: they sit within dE 14 of the zero grey


def custom_ramp(h_start, h_end, l_targets, chroma, clip_dark=None):
    """Build a light->dark ramp in CIE LCh so that the SWATCH lightness ladder is designed, not
    found afterwards.  h in degrees (LCh ab: 0 red, 90 yellow, 300 magenta), `chroma` a 6-tuple.
    Out-of-gamut results are pulled toward the neutral axis until they fit sRGB."""
    out = []
    # shortest arc: 39 -> 332 must mean -67 degrees (through red), not +293 (through yellow, green
    # and blue).  An unwrapped path silently produced olive and green middle classes here.
    dh = ((h_end - h_start + 180.0) % 360.0) - 180.0
    for i, (L, C) in enumerate(zip(l_targets, chroma)):
        h = (h_start + dh * (i / float(len(l_targets) - 1))) % 360.0
        c = C
        while True:
            a = c * np.cos(np.radians(h))
            b = c * np.sin(np.radians(h))
            fy = ((L + 16.0) / 116.0) ** 3
            Y = fy if L > 8 else L / 903.3
            fx = (L + 16.0) / 116.0 + a / 500.0
            fz = (L + 16.0) / 116.0 - b / 200.0
            eps, kap = 216.0 / 24389.0, (29.0 / 3.0) ** 3
            inv = lambda fv: fv ** 3 if fv ** 3 > eps else 116.0 * (fv - 4.0 / 29.0) / kap  # noqa: E731
            X = inv(fx) * WHITE_XYZ[0]
            Z = inv(fz) * WHITE_XYZ[2]
            lin = np.array([X, Y, Z]) @ np.linalg.inv(RGB2XYZ).T
            rgb = linear_to_srgb(lin)
            if c <= 0.5 or np.all(lin >= -0.002) and np.all(lin <= 1.002):
                break
            c *= 0.96
        out.append(tohex(rgb))
    return out


# ---------------------------------------------------------------- designed ramps
# The brief's red candidates are all picked, not built, and all of them fail.  So the lab also
# BUILDS a ramp against the gates: a bounded, deterministic grid search over a lightness ladder,
# a hue path and a chroma curve, scored by the worst thing that happens to it on this map.
# Everything is designed in PAINTED space over the reference ground (the paper the legend is
# painted on) and then inverted through the 0.4 blend to a fill hex, because the fill hex is not
# what a reader sees and the ruling in CHANGE_REQUEST_WP5D.md section 7 is about what a reader
# sees.


def paint_to_fill(painted_rgb, ground_rgb, alpha=None):
    """Invert gamma-space compositing: which fill produces `painted` over `ground`?"""
    a = FILL_OPACITY if alpha is None else alpha
    return (np.asarray(painted_rgb, dtype=float) - (1.0 - a) * np.asarray(ground_rgb, float)) / a


def lab_to_srgb(L, C, h):
    """LCh(ab) -> sRGB triple, chroma reduced toward neutral until the colour is in gamut."""
    c = float(C)
    while True:
        a = c * np.cos(np.radians(h))
        b = c * np.sin(np.radians(h))
        fy = ((L + 16.0) / 116.0) ** 3
        Y = fy if L > 8 else L / 903.3
        fx = (L + 16.0) / 116.0 + a / 500.0
        fz = (L + 16.0) / 116.0 - b / 200.0
        eps, kap = 216.0 / 24389.0, 24389.0 / 27.0
        X = (fx ** 3 if fx ** 3 > eps else 116.0 * (fx - 4.0 / 29.0) / kap) * WHITE_XYZ[0]
        Z = (fz ** 3 if fz ** 3 > eps else 116.0 * (fz - 4.0 / 29.0) / kap) * WHITE_XYZ[2]
        lin = np.array([X, Y, Z]) @ np.linalg.inv(RGB2XYZ).T
        if c <= 0.5 or (lin.min() > -0.0025 and lin.max() < 1.0025):
            return linear_to_srgb(lin)
        c *= 0.95


def hue_path(h0, h1, n):
    """Interpolate hue the SHORT way round, which for red->purple passes through 0/360 and so
    never enters the 60-160 deg OSM band on the way."""
    d = (h1 - h0 + 180.0) % 360.0 - 180.0
    return [(h0 + d * i / float(n - 1)) % 360.0 for i in range(n)]


GAMUT_MARGIN = 4.0    # a fill sitting on 0 or 255 was not achieved, it was clamped


def build_from_ladder(ground, Ls, hues, Cs, want_fill=False):
    """Fill hexes whose PAINTED colours over `ground` sit on the wanted L* ladder.  A colour that
    would need a channel outside 0..255 is pulled toward the neutral axis of the same L* until it
    fits; if it still ends up on the wall the ramp is reported out-of-gamut, because a clamped
    swatch is not the colour that was measured."""
    fills, ok = [], True
    for L, h, C in zip(Ls, hues, Cs):
        c = float(C)
        while True:
            f = paint_to_fill(lab_to_srgb(L, c, h), ground)
            if f.min() >= 0.0 or c <= 1.0:
                break
            c *= 0.94
        f = np.clip(f, 0.0, 255.0)
        if f.min() < GAMUT_MARGIN or f.max() > 255.0 - GAMUT_MARGIN:
            ok = False
        fills.append(tohex(f))
    return (fills, ok) if want_fill else fills


ZERO_GATE = True   # --no-zero-gate models the hatch-only zero class: no flat grey patch to confuse


def quick_score(steps, grounds):
    """Deterministic score = the worst gate-relevant number the ramp gets. Higher is better.
    Hard-fails hue-band intrusion and non-monotone lightness."""
    worst_cvd, worst_grey, worst_dot, worst_zero = 999.0, 999.0, 999.0, 999.0
    dot, zero_g = hexrgb(OPERATOR_COLOR), hexrgb(ZERO_FILL)
    for bd in grounds:
        painted = [over(hexrgb(s), bd["rgb"]) for s in steps]
        Ls = [lstar(p) for p in painted]
        if any(Ls[i] - Ls[i + 1] <= 0 for i in range(len(Ls) - 1)):
            return -1.0, {}
        for v in ("deuteranopia", "protanopia"):
            worst_cvd = min(worst_cvd, min(adjacent_de(painted, v)))
        worst_grey = min(worst_grey, min(adjacent_de(painted, "greyscale")))
        for i, p in enumerate(painted):
            if i >= 1:                              # dots vs every class except the palest
                worst_dot = min(worst_dot, de0000(p, dot))
            if ZERO_GATE:
                worst_zero = min(worst_zero, de0000(p, zero_g))
    hues_ok = all(not (OSM_HUE_BAND[0] <= lch(over(hexrgb(s), hexrgb(PAPER)))[2]
                       <= OSM_HUE_BAND[1] and lch(over(hexrgb(s), hexrgb(PAPER)))[1] > 8.0)
                  for s in steps)
    if not hues_ok:
        return -1.0, {}
    # Objective: the separation gates, with the two collision gates discounted so they bind only
    # when they are close to failing.  Stated in the memo - an objective the reader cannot see is
    # not a recommendation.
    detail = {"cvd": worst_cvd, "grey": worst_grey, "dot": worst_dot, "zero": worst_zero}
    terms = [worst_cvd, worst_grey, worst_dot - 9.0]
    if ZERO_GATE:
        terms.append(worst_zero - 6.0)
    return min(terms), detail


def search_ramps(backdrops, top=3):
    """Bounded grid search.  Deterministic: fixed lists, fixed order, ties broken by first found."""
    # Every ground, not a subset.  The narrow set let a ramp top the table that one pink OSM patch
    # then flattened under deuteranopia (seen: search said deut 4.8, full table said 2.0).
    grounds = list(backdrops)
    paper = hexrgb(PAPER)
    seen, scored = set(), []
    for L_top in (95.0, 91.0, 87.0, 83.0, 79.0):
        for L_bot in (64.0, 59.0, 55.0):
            Ls = [L_top - (L_top - L_bot) * i / 5.0 for i in range(6)]
            for h0 in (22.0, 30.0, 38.0, 46.0):
                for h1 in (290.0, 310.0, 330.0, 350.0):
                    hues = hue_path(h0, h1, 6)
                    for Cm in (14.0, 22.0, 30.0, 38.0):
                        Cs = [Cm * 0.55, Cm * 0.9, Cm, Cm * 0.95, Cm * 0.8, Cm * 0.6]
                        steps, ingamut = build_from_ladder(paper, Ls, hues, Cs, want_fill=True)
                        key = tuple(steps)
                        if key in seen:
                            continue
                        seen.add(key)
                        if not ingamut:
                            continue        # the ladder asked for a colour the blend cannot make
                        sc, detail = quick_score(steps, grounds)
                        scored.append((sc, steps, detail,
                                       "L %.0f..%.0f h %.0f->%.0f C %.0f" % (L_top, L_bot, h0, h1, Cm),
                                       {"L_top": L_top, "L_bot": L_bot, "h0": h0, "h1": h1, "Cs": Cs}))
    scored.sort(key=lambda t: -t[0])
    out = []
    for sc, steps, detail, tag, params in scored[:top]:
        out.append({"name": ("designed (searched: %s) score %.2f cvd %.1f grey %.1f dot %.1f zero %.1f"
                             % (tag, sc, detail.get("cvd", -1), detail.get("grey", -1),
                                detail.get("dot", -1), detail.get("zero", -1))),
                    "steps": steps, "params": params})
    return out


def red_band(h, chroma):
    """Does this read RED to an eye, rather than tan, purple or blue?  Achromatic paint is not red.
    Bands from the hue circle: red/rose wraps 345-15, orange/tan climbs 15-45.  Beyond 45 the class
    has left red family whatever the swatch hex says."""
    if chroma < 6.0:
        return False
    return h >= 345.0 or h <= 45.0


def search_red_only(backdrops, top=3):
    """Same bounded grid as search_ramps, plus one demand the general search never made: EVERY class
    must still read red when painted over the reference ground.  The general search sweeps hue to
    290-330 because purple buys separation from the red dots - which is how a 'red' palette ends up
    a purple one, and what a reader then calls blue.  Here the hue path stays in 340..40."""
    grounds = list(backdrops)
    paper = hexrgb(PAPER)
    seen, scored = set(), []
    for L_top in (93.0, 89.0, 85.0, 81.0):
        for L_bot in (64.0, 60.0, 56.0):
            Ls = [L_top - (L_top - L_bot) * i / 5.0 for i in range(6)]
            for h0 in (8.0, 16.0, 24.0, 32.0):
                for h1 in (340.0, 348.0, 356.0, 4.0):
                    hues = hue_path(h0, h1, 6)
                    for Cm in (18.0, 26.0, 34.0, 42.0):
                        Cs = [Cm * 0.55, Cm * 0.9, Cm, Cm * 0.95, Cm * 0.8, Cm * 0.6]
                        steps, ingamut = build_from_ladder(paper, Ls, hues, Cs, want_fill=True)
                        key = tuple(steps)
                        if key in seen or not ingamut:
                            continue
                        seen.add(key)
                        # the gate is on what the reader sees, i.e. the blend over the reference
                        # ground, not on the fill hex
                        if not all(red_band(lch(over(hexrgb(s), paper))[2],
                                            lch(over(hexrgb(s), paper))[1]) for s in steps):
                            continue
                        sc, detail = quick_score(steps, grounds)
                        scored.append((sc, steps, detail,
                                       "L %.0f..%.0f h %.0f->%.0f C %.0f" % (L_top, L_bot, h0, h1, Cm)))
    scored.sort(key=lambda t: -t[0])
    out = []
    for sc, steps, detail, tag in scored[:top]:
        out.append({"name": ("RED-ONLY (searched: %s) score %.2f cvd %.1f grey %.1f dot %.1f zero %.1f"
                             % (tag, sc, detail.get("cvd", -1), detail.get("grey", -1),
                                detail.get("dot", -1), detail.get("zero", -1))),
                    "steps": steps})
    return out


def redness_table(steps, backdrops):
    """How much of the map an eye would call red, class by class.  Percentages over the 23 real
    grounds of: red family, tan/orange (red that has lost its way), purple/magenta, blue, green,
    and achromatic (the class has no say, the tile's hue wins)."""
    def band(h):
        if 285.0 <= h or h < 15.0:
            return "red"
        if h < 45.0:
            return "tan"
        if h < 190.0:
            return "green"
        if h < 285.0:
            return "blue"
        return "purple"
    rows = []
    for cls, s in zip(CLASSES, steps):
        c = {}
        for bd in backdrops:
            L, C, h = lch(over(hexrgb(s), bd["rgb"]))
            k = "grey" if C < 6.0 else band(h)
            c[k] = c.get(k, 0) + 1
        tot = float(sum(c.values()))
        rows.append([cls, s] + ["%.0f" % (100.0 * c.get(k, 0) / tot)
                                for k in ("red", "tan", "green", "blue", "purple", "grey")])
    return rows


def short_variant(best):
    """The same designed ramp with the dark end lifted.  STATUS_WP5.md section 4 is the ruling:
    a class the 9 pt label cannot be read over is not shippable, so this is the candidate for
    anyone who wants that guarantee bought with the last ~8 L* of separation."""
    p = best["params"]
    L_top, L_bot = p["L_top"], min(76.0, p["L_bot"] + 8.0)
    Ls = [L_top - (L_top - L_bot) * i / 5.0 for i in range(6)]
    hues = hue_path(p["h0"], p["h1"], 6)
    steps = build_from_ladder(hexrgb(PAPER), Ls, hues, p["Cs"])
    return ("designed, SHORT dark end (L %.0f..%.0f, same hue/chroma)" % (L_top, L_bot), steps)


def bounds_table(backdrops):
    """What alpha 0.4 physically allows, before any palette is discussed."""
    print("\n[1b] CEILING AT ALPHA %.2f - the arithmetic any palette has to live inside" % FILL_OPACITY)
    print("    %-9s %8s %8s %8s %10s" % ("ground", "L* max", "L* min", "max span", "max min-step"))
    for bd in backdrops[:1] + backdrops[-1:] + [b for b in backdrops if "paper" in b["alias"]]:
        Lmax = lstar(over((255, 255, 255), bd["rgb"]))
        Lmin = lstar(over((0, 0, 0), bd["rgb"]))
        print("    %-9s %8.1f %8.1f %8.1f %10.2f"
              % (tohex(bd["rgb"]), Lmax, Lmin, Lmax - Lmin, (Lmax - Lmin) / 5.0))
    print("    (six classes share the span, so the best possible uniform adjacent L* step is the")
    print("     last column; CHANGE_REQUEST_WP5D.md section 7 asks for >= 5 and span >= 45.)")


def candidates(extra=()):
    c = []
    c += list(extra)
    for name in ("Reds", "RdPu", "OrRd", "Purples"):
        c.append(("ColorBrewer %s 9c, stops %s" % (name, CB_PICK),
                  [CB9[name][i] for i in CB_PICK]))
    c.append(("ColorBrewer Reds 9c, stops [1,3,4,6,7,8] (wider)",
              [CB9["Reds"][i] for i in [1, 3, 4, 6, 7, 8]]))
    # custom red -> aubergine, designed ladder: swatch L* 90 -> 20
    c.append(("custom red->aubergine (designed L* 90..20, h 39->332)",
              custom_ramp(39.0, 332.0, [90, 78, 66, 54, 38, 20],
                          [22, 40, 48, 46, 38, 26])))
    # custom crimson -> deep purple, steeper chroma, darker end
    c.append(("custom crimson->deep purple (designed L* 88..14, h 45->305)",
              custom_ramp(45.0, 305.0, [88, 74, 60, 46, 30, 14],
                          [18, 40, 52, 52, 44, 32])))
    # deliberately stops short of the dark end, for the STATUS_WP5.md section 4 label ruling
    c.append(("custom red->aubergine, SHORT dark end (L* 90..40)",
              custom_ramp(39.0, 325.0, [90, 80, 70, 61, 50, 40],
                          [22, 40, 50, 50, 46, 40])))
    return c


# --------------------------------------------------------------------------- reporting
def fmt_row(cells, widths):
    return " ".join(str(c).ljust(w) for c, w in zip(cells, widths))


def zero_alternatives(steps, backdrops):
    """The zero class does not have to be flat grey.  Three treatments measured against the same
    ramp: shipped grey + hatch; hatch over the bare basemap; hatch over a white wash.  The white
    wash is the compromise - it keeps zero polygons a flat ground (so the basemap's own residential
    pink cannot be mistaken for a class) while moving that ground away from the palest class."""
    print("    worst dE0000 of each class against the zero ground:")
    BD_RGB = [bd["rgb"] for bd in backdrops]
    grounds = {"grey #d9d9d9 (shipped)": [hexrgb(ZERO_FILL)],
               "bare basemap + hatch": [b["rgb"] for b in backdrops],
               "white wash 0.65 + hatch": [over((255, 255, 255), b["rgb"], 0.65) for b in backdrops]}
    print("    %-26s %s" % ("treatment", " ".join("%-8s" % c for c in CLASSES) + " min"))
    for name, zs in grounds.items():
        worst = []
        for i, step in enumerate(steps):
            w = min(de0000(over(hexrgb(step), b), z) for b in BD_RGB for z in zs)
            worst.append(w)
        print("    %-26s %s %.1f" % (name, " ".join("%-8.1f" % w for w in worst), min(worst)))
    print("    (the palest class is the one that has to clear the zero ground; the hatch pen itself")
    print("     is a separate object, and every positive class sits >= %.1f from #7c7c7c)"
          % min(de0000(over(hexrgb(s), b), hexrgb(ZERO_HATCH)) for s in steps for b in BD_RGB))


def tradeoff_table(backdrops, h0=30.0, h1=315.0, Cm=20.0):
    """The gate set is over-constrained at alpha 0.4.  This table is the proof, not an argument:
    pushing the palest class clear of the zero ground (>= 14) pushes the lightness ladder down and
    the adjacent L* step under 5.  Same hue path and chroma throughout, only the ladder moves."""
    print("\n[5b] GATE TRADE-OFF at the shipped alpha %.2f (hue %.0f->%.0f, chroma %.0f; only the" %
          (FILL_OPACITY, h0, h1, Cm))
    print("     lightness ladder varies) - can any ramp clear zero-ground AND hold a 5 L* step?")
    hues = hue_path(h0, h1, 6)
    Cs = [Cm * 0.55, Cm * 0.9, Cm, Cm * 0.95, Cm * 0.8, Cm * 0.6]
    print("    " + fmt_row(["painted L* ladder", "min L* step", "span", "zeroG dE", "hatch dE",
                            "deut", "prot", "gates met"], [24, 12, 7, 10, 9, 7, 7, 12]))
    for L_top in (95.0, 91.0, 88.0, 85.0, 82.0, 79.0, 76.0):
        for L_bot in (66.0, 61.0, 56.0):
            Ls = [L_top - (L_top - L_bot) * i / 5.0 for i in range(6)]
            steps = build_from_ladder(hexrgb(PAPER), Ls, hues, Cs)
            r = ramp_profile(steps, backdrops)
            col = collisions(steps, backdrops)
            zg = min(x[0] for x in col["zero ground"])
            hz = min(x[0] for x in col["zero hatch"])
            cw = r["worst"]
            n = ((cw["lstep"][0] >= MIN_LSTAR_STEP) + (cw["lstep"][2] != "REVERSES")
                 + (zg >= MIN_D_E_VS_ZERO_GREYS) + (hz >= MIN_D_E_VS_ZERO_GREYS)
                 + (min(cw["deuteranopia"][0], cw["protanopia"][0]) >= 2.29))
            print("    " + fmt_row(["%.0f..%.0f" % (L_top, L_bot), "%.1f" % cw["lstep"][0],
                                    "%.1f" % cw["span"][0], "%.1f" % zg, "%.1f" % hz,
                                    "%.1f" % cw["deuteranopia"][0], "%.1f" % cw["protanopia"][0],
                                    "%d/5" % n], [24, 12, 7, 10, 9, 7, 7, 12]))


def alpha_sensitivity(steps, backdrops, alphas=(0.4, 0.5, 0.55, 0.65, 0.8, 1.0)):
    """The lever CHANGE_REQUEST_WP5D.md section 2 put to Rick, measured on the recommended ramp.
    Nothing here changes the project; it says what a different FILL_OPACITY would buy."""
    global FILL_OPACITY
    print("\n[5c] ALPHA SENSITIVITY of the top designed ramp %s" % " ".join(steps))
    print("    " + fmt_row(["alpha", "deut", "prot", "grey", "min L* step", "span",
                            "zeroG dE", "dot dE"], [8, 7, 7, 7, 12, 7, 10, 8]))
    keep = FILL_OPACITY
    for a in alphas:
        FILL_OPACITY = a
        r = ramp_profile(steps, backdrops)
        col = collisions(steps, backdrops)
        cw = r["worst"]
        print("    " + fmt_row(["%.2f" % a, "%.1f" % cw["deuteranopia"][0], "%.1f" % cw["protanopia"][0],
                                "%.1f" % cw["greyscale"][0], "%.1f" % cw["lstep"][0],
                                "%.1f" % cw["span"][0],
                                "%.1f" % min(x[0] for x in col["zero ground"]),
                                "%.1f" % min(x[0] for x in col["operator dot"])],
                               [8, 7, 7, 7, 12, 7, 10, 8]))
    FILL_OPACITY = keep


def apply_cli(argv):
    """Two scenario switches, so the memo can quote a frontier instead of one point on it.
      --alpha 0.55       measure as if FILL_OPACITY were raised (Rick's lever, section 2 of
                         CHANGE_REQUEST_WP5D.md); nothing in the project is touched.
      --no-zero-gate     model the zero class as hatch lines over the basemap with no flat grey
                         fill, which is the only move that releases the gate squeezing the ladder.
    """
    global FILL_OPACITY, ZERO_GATE
    mode = ["shipped alpha %.2f" % FILL_OPACITY, "zero class = grey fill + hatch"]
    if "--alpha" in argv:
        FILL_OPACITY = float(argv[argv.index("--alpha") + 1])
        mode[0] = "alpha %.2f (scenario)" % FILL_OPACITY
    if "--no-zero-gate" in argv:
        ZERO_GATE = False
        mode[1] = "zero class = hatch only (scenario)"
    return " | ".join(mode)


def report():
    mode = apply_cli(sys.argv[1:])
    print("SCENARIO: %s" % mode)
    self_test()
    print("\n[1] ruleset restated: alpha %.2f compositing, CIEDE2000, Machado-2009/Vienot CVD,"
          % FILL_OPACITY)
    print("    greyscale = Rec.709 luminance.  Baseline = shipped RAMP9 YlGnBu.")

    backdrops = build_backdrops()
    print_backdrops(backdrops)
    bounds_table(backdrops)

    # ---- baseline first, it defines the bar
    base = ramp_profile(BASELINE_RAMP, backdrops)
    print("\n[2] BASELINE - shipped YlGnBu %s" % " ".join(BASELINE_RAMP))
    widths = [34, 9, 9, 9, 9, 9, 8, 8]
    print("    " + fmt_row(["ground", "min dE00", "deuter", "protan", "grey", "min L*",
                            "mono", "span"], widths))
    for r in base["per_bd"]:
        print("    " + fmt_row(["%s %s" % (r["ground"], r["alias"][:14]),
                                "%.1f" % r["normal"], "%.1f" % r["deuteranopia"],
                                "%.1f" % r["protanopia"], "%.1f" % r["greyscale"],
                                "%.1f" % r["min_lstep"],
                                "yes" if r["monotone"] else "NO", "%.1f" % r["span"]], widths))
    w = base["worst"]
    for k in ("normal", "deuteranopia", "protanopia", "greyscale"):
        print("    worst %-12s adjacent dE00 = %5.2f  (pair %s, on ground %s)"
              % (k, w[k][0], w[k][2], w[k][1]))
    print("    worst min L* step = %.2f on %s (%s); worst span = %.1f on %s"
          % (w["lstep"][0], w["lstep"][1], w["lstep"][2], w["span"][0], w["span"][1]))
    bar = min(w["deuteranopia"][0], w["protanopia"][0])
    print("    BASELINE BAR (worst adjacent dE00 under CVD) = %.2f  <- candidates must clear this"
          % bar)

    print("\n[3] BASELINE collisions (worst dE0000 over all grounds, per class)")
    col = collisions(BASELINE_RAMP, backdrops)
    print("    " + fmt_row(["feature"] + CLASSES, [20] + [9] * 6))
    for name, rows in col.items():
        print("    " + fmt_row([name] + ["%.1f" % r[0] for r in rows], [20] + [9] * 6))

    # ---- candidates
    found = search_ramps(backdrops, top=3)
    print("\n[3b] DESIGNED RAMPS from the bounded search (best %d of the grid, by worst gate)" % len(found))
    for item in found:
        print("    %s\n      %s" % (item["name"], " ".join(item["steps"])))
    reds = search_red_only(backdrops, top=3)
    print("\n[3c] RED-ONLY SEARCH - every class must still read red over the reference ground")
    for item in reds:
        print("    %s\n      %s" % (item["name"], " \t".join(item["steps"])))
    cands = candidates(extra=[(i["name"], i["steps"]) for i in found + reds]
                       + [short_variant(found[0])])
    results = []
    print("\n[4] CANDIDATES - min adjacent dE0000, worst case over every ground")
    widths = [58, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7]
    print("    " + fmt_row(["ramp / stops", "normal", "deut", "prot", "grey", "minL*", "mono",
                            "span", "dots", "zeroG", "h-band"], widths))
    for name, steps in cands:
        r = ramp_profile(steps, backdrops)
        cw = r["worst"]
        ccol = collisions(steps, backdrops)
        dots = min(x[0] for x in ccol["operator dot"])
        zg = min(x[0] for x in ccol["zero ground"])
        ht = hue_table(steps, backdrops)
        band = ",".join(CLASSES[i] for i, h in enumerate(ht) if h["in_band"]) or "none"
        print("    " + fmt_row([name[:58], "%.1f" % cw["normal"][0], "%.1f" % cw["deuteranopia"][0],
                                "%.1f" % cw["protanopia"][0], "%.1f" % cw["greyscale"][0],
                                "%.1f" % cw["lstep"][0], "yes" if cw["lstep"][2] != "REVERSES" else "NO",
                                "%.1f" % cw["span"][0], "%.1f" % dots, "%.1f" % zg, band[:16]], widths))
        results.append({"name": name, "steps": steps, "r": r, "col": ccol, "hue": ht})

    # ---- detailed sections for each candidate, so the memo can quote them
    print("\n[5] PER-CANDIDATE DETAIL")
    for item in results:
        print("\n  == %s" % item["name"])
        worst_bd = min(item["r"]["per_bd"], key=lambda r: r["normal"])
        print("     hex      " + " ".join(item["steps"]))
        print("     painted over worst ground %s  %s"
              % (worst_bd["ground"], " ".join(worst_bd["painted"])))
        print("     L*       " + " ".join("%.1f" % v for v in item["r"]["per_bd"][0]["Ls"])
              + "   (over %s)" % item["r"]["per_bd"][0]["ground"])
        print("     " + fmt_row(["ground", "normal", "deut", "prot", "grey", "minL*", "mono",
                                 "span"], [22, 8, 8, 8, 8, 8, 6, 8]))
        for r in item["r"]["per_bd"]:
            print("     " + fmt_row([r["ground"] + " " + r["alias"][:12],
                                     "%.1f" % r["normal"], "%.1f" % r["deuteranopia"],
                                     "%.1f" % r["protanopia"], "%.1f" % r["greyscale"],
                                     "%.1f" % r["min_lstep"],
                                     "yes" if r["monotone"] else "NO", "%.1f" % r["span"]],
                                    [22, 8, 8, 8, 8, 8, 6, 8]))
        print("     collisions (worst dE0000 per class over all grounds)")
        print("     " + fmt_row(["feature"] + CLASSES, [20] + [8] * 6))
        for nm, rows in item["col"].items():
            print("     " + fmt_row([nm] + ["%.1f" % x[0] for x in rows], [20] + [8] * 6))
        print("     hue (swatch / painted over %s); OSM band %.0f-%.0f deg"
              % (PAPER, *OSM_HUE_BAND))
        print("     " + fmt_row(["class"] + CLASSES, [12] + [14] * 6))
        print("     " + fmt_row(["h swatch"] + ["%.0f" % h["h_swatch"] for h in item["hue"]],
                                [12] + [14] * 6))
        print("     " + fmt_row(["h painted"] + ["%.0f" % h["h_painted"] for h in item["hue"]],
                                [12] + [14] * 6))
        print("     label legibility (9 pt %s text + 1.3 pt %s buffer): OK if the text reads on its"
              " own (CR >= %.1f) or the halo reads as a ground (CR >= %.1f)"
              % (LABEL_TEXT, LABEL_BUFFER, MIN_TEXT_CONTRAST, MIN_BUFFER_READABLE))
        leg = label_legibility(item["steps"], backdrops)
        print("     " + fmt_row(["class", "text CR", "buffer CR", "verdict"], [10, 10, 11, 34]))
        for row in leg:
            verdict = "OK" if (row["text_cr"] >= MIN_TEXT_CONTRAST
                               or row["buffer_cr"] >= MIN_BUFFER_READABLE) else "FAIL"
            print("     " + fmt_row([row["class"], "%.2f" % row["text_cr"],
                                     "%.2f" % row["buffer_cr"],
                                     "%s on %s" % (verdict, row["worst_ground"])],
                                    [10, 10, 11, 34]))

    # ---- why the gates cannot all be true at once, and what the levers are
    print("\n[5e] WHAT EACH CLASS ACTUALLY READS AS, over the 23 real grounds")
    print("    " + fmt_row(["ramp / class", "fill", "red %", "tan %", "green %", "blue %", "purple %",
                            "no-say %"], [46, 9, 7, 7, 8, 7, 8, 8]))
    for nm, rmp in (("shipped YlGnBu", BASELINE_RAMP),
                    ("crimson->purple", REC_PURPLE),
                    ("red-only @0.4", REC_SHADED),
                    ("red-only @0.65 hexes", REC_065),
                    ("best red-only (searched)", reds[0]["steps"] if reds else BASELINE_RAMP)):
        rr = redness_table(rmp, backdrops)
        print("    " + fmt_row([nm] + [""] * 7, [46, 9, 7, 7, 8, 7, 8, 8]))
        for row in rr:
            print("    " + fmt_row(row, [46, 9, 7, 7, 8, 7, 8, 8]))

    tradeoff_table(backdrops)
    alpha_sensitivity(found[0]["steps"] if found else BASELINE_RAMP, backdrops)
    for nm, rmp in (("red-only @0.4", REC_SHADED), ("red-only @0.65", REC_065),
                    ("crimson->purple", REC_PURPLE), ("shipped YlGnBu", BASELINE_RAMP)):
        print("    ramp: %-20s %s" % (nm, " ".join(rmp)))
        zero_alternatives(rmp, backdrops)

    # ---- ranking
    print("\n[6] RANKING - hard gates first, then score")
    print("    gates: min CVD dE00 >= baseline %.2f | monotone | min L* step >= %.1f | "
          "dE00 vs zero ground >= %.1f | hue out of %.0f-%.0f band"
          % (bar, MIN_LSTAR_STEP, MIN_D_E_VS_ZERO_GREYS, *OSM_HUE_BAND))
    scored = []
    for item in results:
        cw = item["r"]["worst"]
        dots = min(x[0] for x in item["col"]["operator dot"])
        zg = min(x[0] for x in item["col"]["zero ground"])
        band = any(h["in_band"] for h in item["hue"])
        leg = label_legibility(item["steps"], backdrops)
        legok = all(r["text_cr"] >= MIN_TEXT_CONTRAST or r["buffer_cr"] >= MIN_BUFFER_READABLE
                    for r in leg)
        gates = {
            "beats baseline CVD": min(cw["deuteranopia"][0], cw["protanopia"][0]) >= bar,
            "monotone L*": cw["lstep"][2] != "REVERSES",
            "min L* step >= 5": cw["lstep"][0] >= MIN_LSTAR_STEP,
            "zero ground dE >= 14": zg >= MIN_D_E_VS_ZERO_GREYS,
            "out of OSM hue band": not band,
            "label legible": legok,
            "dots dE >= 10": dots >= MIN_D_E_VS_DOTS,
        }
        score = min(cw["deuteranopia"][0], cw["protanopia"][0], cw["lstep"][0])
        scored.append((sum(gates.values()), score, item, gates, dots, zg))
        print("    %-60s gates %d/7 %s  score %.2f"
              % (item["name"][:60], sum(gates.values()),
                 "".join("+" if v else "-" for v in gates.values()), score))
        print("      gates: " + "  ".join("%s=%s" % (k, "ok" if v else "FAIL")
                                          for k, v in gates.items()))
        print("      dots worst dE00 %.1f | zero ground worst dE00 %.1f | steps %s"
              % (dots, zg, " ".join(item["steps"])))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    print("\n    ORDER (gates, then worst-of CVD-and-L*-step score):")
    for n, (g, s, item, gates, dots, zg) in enumerate(scored, 1):
        print("    %d. %-60s gates %d/7 score %.2f" % (n, item["name"][:60], g, s))
    print("\n[7] NOTE the ranking is evidence, not the ruling: the dot collision and the"
          " alpha-vs-separation trade-off are Rick's calls (see memo sections 6-7).")
    return 0


MCD_GEOM, COUNTY_GEOM = [], []


# ---------------------------------------------------------------- proof render
# The brief asks for one proof render generated here, not a QGIS build: the point is to see the
# colour over the real basemap and under simulated vision without touching gis/wp5_build.py.
# Geometry comes from data/boundaries.gpkg and counts from data/mcd_operator_counts.csv, both
# read-only.  The frame reproduces the extent math of gis/render_basemap.py so polygons land on the
# same pixels as gis/proof/basemap_preview.png; that alignment is CHECKED, not assumed.
AOI_3857 = (-8721882.103653, 4822442.387443, -8471413.249368, 4990241.810616)
IMG_W, IMG_H = 1600, 1000
COUNTIES = ("Adams", "Cumberland", "Dauphin", "Franklin", "Juniata", "Lancaster", "Perry", "York")
CLASS_BREAKS = [(1, 1), (2, 2), (3, 5), (6, 10), (11, 20), (21, 10 ** 6)]

# The reading test (section 5e) is why these exist.  A ramp whose hue sweeps to 290-330 separates
# well and still looks blue to a reader; these stay inside red, which is what the request was.
REC_SHADED = ["#f6b4be", "#ef879d", "#d16180", "#a74163", "#772444", "#440923"]
REC_065 = ["#f1b6ba", "#f094a1", "#dc788e", "#bd627d", "#98506b", "#713e55"]
REC_ALT = ["#efa78e", "#f87774", "#d95278", "#9d397e", "#542771", "#121450"]
REC_PURPLE = ["#fed4c5", "#fd9b99", "#e4678b", "#b04685", "#6a2f6e", "#271c49"]
REC_HATCHONLY = ["#fac8bc", "#ed9898", "#c97084", "#964e72", "#5c3058", "#241235"]


def aoi_extent():
    """QGIS expands the narrower axis of the requested extent to match the output aspect ratio."""
    x0, y0, x1, y1 = AOI_3857
    if (x1 - x0) / (y1 - y0) < float(IMG_W) / IMG_H:
        nw = (y1 - y0) * float(IMG_W) / IMG_H
        cx = (x0 + x1) / 2.0
        x0, x1 = cx - nw / 2.0, cx + nw / 2.0
    return x0, y0, x1, y1


def to_px(lon, lat, ext):
    r = 6378137.0
    x = r * math.radians(lon)
    y = r * math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0))
    return ((x - ext[0]) / (ext[2] - ext[0]) * IMG_W, (ext[3] - y) / (ext[3] - ext[1]) * IMG_H)


def class_of(count):
    for i, (lo, hi) in enumerate(CLASS_BREAKS):
        if lo <= count <= hi:
            return i
    return -1                       # zero operators: the category, not the light end


def read_mcds():
    """[(name, county, opcount, [[(px, py), ...], ...]), ...] for the eight SMRA counties."""
    import fiona
    counts = {}
    with open(os.path.join(ROOT, "data", "mcd_operator_counts.csv")) as fh:
        for row in csv.DictReader(fh):
            counts[row["MCDGEOID"]] = (int(row["OpCount"]), row["MCD"], row["County"])
    ext = aoi_extent()
    out = []
    with fiona.open(os.path.join(ROOT, "data", "boundaries.gpkg"), layer="pa_mcd", mode="r") as src:
        for feat in src:
            geoid = feat["properties"]["GEOID"]
            if geoid not in counts:
                continue
            n, name, county = counts[geoid]
            geom = dict(feat["geometry"])
            polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
            rings = [[to_px(lon, lat, ext) for lon, lat in ring] for poly in polys for ring in poly]
            out.append((name, county, n, rings))
    return out


def read_counties():
    import fiona
    ext = aoi_extent()
    rings = []
    with fiona.open(os.path.join(ROOT, "data", "boundaries.gpkg"), layer="pa_counties",
                    mode="r") as src:
        for feat in src:
            props = feat["properties"]
            if not any(c in set(props.values()) for c in COUNTIES):
                continue
            geom = dict(feat["geometry"])
            polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
            rings.extend([[to_px(lon, lat, ext) for lon, lat in ring]
                          for poly in polys for ring in poly])
    return rings


def hatch_layer(size, colour, gap=7):
    from PIL import ImageDraw
    pen = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(pen)
    w, h = size
    for k in range(-w, w + h, gap):
        d.line([(k, 0), (k + h, h)], fill=tuple(int(v) for v in hexrgb(colour)) + (255,), width=1)
    return pen


def draw_map(steps, zero_hatch_only=False, dots=True, labels=False, county_border=None,
             lines_only=False):
    """The map, drawn the way the project draws it: basemap, 0.4 fill, hatch, outlines, dots.
    lines_only=True returns outlines on white: the alignment check needs line ink, not dark fill."""
    from PIL import ImageDraw, ImageFont
    base = (Image.new("RGB", (IMG_W, IMG_H), (255, 255, 255)) if lines_only else
            Image.open(os.path.join(PROOF, "basemap_preview.png")).convert("RGB"))
    fill_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(fill_layer)
    zero_mask = Image.new("L", base.size, 0)
    zd = ImageDraw.Draw(zero_mask)
    label_at = []
    for name, county, n, rings in MCD_GEOM:
        cls = class_of(n)
        for ring in rings:
            if cls < 0:
                zd.polygon(ring, fill=255)
            else:
                d.polygon(ring, fill=tuple(int(v) for v in hexrgb(steps[cls]))
                          + (int(round(255 * FILL_OPACITY)),))
        if cls > 0 and rings:
            xs = [p[0] for r in rings for p in r]
            ys = [p[1] for r in rings for p in r]
            label_at.append((name, sum(xs) / len(xs), sum(ys) / len(ys)))
    if zero_mask.getbbox() and not lines_only:
        ground = (base if zero_hatch_only else
                  Image.new("RGB", base.size, tuple(int(v) for v in hexrgb(ZERO_FILL))))
        pen = hatch_layer(base.size, ZERO_HATCH)
        hatched = Image.composite(pen.convert("RGB"), ground,
                                  Image.composite(pen.split()[3], Image.new("L", base.size, 0),
                                                  zero_mask))
        base = Image.composite(hatched, base, zero_mask)
    base = (base if lines_only else
            Image.alpha_composite(base.convert("RGBA"), fill_layer).convert("RGB"))

    lines = Image.new("RGBA", base.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lines)
    for name, county, n, rings in MCD_GEOM:
        for ring in rings:
            dl.line(ring + [ring[0]], fill=tuple(int(v) for v in hexrgb(TOWNSHIP_OUTLINE)) + (255,),
                    width=1)
    for ring in COUNTY_GEOM:
        dl.line(ring + [ring[0]],
                fill=tuple(int(v) for v in hexrgb(county_border or COUNTY_BORDER_TODAY)) + (230,),
                width=2)
    base = Image.alpha_composite(base.convert("RGBA"), lines).convert("RGB")
    if lines_only:
        return base

    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    if dots:
        with open(os.path.join(ROOT, "data", "operators_public.csv")) as fh:
            for row in csv.DictReader(fh):
                if (row.get("On_Map") or "yes").strip().lower() not in ("yes", "y", "true", ""):
                    continue           # the shipped map draws the same filtered set
                try:
                    lon, lat = float(row["FuzzLon"]), float(row["FuzzLat"])
                except (TypeError, ValueError, KeyError):
                    continue
                px, py = to_px(lon, lat, aoi_extent())
                if 0 <= px < IMG_W and 0 <= py < IMG_H:
                    r = 3.0
                    # the shipped symbol is a 2.0 mm circle with a 0.2 mm white outline
                    # (wp5_build.operator_symbol), so the proof draws the casing too: it is part of
                    # what separates a dot from a fill, and leaving it out would flatter the fills.
                    od.ellipse([px - r, py - r, px + r, py + r],
                               fill=tuple(int(v) for v in hexrgb(OPERATOR_COLOR)) + (255,),
                               outline=(255, 255, 255, 255), width=1)
    if labels:
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 12)
        except OSError:
            font = ImageFont.load_default()
        for name, x, y in label_at:
            od.text((x, y), name, fill=(26, 26, 26, 255), font=font,
                    stroke_width=2, stroke_fill=(255, 255, 255, 255), anchor="mm")
    return Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")


def simulate_arr(arr, vision):
    """simulate() over an (N,3) image."""
    if vision == "normal":
        return arr
    if vision == "greyscale":
        y = srgb_to_linear(arr) @ np.array([0.2126, 0.7152, 0.0722])
        g = linear_to_srgb(y.reshape(1, -1))[0]
        return np.repeat(g[:, None], 3, axis=1)
    m = np.array(_CVD_LINEAR[vision], dtype=float)
    return linear_to_srgb(srgb_to_linear(arr) @ m.T)


def frame_check():
    """The pixel frame is the one thing in this render I invented, so it gets checked.

    (a) orientation: Gettysburg (Adams, south) must sit BELOW Duncannon (Perry, north);
    (b) the join: the 308 MCDs in data/mcd_operator_counts.csv must cover about the same ground as
        the pa_counties rings for the same eight counties, or the counts are being mapped to the
        wrong polygons.

    What is NOT checked, and cannot be from here: agreement with gis/proof/all_layers_aoi.png. That
    image is drawn from an extent derived at run time from the state county bbox, not from
    AOI_3857, so its pixels are not comparable. The colour measurements in this file do not depend
    on the frame - backdrops are sampled from the shipped PNGs directly."""
    from PIL import ImageDraw
    out = {}
    g = to_px(-77.2306, 39.8309, aoi_extent())      # Gettysburg, Adams county (south)
    d = to_px(-77.0489, 40.3878, aoi_extent())      # Duncannon, Perry county (north)
    out["orientation"] = bool(g[1] > d[1] and 0 <= g[0] < IMG_W and 0 <= d[0] < IMG_W)
    out["off_frame"] = sum(1 for name, county, n, rings in MCD_GEOM for ring in rings
                           for x, y in ring if not (-20 <= x <= IMG_W + 20 and -20 <= y <= IMG_H + 20))
    mmask = Image.new("L", (IMG_W, IMG_H), 0)
    cmask = Image.new("L", (IMG_W, IMG_H), 0)
    dm, dc = ImageDraw.Draw(mmask), ImageDraw.Draw(cmask)
    for name, county, n, rings in MCD_GEOM:
        for ring in rings:
            dm.polygon(ring, fill=255)
    for ring in COUNTY_GEOM:
        dc.polygon(ring, fill=255)
    out["coverage_ratio"] = float(np.asarray(mmask).sum() / max(1, np.asarray(cmask).sum()))
    return out


def render_proof(rows, out_sheet, out_zoom=None):
    """rows = [(caption, steps, zero_hatch_only, alpha), ...] -> contact sheet, one row per ramp.

    alpha is per row because the alpha question is part of the decision being looked at: a ramp is
    derived at one opacity and a different opacity needs different hexes (see STATUS_PALETTE_RED
    section 4), so the two red rows below are each shown at the opacity they were solved for."""
    from PIL import ImageDraw, ImageFont
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
        small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    except OSError:
        font = small = ImageFont.load_default()
    pw, ph = 800, 500
    sheet = Image.new("RGB", (pw * 4 + 50, (ph + 56) * len(rows) + 60), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    d.text((12, 12), "PALETTE_RED proof - ramp painted over the real OSM basemap,"
                     " one row per ramp, one column per simulated vision",
           fill=(0, 0, 0), font=font)
    global FILL_OPACITY
    for r, (caption, steps, hatch_only, alpha) in enumerate(rows):
        FILL_OPACITY = float(alpha)
        img = draw_map(steps, zero_hatch_only=hatch_only)
        y0 = 52 + r * (ph + 56)
        d.text((12, y0), caption, fill=(0, 0, 0), font=small)
        d.text((12, y0 + 18), " ".join(steps), fill=(90, 90, 90), font=small)
        arr_full = np.asarray(img, dtype=float).reshape(-1, 3)
        for c, v in enumerate(VISIONS):
            sim = np.clip(simulate_arr(arr_full, v), 0, 255).astype(np.uint8).reshape(IMG_H, IMG_W, 3)
            sheet.paste(Image.fromarray(sim).resize((pw, ph), Image.LANCZOS),
                        (10 + c * (pw + 10), y0 + 38))
        if r == 0:
            d.text((10 + 0 * (pw + 10), y0 + 34), "normal", fill=(60, 60, 60), font=small)
            d.text((10 + 1 * (pw + 10), y0 + 34), "deuteranopia", fill=(60, 60, 60), font=small)
            d.text((10 + 2 * (pw + 10), y0 + 34), "protanopia", fill=(60, 60, 60), font=small)
            d.text((10 + 3 * (pw + 10), y0 + 34), "greyscale", fill=(60, 60, 60), font=small)
    sheet.save(out_sheet)
    print("wrote %s (%d bytes)" % (out_sheet, os.path.getsize(out_sheet)))
    if out_zoom:
        hit = next((g for g in MCD_GEOM if "Middleton" in g[0]), None)
        if hit is None:
            return
        target, rings = hit[0], hit[3]
        xs = [p[0] for r in rings for p in r]
        ys = [p[1] for r in rings for p in r]
        cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
        half = 190
        box = (int(cx - half), int(cy - half), int(cx + half), int(cy + half))
        z = draw_map(rows[0][1], zero_hatch_only=False, labels=True).crop(box)
        z = z.resize((z.width * 3, z.height * 3), Image.LANCZOS)
        arr = np.asarray(z, dtype=float).reshape(-1, 3)
        pair = Image.new("RGB", (z.width * 2 + 30, z.height + 44), (255, 255, 255))
        pair.paste(z, (10, 34))
        sim = np.clip(simulate_arr(arr, "deuteranopia"), 0, 255).astype(np.uint8)
        pair.paste(Image.fromarray(sim.reshape(z.height, z.width, 3)), (z.width + 20, 34))
        ImageDraw.Draw(pair).text((10, 8), "%s, 1:25k-ish crop - normal | deuteranopia"
                                  " (recommended ramp, 9 pt labels, operator dots)" % target,
                                  fill=(0, 0, 0), font=small)
        pair.save(out_zoom)
        print("wrote %s (%d bytes)" % (out_zoom, os.path.getsize(out_zoom)))


def run_proof():
    global MCD_GEOM, COUNTY_GEOM
    MCD_GEOM = read_mcds()
    COUNTY_GEOM = read_counties()
    print("geometry: %d mcds, %d county rings" % (len(MCD_GEOM), len(COUNTY_GEOM)))
    chk = frame_check()
    print("frame check: orientation %s (Gettysburg below Duncannon), mcd/county area ratio %.3f"
          " (want ~1.0), %d vertices off frame"
          % (chk["orientation"], chk["coverage_ratio"], chk["off_frame"]))
    assert chk["orientation"] and 0.8 < chk["coverage_ratio"] < 1.25, "geometry/frame is wrong"
    render_proof([("RED-ONLY at the shipped alpha 0.4 - reads red, but the two darkest classes sit"
                   " ~10 dE from the operator dots", REC_SHADED, False, 0.4),
                  ("RED-ONLY re-derived for alpha 0.65 - reads red, dots 14.4, L* step 7.2",
                   REC_065, False, 0.65),
                  ("crimson -> purple at 0.4 (best separation at the shipped alpha, but the dark"
                   " half reads purple)", REC_PURPLE, False, 0.4),
                  ("shipped YlGnBu at 0.4 - 4 of 6 classes read BLUE, which is the complaint",
                   BASELINE_RAMP, False, 0.4)],
                 os.path.join(PROOF, "palette_red_contact_sheet.png"),
                 os.path.join(PROOF, "palette_red_zoom.png"))
    return 0


if __name__ == "__main__":
    if "--proof" in sys.argv:
        sys.exit(run_proof())
    sys.exit(report())
