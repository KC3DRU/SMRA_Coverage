#!/usr/bin/env python3
"""Which townships have members but print no number?

The counts layer is `PreventOverlap`, so a number that collides with its own township
name is dropped rather than moved (rule 5 of briefs/COUNT_LABELS.md: the count
disappears before the name does). That is a deliberate loss, but it is a loss, and on a
sheet the EOC reads aloud someone has to know which member-bearing townships are silent.

Reads the sidecar the print path writes (print/preview/page_labels.json) - the record of
what actually got a rect on paper - and the OpCount of every township from the shipped
project. Prints, per county page, the townships with OpCount >= 1 and no count rect.

Run after wp5_print.py --pdf. Exit code 1 if the sidecar is missing or older than the
PDF, because a stale sidecar would silently report last week's silences.
"""
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gis"))
sys.path.insert(0, os.path.join(ROOT, "tools"))


def main():
    # QgsApplication first: wp5_print reads the project at import-adjacent scope and importing
    # it before the application object exists segfaults at the provider open, not at the line
    # that caused it.
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    app.initQgis()
    import wp5_print as P

    if not os.path.exists(P.LABELS_JSON):
        print("NO SIDECAR at %s - run wp5_print.py --pdf first" % P.LABELS_JSON)
        return 1
    if os.path.getmtime(P.LABELS_JSON) + 1 < os.path.getmtime(P.OUT_PDF):
        print("STALE SIDECAR: %s is older than %s" % (P.LABELS_JSON, P.OUT_PDF))
        return 1

    counts_by_mcd = {}
    with open(os.path.join(ROOT, "data", "mcd_operator_counts.csv")) as fh:
        for row in csv.DictReader(fh):
            counts_by_mcd[row["MCDGEOID"]] = int(row["OpCount"] or 0)

    from qgis.core import QgsProject
    proj = QgsProject()
    proj.read(P.PROJECT)
    lay = P.get(proj, P.COUNTS_LAYER)

    side = P.sidecar_records(P.LABELS_JSON)   # header-aware, see wp5_print.sidecar_records
    total_members = silent = 0
    rows = []
    for spec in P.specs_iter():
        county = spec.get("cut")
        if not county:
            continue
        rec = side.get(str(spec["no"])) or side.get(spec["no"]) or {}
        placed = {l["fid"] for l in rec.get("labels", []) if l["layer"] == "count"}
        miss = []
        for f in lay.getFeatures():
            if str(f["CO_NAME"]) != county:
                continue
            n = counts_by_mcd.get(str(f["GEOID"]))
            if not n:
                continue
            total_members += 1
            if f.id() not in placed:
                silent += 1
                miss.append("%s (%d)" % (f["pd_LABEL"], n))
        rows.append((county, len(placed), sorted(miss)))

    print("townships with >=1 member: %d   printed: %d   silent: %d\n"
          % (total_members, total_members - silent, silent))
    for county, npl, miss in rows:
        print("  %-11s %2d numbers printed, %d silent" % (county, npl, len(miss)))
        if miss:
            print("      " + "; ".join(miss))
    print("\nSilent means the number lost a collision to its own township name and was")
    print("dropped, per rule 5. It does NOT mean the township has no members.")
    # Hard exit, not return: returning unwinds the QgsProject and its two read-only GeoPackage
    # providers, which segfaults on this machine after the work is finished and the answer is
    # already on stdout - a 139 with a correct report is worse than a 0, because the next person
    # re-runs it and trusts nothing.
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
