"""exp7: does the ORDER of the six hues change the CVD / greyscale floor?
And the per-class 'does this class ever vanish into the tile' breakdown."""
import itertools
import numpy as np
import palette_red_lab as P
import palette_vivid_lab as V

G = P.build_backdrops()
HUES = [105, 65, 25, 350, 300, 250]
L40 = [95, 87, 79, 71, 63, 55]
ALPHA = 0.65

rows = []
for perm in itertools.permutations(HUES):
    f, ach = V.ladder(L40, list(perm), 45.0, ALPHA)
    if max(abs(a - t) for a, t in zip(ach, L40)) > 1.5:
        continue
    r = V.profile(f, ALPHA, {})
    if not r["monotone"]:
        continue
    score = min(r["adj"]["deuteranopia"][0], r["adj"]["protanopia"][0], r["adj"]["greyscale"][0])
    rows.append((score, r["adj"]["deuteranopia"][0], r["adj"]["protanopia"][0],
                 r["adj"]["greyscale"][0], r["adj"]["normal"][0], r["zero"][0],
                 r["invis"][0], r["min_lstep"], list(perm), f))
rows.sort(reverse=True)
print("720 orders of the same six hues, ladder 95->55, chroma 45, alpha 0.65")
print("kept %d in-gamut and monotone\n" % len(rows))
print("  score   deut  prot  grey   norm   zero  vanish  step | hues (pale -> dark)")
for s in rows[:12]:
    print("  %5.1f  %5.1f %5.1f %5.1f %5.1f %5.1f  %5.1f %5.1f | %s"
          % (s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7], s[8]))
print("  ...")
for s in rows[-3:]:
    print("  %5.1f  %5.1f %5.1f %5.1f %5.1f %5.1f  %5.1f %5.1f | %s"
          % (s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7], s[8]))
best = rows[0]
print("\nbest order fills: %s" % best[9])

print("\nper-class 'does it vanish into the tile' for the two finalists")
for nm, f in (("span40", ["#fbf66d", "#ffbf8c", "#ff8b87", "#f458a1", "#6c58d3", "#005284"]),
              ("span30", ["#eee960", "#ffba84", "#ff918d", "#ff65ae", "#826ce9", "#0770ae"]),
              ("red today", P.RAMP_SHIP_B)):
    print("  %s  %s" % (nm, " ".join(f)))
    for i, h in enumerate(f):
        w = min((P.de0000(P.over(P.hexrgb(h), b["rgb"], ALPHA), b["rgb"]), b["alias"][0])
                for b in G)
        wp = P.de0000(P.over(P.hexrgb(h), P.hexrgb(P.PAPER), ALPHA), P.hexrgb(P.PAPER))
        print("     %-6s %-9s vanishes into %5.1f (%s)   vs paper %5.1f"
              % (P.CLASSES[i], h, w[0], w[1], wp))
