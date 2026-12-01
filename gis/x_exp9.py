"""exp9: B-deep - does dropping the pale end off white buy the vanishes number?

B's class-vanishes is 4.7 (class 2, a pale pink, over a pale pinkish ground). Anything
that fixes that has to move the whole pale half down, not just the yellow rung.
"""
import palette_red_lab as P
import palette_vivid_lab as V

HUES = [105, 25, 349, 300, 65, 249]
ALPHA = 0.65
print("ladder sweep at alpha 0.65, interleaved hues %s" % HUES)
print("  variant                       fills                                    "
      "|    N   deut  prot  grey  step  span  zero  vanish  worst-pair-where")
rows = []
for top in (95, 92, 90, 88, 86, 84):
    for bot in (55, 52, 50):
        if top - bot < 28:
            continue
        step = (top - bot) / 5.0
        Ls = [top - i * step for i in range(6)]
        for C in (45.0, 55.0):
            f, ach = V.ladder(Ls, HUES, C, ALPHA)
            if max(abs(a - t) for a, t in zip(ach, Ls)) > 1.5:
                continue
            r = V.profile(f, ALPHA, {})
            if not r["monotone"]:
                continue
            name = "top %d bot %d C%d" % (top, bot, int(C))
            rows.append((r["invis"][0], name, r, f))
rows.sort(reverse=True)
for v, name, r, f in rows[:14]:
    print("  %-27s %s | %4.1f %5.1f %5.1f %5.1f %5.1f %5.1f %5.1f  %5.1f   %s"
          % (name, " ".join(f), r["adj"]["normal"][0], r["adj"]["deuteranopia"][0],
             r["adj"]["protanopia"][0], r["adj"]["greyscale"][0], r["min_lstep"], r["span"],
             r["zero"][0], r["invis"][0], r["invis"][1] + " on " + r["invis"][2]))
print("\n  (B as recommended: top 95 bot 55 C45 -> vanish 4.7, N 11.6, deut 7.3, prot 12.6)")

print("\nsame but pushing chroma only on the two palest rungs (the pale half is the problem)")
for C0 in (55, 65, 75):
    Ls = [90 - i * 7.0 for i in range(6)]
    f = []
    for i, (h, Lt) in enumerate(zip(HUES, Ls)):
        Cs = [C0 if i <= 1 else 45.0][0]
        g, ach = V.ladder([Lt], [h], Cs, ALPHA)
        f.append(g[0])
    r = V.profile(f, ALPHA, {})
    print("  pale C %-3d (L* 90->55)     %s | %4.1f %5.1f %5.1f %5.1f %5.1f %5.1f %5.1f  %5.1f  %s"
          % (C0, " ".join(f), r["adj"]["normal"][0], r["adj"]["deuteranopia"][0],
             r["adj"]["protanopia"][0], r["adj"]["greyscale"][0], r["min_lstep"], r["span"],
             r["zero"][0], r["invis"][0], r["invis"][1] + " on " + r["invis"][2]))
