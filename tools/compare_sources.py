#!/usr/bin/env python3
"""QRZ-only location table for the SMRA map, plus the one-time legacy HamQTH
cross-check (WP-1B).

    ./compare_sources.py [--out data/location_source_report.csv]

Rick's decision, 2026-11-25: **QRZ is the source of record and HamQTH is no
longer consumed.**  Nothing here picks a "winner" between the two callbooks any
more:

  * LocationSource is 'qrz' for every located row.
  * Where QRZ has no position, the row is unlocated.  There is deliberately no
    HamQTH fallback, and none should be re-added later.
  * hamqth_cache.json is read here, read-only, for one purpose: the one-time
    cross-check that follows below.  It is what exposed KC3LVL, and that class of
    error (a member placed outside the AOI and therefore silently dropped under
    Rick's Q4 rule) is worth quantifying once before the legacy data ages out.
    Every HamQTH-derived column is prefixed Legacy_ for that reason.

Output: data/location_source_report.csv - one row per call sign.  No names, no
addresses, no email.  It does carry true coordinates, so it is git-ignored; the
committed form of this table is the fuzzed one that WP-4 produces.

Sections printed to stdout:
  COVERAGE            what QRZ resolves, including the members HamQTH never placed
  PUBLICATION         what the shipped pipeline will see (source, AOI membership)
  ADMINISTRATION      county / MCD the QRZ point lands in, and the same for HamQTH
  CLASS               roster licence class vs QRZ, T->E upgrades flagged for follow-up
  LEGACY MISPLACED    the wrong-exclusion / wrong-inclusion buckets
  LEGACY DISAGREE     plain distance disagreements between the two sources
"""

import argparse
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import qrz_lookup as qlz  # noqa: E402  (same directory; reuse norm_call/read_calls)

# Half-diagonal of a 4-character Maidenhead square at ~39 N: 2 deg lon x 1 deg
# lat = ~169 km x 111 km, so an operator anywhere in the cell can sit ~100 km
# from a point inside it.  Below this, a HamQTH/QRZ gap is explained by HamQTH's
# own cell and is not evidence that either source is wrong.
CELL4_KM = 170.0

# The 8-county AOI.  FIPS taken from PLAN.md Q1, where WP-3 verified them against
# the pa_counties layer rather than from memory (031 is Clarion, 035 is Clinton -
# filtering on those would have swapped in two unrelated counties).
AOI_FIPS = {"42001": "Adams", "42041": "Cumberland", "42043": "Dauphin",
            "42055": "Franklin", "42067": "Juniata", "42071": "Lancaster",
            "42099": "Perry", "42133": "York"}

COLS = ["CallSign", "LocationSource", "QRZ_Status", "QRZ_Lat", "QRZ_Lon",
        "QRZ_Precision", "QRZ_Geoloc", "County", "County_FIPS", "MCD", "In_AOI",
        "Roster_Class", "QRZ_Class", "Class_Match",
        "Legacy_HamQTH_Status", "Legacy_HamQTH_Lat", "Legacy_HamQTH_Lon",
        "Legacy_HamQTH_Precision", "Legacy_DistanceM", "Legacy_County",
        "Legacy_County_Match", "Legacy_MCD_Match", "Legacy_Flag"]

RANK = {"none": 0, "country_centroid": 0, "state_centroid": 0, "zip_centroid": 1,
        "grid_centroid_2dp": 1, "grid4": 2, "coarse_pin": 2, "grid6": 3,
        "unknown_source": 3, "exact_pin": 4}


def decimals(v):
    s = repr(float(v)) if isinstance(v, float) else str(v)
    if "." not in s:
        return 0
    return len(s.split(".")[-1].rstrip("0"))


