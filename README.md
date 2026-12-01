# SMRA Coverage Map

**Amateur radio operator coverage across eight counties in south-central Pennsylvania: Adams,
Cumberland, Dauphin, Franklin, Juniata, Lancaster, Perry, York.**

A working coverage map: datasets, boundary files, a QGIS project, a print pipeline, and the checks
that catch mistakes in any of them.

Built by **Rick Stoner (KC3DRU)**, a member of the South Mountain Radio Amateurs, from the club's
membership roster. It is a personal project and an experiment, not a club publication.

## Why it exists

In Pennsylvania an emergency is handled first by the local municipality. The coordinator calls
neighboring townships under a mutual aid agreement, and asks the county only when that runs out. The
question behind this map is narrow: **how many townships have an amateur radio operator living in
them?**

For an emergency management coordinator that is a list of potential resources already in the
community. Club members do not self-deploy — they are available to be called on by the incident
manager when auxiliary communications are needed. The map's only job is to show, before an incident,
that somebody is in the boundary to call. A county EOC gets the same picture across all eight
counties at once.

**The map deliberately does not show where any operator lives.** Every published position is
intentionally obscured by up to 400 m and every name is reduced to a first name. A coordinator can
see that a township has operators; they cannot find a house. The next step after deciding auxiliary
communications are needed is the roster and a phone call, not a coordinate.

Two limits matter more than anything about the styling:

- **One club's roster is a small slice.** This counts the members of a single club based in Cumberland
  County. Other clubs and unaffiliated operators work the same area, so the real pool available to a
  municipality or EOC is larger than anything printed here.
- **These are residential positions, and operators move.** On the afternoon of an incident the operator
  who can help may be one whose dot is an hour away, or one who isn't on the map at all. A township
  with no dot is not a township with no hams in it.

## This project was written by an AI agent

Every line of code, documentation, and testing in this repository was written by an AI coding agent:
**Pi.dev** running **Qwen3.8-Flash-Next**, over roughly a week of sessions. Rick has been a software
developer for more than 40 years and works today as a data scientist and the geospatial lead for his
office, with many hand-built QGIS projects behind him. The point of this one was to see how far an
open-source LLM would get building a real map from real data under real constraints, for someone who
can tell when it is wrong.

Which is the right way to use the result: verify it rather than take it on faith.

- Run the checks instead of trusting a review. Every number quoted in these documents can be
  regenerated with a command on the same page.
- A green check means the tree matches a defined set of rules. Each gate says out loud what it does
  not prove. Read that part first.
- **Have your own clanker check it before you run it.** Point an agent at what matters: what
  `tools/build_public_dataset.py` reads and writes, whether the fuzz in `tools/privacy_guard.py`
  really limits re-identification the way the documentation claims, whether any code path talks to a
  network, and whether a QA gate can pass while being wrong. Tell your agent the author is an AI too,
  and that agreeing with the comments is not evidence. Open an issue if the review turns up something
  real.

**Permissions.** No license is granted. The code is offered as-is with no warranty. The datasets come
from club membership records and are not Rick's to license, so please don't republish them.

| | |
|---|---|
| Operators on the roster with a live call sign | **279** |
| Operators drawn on the map | **250** |
| Municipalities counted (zeros included) | **308** |
| Municipalities with at least one member living in them | **81 of 308 — 26.3 %** |
| Counties in the area of interest | 8 |
| Boundary vintage | U.S. Census TIGER/Line 2024 |
| Printed sheet | 9 pages, letter landscape, 300 dpi |

The 29 live call signs that don't appear on the map are missing for ordinary reasons: 12 have a home
position outside the eight counties (Bucks, Butler, Carbon, Clearfield, Jefferson, Lebanon, Luzerne,
Mifflin, Monroe) and 17 have no usable position on file, either no address in the roster or an address
that wouldn't geocode. When the roster gets a workable address, the point shows up on the next build.

```bash
python3 -c "import csv,collections; r=list(csv.DictReader(open('data/operators_public.csv'))); \
print(collections.Counter('no usable position on file' if not x['County'] \
      else 'position outside the eight counties' for x in r if x['On_Map']=='no'))"
```

The 227 municipalities with a count of zero are a different fact: nobody from this club lives there,
which probably says more about where one club recruits than about those townships.

## Trying it yourself

```bash
git clone <this repository> && cd smra_coverage
git config core.hooksPath .githooks            # install the privacy gates
# put your own membership CSV and callbook cache in the repository root (both git-ignored)

python3 tools/privacy_guard.py                 # must report 0 leaks
python3 tools/build_public_dataset.py --report # builds the operator layer
python3 tools/build_municipality_summary.py --report
python3 tools/boundaries_checksum.py && python3 tools/qa_map.py
```

Then open `data/smra_coverage.qgz` in QGIS 3.44+, GDAL 3.8+, Python 3.12. Requirements, the expected
columns of that membership CSV, and the callbook cache format are documented in
**[`data/INPUT_FORMAT.md`](data/INPUT_FORMAT.md)**. The build is deterministic and needs no network
access; the map's basemaps do.

The operator layer reads `data/operators_public.csv`, which is deliberately not published, so that one
layer stays empty until the build has run on your machine. Counties, township shading, and labels open
immediately.

## Where to look next

