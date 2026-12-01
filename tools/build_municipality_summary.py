#!/usr/bin/env python3
"""
build_municipality_summary.py — WP-4c: regenerate `data/municipality_summary_public.csv`.

The table the EOC reads when they ask "who do we have in South Middleton?". Counts only: no call
signs, no coordinates, so it is publishable in the same places the operator layer is not.

Why this script exists: the file had no committed producer, and the version that got committed
counted a member whose roster home town is `Hanover, NH` as an unlocated member of **Hanover
borough, York County, Pennsylvania**. A New Hampshire place name had been matched into a
Pennsylvania municipality because the matcher looked at the town and threw the state away. Fixed
in code here, not by hand in the spreadsheet.

The two rules that file must never break

1. **STATE, not just town.** A home town carrying a state suffix is only eligible for a PA
   municipality when that suffix is PA. `Hanover, NH` and `Venice, FL` name places in other
   states; they are excluded and listed in the report. A home town with no suffix (the common
   case) is not evidence of anything except a name, so it is only used when the name is
   unambiguous. If the member's callbook record says they live outside PA, the town string is
   not used either.
2. **Only unambiguous names.** The normalised home town must name exactly one municipality in
   the eight counties. `York, PA` matches both York city and York township, so it is refused,
   twice, rather than coin-flipped. A name that matches nothing (`Hershey, PA` is unincorporated,
   `Kempton, PA` is in Berks) is refused too. Refusals are listed, never guessed.

`Unlocated_members_in_town` counts only members with **no usable coordinates**. Everybody else is
placed by the polygon their residence coordinate falls in, via `data/operators_public.csv`, which
is itself the output of `tools/build_public_dataset.py`. Coordinates decide; text fields are for
chasing.

Reads:  data/operators_public.csv, Membership20261124.csv, data/boundaries.gpkg (read-only)
Writes: data/municipality_summary_public.csv
No network, no HamQTH, deterministic.

  python3 tools/build_municipality_summary.py            # write the table
  python3 tools/build_municipality_summary.py --report   # and print the assignment audit
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sqlite3
import sys
from collections import Counter, OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gpkg_readonly                                # noqa: E402  WP-9: read-only guard
from build_public_dataset import (AOI_COUNTIES, GPKG, OUT_CSV, ROSTER_CSV, ROOT,  # noqa: E402
                                  is_deceased, load_inputs, norm_callsign, usable_position)

OUT = os.path.join(ROOT, "data", "municipality_summary_public.csv")
COLUMNS = ["GEOID", "Municipality", "County", "Operators_exact_pin",
           "Operators_low_precision", "Operators_total", "Unlocated_members_in_town"]
LOW_PRECISION = {"ZIP centroid", "coarse pin"}


def aoi_municipalities():
    """[(GEOID, NAME, CO_FIPS)] for all 308 AOI municipalities, ordered county then name."""
    # read-only: this is a reader of the source of truth, not a writer (WP-9)
    gpkg_readonly.ensure_read_only(GPKG, why="municipality summary reads it", quiet=True)
    conn = gpkg_readonly.sqlite_read_only(GPKG)
    ph = ",".join("?" * len(AOI_COUNTIES))
    rows = conn.execute(
        f"SELECT GEOID, NAME, CO_FIPS FROM pa_mcd WHERE CO_FIPS IN ({ph}) "
        f"ORDER BY GEOID", list(AOI_COUNTIES)).fetchall()
    conn.close()
    return rows


def norm_name(s):
    """Normalise a place name for matching only: fold case and punctuation, collapse spaces."""
    s = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def split_town_state(raw):
    """'Hanover, NH' -> ('hanover', 'NH'); 'Mechanicsburg' -> ('mechanicsburg', '').

    Only a two-letter state suffix is stripped. Anything else stays part of the name, because
    'Washington, D.C.' or 'Washington, Oh' must not silently become 'washington'.
    """
    s = (raw or "").strip()
    m = re.match(r"^(.*?)[,\s]+([A-Za-z]{2})\.?$", s)
    if m and m.group(2).upper() not in ("ST",):
        return norm_name(m.group(1)), m.group(2).upper()
    return norm_name(s), ""


def unlocated_members(roster, qrz):
    """Roster rows with no usable coordinates -> [(cs, home_town, qrz_state, marked_deceased)].

    These are exactly the members the municipality table may reach by home town. Anyone with a
    position is counted where the polygon says, never where an old text field says.

    A row whose call sign carries ` - SK` (a death reported to the club) is RETURNED AND FLAGGED
    BUT NEVER COUNTED. `Unlocated_members_in_town` is a work list: it answers "who can we still
    reach to fix this row", and a member the roster marks deceased cannot be reached. The club's
    own reconciliation (qa_map check 6) already treats deceased as its own bucket beside
    unlocated, so counting one here would put the same person in two buckets and would publish a
    dead member as a reachable volunteer. WP-8's accepted table counted it; that is the defect
    this excludes, and the report names the row it drops so the decision is reversible in the
    open rather than buried in a total.
    """
    out, seen = [], set()
    for r in roster:
        raw_cs = r.get("Call Sign", "")
        cs = norm_callsign(raw_cs)
        if cs and cs in seen:
            continue                      # WD3WTF appears twice; count the operator once
        if cs:
            seen.add(cs)
        rec = qrz.get(cs) if cs else None
        if usable_position(rec) is not None:
            continue
        out.append((cs, (r.get("Home Town") or "").strip(),
                    ((rec or {}).get("state") or "").strip().upper(), is_deceased(raw_cs)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    munis = aoi_municipalities()
    names0 = {g: n for g, n, _ in munis}
    by_name = {}
    for geoid, name, co in munis:
        by_name.setdefault(norm_name(name), []).append(geoid)

    # operators by municipality, from the published fuzzed points (the same layer the map draws,
    # so the table and the map can never disagree).
    exact, low = Counter(), Counter()
    plotted = unattributed = 0
    with open(OUT_CSV, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["On_Map"].strip() != "yes":
                continue
            plotted += 1
            g = row["MCDGEOID"].strip()
            if not g:
                unattributed += 1          # on a township line: county level only
                continue
            (low if row["LocationPrecision"].strip() in LOW_PRECISION else exact)[g] += 1

    roster, qrz = load_inputs()
    no_position = unlocated_members(roster, qrz)
    assigned, refused, skipped_dead = Counter(), [], []
    for cs, town_raw, qrz_state, dead in no_position:
        town, state = split_town_state(town_raw)
        if not town:
            refused.append((cs, town_raw, "home town field is blank"))
            continue
        if state and state != "PA":
            refused.append((cs, town_raw, f"home town names a place in {state}, not Pennsylvania"))
            continue
        if not state and qrz_state and qrz_state != "PA":
            refused.append((cs, town_raw,
                            f"no state on the home town but the callbook has {qrz_state}"))
            continue
        hits = by_name.get(town, [])
        if len(hits) == 1:
            if dead:
                skipped_dead.append((names0[hits[0]], cs or "(no call sign)"))
                continue
            assigned[hits[0]] += 1
        elif len(hits) > 1:
            refused.append((cs, town_raw,
                            f"names {len(hits)} AOI municipalities ({', '.join(sorted(hits))})"))
        else:
            refused.append((cs, town_raw, "no AOI municipality of that name"))

    rows = []
    for geoid, name, co in munis:
        e, l, u = exact.get(geoid, 0), low.get(geoid, 0), assigned.get(geoid, 0)
        rows.append([geoid, name, AOI_COUNTIES[co], e, l, e + l, u])

    # CRLF, not LF: this file was accepted in CRLF and the point of this script is that
    # regenerating it changes nothing. Content, not cosmetics, should show up in review.
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\r\n")
        w.writerow(COLUMNS)
        w.writerows(rows)

    if args.report:
        tot = sum(r[5] for r in rows)
        print("=== WP-4c municipality summary ===")
        print(f"municipalities={len(rows)} (expected 308)")
        print(f"operators placed={tot} exact_pin={sum(exact.values())} low_precision={sum(low.values())}")
        print(f"plotted in the AOI={plotted}; of those attributed to no municipality "
              f"(on a township line, county level only)={unattributed}")
        print(f"  -> municipality totals can be below the county totals by {unattributed}; "
              f"explained in data/README_DATA.md, not a lost member")
        print(f"municipalities with at least one operator={sum(1 for r in rows if r[5])}")
        print(f"unlocated members assigned by home town={sum(assigned.values())}")
        names = {g: n for g, n, _ in munis}
        for g, n in sorted(assigned.items(), key=lambda kv: (-kv[1], names[kv[0]])):
            print(f"    {names[g]:16} {n}")
        if skipped_dead:
            print(f"  deceased rows (- SK) that name an AOI home town, EXCLUDED from the tally: "
                  f"{len(skipped_dead)} -> "
                  f"{', '.join(f'{t} ({c})' for t, c in sorted(skipped_dead))}")
            print("  they would have added "
                  f"{', '.join(f'{t} +1' for t, _ in sorted(skipped_dead))}; the column is a "
                  "work list of members who can still be contacted, and check 6 already counts "
                  "the deceased in their own bucket")
        print(f"home towns REFUSED (never guessed): {len(refused)}")
        for cs, town_raw, why in sorted(refused, key=lambda x: (x[1].lower(), x[0])):
            print(f"    {(town_raw or '(blank)'):22} {cs or '(no call sign)':9} {why}")
        print(f"roster rows with no usable coordinates={len(no_position)}"
              f" (of which deceased and therefore not tallied={sum(1 for r in no_position if r[3])})")


if __name__ == "__main__":
    main()
