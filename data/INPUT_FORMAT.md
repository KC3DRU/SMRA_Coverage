# Input formats — building your own version

Everything the build reads, what each field has to look like, and what happens when it doesn't.
The two private inputs are git-ignored and are not in this repository; the rest of what you need
(boundaries, QGIS project, styling, print pipeline) is committed.

## 1. Membership roster — `Membership20261124.csv`, repository root

The filename is the `ROSTER_CSV` constant near the top of `tools/build_public_dataset.py`; rename your
file to match or edit the constant. UTF-8 with or without BOM, comma-delimited, one header row.

| Header (exact) | Required | What the build accepts |
|---|---|---|
| `Call Sign` | yes | Plain call sign in any case (`kc3rbw`). An ARRL mail-forwarding address (`CALLSIGN@arrl.net`) is reduced to the part before the `@`. A deceased marker (`W3SMF - SK`) drops the row — the match is word-boundary based, so a call sign that merely contains those letters, `KG3SKY`, is not affected. Anything that is not `A-Z0-9/` is stripped. A row whose call sign normalises to empty is skipped. A repeat call sign is skipped, first row wins. |
| `First Name` | recommended | Published verbatim. Nothing else from the roster is published: no surname, no address, no phone, no email. |
| `License Class` | optional | Only the first letter matters: `T` Technician, `G` General, `E`/`A` Amateur Extra. If the callbook has a class and it disagrees, the callbook wins and the disagreement is printed in the build report. |

Everything else in the roster is ignored by the public build. The six capability columns
(`HF Equip`, `DMR Radio`, `WinLink`, `NVIS Antenna`, `GO Kit`, `Portable Power`) are written out blank
because the club has never collected them; the columns exist so a future survey has somewhere to land.
If you have your own capability data, that is where it goes.

## 2. Callbook cache — `qrz_cache.json`, repository root

A JSON object keyed by upper-case call sign. `tools/qrz_lookup.py` builds and refreshes it; read
[`../gis/QRZ_TOS.md`](../gis/QRZ_TOS.md) before you point it at the callbook, and note that the cache
holds members' addresses, so it must stay out of version control (it is git-ignored).

Keys the public build actually reads:

| Key | Used for |
|---|---|
| `lat`, `lon` | The true position. Missing, zero, or the HamQTH "United States" placeholder (`40.72, -74.06` ±0.01) means no position, and the member is listed but not mapped. |
| `precision` | One of `exact_pin`, `grid6`, `grid4`, `zip_centroid`, `coarse_pin`. Published as a plain-English legend value. `zip_centroid` and `coarse_pin` are treated as soft: good enough for the county, not trusted for township assignment. |
| `class` | License class, preferred over the roster's |
| `county`, `state` | Cross-checked against the polygon the point actually falls in. Disagreements go in the report; the polygon wins. |
| `status` | Whether the lookup succeeded, failed, or found no record. `absent` is treated as no position. |
| `fname`, `city`, `zip`, `grid`, `geoloc`, `moddate`, `looked_up` | Carried for QA and the private master. `addr1`, `attn` and friends are address data: they never leave the machine, and the privacy guard searches for them if you commit them. |

One project-specific guard to know about: the build refuses to run when the cache holds fewer than 279
records, because a partial callbook run silently produces a map with holes in it. Change that constant
for your own roster size, or better, change the check to compare against your roster row count.

## 3. Availability overrides — `data/availability_overrides.csv`

Optional. Columns `CallSign`, `Availability`, `DecidedBy`, `DecidedOn`, `Note`. Allowed values:
`resident`, `dual_residence`, `unavailable_assumed`, `not_resident_self_reported`, `unknown`. Anyone
not listed is `unknown`, which is the honest default because nobody has been asked. An unknown value
or a ruling with no `DecidedBy` stops the build. As published here this file has its header and no
rows: a call sign paired with a personal circumstance is identifying data, so the rows stay private
even though the mechanism is public.

## 4. Boundaries

`data/boundaries.gpkg` and `data/pa_municipalities.gpkg` are committed, so you can build and render
without downloading anything. To rebuild them from source, `gis/PROVENANCE.md` has the URLs, the
per-file SHA-256, the commands, and the two build scripts in full.

## 5. Trying it end to end

```bash
git clone <this repository> && cd smra_coverage
git config core.hooksPath .githooks                 # install the privacy gates
# put your roster CSV and callbook cache in the repository root (both git-ignored)

python3 tools/privacy_guard.py                      # must report 0 leaks
python3 tools/build_public_dataset.py --report      # operators_public.csv/.geojson, mcd counts
python3 tools/build_municipality_summary.py --report
python3 tools/boundaries_checksum.py                # polygons match what this map was audited against
python3 tools/qa_map.py                             # map, project and print assertions
```

Then open `data/smra_coverage.qgz` in QGIS 3.44+. The operator layer reads
`data/operators_public.csv`, which is deliberately not published, so that one layer stays empty until
the build has run on your machine. Everything else — counties, township shading, labels — opens
immediately.