| I want to… | Go to |
|---|---|
| Read the map | **[`gis/USAGE.md`](gis/USAGE.md)** |
| Understand a column or a rule | **[`data/README_DATA.md`](data/README_DATA.md)** |
| Supply my own roster and callbook data | **[`data/INPUT_FORMAT.md`](data/INPUT_FORMAT.md)** |
| Reprint the sheet | [`gis/wp5_print.py`](gis/wp5_print.py) — `--check`, `--pdf`, `--verify-pdf` |
| Check that nothing personal leaked | `python3 tools/privacy_guard.py --history` |
| Trace where a boundary came from | **[`gis/PROVENANCE.md`](gis/PROVENANCE.md)** |

## What is in this repository

```
data/       published datasets, boundary GeoPackages, QGIS projects, data documentation
tools/      dataset build, privacy guard, callbook lookup, QA harness
gis/        QGIS project construction, layer styling, print pipeline, size and count gates
print/      the printed deliverable
.githooks/  the commit and push gates
```

Everything tracked here went through the privacy gate before publication. Working notes are not
included — no task briefs, status reports, project log, or QA screenshots — and neither are the private
inputs (roster, callbook cache) or the operator point files, which are git-ignored and rebuilt locally.
Some comments and documents still cite internal notes by name or commit hash; read those as pointers to
material that isn't published. Every tool and command here runs as it stands.

## Reading the map

`data/smra_coverage.qgz` opens with everything wired up: a desaturated basemap, operator points at one
size, and a grouped, numbered layer tree so the person at the screen picks a view instead of assembling
one. Township shading uses a manual break rather than quantiles — 73.7 % of the counted municipalities
have no resident operator on this roster, and quantiles on that distribution produce a one-color map.

Before the map is used to make a decision:

- **A dot is an obscured residential position.** Not an address, not availability, not a statement
  about anyone's equipment.
- **The `Availability` column is almost entirely `unknown`, because nobody has been asked.** A blank is
  not a "no", and `unknown` does not mean unavailable.
- **This is the wrong file for building a call-out list.** The contact master is private and not in
  this repository, and the right next step after a name is a phone call.

## The privacy model

| | |
|---|---|
| Position published | Deterministic fuzz: seed = call sign, offset up to 400 m, kept inside the municipality the true point fell in, rounded to 4 decimals |
| Name published | First name only |
| Never committed | Surnames, street addresses, telephone numbers, true coordinates, grid squares, email |
| Not published at all | The operator point file itself — `operators_public.csv` and `.geojson` are git-ignored and rebuilt locally |
| Consent | A `PublicMap_Release` field exists and is **empty for every member**: nobody has been asked. What protects the member is reduction — obscured position, first name only, no contact data |
| Enforcement | `.githooks/pre-commit` blocks a commit that carries a member value |

`On_Map` means *a position is on file*. It has never been gated by a member's answer, and the
documentation is careful never to let it read like one.

## Quality gates

```bash
python3 tools/privacy_guard.py            # scan every tracked file and container
python3 tools/privacy_guard.py --selftest # prove the guard can still fail
python3 tools/privacy_guard.py --history  # scan every commit, not just the tree
python3 tools/boundaries_checksum.py      # polygons match what this map was audited against
python3 tools/qa_map.py                   # map, project and print assertions
```

The guard exits **0** clean, **1** on a hit, and **2** when it couldn't read its own inputs — which is
a failure, not a pass. It looks inside containers rather than only reading text: GeoPackages, QGIS
projects, zip archives, and PDFs whose text is drawn as curves, which it rasterizes and runs through
OCR. It scans its own source too, so the tool that owns the rules is subject to them.

A boundary change moves people between municipality counts, so `data/boundaries.gpkg` is opened
read-only everywhere and `tools/boundaries_checksum.py` hashes feature content instead of file bytes.
QGIS rewriting metadata can't hide a polygon edit inside a changed hash.

Boundaries come from `data/boundaries.gpkg` (EPSG:4269): `pa_counties` (67), `pa_mcd` (2,573 county
subdivisions), `pa_zcta` (1,726), plus PennDOT/PASDA municipals in `data/pa_municipalities.gpkg` used
as a second opinion in QA. URLs, hashes, and the build scripts are in
[`gis/PROVENANCE.md`](gis/PROVENANCE.md). Attribution for any derived map:

> Boundaries: U.S. Census Bureau, TIGER/Line Round 2 (2024 vintage)

## Printing

`print/SMRA_membership_maps_2026.pdf` — one overview page plus one page per county, each with that
county's municipality labels and a members-by-township table under the map.

```bash
QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --pdf          # the merged sheet
QT_QPA_PLATFORM=offscreen python3 -u gis/wp5_print.py --verify-pdf print/SMRA_membership_maps_2026.pdf
```

`--verify-pdf` measures the rendered pages instead of assuming that because the code ran the output is
right: ink coverage, margins, whether shading painted, whether labels collide, and whether a page's
township table agrees with the counts that page colors.

## Working on it

Both hooks can be skipped with `--no-verify`, and both tell you what that costs: a value in a commit is
in the object database and in every clone made afterwards, and deleting the file later doesn't take it
back out. Two habits keep the repository clean: stage only what you changed (`git add <path>`, never
`git add -A`), and use invented examples rather than real records in documentation — examples are more
convincing when they're real, which is exactly why the standard here is invented and marked as such.

If a listing is wrong — wrong municipality, a member who moved, a call sign that shouldn't be on the
map — the fix belongs in the roster, not in the map. See the "If something looks wrong" table in
[`gis/USAGE.md`](gis/USAGE.md). Rebuilding won't fix a bad row.

---

*Built by Rick Stoner (KC3DRU) with [Pi.dev](https://pi.dev) and Qwen3.8-Flash-Next. Not an official
South Mountain Radio Amateurs artifact. Verify before you run it.*