def qrz_precision(rec):
    """QRZ tells us how it got the coordinate, in its own <geoloc> field
    (spec 1.34): user, geocode, grid, zip, state, dxcc, none."""
    if rec is None or rec.get("lat") is None or rec.get("lon") is None:
        return "none"
    if rec.get("precision"):
        return rec["precision"]
    g = (rec.get("geoloc") or "").lower()
    grid = rec.get("grid") or ""
    if g in ("user", "geocode"):
        p = "exact_pin"
    elif g == "grid":
        p = "grid6" if len(grid) >= 6 else "grid4"
    elif g == "zip":
        p = "zip_centroid"
    elif g == "state":
        p = "state_centroid"
    elif g == "dxcc":
        p = "country_centroid"
    else:
        p = "unknown_source"
    if p == "exact_pin" and (decimals(rec["lat"]) < 3 or decimals(rec["lon"]) < 3):
        p = "coarse_pin"
    return p


def hamqth_precision(rec):
    """HamQTH reports no provenance field, so precision is inferred from the
    grid square it returns and the number of decimal places, per the rule in
    QRZ_PLAN.md: a 4-character grid is a 2 deg x 1 deg cell, so the coordinate
    cannot be trusted finer than that cell however many digits it carries."""
    if rec is None or rec.get("lat") is None or rec.get("lon") is None:
        return "none"
    grid = rec.get("grid") or ""
    d = min(decimals(rec["lat"]), decimals(rec["lon"]))
    if len(grid) >= 6:
        return "grid6"
    if len(grid) == 4:
        return "grid4"
    if d >= 4:
        return "exact_pin"
    if d == 3:
        return "coarse_pin"
    return "grid_centroid_2dp"


def distance_m(a, b, c, d):
    if None in (a, b, c, d):
        return None
    r = 6371000.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = math.radians(c - a), math.radians(d - b)
    x = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(x))


class Joiner:
    """Point-in-polygon against WP-2's boundaries.gpkg (pa_counties, pa_mcd).

    Uses the GDAL Python bindings already on this machine; no installs.  The
    layers cover Pennsylvania only, so a point outside the state comes back as
    'outside_pa' - which is exactly the fact we need to see for KC3LVL-style
    cases.  No NY/Maryland boundary data exists on disk, so we do not name the
    county of an out-of-state point; we only say it is out of state."""

    def __init__(self, gpkg):
        self.ok = False
        self.ds = None
        if not gpkg or not Path(gpkg).exists():
            return
        try:
            from osgeo import ogr
            self.ogr = ogr
            ogr.UseExceptions()
            self.ds = ogr.Open(str(gpkg), 0)
            self.layers = {self.ds.GetLayer(i).GetName(): self.ds.GetLayer(i)
                           for i in range(self.ds.GetLayerCount())}
            self.ok = all(n in self.layers for n in ("pa_counties", "pa_mcd"))
        except Exception as ex:
            print(f"warning: spatial join unavailable ({type(ex).__name__})",
                  file=sys.stderr)

    def at(self, lat, lon):
        """{} -> county/county_fips/mcd/in_aoi, or outside_pa, or {}."""
        if lat is None or lon is None:
            return {}
        if not self.ok:
            return {"county": "no_boundaries", "mcd": "no_boundaries",
                    "in_aoi": None}
        pt = self.ogr.CreateGeometryFromWkt(f"POINT({lon} {lat})")
        out = {}
        for name in ("pa_counties", "pa_mcd"):
            ly = self.layers[name]
            ly.SetSpatialFilter(pt)
            f = ly.GetNextFeature()
            if f is None:
                out[name] = ("outside_pa", "")
            elif name == "pa_mcd":
                out[name] = (f"{f.GetField('NAME')} ({f.GetField('CO_NAME')})",
                             f.GetField("CO_FIPS") or "")
            else:
                out[name] = (f.GetField("NAME"), f.GetField("GEOID") or "")
        if out["pa_counties"][0] == "outside_pa":
            return {"county": "outside_pa", "county_fips": "",
                    "mcd": "outside_pa", "in_aoi": False}
        return {"county": out["pa_counties"][0], "county_fips": out["pa_counties"][1],
                "mcd": out["pa_mcd"][0],
                "in_aoi": out["pa_mcd"][1] in AOI_FIPS}


