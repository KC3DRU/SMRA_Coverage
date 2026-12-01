# SMRA operator map — data dictionary

Everything in this folder that is committed is safe to publish. Nothing in it contains a street
address, an email, a phone number, a grid square, a ZIP code, a surname, or an exact (unfuzzed)
position. True positions live only in `members_private.csv`, which is git-ignored and never leaves
this machine.

Rebuild everything with `python3 tools/build_public_dataset.py --report`, then
`python3 tools/build_municipality_summary.py --report`. No network, no package installs,
byte-identical output on repeat runs.

---

## The three rules every file here obeys

**1. A point is a residence, not an offer to help.**
`On_Map=yes` means one thing and one thing only: the roster holds a residence coordinate for this
member that falls inside one of the eight counties.
That is a fact about **our data**, not a permission from the member — see *Never asked* below. It
does **not** mean the member is available, able to respond, has equipment, has a digital radio, can
power a site, consents to being published, or has been contacted. Availability is a separate column,
`Availability`, and it never moves a point. Since WP-4d that column reads `unknown` for every
member except two, because **no member has ever been asked**; the two exceptions are the maintainer's
own rulings, recorded in `availability_overrides.csv`, whose rows are not published here (see that
section). Neither is a statement about the other members. A few
members are drawn in a county whose name disagrees with what they typed into the roster. The rulings
themselves are in that file, not here, and this documentation deliberately repeats none of their
details. Anyone reading this table to build a call-out list is reading the wrong table — use the
private master and then pick up the telephone.

**2. The polygon beats the text.**
Where a member is drawn, and which county and municipality totals they land in, is decided by their
coordinate inside a Census boundary. A disagreeing city, county, ZIP or home-town **string** is a
field to correct in the roster, never a reason to move or delete a point. That is why some rows here
have a `County` that does not match what the member typed into the roster, and why the roster fix
list exists separately.

---

## Rule 3: a place name means nothing without its state

County and municipality names recur across state lines: `Cumberland` is a Pennsylvania county and a
Maryland one; `York`, `Franklin`, `Wayne`, `Bedford`, `Orange`, `Richmond` and about twenty-five
others appear in multiple states. The defect this rule comes from: a roster row reading
`Hanover, NH` was once counted as an unlocated member in **Hanover borough, York County, PA**.

Every place-name comparison in the pipeline now checks the state first:

* `tools/build_municipality_summary.py` parses a trailing `, XX` off the home town, rejects a
  non-PA suffix, and refuses an *unqualified* name when the member's own callbook state is not PA
  or when the name matches more than one municipality in the eight-county area. Eight rows are
  refused and named in its report; refusal is the safe answer, because a wrong assignment invents a
  member in someone's town.
* The county cross-checks in `tools/build_public_dataset.py` (callbook county string, and the closed
  legacy HamQTH comparison) only compare names when the recorded state is PA. That changed the
  reported counts, and the change is the point: 5 members whose county string *matched* are now
  listed as **not comparable** instead — their pins land in a Pennsylvania county while their own
  callbook state field says NY, AL, TX or SD, which is a question for a human, not an agreement.
  And 4 of the 43 previously reported "legacy HamQTH county disagreements" were the legacy service
  correctly saying *outside PA* about members whose own state field is not PA: the legacy geocoder
  was right, and the old state-blind comparison was counting that as an error. The honest number is
  39.
* Coordinates never change because of a text field. The five pinned-in-PA-but-stated-elsewhere
  members stay on the map; the roster text is what gets chased up.

## `operators_public.csv` — one row per live club call sign

**Built locally, not committed.** The format is documented here because the build produces it and
the QGIS project reads it; the file itself stays off the published repository, since one row per
member is the thing a reader is least entitled to copy. Regenerate it with
`python3 tools/build_public_dataset.py` (inputs in `INPUT_FORMAT.md`).

279 rows. Produced by `tools/build_public_dataset.py`. This is the table behind the map; a
spreadsheet user can filter it without GIS.

