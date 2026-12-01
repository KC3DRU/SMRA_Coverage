# QRZ.com XML interface — plan, from the spec

Source read on **2026-11-25**: <https://www.qrz.com/page/current_spec.html> —
*"QRZ XML Logbook Data Specification", Version 1.34, dated July 15, 2020*
(Fred Lloyd AA7BQ / Stephen McLaughlin VA7STV). Local copy:
`/tmp/wp1b/current_spec.html` (+ plain text `spec.txt`) for this session only.

Anything marked **NOT IN SPEC** was looked for and is not stated in v1.34.
Do not treat those as facts; do not implement against them.

---

## 1. Endpoint and request form

> "The QRZ XML service is located at https://xmldata.qrz.com/xml/."

Versioned, since spec 1.25:

> "https://xmldata.qrz.com/xml/version_identifier/?<query parameters>"

with `current` meaning "Use the latest available version". We use
`https://xmldata.qrz.com/xml/current/`.

Requests are plain HTTP with query-string arguments; GET **or** POST:

> "Requests are made as query string arguments to a standard HTTP URL."
> "Note that requests to the XML service port may utilize either HTTP GET or HTTP POST methods."

Parameter separator is `&` **or** `;`:

> "The URI may use either the ampersand (&) or the semicolon (;) as the parameter separator."

**Session handshake.** Login once, reuse the key:

> "To perform a simple login and obtain a session key, the client program sends the username and password using either an HTTP GET or POST operation."
> `https://xmldata.qrz.com/xml/current/?username=xx1xxx;password=abcdef;agent=q5.0`

> "All post-login interactions with the server require that a dynamic session key be included with each request. The session key is sent by specifying the s= parameter."
> "As a general programming pattern, clients should expect to perform only one login operation per session."

**Callsign lookup** (the call we care about):

> "To make a callsign query, simply pass the current session key in the s= parameter, followed by a callsign= parameter."
> `https://xmldata.qrz.com/xml/current/?s=f894c4bd29f3923f3bacf02c532d7bd9;callsign=aa7bq`

Other methods exist (`dxcc=`, `html=`) — we do not use them. `html=` is called out
as the one call that "does not return XML, but rather regular HTML".

## 2. Auth — what is required, and where the password must never go

| item | spec | our implementation |
|---|---|---|
| username | required ("The required parameters are username and password") | `~/.config/qrz/credentials` `[qrz] username=`, or `QRZ_USER` |
| password | required | same file / `QRZ_PASS`; **never argv, never printed, never logged, never in the cache** |
| API key | **NOT IN SPEC** — there is no separate API key; `s=` is a *session* key, not a credential | session key cached in `~/.cache/qrz_session.json` (outside the repo, chmod 600) |
| agent | "The use of the agent parameter is strongly recommended as it assists in troubleshooting"; "if the agent parameter is not used, the [server] will attempt to use the HTTP_USER_AGENT string" | `agent=smra-club-map/1.0` **and** a `User-Agent` header |
| subscription | "an active QRZ Logbook Data subscription is required to access most of its features. Non-subscriber access limits the data fields that are returned" | checked at `--login`; `SubExp` is reported by the server |

**Where the password must never appear.** The spec's own example puts it in the
URL query string. We deliberately use the spec-permitted POST form instead
(`username=...&password=***&agent=...` as the request body to the bare endpoint)
so the password cannot land in a URL that survives in a shell history line, a
proxy/access log, or a `--dry-run` printout. `--dry-run` renders it as
`password=***` (and masks the username too).

Session-key caution, from the spec:

> "A session key is valid only for a single user and may become immediately invalidated if it is detected that the user's IP address or other identifying information changes after login has been completed."

Practical consequence: running this tool from home and from the EOC on the same
account will invalidate the cached key. The tool clears the cached key and
re-logins once, then stops cleanly rather than retrying.

## 3. Rate limits, caching, volume

