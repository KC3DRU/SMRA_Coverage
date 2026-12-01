#!/usr/bin/env python3
"""
build_private_master.py — WP-4 addendum: the outreach master for club officers and the EOC.

Writes data/members_private.csv, ONE ROW PER ROSTER ROW (311), git-ignored, never committed,
never published. This is the only place the QRZ street address and the true (unfuzzed)
coordinates live outside the caches.

Design decisions the supervisor set on 2026-11-25:
  * Licence class is shown TWICE, side by side: LicenseClass_roster and LicenseClass_qrz.
    QRZ never silently overwrites the roster; an upgrade is a renewal chase, not a correction.
  * Position precision is carried, never upgraded (exact pin / ZIP centroid / coarse pin).
  * County_join / MCD_join are the polygon results from build_public_dataset.py (polygon wins
    over any county string); County_qrz keeps the QRZ string for the human cross-check.
  * Capability columns exist and are empty. The public file carries the six the club has always
    claimed; this file additionally carries the seven WP-10 questionnaire targets (SCAN_MAP.md
    section 3) that the release rules do not permit in a public file, also empty, so the outreach
    form has somewhere to write on the day the paper comes back.
  * Availability defaults to `unknown` (WP-4d: nobody has ever been asked, so `resident` was a
    default asserting a fact) and is set only by data/availability_overrides.csv, the officer-owned
    record of who is reachable in a Carlisle crisis. Being on the map says nothing about it, and it
    moves no coordinate.
  * Consent columns `EOC_Release` and `PublicMap_Release` are blank, and `On_Map` is not one of
    them: On_Map means the club holds an in-AOI coordinate, never that the member agreed to be
    published.

Reads: Membership20261124.csv, qrz_cache.json, data/boundaries.gpkg (via the public builder).
No network. No HamQTH. Deterministic.

  python3 tools/build_private_master.py            # write data/members_private.csv
  python3 tools/build_private_master.py --report   # also print a short summary
"""

from __future__ import annotations

import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_public_dataset import (AVAIL_DEFAULT, AVAIL_VALUES, CAPABILITIES, CLASS_LONG,  # noqa: E402
                                  OUT_CSV,
                                  PRECISION_PUBLIC, ROSTER_CSV, ROOT, build, is_deceased,
                                  load_inputs, norm_callsign)

OUT_PRIVATE = os.path.join(ROOT, "data", "members_private.csv")

# ---------------------------------------------------------------------------
# A derived comparison flag is a claim that a comparison RAN. WP-4e, after QA 16b.
#
# `ClassDisagrees` used to answer `no` from an `else` that also fired when neither licence class was
# known, so 34 members were written up as "checked, the two sources agree" on rows where one of the
# two sources does not exist. `County_compare` used to answer `yes` - "these county strings may be
# compared" - from the state field alone, including for members who have no county string at all.
# Both are the same error as the 309 `resident` values removed in WP-4d: certainty published where
# nothing was compared. The honest cell is the empty string, which README_DATA.md already defines as
# "not asked / not comparable".
#
# The rule is declared once here and enforced by assert_derived_flags() before the file is written,
# so the next derived column that forgets its inputs stops the build instead of turning up in a QA
# report weeks later.
DERIVED_FLAGS = (
    # column, the inputs the comparison needs, what a value without them would be claiming
    ("ClassDisagrees", ("LicenseClass_roster", "LicenseClass_qrz"),
     "the roster licence class and the callbook licence class were compared and agree"),
    ("County_compare", ("County_qrz", "County_join"),
     "the callbook county and the polygon county were compared and are comparable"),
)
# Two notes on the input lists, because both are places a later reader could "simplify" this back
# into a defect:
#  * County_compare needs BOTH county strings, not just the callbook one. QA 16b declares only
#    County_qrz; requiring the polygon side as well is stricter, and it is the lead's own wording
#    ("inputs not both present"). It blanks 16 further rows whose verdict - 14 of them a non-PA
#    state - is still readable from the `State` column in the same row, so nothing is lost.
#  * `Deceased` and `DuplicateCallSign` were run through the same rule and left alone on purpose:
#    both come from the roster, not the callbook, so an absent QRZ record is not a missing input for
#    them. Writing the dismissal down is the difference between a sweep that ran and one that was
#    quietly narrowed.


