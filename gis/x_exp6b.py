"""exp6: census box for the shortlist, then a contact sheet Rick can look at."""
import os
import numpy as np
from PIL import Image, ImageDraw
import palette_red_lab as P
import dot_color_lab as D

PROOF = P.PROOF
PAL40 = ["#fbf66d", "#ffbcb8", "#ff85be", "#8e79f6", "#b05506", "#005284"]
PAL30 = ["#eee960", "#ffba84", "#ff918d", "#ff65ae", "#826ce9", "#0770ae"]
RED = ["#f1b6ba", "#f094a1", "#dc788e", "#bd627d", "#98506b", "#713e55"]
DOTS = [("today violet", "#4b2e83"), ("fluorescent lime", "#aeea00"), ("lime 500", "#7cb518"),
        ("kelly", "#4ca64c"), ("olive", "#6b8e23"), ("forest", "#33691e")]

print("census: pixels wp5_render.py's DOT_RGB box would call a dot")
for nm, h in DOTS:
    c = D.mask_hits(h, "basemap_preview.png")
    a = D.mask_hits(h, "all_layers_aoi.png")
    print("  %-17s %-9s basemap_preview (no dots in it): wide %5d  tight %4d |"
          " all_layers: wide %5d (%.2fx the red dot)  tight %4d"
          % (nm, h, c[0], c[2], a[0], a[0] / 5610.0, a[2]))

# ---- contact sheet: a real crop of the basemap, painted with each palette, dotted by hand
src = Image.open(os.path.join(PROOF, "basemap_preview.png")).convert("RGB")
CROP = (780, 640, 780 + 190, 640 + 130)          # Harrisburg/river block, mixed inks
crop = src.crop(CROP).resize((190 * 2, 130 * 2), Image.LANCZOS)
S = 3


def sheet(path, palette, alpha, grid=(3, 2)):
    tiles = []
    for dn, dh in DOTS:
        im = crop.copy()
        d = ImageDraw.Draw(im, "RGBA")
        # fake townships: a coarse grid of cells painted with the palette, like the shipped fill
        W, H = im.size
        for gy in range(4):
            for gx in range(6):
                cls = (gx * 4 + gy * 7 + (gx * gy)) % 6
                x0, y0 = gx * W // 6, gy * H // 4
                d.rectangle([x0 + 2, y0 + 2, x0 + W // 6 - 3, y0 + H // 4 - 3],
                            fill=tuple(int(v) for v in P.over(P.hexrgb(palette[cls]),
                                                              np.array(im.getpixel(
                                                                  (x0 + 4, y0 + 4))), alpha)) + (255,))
        for gy in range(4):
            for gx in range(6):
                cx, cy = (gx + 0.5) * W // 6, (gy + 0.5) * H // 4
                d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=dh, outline="#ffffff", width=2)
        tiles.append((dn + "  " + dh, im))
    cols, rows = grid
    w, h = tiles[0][1].size
    n = len(tiles)
    rows = (n + cols - 1) // cols
    out = Image.new("RGB", (cols * (w + 14) + 14, rows * (h + 24) + 14), "#ffffff")
    d = ImageDraw.Draw(out)
    for k, (label, im) in enumerate(tiles):
        cx, cy = 14 + (k % cols) * (w + 14), 10 + (k // cols) * (h + 24)
        d.text((cx, cy), label, fill="#000000")
        out.paste(im, (cx, cy + 16))
    out.save(path)
    print("wrote %s  (%d x %d)" % (path, out.size[0], out.size[1]))


os.makedirs("/tmp/pv", exist_ok=True)
sheet("/tmp/pv/paletteB_dots.png", PAL40, 0.65)
sheet("/tmp/pv/palette30_dots.png", PAL30, 0.65)
sheet("/tmp/pv/red_today_dots.png", RED, 0.65)

# legend strips: the six classes as the reader sees them on paper, plus the zero swatch
for nm, pal, a in (("span40", PAL40, 0.65), ("span30", PAL30, 0.65), ("red today", RED, 0.65)):
    im = Image.new("RGB", (6 * 90 + 110, 90), "#f2f2f2")
    d = ImageDraw.Draw(im)
    for i, h in enumerate(pal):
        p = P.over(P.hexrgb(h), P.hexrgb(P.PAPER), a)
        d.rectangle([10 + i * 90, 10, 90 + i * 90, 60], fill=tuple(int(v) for v in p))
        d.text((12 + i * 90, 64), "%s\n%s" % (P.CLASSES[i], h), fill="#1a1a1a")
    d.rectangle([10 + 6 * 90, 10, 90 + 6 * 90, 60], fill=tuple(int(v) for v in P.hexrgb(P.ZERO_FILL)))
    d.text((12 + 6 * 90, 64), "0 (legend)\n#d9d9d9", fill="#1a1a1a")
    out = "/tmp/pv/key_%s.png" % nm.replace(" ", "")
    im.save(out)
    print("wrote", out)
for nm, f in (("B", PAL40),):
    im = Image.new("RGB", (6 * 90 + 10, 90), "#f2f2f2")
    d = ImageDraw.Draw(im)
    for i, h in enumerate(f):
        p = P.over(P.hexrgb(h), P.hexrgb(P.PAPER), 0.65)
        d.rectangle([10 + i * 90, 10, 90 + i * 90, 60], fill=tuple(int(v) for v in p))
        d.text((12 + i * 90, 64), "%s\n%s" % (P.CLASSES[i], h), fill="#1a1a1a")
    im.save("/tmp/pv/keyB.png")
    g = Image.new("RGB", (6 * 90 + 10, 90), "#add19e")
    d = ImageDraw.Draw(g)
    for i, h in enumerate(f):
        p = P.over(P.hexrgb(h), P.hexrgb("#add19e"), 0.65)
        d.rectangle([10 + i * 90, 10, 90 + i * 90, 60], fill=tuple(int(v) for v in p))
        d.text((12 + i * 90, 64), "on woodland", fill="#1a1a1a")
    g.save("/tmp/pv/keyB_woodland.png")