| Column | Meaning |
|---|---|
| `CallSign` | Club call sign, normalised to upper case. Some roster rows store the call sign as an ARRL mail-forwarding address (`CALLSIGN@arrl.example`, the shape only — a member's real address does not belong in a tracked file, and one spent weeks in this documentation until the guard found it); it is stored here as the bare upper-case call sign. A ` - SK` suffix (a death reported to the club) excludes the row from the map. |
| `FirstName` | Given name from the roster. First names only, deliberately: enough for a net controller to say "the operator in Camp Hill" on the air without publishing a household. Surnames stay in the private master. (No real member's name is used as an example anywhere in this file — the guard treats "a plausible name and town" as a value worth flagging, and it is right.) |
| `LicenseClass` | Roster class, or the callbook class where the roster left it blank. Never overwritten by the callbook when the two disagree — the disagreements (all upgrades) are listed in the build report and in the private file. |
| `FuzzLat`, `FuzzLon` | **Published position. Not anyone's address.** Deterministic jitter, seed = call sign, up to 400 m, forced to stay inside the municipality (or, for one member, the county) the true point fell in, then rounded to 4 decimals ≈ 11 m. Same input, same output, so the file can be rebuilt and diffed. Never put these in a dispatch ticket as a location. |
| `LocationSource` | Always `qrz` in this build — the callbook position, which is the only source after the legacy geocoder was retired. |
| `LocationPrecision` | How good the *true* point was before fuzzing: `exact pin` (member-set pin), `ZIP centroid` (a town centre, could be 10 km off), `coarse pin` (a user-set point that looks rounded). Across the club: 24 ZIP-centroid and 4 coarse-pin members, of which 22 and 3 are mapped — 25 of the 250 mapped points are soft, and those are the ones to chase for a real pin. They are counted like any other point; the column exists so nobody over-reads a township total. |
| `County`, `CountyGEOID` | County **whose polygon contains the coordinate**, from TIGER `pa_counties`. Filled in for every row with a position, including members outside the eight counties, so you can see where someone actually is. `CountyGEOID` is the 5-digit Census FIPS code. |
| `MCD`, `MCDGEOID` | Municipality (township / borough / city) whose polygon contains the coordinate, from TIGER `pa_mcd`. **Only filled in for mapped members**; left blank for anyone outside the eight counties, because a non-mapped member's home township is not information the public map needs. One mapped member has a blank `MCD` — see the boundary note below. |
| `On_Map` | `yes` = drawn on the public map and in the GeoJSON. `no` = no usable position, or the position falls outside the eight counties. **This is a data flag, not a consent flag.** It has never been gated by a member's answer; the consent field that would gate it is `PublicMap_Release` in the private master, and it is empty for all 311 rows. Publishing these points rests on no approval — not a member's, and not the club's. It rests on reduction (fuzzed position, first name only, no contact data) and on saying plainly, when anyone asks whose map this is, that it is one member's personal project. |
| `HF Equip`, `DMR Radio`, `WinLink`, `NVIS Antenna`, `GO Kit`, `Portable Power` | Capability columns, **blank on purpose in this build**. Nobody has been asked yet. Do not infer a value from anything else in this file, and do not let a blank be read as "no". |
| `InAOI` | `yes` if the county polygon hit is one of the eight SMRA counties (Adams, Cumberland, Dauphin, Franklin, Juniata, Lancaster, Perry, York). |
| `Availability` | `unknown` (**the default, and the honest one**: the member has never been asked), `resident` (someone confirmed they live here year-round — currently nobody, because nobody has been asked), `dual_residence` (maintains a household both inside and outside the area), `unavailable_assumed` (**our** guess, stated by the maintainer, not verified), `not_resident_self_reported` (**their** answer: the member says they spend most of the year elsewhere). Values come only from `availability_overrides.csv`; a coordinate never produces one. **Counts are not affected by this column** — see rule 1. Until WP-4d the default was `resident`, which put 309 asserted year-round residents into a file an emergency services office reads; the difference between an assumption and an answer matters most exactly where someone is about to act on it. `unknown` never means `unavailable`. |

## `operators_public.geojson` — the same thing as map geometry

Also built locally and not committed, for the same reason.


250 features, one per `On_Map=yes` row, `Point` in WGS84 (lon, lat), properties = the CSV columns
minus the two coordinate columns (they are the geometry). `metadata` carries the plotted count, the
split by precision, the fuzz radius, and the county FIPS list; `description` carries the plain-English
warning. QGIS users: this file is already in the project.

## `mcd_operator_counts.csv` — municipality totals, including the zeros

308 rows, every municipality in the eight counties, produced by `tools/build_public_dataset.py`.
Left-joined, so a municipality with nobody is a `0`, never an empty line: an absence is a fact the
EOC needs (73.7 % of AOI municipalities have no resident operator).

| Column | Meaning |
|---|---|
| `MCDGEOID` | 11-digit Census county-subdivision FIPS. Join key for the map layer (`pa_mcd`, field `GEOID`). |
| `MCD`, `County`, `CountyGEOID` | Municipality and county names as the Census spells them, plus the county FIPS. |
| `OpCount` | Mapped members whose **published fuzzed point** falls in this municipality. Integer, 0 allowed, never blank. |
| `SharePct` | `OpCount` as a share of **all** mapped AOI operators (250), so it is comparable between municipalities. It sums to just under 100 % — the missing fraction is the county-only member below. |

Colour the choropleth with manual breaks `0 / 1-2 / 3-5 / 6-10 / 11+`; a quantile scheme on 73.7 %
zeros produces a one-colour map.

## `municipality_summary_public.csv` — municipality totals plus the unlocated

308 rows, produced by `tools/build_municipality_summary.py`. Counts only, no call signs.

| Column | Meaning |
|---|---|
| `GEOID`, `Municipality`, `County` | Same municipality as `mcd_operator_counts.csv` (`GEOID` = `MCDGEOID`). |
| `Operators_exact_pin`, `Operators_low_precision` | Mapped members split by the precision of the *true* point before fuzzing. Sum = `Operators_total`. |
| `Operators_total` | Mapped members in the municipality. Sum is 249, one fewer than the 250 mapped, for the boundary reason below. |
| `Unlocated_members_in_town` | Members with **no usable coordinates at all** whose roster home town names exactly one municipality in the eight counties. 23 members. This is a *contact* column, not a position: they are a name and a town, not a place on the map, and they are **not** in `Operators_total`. A roster row the club still carries that is marked deceased (` - SK`) is **excluded**: this column answers "who can still be phoned to fix this", and the club's own reconciliation already counts the deceased in their own bucket, so counting them here would double-file a dead member as a reachable volunteer. |

Home towns are matched **with the state attached and only when the name is unambiguous**.
`Hanover, NH` and `Venice, FL` are excluded because they name places in New Hampshire and Florida,
not Pennsylvania. `York, PA` is refused (twice) because two AOI municipalities are called York — a
city and a township — and picking one is a coin flip. `Hershey, PA` and `Boiling Springs, PA` are
refused because they are unincorporated: no municipality bears the name. Every refusal is listed by
`tools/build_municipality_summary.py --report`; nothing here is guessed.

The one row this excludes is a deceased member whose home town is an AOI municipality; the report
names it and says what it would have added, so the decision stays reversible in the open rather than
buried in a total. It changed one cell — Camp Hill 2 to 1 — and is the reason the totals are 23
where WP-8 published 24.

## `availability_overrides.csv` — the mechanism is published, the rows are not

Columns: `CallSign`, `Availability`, `DecidedBy`, `DecidedOn`, `Note`. **As committed here this file
carries its header and no data rows.** The mechanism is part of the build and belongs in the
repository; the rulings do not. A callsign paired with a unique personal circumstance is identifying
data even when the position is fuzzed, even when the circumstance sounds harmless, and no automated
guard will catch it — so the rows stay with the maintainer, and this documentation deliberately
describes none of them.

This file, and not the code, is what makes an availability ruling survive the next rebuild; a member
absent from it is `unknown`, because nobody has been asked. Every value in it must name a person in
`DecidedBy` and say in `Note` what the ruling rests on — including whether it rests on an assumption.

Allowed values are `resident`, `dual_residence`, `unavailable_assumed`, `not_resident_self_reported`
and `unknown`. The last two exist because they are different kinds of statement:
`unavailable_assumed` is what **the maintainer guessed**, `not_resident_self_reported` is what **a
member said**. When the questionnaire comes back and someone ticks "I spend most of the year elsewhere", put
them in the second one. Filing a member's own answer under a label reserved for our guesses loses the
fact that it was ever their answer, and teaches the next reader to treat assumptions and self-reports
as one thing.

The privacy guard searches committed text for street strings, emails, grid squares and true
coordinates, and it does **not** search free prose for a place a QTH string mentioned. That is why
rows are withheld rather than redacted: the `Note` column is free text, and the identifying thing in
it is rarely a format the guard can recognise. If you maintain a copy with rows in it, keep it out of
the published tree — describe the *decision*, never the person's circumstances.

---

## The missing one: a member on a township line

`Operators_total` sums to 249 while the map draws 250. This is planned, and it is not a lost member.

AA3HB lives at a point that lies exactly on the shared boundary between Hampden township and
Mechanicsburg borough in Cumberland County. Strict `ST_Contains` — the DE-9IM rule QGIS and
PostGIS both use — says a point on a boundary is inside **neither** polygon. Verified:
`ST_Contains` is 0 for both and `ST_Touches` is 1, and the distance to the shared line is 0 m.

So:

- he **is** on the map and in the county totals — inside Cumberland County, unambiguously;
- he is in **no** municipality total, because choosing between the two touching townships would be
  a guess published as a fact, and this project's own rule is that a guess is worse than a blank;
- **nobody nudged his point.** No tolerance was added, no buffer was applied, and his published
  coordinate is the same fuzzed position as before. The fuzzed point itself sits cleanly inside
  Cumberland County (checked with `ST_Contains`); it carries no municipality label, which is the
  honest description of the situation.

If a future rebuild shows `Operators_total` summing to 250, someone forced that choice; ask before
printing the map.

## The rest of this folder

| File | What it is |
|---|---|
| `boundaries.gpkg` | Census/TIGER boundaries: `pa_counties` (67), `pa_mcd` (2573 county subdivisions), `pa_zcta`. EPSG:4269 (NAD83). The polygons every count in this folder comes from. Read-only in every script. |
| `pa_municipalities.gpkg` | PennDOT/PASDA municipal boundaries, used by the QA harness as an independent second opinion on municipality membership. |
| `unlocated_by_hometown.csv` | WP-6 outreach aid: members with no position grouped by the raw home-town string. **Grouping, not mapping** — the strings are inconsistent (`Mechanicsburg`, `Mechanicsburg, PA`, `mechanicsburg`), no state is checked, and nothing here has been matched to a municipality polygon. It has no committed generator (WP-6 produced it ad hoc, commit `a549c1a`). Use `municipality_summary_public.csv` for any count that will be quoted. |
| `availability_overrides.csv` | Header only; the rulings and their rows are held by the maintainer. |
| `smra_coverage.qgz`, `basemap_smra_6co.qgz` | QGIS projects (WP-5, WP-2). Not data; they point at the files above. |
| `location_source_report.csv`, `members_private.csv`, `outreach_unlocated_private.csv`, `roster_review_private.csv`, `raw/` | **Git-ignored working files.** Private or closed-source-comparison material; they stay on this machine. The privacy guard checks committed files, not these. |

## Privacy guard

Two scanners exist. `python3 tools/privacy_guard.py` (WP-6) is the canonical one: it parses every
tracked file and every container inside them and searches for all 500+ roster and callbook values —
e-mails, phones, street strings, grid squares, true coordinates — plus shape rules for anything that
looks like a credential. `python3 tools/build_public_dataset.py --privacy-guard` is the lighter
check that ships with the build. Both exit non-zero on a hit.

**Illustrate with a shape, never with a record.** A data dictionary invites examples, and an
example is more convincing when it is real — which is exactly why it must not be. Every
illustration in this file is a pattern (`CALLSIGN@arrl.example`), not anybody's address. No
member's address, telephone, grid, street, home town paired with a call sign, or given name
paired with a town appears in a tracked file — including in prose that says "for example". If an
example needs to be concrete, invent it and mark it invented.

**On citations in these documents.** They were written during the club's internal build, so they
sometimes cite internal records, task briefs and commit hashes. Those are deliberately not part of
this repository; read such a citation as a pointer to material the club holds. Every tool, dataset
and command quoted in them runs from this repository as it stands.


## Never asked: the columns that are blank on purpose

WP-10's questionnaire (the club's questionnaire brief, held internally) needs nine fields the club has
never collected. They now exist in **`data/members_private.csv` only** — never asked, so never
filled:

Seven capability answers, named exactly as SCAN_MAP proposes so the scan sheet, the transcription
tool and the CSV agree the day the paper comes back: `Handheld`, `BaseOrMobile`, `SatDigital`,
`EmCommTraining`, `PortableSiteVehicle`, `EOCLiaison`, `RepeaterHostOK`.

Two consents, `yes` or empty: `EOC_Release` (may the county EOC be given this row at all) and
`PublicMap_Release` (the member's own tick for appearing on a public map).

Four things follow, and they are the reason this section exists rather than a silent schema change:

- **None of them are in the public file.** An empty capability column in a document an EOC reads
  would imply we asked, and a released row whose consent column is empty is not permission.
- **A blank is not a no.** It means the question was never put. Do not let a total over these
  columns be quoted as "how many members can do X".
- **A blank comparison flag is not an agreement either.** In the private master, `ClassDisagrees`
  and `County_compare` are blank wherever one side of the comparison does not exist — 34 rows and 48
  rows. `ClassDisagrees=no` now means only "both sources name a class, and they match", never
  "nobody knows"; `County_compare=yes` guarantees two county strings were actually put side by side. The rule that keeps this true is rule 10 of `CONTRIBUTING.md`: a derived
  flag declares its inputs and the builder refuses to write a row that breaks it.
- **A handheld is not HF equipment.** `Handheld` and `BaseOrMobile` are separate from the six
  legacy capability columns for one reason: filing a VHF/UHF handheld under `HF Equip` inflates the
  single number an EOC reads most closely. When the paper arrives, key it into the column named here
  and nowhere else.

`On_Map` is deliberately absent from that list: it already exists and already means something else.
It has never been member-gated, and renaming its meaning after the fact would be the quietest way
to fake a consent we do not hold.