def derived(flag, *inputs):
    """The flag when every input carries a value, else "". Pass the already-normalised strings that
    go into the row, so the check and the file can never disagree about what 'present' means."""
    return flag if all((v or "").strip() for v in inputs) else ""


def assert_derived_flags(rows):
    """Refuse to write a file whose derived flags assert comparisons that could not have run."""
    bad = ["%s row %s %s: %s=%r while %s is empty, which asserts %s"
           % (col, r.get("RosterRow"), r.get("CallSign") or "(no call sign)", col, r[col],
              "/".join(i for i in inputs if not (r.get(i) or "").strip()), claim)
           for r in rows for col, inputs, claim in DERIVED_FLAGS
           if (r.get(col) or "").strip()
           and any(not (r.get(i) or "").strip() for i in inputs)]
    if bad:
        sys.exit("FATAL: %d derived flag(s) assert a comparison that could not have run:\n  %s\n"
                 "An empty cell is the honest answer when one side of a comparison is missing. Set "
                 "the column with derived(), or add the genuinely required inputs to DERIVED_FLAGS."
                 % (len(bad), "\n  ".join(bad[:15])))

# WP-4d: the seven capability answers and the two release consents that member_survey/SCAN_MAP.md
# section 3 says have no column today. The names are SCAN_MAP's, spelled exactly, so the paper scan
# sheet, the transcription tool and this file agree the day the questionnaires come back.
#
# Every one of these is written BLANK, because the questionnaire has not gone out. A blank column
# is an honest "never asked"; a filled one would be an invention. They are here so the schema is
# ready, and so that nobody, on the day the paper arrives, files a VHF/UHF handheld under
# "HF Equip" to fill an empty column - the exact failure WP-10 warns about, which would inflate the
# one number an EOC reads.
#
# Private only. They are NOT in data/operators_public.csv: an empty capability column in a file an
# EOC reads would imply we asked, and consent to release anything (EOC_Release, PublicMap_Release)
# is exactly what we do not yet hold.
SURVEY_COLUMNS = ("Handheld", "BaseOrMobile", "SatDigital", "EmCommTraining",
                  "PortableSiteVehicle", "EOCLiaison", "RepeaterHostOK")
# "yes" or empty. EOC_Release = permission to hand the county EOC this row at all.
# PublicMap_Release = the member's own C3 tick. It is NOT On_Map: On_Map has always meant "the club
# holds an in-AOI coordinate", a fact about our data, never a permission from the person.
CONSENT_COLUMNS = ("EOC_Release", "PublicMap_Release")