- Minimum interval between queries: **NOT IN SPEC.**
- How long a result may be cached: **NOT IN SPEC** (the spec only says to cache the
  *session key*: "Client programs should cache all session keys provided by the server
  and reuse them until they expire").
- Daily volume cap: **NOT IN SPEC.** The only volume-related statement is informational:
  > "Count | Number of lookups performed by this user in the current 24 hour period"
- "Please use this option sparingly so as not to overburden the server" applies only to `dxcc=all`.
- Required User-Agent/identification: **NOT IN SPEC as a requirement**; `agent=` is
  "strongly recommended" and the server falls back to `HTTP_USER_AGENT`.
- One hard limit *is* stated: the `Connection refused` error "does indicate that
  successful login will not be possible for at least 24 hours."

Because nothing is specified, these are **our own** limits, recorded so nobody
mistakes them for QRZ rules: 5 s between lookups (280 call signs ≈ 24 min), a
400-lookup ceiling per run, and `Session/Count` treated as a warning only — a
fresh login on 2026-11-25 already reported **Count=4291** for this account,
which includes other applications, so it cannot be used as a stop signal.

## 4. `<Status>` values

**There is no `<Status>` element in spec 1.34.** The words `login`, `validate`,
`fetched`, `notfound`, `restricted` as *status codes* are **NOT IN SPEC** — they
circulate in third-party client code, not in this document. The spec defines
exactly two machine-readable signals:

1. `<Session><Error>text</Error>` — "If the `<Session>` node contains an `<Error>`
   sub-node, then the message should be examined and/or presented to the user."
   Named examples: `"password incorrect"`, `"session timeout"`,
   `"callsign not found"`, and the special `"Connection refused"`.
2. **Absence of `<Key>`** — "Any response from the server that does not contain
   the Key element indicates that no valid session exists and that a re-login is
   required to continue."

Plus `<Message>`: e.g. "A subscription is required to obtain the complete data".

Our tool normalises replies to these words and documents each as *our* vocabulary:

| our status | derived from | what the tool does |
|---|---|---|
| `ok` | a `<Callsign>` node with a `call` | store the stripped record |
| `no_position` | `<Callsign>` present, `lat`/`lon` absent | store; excluded from the map, kept for the count |
| `notfound` | `Error` starting "Not found" | store; HamQTH cross-check becomes the fallback |
| `need_login` | no `<Key>` in the reply | clear the cached key, re-login once, retry once, then stop |
| `bad_credentials` | `Error` "password incorrect"/"invalid" | **stop**, no retry |
| `connection_refused` | spec: no login possible for ≥24 h | **stop hard**, tell the human |
| `restricted` | `Error` containing "restricted"/"not permitted"/"not authorized" — keyword list is ours, **NOT IN SPEC** | store, flag for a human |
| `empty`, `unparseable`, `error`, `http_<code>` | fallbacks | back off, resume on the next run |

If a server sends an undeclared `<Status>` node we record its text verbatim in
`status_detail` and let the spec-defined logic decide — which is exactly what the
forward-compatibility clause demands:

> "client programs [must] carefully parse the data received in an 'object=attribute' manner while ignoring any unknown nodes or attributes, and do so without raising an error condition."

## 5. Response fields → our columns

Verified against the spec's "Callsign node fields" table and its worked example.

| our column | QRZ field | spec wording | note |
|---|---|---|---|
| `CallSign` | `call` | "callsign" | |
| `FirstName` | `fname` | "first name" | **first name only**; `name` is the surname and is deliberately dropped |
| `City` | `addr2` | "address line 2 (i.e, city name)" | |
| **EXCLUDE** | `addr1` | "address line 1 (i.e. house # and street)" | **this is the home street address.** Never stored, never logged. Only a boolean `addr_present` is kept |
| **EXCLUDE** | `attn` | "Attention address line, this line should be prepended to the address" | also new in 1.34, also PII, never stored |
| `State` | `state` | "state (USA Only)" | |
| `ZIP` | `zip` | "Zip/postal code" | |
| `County` | `county` | "county name (USA)" | we already use FIPS via WP-2; `fips` ("FIPS county identifier (USA)") is available if the name mismatch bites |
| `Lat/Lon` | `lat`, `lon` | "lattitude of address (signed decimal)", "longitude of address (signed decimal)" | |
| `Grid` | `grid` | "grid locator" | |
| `Precision` | `geoloc` | "Describes source of lat/long data" | the single most valuable field for us — see §6 |
| `Class` | `class` | "license class" | HamQTH has no class field; this is a real gain |
| `QSL Manager` | `qslmgr` | "QSL manager info" | not stored in phase 1; available |
| equipment text | **NOT IN SPEC** | the XML interface has **no** `rig`/`ant` fields | `<bio>` is "approximate length of the bio HTML in bytes", *not* the text. Bio HTML needs a separate `html=` call that returns HTML. We store `rig_or_bio_hash` = sha256 of `bio|biodate|moddate`, purely a change-detector |
| `QRZDig` | **NOT IN SPEC** | not a field in v1.34 | |
| eQSL / paper / LoTW | `eqsl`, `mqsl`, `lotw` | "Will accept e-qsl (0/1 or blank if unknown)", "Will return paper QSL…", "Will accept LOTW…" | present in the API; not stored in phase 1 to keep the cache minimal |
| `ModDate` | `moddate` | "QRZ callsign last modified date" | lowercase, unlike the brief's `ModDate` |
| — | `email`, `born`, `AreaCode`, `image`, `url`, `u_views`, `p_call`, `expdate` | | identity/contact data; deliberately excluded |

### A member who hid their location

The spec has no "hidden" flag. What it does define is how the coordinate is
derived, and `geoloc` covers the case:

> "none - no value could be determined"

So a hidden/unpublished QTH looks like: a perfectly good `<Callsign>` record —
`call`, `fname`, `class` present — with **no `lat`/`lon`** and `geoloc=none`
(often with empty `addr1`/`addr2`/`zip` too). Our tool stores that as
`status=no_position`, `precision=none`.
A member with no QRZ page at all is `<Error>Not found: xxx</Error>` → `notfound`.
Anything else that could represent a privacy restriction is **NOT IN SPEC**; if
`Error` contains "restricted"/"not permitted"/"not authorized" we store
`restricted` and send it to a human rather than guessing.

## 6. Precision rule (the judgement the brief asked for)

Deriving precision from decimal places alone is wrong, and QRZ tells us why:

> "In most cases, when neither a lat/long pair or grid is known for a USA record, it will be derived from its postal address… a Zip Code database is used to return an approximate location… the geographic coordinates of the state's approximate center are used." (and for non-USA records, the DXCC-entity centre)

**Rule used: trust QRZ's own `geoloc` field first; use decimal places only to
downgrade.** Ranks (0 = useless, 4 = best):

| rank | label | from |
|---|---|---|
| 0 | `none` | no `lat`/`lon` (`geoloc=none`) |
| 0 | `country_centroid` / `state_centroid` | `geoloc=dxcc` / `state` |
| 1 | `zip_centroid` | `geoloc=zip` |
| 2 | `grid4` | `geoloc=grid` with a 4-char square (a 2° × 1° cell, ~170 × 111 km) |
| 2 | `coarse_pin` | claims `user`/`geocode` but <3 decimal places |
| 3 | `grid6` | 6-char square (~22 × 11 km) |
| 4 | `exact_pin` | `geoloc=user` or `geocode`, ≥3 decimals |

HamQTH has no provenance field, so for HamQTH the rule is inferred
(`compare_sources.py:hamqth_precision`): 6-char grid → `grid6`; **4-char grid →
`grid4` no matter how many decimals the coordinate carries** — a point inside a
2° × 1° cell cannot honestly be called better than that cell; otherwise fall back
to decimal places (≥4 → `exact_pin`, 3 → `coarse_pin`, ≤2 → `grid_centroid_2dp`).

Measured on the HamQTH cache (2026-11-25): of 218 located rows, **210 are 4-char
grid squares** and 191 carry only two decimal places. Only 5 have a 6-char grid.

**Winner rule** (as briefed, in order): a position at all → finer precision →
both agreeing within 2 km → HamQTH. Ties go to HamQTH so the run never makes the
map worse. `DistanceM` > 5 km is a `DISAGREE`. Because a 4-char cell is ~170 km
across, we separate "gap explained by HamQTH's own cell" from "too far apart to
be the same person": > **170 km** is listed as a definite conflict.

## 7. Fuzz rule for phase 2 — recorded here, implemented by WP-4

1. **Fuzz radius 400 m** (Rick's quarter mile), replacing the 2.5 km in PLAN.md.
2. **Every published row carries its source precision**, and the fuzz is only
   honest where the underlying point is finer than the fuzz: 400 m around a
   `zip_centroid` or `grid4` value is theatre; 400 m around an `exact_pin` is real.
   Publish the `Precision` column with the dataset — do not silently ship
   `grid4` points as if they were pins. For `grid4`/`zip_centroid` rows the
   effective anonymity set is already large; the honest statement is
   "±(cell size)", not "±400 m".
3. **`LocationSource`** = `qrz` / `hamqth` / `both-agree`, carried into the map
   metadata (and the layer's attribution) so provenance survives.
4. Do not publish `addr1`/`attn` at any stage — they are never in
   `qrz_cache.json`, but a future re-lookup with a different tool could re-add them.

## 8. Run order (this is the 2-minute hand-off)

```bash
cd /home/rick/data/research/smraMap
python3 tools/qrz_lookup.py --selftest           # 53/53 PASS, offline, no creds
python3 tools/qrz_lookup.py --login              # prints OK  (done 2026-11-25: OK)
python3 tools/qrz_lookup.py --csv Membership20261124.csv   # all 280, ~24 min
python3 tools/compare_sources.py                 # data/location_source_report.csv
```

`--csv` accepts the membership CSV (uses the *Call Sign* column, skips "SK"
members) or a plain one-call-per-line file. Re-runs resume from
`qrz_cache.json`; only non-`ok` rows are re-queried unless `--refresh`.

## 9. Live observations from this session (2026-11-25, not from the spec)

- `--login` returned a session key; `SubExp` parsed, `Session/Count` = **4291**.
- Real responses carry a **default XML namespace** the printed spec example does
  not: `<QRZDatabase xmlns="http://xmldata.qrz.com" version="1.34">`. A naive
  parser sees no `Callsign`/`Key` nodes at all. Fixed in `parse_xml()` and locked
  by `tools/testdata/namespaced_login.xml` / `namespaced_call.xml`.
- The spec's own example XML contains a typo: `<ituzone>2</ituzzone>`. Harmless,
  but a reminder not to trust the printed example over the live wire.
- 10 live lookups: 9 `ok`, all `exact_pin` (`geoloc` = `user` or `geocode`),
  1 `notfound` (W3KBI). See `gis/STATUS_WP1B.md` for the table.