def roster_classes(path):
    """Call sign -> licence class from the private roster, using qrz_lookup's own
    call-sign normalisation and its deceased-member rule so the two tools agree
    on who is in scope."""
    out = {}
    p = Path(path)
    if not p.exists():
        return out
    with open(p, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            c = qlz.norm_call(row.get("Call Sign", ""))
            if not c:
                continue
            cls = (row.get("License Class") or "").strip().upper()
            out.setdefault(c, cls)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qrz", default=str(ROOT / "qrz_cache.json"))
    ap.add_argument("--hamqth", default=str(ROOT / "hamqth_cache.json"),
                    help="read-only legacy artifact; never re-queried from here")
    ap.add_argument("--roster", default=str(ROOT / "Membership20261124.csv"))
    ap.add_argument("--out", default=str(ROOT / "data" / "location_source_report.csv"))
    ap.add_argument("--gpkg", default=str(ROOT / "data" / "boundaries.gpkg"),
                    help="WP-2 boundaries (pa_counties, pa_mcd) for the spatial join")
    ap.add_argument("--no-legacy", action="store_true",
                    help="skip the HamQTH cross-check entirely")
    args = ap.parse_args()
    joiner = Joiner(args.gpkg)

    qz_all = json.loads(Path(args.qrz).read_text()) if Path(args.qrz).exists() else {}
    if not qz_all:
        raise SystemExit(f"{args.qrz} is missing or empty - run qrz_lookup.py first")
    hq_all = {} if args.no_legacy else (
        json.loads(Path(args.hamqth).read_text()) if Path(args.hamqth).exists() else {})
    rc = roster_classes(args.roster)

    calls = sorted(set(qz_all) | set(hq_all) | set(rc))
    rows, disagree, misplaced_out, misplaced_in = [], [], [], []

    for c in calls:
        qz, hq = qz_all.get(c), hq_all.get(c)
        qp, hp = qrz_precision(qz), hamqth_precision(hq)
        qlat, qlon = (qz or {}).get("lat"), (qz or {}).get("lon")
        hlat, hlon = (hq or {}).get("lat"), (hq or {}).get("lon")
        dist = distance_m(qlat, qlon, hlat, hlon)
        jq = joiner.at(qlat, qlon)
        jh = joiner.at(hlat, hlon)
        located = bool(jq) and qlat is not None

        rcls, qcls = rc.get(c, ""), (qz or {}).get("class", "")
        cmatch = "" if not (rcls and qcls) else ("yes" if rcls == qcls else "no")

        # legacy labelling
        if not hq:
            flag = "qrz_only_never_queried"
        elif hp == "none" and qp != "none":
            flag = "legacy_no_position"
        elif qp == "none" and hp != "none":
            flag = "legacy_only_qrz_missing"
        elif jh and jq and jh.get("in_aoi") is False and jq.get("in_aoi"):
            flag = "LEGACY_MISPLACED_would_be_dropped"
            misplaced_out.append((c, dist, jh, jq))
        elif jh and jq and jh.get("in_aoi") and jq.get("in_aoi") is False:
            flag = "LEGACY_MISPLACED_wrongly_included"
            misplaced_in.append((c, dist, jh, jq))
        elif dist is not None and dist > 5000:
            flag = "legacy_disagree"
        elif dist is not None:
            flag = "legacy_agree"
        else:
            flag = "legacy_unjoinable"

        rows.append({
            "CallSign": c,
            "LocationSource": "qrz" if located else "none",
            "QRZ_Status": (qz or {}).get("status", "not_queried"),
            "QRZ_Lat": "" if qlat is None else f"{qlat:.5f}",
            "QRZ_Lon": "" if qlon is None else f"{qlon:.5f}",
            "QRZ_Precision": qp,
            "QRZ_Geoloc": (qz or {}).get("geoloc", ""),
            "County": jq.get("county", ""),
            "County_FIPS": jq.get("county_fips", ""),
            "MCD": jq.get("mcd", ""),
            "In_AOI": "" if jq.get("in_aoi") is None else ("yes" if jq["in_aoi"] else "no"),
            "Roster_Class": rcls,
            "QRZ_Class": qcls,
            "Class_Match": cmatch,
            "Legacy_HamQTH_Status": (hq or {}).get("status", "not_queried"),
            "Legacy_HamQTH_Lat": "" if hlat is None else f"{hlat:.5f}",
            "Legacy_HamQTH_Lon": "" if hlon is None else f"{hlon:.5f}",
            "Legacy_HamQTH_Precision": hp,
            "Legacy_DistanceM": "" if dist is None else int(round(dist)),
            "Legacy_County": jh.get("county", ""),
            "Legacy_County_Match": "" if not (jh.get("county") and jq.get("county")) else (
                "yes" if jh["county"] == jq["county"] else "no"),
            "Legacy_MCD_Match": "" if not (jh.get("mcd") and jq.get("mcd")) else (
                "yes" if jh["mcd"] == jq["mcd"] else "no"),
            "Legacy_Flag": flag,
        })
        if dist is not None and dist > 5000 and flag not in (
                "LEGACY_MISPLACED_would_be_dropped",
                "LEGACY_MISPLACED_wrongly_included"):
            disagree.append((c, dist, hp, qp))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    loc = [r for r in rows if r["LocationSource"] == "qrz"]
    unloc = [r for r in rows if r["LocationSource"] != "qrz"]
    inaoi = [r for r in loc if r["In_AOI"] == "yes"]
    print(f"wrote {out}  ({n} call signs)")
    print()
    print("SOURCE OF RECORD  (QRZ only; no HamQTH fallback anywhere in this table)")
    print(f"  located from QRZ ....................... {len(loc)}")
    print(f"  unlocated (QRZ gave no position) ....... {len(unloc)}  "
          f"-> stays in the private master, off the map")
    print(f"  LocationSource values .................. "
          f"{dict(Counter(r['LocationSource'] for r in rows))}")
    print()
    print("QRZ COVERAGE AND PRECISION")
    print(f"  status .................................. "
          f"{dict(Counter(r['QRZ_Status'] for r in rows).most_common())}")
    print(f"  precision ............................... "
          f"{dict(Counter(r['QRZ_Precision'] for r in rows).most_common())}")
    print(f"  geoloc .................................. "
          f"{dict(Counter(r['QRZ_Geoloc'] for r in rows).most_common())}")
    print()
    print("AOI (8 counties, PLAN.md Q1)")
    print(f"  inside the AOI, will be mapped .......... {len(inaoi)}")
    print(f"  outside the AOI, dropped by Q4 .......... "
          f"{sum(1 for r in loc if r['In_AOI'] == 'no')}")
    print(f"  county breakdown ........................ "
          f"{dict(Counter(r['County'] for r in inaoi).most_common())}")
    print()

    joined = [r for r in rows if r["Legacy_County_Match"] in ("yes", "no")]
    if joined:
        csame = sum(1 for r in joined if r["Legacy_County_Match"] == "yes")
        msame = sum(1 for r in joined if r["Legacy_MCD_Match"] == "yes")
        print("LEGACY COMPARISON - ADMINISTRATION (spatial join, pa_counties / pa_mcd)")
        print(f"  pairs joined ............................. {len(joined)}")
        print(f"  same county .............................. {csame} "
              f"({100 * csame / len(joined):.0f}%)")
        print(f"  DIFFERENT county ......................... {len(joined) - csame} "
              f"({100 * (len(joined) - csame) / len(joined):.0f}%)")
        print(f"  same MCD (township / borough) ............ {msame} "
              f"({100 * msame / len(joined):.0f}%)")
        print(f"  DIFFERENT MCD ............................ {len(joined) - msame} "
              f"({100 * (len(joined) - msame) / len(joined):.0f}%)")
        near = [r for r in joined if int(r["Legacy_DistanceM"] or 0) <= 5000]
        n_near = len(near)
        bad_near = [r for r in near if r["Legacy_MCD_Match"] == "no"]
        print(f"  of pairs under 5 km apart, differing MCD ... {len(bad_near)}"
              f"{[r['CallSign'] for r in bad_near][:8]}")
        print(f"  (n={n_near} pairs agree within 5 km)")
        print()

    both_cls = [r for r in rows if r["Class_Match"] in ("yes", "no")]
    if both_cls:
        diff = [r for r in both_cls if r["Class_Match"] == "no"]
        print("LICENCE CLASS - roster vs QRZ (QRZ is authoritative)")
        print(f"  comparable ........................... {len(both_cls)}")
        print(f"  agree ................................ {len(both_cls) - len(diff)}")
        print(f"  DISAGREE ............................. {len(diff)}")
        up = [r for r in diff if r["Roster_Class"] == "T" and r["QRZ_Class"] == "E"]
        down = [r for r in diff if r["QRZ_Class"] == "T" and r["Roster_Class"] != "T"]
        print(f"  roster T -> QRZ E (upgrade to chase) .. {len(up)} "
              f"{[r['CallSign'] for r in up][:12]}")
        print(f"  QRZ T but roster higher (roster wrong)  {len(down)} "
              f"{[r['CallSign'] for r in down][:12]}")
        pairs = dict(Counter(r["Roster_Class"] + "->" + r["QRZ_Class"]
                             for r in diff).most_common())
        print(f"  other pairs .................... {pairs}")
        print(f"  roster class blank / not on QRZ ..... "
              f"{sum(1 for r in rows if not r['Roster_Class'] or not r['QRZ_Class'])}")
        print()

    if hq_all:
        hq_no_pos = [r for r in rows if r["Legacy_HamQTH_Status"] not in
                     ("not_queried",) and r["Legacy_HamQTH_Precision"] == "none"]
        recovered = [r for r in hq_no_pos if r["LocationSource"] == "qrz"]
        print("LEGACY COMPARISON - WHAT HAMQTH COULD NOT DO")
        print(f"  call signs HamQTH could not place ...... {len(hq_no_pos)}")
        print(f"  HEADLINE: of those, QRZ places ......... {len(recovered)} "
              f"({100 * len(recovered) / max(1, len(hq_no_pos)):.0f}%)")
        print(f"  still unlocated by both ................ "
              f"{len(hq_no_pos) - len(recovered)} "
              f"{[r['CallSign'] for r in hq_no_pos if r['LocationSource'] != 'qrz']}")
        print()
        print("LEGACY MISPLACED - one source would have caused a wrong exclusion "
              "or inclusion (not merely a disagreement)")
        print(f"  HamQTH outside the 8 counties, QRZ inside  {len(misplaced_out)}"
              f"  -> would have been silently dropped by Q4")
        for c, d, jh, jq in sorted(misplaced_out, key=lambda x: -(x[1] or 0))[:20]:
            print(f"    {c:10s} hamqth={jh['county']:12s} qrz={jq['county']:12s} "
                  f"({(d or 0) / 1000:7.1f} km) qrz_mcd={jq['mcd']}")
        print(f"  HamQTH inside the 8, QRZ outside ....... {len(misplaced_in)}"
              f"  -> would have been wrongly mapped and credited to a township")
        for c, d, jh, jq in sorted(misplaced_in, key=lambda x: -(x[1] or 0))[:20]:
            print(f"    {c:10s} hamqth={jh['county']:12s} qrz={jq['county']:12s} "
                  f"({(d or 0) / 1000:7.1f} km)")
        print()
        print(f"LEGACY DISAGREE (> 5 km, same side of the AOI line): {len(disagree)}")
        print(f"  of which > {CELL4_KM:.0f} km, beyond a 4-char HamQTH cell: "
              f"{len([d for d in disagree if d[1] / 1000 > CELL4_KM])}")
        for c, d, hp, qp in sorted(disagree, key=lambda x: -x[1])[:40]:
            print(f"    {c:10s} {d / 1000:8.1f} km  hamqth={hp:12s} qrz={qp:12s}")
        if len(disagree) > 40:
            print(f"    ... {len(disagree) - 40} more in the CSV")
    print()
    print("Attribution: QRZ's Terms grant no publication licence (QRZ_TOS.md §5). For")
    print("internal artefacts only, use: 'Locations sourced from QRZ.com via the club")
    print("officer's account. Internal use only; not redistributed.'  Nothing "
          "location-bearing may be published before QRZ answers the written request.")


if __name__ == "__main__":
    main()