COLUMNS = [
    "RosterRow",                 # 1-based line in Membership20261124.csv, for audit
    "FirstName", "LastName", "HomeTown", "Email", "Phone",
    "MembershipType", "DuesPaidThru", "DateJoined", "ARRLMember", "VE",
    "CallSign", "CallSign_raw", "Deceased", "DuplicateCallSign",
    "LicenseClass_roster", "LicenseClass_qrz", "ClassDisagrees",
    "QRZ_Status", "Street", "City", "State", "ZIP", "County_qrz", "County_compare",
    "Name_on_QRZ",
    "TrueLat", "TrueLon", "Grid_qrz", "LocationSource", "LocationPrecision",
    "QRZ_ModDate", "QRZ_Geoloc",
    "County_join", "CountyGEOID_join", "MCD_join", "MCDGEOID_join",
    "InAOI", "On_Map", "Availability", "MapLat_fuzz", "MapLon_fuzz",
] + list(CAPABILITIES) + list(SURVEY_COLUMNS) + list(CONSENT_COLUMNS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    roster, qrz = load_inputs()
    b = build()
    avail = b["availability"]

    # Callsigns appearing more than once in the roster (WD3WTF): flag every row so nobody
    # double-chases dues or double-invites.
    seen = {}
    for r in roster:
        cs = norm_callsign(r.get("Call Sign", ""))
        if cs:
            seen[cs] = seen.get(cs, 0) + 1

    rows = []
    for i, r in enumerate(roster, start=1):
        raw = r.get("Call Sign", "")
        cs = norm_callsign(raw)
        rec = qrz.get(cs) or {}
        pub, meta = (b["rows"].get(cs) or ({}, {}))
        roster_cls = (r.get("License Class") or "").strip().upper()[:1]
        qrz_cls = (rec.get("class") or "").strip().upper()[:1]
        # The four values a derived flag is allowed to depend on, resolved once so the flag and the
        # columns it compares are read from the same place (see DERIVED_FLAGS).
        cls_roster = CLASS_LONG.get(roster_cls, roster_cls)
        cls_qrz = CLASS_LONG.get(qrz_cls, qrz_cls)
        county_qrz = (rec.get("county") or "").strip()
        qrz_state = (rec.get("state") or "").strip().upper()
        row = {
            "RosterRow": i,
            "FirstName": (r.get("First Name") or "").strip(),
            "LastName": (r.get("Last Name") or "").strip(),
            "HomeTown": (r.get("Home Town") or "").strip(),
            "Email": (r.get("Email") or "").strip(),
            "Phone": (r.get("Phone") or "").strip(),
            "MembershipType": (r.get("Membership Type") or "").strip(),
            "DuesPaidThru": (r.get("Dues Paid Thru") or "").strip(),
            "DateJoined": (r.get("Date Joined") or "").strip(),
            "ARRLMember": (r.get("ARRL Member") or "").strip(),
            "VE": (r.get("VE") or "").strip(),
            "CallSign": cs,
            "CallSign_raw": (raw or "").strip(),
            "Deceased": "yes" if is_deceased(raw) else "no",
            "DuplicateCallSign": "yes" if cs and seen.get(cs, 0) > 1 else "no",
            "LicenseClass_roster": cls_roster,
            "LicenseClass_qrz": cls_qrz,
            # WP-4e: blank unless BOTH classes are known. `no` used to mean either "they agree" or
            # "nobody knows"; now `no` means only "they agree" and an unknown is visibly unknown.
            "ClassDisagrees": derived(
                "yes" if (roster_cls and qrz_cls and roster_cls != qrz_cls) else "no",
                cls_roster, cls_qrz),
            "QRZ_Status": rec.get("status") or ("absent" if not cs else "not looked up"),
            "Street": (rec.get("addr1") or "").strip(),
            "City": (rec.get("city") or "").strip(),
            "State": (rec.get("state") or "").strip(),
            "ZIP": (rec.get("zip") or "").strip(),
            "County_qrz": county_qrz,
            # County names are only comparable inside one state: 'Cumberland' is a Pennsylvania
            # county and a Maryland one, and 'York', 'Franklin', 'Wayne', 'Bedford' and about 25
            # more recur across states. This column says whether the two county strings may be
            # compared at all, so the disagreement count can never be inflated - or silenced - by
            # a name that means a different place 200 km away.
            # WP-4e: and it says nothing at all unless there are two counties to compare. On the 48
            # rows where either side is absent it is blank, so `yes` now guarantees a real pair.
            "County_compare": derived(
                "yes" if qrz_state in ("", "PA") else "no_" + (qrz_state or "blank"),
                county_qrz, pub.get("County", "")),
            "Name_on_QRZ": (rec.get("attn") or "").strip(),
            "TrueLat": rec.get("lat") if rec.get("lat") is not None else "",
            "TrueLon": rec.get("lon") if rec.get("lon") is not None else "",
            "Grid_qrz": (rec.get("grid") or "").strip(),
            "LocationSource": "qrz" if rec else "",
            "LocationPrecision": PRECISION_PUBLIC.get(rec.get("precision") or "", ""),
            "QRZ_ModDate": (rec.get("moddate") or "").strip(),
            "QRZ_Geoloc": (rec.get("geoloc") or "").strip(),
            "County_join": pub.get("County", ""),
            "CountyGEOID_join": pub.get("CountyGEOID", ""),
            "MCD_join": pub.get("MCD", ""),
            "MCDGEOID_join": pub.get("MCDGEOID", ""),
            "InAOI": pub.get("InAOI", ""),
            # On_Map = "the club holds a residence coordinate inside the eight counties". It has
            # never been gated by a member's consent tick, and it says nothing about the person
            # being available, willing, or reachable. See PublicMap_Release below.
            "On_Map": pub.get("On_Map", ""),
            # WP-4d: defaults to "unknown", which is the truth - nobody has been asked. Only an
            # officer ruling in data/availability_overrides.csv puts anything else here, and this
            # file is where officers read those rulings; to make one permanent, copy it into the
            # overrides file so it survives a rebuild.
            "Availability": avail.get(cs, AVAIL_DEFAULT),
            "MapLat_fuzz": pub.get("FuzzLat", ""),
            "MapLon_fuzz": pub.get("FuzzLon", ""),
            **{c: "" for c in CAPABILITIES},
            # Capability answers and consents: blank by construction, derived from nothing.
            **{c: "" for c in SURVEY_COLUMNS + CONSENT_COLUMNS},
        }
        # Checked as built, not after the fact: a violation names the roster line that caused it.
        assert_derived_flags([row])
        rows.append(row)

    # Redundant with the per-row check on purpose: a later fix-up pass over `rows` would otherwise
    # be able to re-attach a flag nobody validated. This is the last gate before the file exists.
    assert_derived_flags(rows)

    with open(OUT_PRIVATE, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    if args.report:
        n = len(rows)
        print("=== WP-4 private master (data/members_private.csv, GIT-IGNORED) ===")
        print(f"rows={n} (must equal roster rows 311)")
        print(f"with_call_sign={sum(1 for x in rows if x['CallSign'])}")
        print(f"deceased={sum(1 for x in rows if x['Deceased'] == 'yes')}")
        print(f"duplicate_call_sign_rows={sum(1 for x in rows if x['DuplicateCallSign'] == 'yes')}")
        print(f"qrz_status_ok={sum(1 for x in rows if x['QRZ_Status'] == 'ok')}")
        print(f"street_present={sum(1 for x in rows if x['Street'])}")
        print(f"class_disagreements={sum(1 for x in rows if x['ClassDisagrees'] == 'yes')} "
              f"(shown side by side, roster never overwritten)")
        b_cls = [x for x in rows if not x["ClassDisagrees"]]
        print(f"class_flag_blank_not_comparable={len(b_cls)} "
              f"(roster class absent on {sum(1 for x in b_cls if not x['LicenseClass_roster'])}, "
              f"callbook class absent on {sum(1 for x in b_cls if not x['LicenseClass_qrz'])}) - "
              f"WP-4e: `no` now means the two sources agree, never that nobody knows")
        print(f"county_join_present={sum(1 for x in rows if x['County_join'])}")
        cmp_ok = [x for x in rows if x["County_qrz"] and x["County_join"]
                  and x["County_compare"] == "yes"]
        cmp_no = [x for x in rows if x["County_qrz"] and x["County_join"]
                  and x["County_compare"] != "yes"]
        print(f"county_string_disagreements={sum(1 for x in cmp_ok if x['County_qrz'].lower() != x['County_join'].lower())} "
              f"(only rows whose callbook state is PA; {len(cmp_no)} rows not comparable because "
              f"the callbook state is elsewhere: "
              f"{', '.join(sorted(x['CallSign'] + '/' + x['County_compare'][3:] for x in cmp_no)) or 'none'})")
        b_cc = [x for x in rows if not x["County_compare"]]
        print(f"county_flag_blank_not_comparable={len(b_cc)} "
              f"(no callbook county on {sum(1 for x in b_cc if not x['County_qrz'])}, no polygon "
              f"county on {sum(1 for x in b_cc if not x['County_join'])}) - WP-4e: `yes` now "
              f"guarantees two counties were actually put side by side")
        print(f"mcd_join_present={sum(1 for x in rows if x['MCD_join'])}")
        print(f"on_map_yes={sum(1 for x in rows if x['On_Map'] == 'yes')}")
        print(f"availability: default for an unanswered member = {AVAIL_DEFAULT!r} "
              f"(WP-10: member-answered availability values on file = 0)")
        for v in AVAIL_VALUES:
            print(f"availability {v:26}={sum(1 for x in rows if x['Availability'] == v)}")
        print(f"survey columns added blank (questionnaire not yet issued): {len(SURVEY_COLUMNS)}"
              f" -> {', '.join(SURVEY_COLUMNS)}")
        for c in CONSENT_COLUMNS:
            print(f"consent {c:18}='yes' on {sum(1 for x in rows if x[c] == 'yes')} rows "
                  f"(blank = never asked; On_Map does NOT imply {c})")
        for prec in ("exact pin", "ZIP centroid", "coarse pin"):
            print(f"precision '{prec}'={sum(1 for x in rows if x['LocationPrecision'] == prec)}")
        print(f"public file rows for comparison={sum(1 for _ in open(OUT_CSV)) - 1}")


if __name__ == "__main__":
    main()
