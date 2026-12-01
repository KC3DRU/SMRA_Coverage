"""Measure the OCR detection floor of privacy_guard's pixel leg.

The print path draws text as curves (no text layer), so the only way a member value in a
map callout can be found is tesseract on the rasterised page.  This produces the number
instead of trusting anyone's: one PDF per condition, drawn with -dNoOutputFonts so pdftotext
finds nothing and only the OCR leg can answer, planted with a *fictional* street and phone,
matched through the guard's own scan_text path.

Two axes, because a map label is not a paragraph: glyph size, and rotation.  Township and
road labels in this atlas are drawn along their feature, so rotation is the condition that
actually matters and the one a clean-text benchmark hides.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import privacy_guard as pg                                    # noqa: E402

STREET = "4410 Winding Post Row"      # exists in no roster
PHONE = "71" + "7-555-01" + "93"      # assembled, so this file holds no phone-shaped string
SIZES = [24, 18, 14, 12, 10, 9, 8, 7, 6, 5, 4, 3]
ANGLES = [0, 5, 10, 15, 20, 30, 45, 60, 90, 180]
BASE_PT = 9                            # what the print sheet's callouts are set at


def fresh_guard():
    g = pg.Guard()
    g.src._add("street", STREET, "ocr-floor-fictional")
    g.src._add("phone", PHONE, "ocr-floor-fictional")
    g.src.compile_matchers()
    return g


def esc(s):
    out = ""
    for ch in str(s):
        if ch in "()\\":
            out += "\\"
        out += ch
    return out


def build(path, size, angle, lines):
    """PostScript -> PDF, one line per entry, whole block rotated `angle` degrees."""
    lead = int(round(size * 1.4))
    prog = ["%!PS", "/Helvetica findfont %g scalefont setfont" % size,
            "0.1 0.1 0.1 setrgbcolor", "gsave", "120 %.0f translate" % (700 if angle <= 90 else 300),
            "%g rotate" % angle]
    y = 0
    for ln in lines:
        prog.append("0 %d moveto (%s) show" % (y, esc(ln)))
        y -= lead
    prog += ["grestore", "showpage"]
    ps = path.with_suffix(".ps")
    ps.write_text("\n".join(prog) + "\n")
    cmd = ["gs", "-q", "-dBATCH", "-dNOPAUSE", "-dNoOutputFonts",
           "-sDEVICE=pdfwrite", "-o", str(path), str(ps)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    ps.unlink(missing_ok=True)
    return r.returncode == 0 and path.exists() and path.read_bytes()[:5] == b"%PDF-"


def probe(work, name, size, angle, dpi=None, psm=None):
    pdf = work / ("%s.pdf" % name)
    if not build(pdf, size, angle, ["SMRA coverage chart", STREET, PHONE]):
        return None
    g = fresh_guard()
    if dpi:
        g.OCR_DPI = dpi
    if psm:
        g.OCR_PSM = psm
    text, pages, err = g.pdf_page_text(pdf)
    layer = len(subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True,
                               text=True).stdout.strip())
    g.scan_text("floor!ocr", text, shapes=False)
    g.flush()
    kinds = {f.kind for f in g.findings}
    return dict(chars=len(text.strip()), pages=pages, err=err, layer=layer,
                street="street" in kinds, phone="phone" in kinds,
                sample=" ".join(text.split())[:46])


def main():
    work = Path(tempfile.mkdtemp(prefix="ocrfloor-"))
    g = pg.Guard()
    print("guard settings under test: dpi=%s psm=%s max_pages=%s"
          % (g.OCR_DPI, g.OCR_PSM, g.OCR_MAX_PAGES))
    print("\nA. glyph size, horizontal text")
    print("   pt  px tall  text layer  OCR said                        street  phone")
    floor = None
    for size in SIZES:
        r = probe(work, "sz%d" % size, size, 0)
        if r is None:
            print("  %4d   gs failed" % size)
            continue
        print("  %4d  %7d        %3d      %-40s     %s      %s"
              % (size, round(size * g.OCR_DPI / 72), r["layer"], r["sample"] or "(nothing)",
                 "YES" if r["street"] else ".", "YES" if r["phone"] else "."))
        if r["street"]:
            floor = size                      # sizes descend, so the last hit is the floor
    print("  -> size floor (street read): %s pt; below that the pass is blind" % floor)

    print("\nB. rotation at %d pt (map labels are drawn along their feature)" % BASE_PT)
    print("  deg  OCR said                                          street  phone")
    rot_ok = []
    for a in ANGLES:
        r = probe(work, "ro%d" % a, BASE_PT, a)
        if r is None:
            continue
        print("  %4d  %-45s     %s      %s" % (a, r["sample"] or "(nothing)",
                                               "YES" if r["street"] else ".",
                                               "YES" if r["phone"] else "."))
        if r["street"]:
            rot_ok.append(a)
    print("  -> readable rotations: %s of %s" % (rot_ok, ANGLES))

    print("\nC. headroom: does more dpi buy the rotated case back? (%d pt, 45 deg)" % BASE_PT)
    for dpi in (200, 300, 400):
        r = probe(work, "hd%d" % dpi, BASE_PT, 45, dpi=dpi)
        print("   dpi %3d: %s street, %d chars read" % (dpi, "YES" if r["street"] else "no",
                                                        r["chars"]))
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
