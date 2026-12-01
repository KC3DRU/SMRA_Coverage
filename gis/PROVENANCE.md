# WP-3 provenance — boundary data for the SMRA coverage map

Built **2026-11-25** in `/home/rick/data/research/smraMap`. Every number below was pasted from a
command actually run on this machine; nothing here is estimated unless a line says so explicitly.

## 0. What is offline and what is not

| Data | Where | Works with no internet |
|---|---|---|
| PA counties (67) | `data/boundaries.gpkg` → `pa_counties` | **yes** |
| PA county subdivisions / municipalities (2,573) | `data/boundaries.gpkg` → `pa_mcd` | **yes** |
| PA ZCTA5 (ZIP) polygons + representative point (1,726) | `data/boundaries.gpkg` → `pa_zcta` | **yes** |
| USGS topographic basemap | online service only, see §6 and `gis/providers/` | **no** — ONLINE OVERLAY ONLY |
| PA municipal boundaries from the Commonwealth (PennDOT/PASDA) | online service only, see §6 | **no** — ONLINE OVERLAY ONLY (the offline copy is `pa_mcd`) |

A raster basemap cannot live in the GeoPackage. For the EOC's no-internet case the tiles have to
be pre-fetched; `gis/providers/usgs-tnm-topo-wmts.provider` names the exact tile URL to pre-fetch.

## 1. CRS and geometry conventions (one statement, applies to all three layers)

* **CRS: EPSG:4269 (NAD83, geographic, lon/lat)** for all three layers. This is the native TIGER/Line
  CRS; nothing was reprojected, so no datum shift was introduced. EPSG:4269 and EPSG:4326 have the
  same ellipsoid and prime meridian, so a project set to EPSG:4326 will display these layers without
  reprojection error (differences only matter for NAD83(2011) realizations, not for a 6-county map).
* **Geometry type: MultiPolygon** for all three layers. Single polygons were promoted with
  `ogr.ForceToMultiPolygon()` so the layer type matches the stored geometry (GeoPackage spec).
* Areas were computed for QC and for the ZCTA→county decision in **EPSG:5070** (NAD83 /
  Albers Conic Equal Area, CONUS) — never in degrees. See the axis-order trap in §5.
* File after build + `VACUUM`: `data/boundaries.gpkg`, **51,273,728 bytes**, three layers.

## 2. Sources — the table the brief asked for

| dataset | exact URL | HTTP | bytes | SHA-256 | downloaded (`date -Is`) | edition | license / attribution | gpkg layer | features |
|---|---|---|---|---|---|---|---|---|---|
| PA counties, nationwide file | `https://www2.census.gov/geo/tiger/TIGER2024/COUNTY/tl_2024_us_county.zip` | 200 | 83,913,260 | `04e668d3502757c837c13444730547cd967f28a2c49aeffb873d1792ab2cb97b` | 2026-11-25T12:57 (re-streamed + re-hashed 17:09:01) | TIGER/Line **2024** | US Census Bureau TIGER/Line; attribution below | `pa_counties` | 67 |
| PA county subdivisions | `https://www2.census.gov/geo/tiger/TIGER2024/COUSUB/tl_2024_42_cousub.zip` | 200 | 11,277,436 | `3bf78d7f0ef09410c7f839c9f76e158b8794b440dc86db517ab1333daced6c9c` | 2026-11-25T12:57 | TIGER/Line **2024** | as above | `pa_mcd` (geometry, `NAME`, `LSAD`) | 2,573 |
| ZCTA5, nationwide file | `https://www2.census.gov/geo/tiger/TIGER2024/ZCTA520/tl_2024_us_zcta520.zip` | 200 | 528,806,468 | `d96229dd890f71ec0a534b4ead7fefa5e53916c0ae8779198f8f90787b400753` | 2026-11-25T13:04:12 (9.09 s, re-streamed + re-hashed 17:09:06) | TIGER/Line **2024** (2020-vintage ZCTA geography, hence the `20` field suffixes) | as above | `pa_zcta` | 1,726 |
| PA county subdivisions, 2020 vintage | `https://www2.census.gov/geo/tiger/TIGER2020/COUSUB/tl_2020_42_cousub.zip` | 200 | 10,780,527 | `fbd7d2956a8d5853e5d973f4e98addac69a048855ffa02bdd5c5cb502c7df179` | 2026-11-25T13:15 | TIGER/Line **2020** | as above | not a layer — supplies `pa_mcd.CENSUSNAME` | 2,573 read |
| PA county subdivisions, 2019 vintage | `https://www2.census.gov/geo/tiger/TIGER2019/COUSUB/tl_2019_42_cousub.zip` | 200 | 10,626,461 | `bff8e554246c0f45f25b49a3d5b8911de70d573daad7f8eea425beac62d236be` | 2026-11-25T13:27 | TIGER/Line **2019** | as above | not a layer — negative check only (§4.1) | 2,573 read |

Integrity check actually run on the three TIGER2024 files:

```
$ unzip -tq tl_2024_42_cousub.zip tl_2024_us_county.zip tl_2024_us_zcta520.zip   (one per file)
No errors detected in compressed data of tl_2024_42_cousub.zip.
No errors detected in compressed data of tl_2024_us_county.zip.
No errors detected in compressed data of tl_2024_us_zcta520.zip.
```

**Attribution string to use on any map**: `Boundaries: U.S. Census Bureau, TIGER/Line Round 2 (2024 vintage)`.
What was actually verified here: the ISO 19139 sidecars inside the zips contain **empty**
`useConstraints` / `accessConstraints` / `otherConstraints` elements (grep found the tags with no
text), so no licence statement travels with the download. The Census Bureau describes TIGER/Line
products as public domain; that statement was **not** re-fetched during this session, so treat the
attribution line above as the safe form rather than as a licence finding.

### 2.1 URLs tried and rejected (so nobody re-guesses them)

```
404  https://www2.census.gov/geo/tiger/TIGER2024/COUNTY/tl_2024_42_county.zip     (no per-state county file exists)
404  https://www2.census.gov/geo/tiger/TIGER2024/COUNTYSUB/tl_2024_42_countysub.zip  (layer directory is COUSUB, not COUNTYSUB)
404  https://www2.census.gov/geo/tiger/TIGER2024/ZCTA5/tl_2024_zcta542.zip        (layer directory is ZCTA520)
404  https://www2.census.gov/geo/tiger/TIGER2025/COUNTY/tl_2024_42_county.zip     (TIGER2025 has no per-state county file either)
404  https://www2.census.gov/geo/gazetteer/gazetteer/zcta520_C042_r.txt
404  https://www2.census.gov/geo/tiger/TIGER2010/COUSUB/tl_2010_42_cousub.zip
```
The naming that works was read from the live directory listings: `TIGER2024/COUSUB/` (per state,
`tl_2024_42_cousub.zip`), `TIGER2024/COUNTY/` (nationwide only, `tl_2024_us_county.zip`),
`TIGER2024/ZCTA520/` (nationwide only, `tl_2024_us_zcta520.zip`).

### 2.2 Files deliberately deleted from `data/raw/` (supervisor instruction, disk at 90 %)

| deleted | size | SHA-256 kept above | re-download |
|---|---|---|---|
| `tl_2024_us_county.zip` | 80 MiB | yes, row 1 | yes — hash re-verified identical at 17:09:01 |
| `tl_2024_us_zcta520.zip` | 505 MiB | yes, row 3 | yes — hash re-verified identical at 17:09:06 |
| `tl_2024_us_county/` (extracted, 128 MB) | after `pa_counties` + ZCTA build | the nationwide shapefile is only needed to rebuild `pa_zcta` |
| `tl_2024_us_zcta520/` (extracted, 788 MB) | after the `pa_zcta` build | re-extract from the URL in row 3 |
| `tl_2019_42_cousub.zip` + extracted dir (28 MB) | 17:30 | same URL as row 5 |

Deleted at 17:30, releasing ~963 MB (`du` before: 788 M + 128 M + 17 M + 11 M).

**Still on disk in `data/raw/`** (re-hashed at 16:4x, values above): `tl_2024_42_cousub.zip` +
extracted dir (the `pa_mcd` geometry source) and `tl_2020_42_cousub.zip` + extracted dir (the
`CENSUSNAME` source) - 58 MB together. Rebuilding `pa_zcta` from scratch needs one re-download of
`tl_2024_us_county.zip` + `tl_2024_us_zcta520.zip` (~613 MB, ~10 s at the measured 67 MB/s, hashes
in rows 1 and 3). The 2019 vintage was deleted because its only purpose was the negative check in
§4.1 and its hash is recorded here.

## 3. Build commands

The brief said "build with `ogr2ogr`". `pa_counties` was first made with `ogr2ogr`; the parts that
carry real logic (the 2020-name join, the ZCTA→primary-county rule, geometry repair) cannot be
expressed in one `ogr2ogr` call, so the final layers are built by two short GDAL-Python scripts
(`osgeo` bindings, GDAL 3.8.4 — no packages installed, no `geopandas`/`shapely`). Both scripts are
included in full in Appendices A and B, so this is reproducible command for command.

```bash
# the initial county layer (this exact command produced the first pa_counties; the python
# rebuild below replaced it, adding LSAD_TYPE and forcing MULTIPOLYGON)
ogr2ogr -f GPKG data/boundaries.gpkg data/raw/tl_2024_us_county/tl_2024_us_county.shp \
        pa_counties -where "STATEFP='42'" -nln pa_counties

# final build, in order
python3 build_gpkg_counties_mcd.py     # appendix A  -> pa_counties, pa_mcd   (recreates the file)
python3 build_gpkg_zcta_v3.py          # appendix B  -> pa_zcta               (replaces that layer only)

# shrink after layer replacement
sqlite3 data/boundaries.gpkg "VACUUM;"

# verify (quoted verbatim in §7)
ogrinfo -so data/boundaries.gpkg pa_counties
ogrinfo -so data/boundaries.gpkg pa_mcd
ogrinfo -so data/boundaries.gpkg pa_zcta
```
The scripts lived in `/tmp/wp3/` (out-of-tree scratch; `data/raw/` is reserved for downloads and
the brief restricted which project files I may create, so the code is preserved here instead).

## 4. Where each non-obvious field comes from

### 4.1 `pa_mcd.CENSUSNAME` — derived, and the source does not contain it
TIGER/Line COUSUB **stopped publishing `CENSUSNAME`** before the 2019 vintage. Measured, not assumed:
`tl_2024_42_cousub.dbf`, `tl_2020_42_cousub.dbf` and `tl_2019_42_cousub.dbf` were all opened and none
has the field (the 2019 file was downloaded purely to establish this). So:

> `CENSUSNAME` = the 2020 TIGER/Line `NAME` joined on `GEOID` (the literal 2020 Census name),
> falling back to the 2024 `NAME` where a `GEOID` is absent from the 2020 file. Derived, not native.

Measured outcome: **2,573 of 2,573 GEOIDs matched; 0 unmatched; 0 renames** — every PA county
subdivision has the same name in the 2020 and 2024 vintages, so in this file `CENSUSNAME == NAME`
for all rows. That is a finding, not a shortcut, and it is why the fallback branch never fired.

### 4.2 `LSAD_TYPE` (both layers) — derived
TIGER2024 COUSUB has `LSAD` (2-char code) and `NAMELSAD` ("Addison Township") but no plain
description text. `LSAD_TYPE` = `NAMELSAD` with the `NAME` prefix stripped ("Township").
PA COUSUB code distribution measured over the 2,573 features: `44` township 1,547 · `21` borough 964 ·
`25` city 57 · `37` municipality 3 · `43` town 1 (Bloomsburg, the only incorporated town in PA) ·
`00` "county subdivisions not defined" 1 (GEOID `4204900000`, Cameron County — a real residual
polygon, kept and labelled, not in any of the 8 SMRA counties).

### 4.3 `pa_zcta.PRIMARY_COUNTY_NAME` / `_FIPS` — max-area rule, computed
`ZCTA520` carries **no county field**, so the join is spatial:

1. load the 243 counties whose envelope falls in the PA bbox plus 1° (`-81.6 38.7 -73.6 43.6`);
2. for each ZCTA, intersect with every county whose envelope it touches and whose geometry it
   intersects; compute each intersection area in EPSG:5070;
3. **primary county = the county holding the largest intersection area anywhere in the US.**
   A ZCTA is a PA ZCTA only if that county's `STATEFP = '42'`.

Why a *global* primary county and not a "≥0.1 km² inside PA" threshold (the first attempt):
the threshold produced both a false negative and false positives — ZCTA 17010 (Lebanon Co., a real
ZIP of 0.017 km²) was dropped, while Maryland/New Jersey ZIPs with a thin tail across the state line
were kept. The single max-area rule fixes both directions. Measured: 2,382 ZCTAs touch PA,
**1,726 kept**, 516 skipped because their primary county is in another state.

Stored geometry = union of the per-county intersections restricted to PA counties. Because the 67
PA county polygons tile the state exactly, that union **is** the ZCTA clipped to Pennsylvania — no
separate state outline or dissolve step was needed.

### 4.4 `pa_zcta.INTPTLAT` / `INTPTLON` — representative point
Prefer TIGER `INTPTLON20`/`INTPTLAT20` (the Census internal point, which the Census guarantees is
inside the *unclipped* ZCTA). It is replaced when it falls outside PA or exactly on the clipped
boundary, because WP-4 places labels and hit-tests with it. Every candidate is verified with
`Contains()` before being written. `REPPOINT_SOURCE` records which was used:
`tiger_intpt` **1,678** · `point_on_surface` **48** (`point_on_surface_part`, `centroid_part`,
`shrunk_part_centroid` were tried next but never needed). `INTPT_IN_PRIMARY = 1` means the original
Census point lies in the primary county (1,678 rows are 1, 48 are 0).

## 5. Gotchas found the hard way (each one changed the output)

1. **Axis order destroyed the areas.** `osr.SpatialReference().ImportFromEPSG(4269)` defaults to
   lat/lat-axis order while the shapefile stores lon/lat, so `CoordinateTransformation` to EPSG:5070
   produced areas smaller by a factor ≈3.5 (PA summed to 33,467 km²; York 711 km²). Fix: call
   `SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)` on **both** SRS objects. After the fix the
   67 counties sum to **119,279 km²** against the Census figure 119,283 km², and spot checks land on
   known values (York 2,358.8 km² incl. water, Philadelphia 368.9 km²).
2. **`Intersection()` of a ZCTA with a county can be a line.** When a ZIP only touches a county
   border GDAL returns `Multi LineString`; `Area()` then warns and `AddGeometry()` fails with
   "Unsupported geometry type". Non-surface intersections are treated as area 0 and dropped.
3. **Two county pieces of one ZIP can form an invalid "bowtie".** 12 ZCTAs that straddle two PA
   counties assembled into multipolygons GEOS rejected (`IsValid()` false). `Buffer(0)` repairs them
   with area unchanged (relative change < 1e-6 enforced, otherwise the repair is refused). The 12:
   `18054 18844 18446 16407 17824 16438 19529 18070 18610 17222 15724 18603`. After repair: 0 invalid.
4. **A swapped X/Y in the fallback representative point.** The v2 build wrote longitude into
   `INTPTLAT` for the 48 fallback rows (detected by QA: points ~19,000 km from their own polygon).
   Fixed in v3, and the QA test "representative point inside its own polygon" is now part of §7.
5. **`SetGeometry()` is not implicit.** An intermediate v2 run wrote all 1,726 rows with NULL
   geometry because the clipped polygon was never attached to the feature. Attributes were right,
   which is exactly why the QA counts NULL/empty geometry separately.
6. **Float overshoot** made `PA_SHARE_PCT` print as 100.00000000000573; both share fields are clamped
   with `min(100.0, ...)`.
7. **Geometry lifetime.** `GetGeometryRef()` pointers stored during feature iteration die with the
   feature (`TypeError: argument 2 of type OGRGeometryShadow *`). All cached geometries are `.Clone()`d.
8. The nationwide `tl_2024_us_zcta520` shapefile ships **without a `.qix`** index, so
   `SetSpatialFilterRect` does a linear envelope scan of 33,791 features. It still finished in about
   14 minutes; no index was fabricated.
9. Benign noise: GDAL/SWIG prints "memory leak of type ...Shadow, no destructor found" at every
   interpreter exit. It is Python refcounting in the bindings, not data loss.

## 6. Online overlay providers — measured status

Three `.provider` XML files in `gis/providers/` (schema note: QGIS has no native `.provider` file
format, so these are this project's own machine-readable endpoint records; the same URLs go into
QGIS's normal WMS/WMTS connection dialog):

| file | endpoint | label | measured |
|---|---|---|---|
| `pasda-pendot-pa-municipalities.provider` | PASDA/PennDOT `Pa Municipalities 2026_07` — WMS `mapservices.pasda.psu.edu/server/services/pasda/PennDOT/MapServer/WMSServer`, layer `10`; ArcGIS REST `.../rest/.../MapServer/10` | ONLINE OVERLAY ONLY — NOT AVAILABLE OFFLINE | WMS caps 200 (54,335 B); GetMap 200, 3,080 B PNG with 890 non-white pixels; REST 200 (10,705 B); layer JSON 200 (6,952 B); statewide count 2,567; the 8 SMRA counties **308** |
| `usgs-tnm-topo-wmts.provider` | USGS The National Map **USGSTopo** WMTS `basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/WMTS/1.0.0/WMTSCapabilities.xml` | ONLINE OVERLAY ONLY — NOT AVAILABLE OFFLINE | caps 200 (17,339 B); GetTile z12 r1551 c1172 200, 26,206 B JPEG, 15,091 distinct colours |
| `usgs-tnm-topo-wms.provider` | USGS USGSTopo WMS `basemap.nationalmap.gov/arcgis/services/USGSTopo/MapServer/WMSServer` (note: **no `/rest/`** in the path) | ONLINE OVERLAY ONLY — NOT AVAILABLE OFFLINE | caps 200 (6,410 B, CRS:84/4326/3857/102100); GetMap 200, 157,829 B JPEG 800×600, 69,385 colours |

Negative results, all measured 2026-11-25 (so they are not retried later):

```
404   https://mapservices.pasda.psu.edu/server/wfs?service=WFS&version=2.0.0&request=GetCapabilities
        -> no WFS on the PASDA map server; use the ArcGIS REST query endpoint for geometry
400   https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/WMSServer?...
        -> "Error: Invalid URL"; WMS is only published under /arcgis/services/ (without /rest/)
200   https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryTopo/MapServer?f=json
        -> body is ArcGIS error JSON "Service USGSImageryTopo/MapServer not found" (service removed)
000   https://raster.nationalmap.gov/arcgis/services/DRG/TNM_Digital_Raster_Graphics/MapServer/WMSServer?...
        -> connection timed out after 45 s. The legacy scanned-1:24k DRG WMS is dead.
404   https://prd-tnm.s3.amazonaws.com/StagedMaps/DRQG/
000   https://viewer.nationalmap.gov/tnm/            -> DNS does not resolve
403   https://apps.nationalmap.gov/services/services.json   (S3 "AccessDenied")
403   https://www.usgs.gov/faqs/where-can-i-find-a-list-urls-national-map-services
```
**Answer to the brief's question (b)**: no live WMS/WFS of *scanned 1:24k quadrangles* (DRQG) was
found from this machine. The current USGS equivalent is the USGSTopo composite service verified
above (contours, names, boundaries, transportation), which is what the project uses. The directory
`https://basemap.nationalmap.gov/arcgis/rest/services?f=json` (200, 242 B) lists exactly
`USGSHydroCached, USGSImageryOnly, USGSShadedReliefOnly, USGSTopo` — that is the whole current set.

Independent cross-check that the offline municipal layer is right, from the Commonwealth's own
service (per-county `groupByFieldsForStatistics` on `FIPS_COUNT`):

| county | `pa_mcd` (this file) | PennDOT/PASDA PaMUNIA 2026_07 |
|---|---|---|
| Adams | 34 | 34 |
| Cumberland | 33 | 33 |
| Dauphin | 40 | 40 |
| Franklin | 22 | 22 |
| Juniata | 17 | 17 |
| Lancaster | 60 | 60 |
| Perry | 30 | 30 |
| York | 72 | 72 |
| **total** | **308** | **308** |

## 7. QA output (verbatim)

### 7.1 `ogrinfo -so data/boundaries.gpkg <layer>` — the feature counts, quoted verbatim

```
$ ogrinfo -so data/boundaries.gpkg pa_counties
INFO: Open of `data/boundaries.gpkg'
      using driver `GPKG' successful.

Layer name: pa_counties
Geometry: Multi Polygon
Feature Count: 67
Extent: (-80.519851, 39.719799) - (-74.689561, 42.516072)
Layer SRS WKT:
GEOGCRS["NAD83",
    DATUM["North American Datum 1983",
        ELLIPSOID["GRS 1980",6378137,298.257222101,
            LENGTHUNIT["metre",1]]],
    PRIMEM["Greenwich",0,
        ANGLEUNIT["degree",0.0174532925199433]],
    CS[ellipsoidal,2],
        AXIS["geodetic latitude (Lat)",north,
            ORDER[1],
            ANGLEUNIT["degree",0.0174532925199433]],
        AXIS["geodetic longitude (Lon)",east,
            ORDER[2],
            ANGLEUNIT["degree",0.0174532925199433]],
    USAGE[
        SCOPE["Geodesy."],
        AREA["North America - onshore and offshore: Canada - Alberta; British Columbia; Manitoba; New Brunswick; Newfoundland and Labrador; Northwest Territories; Nova Scotia; Nunavut; Ontario; Prince Edward Island; Quebec; Saskatchewan; Yukon. Puerto Rico. United States (USA) - Alabama; Alaska; Arizona; Arkansas; California; Colorado; Connecticut; Delaware; Florida; Georgia; Hawaii; Idaho; Illinois; Indiana; Iowa; Kansas; Kentucky; Louisiana; Maine; Maryland; Massachusetts; Michigan; Minnesota; Mississippi; Missouri; Montana; Nebraska; Nevada; New Hampshire; New Jersey; New Mexico; New York; North Carolina; North Dakota; Ohio; Oklahoma; Oregon; Pennsylvania; Rhode Island; South Carolina; South Dakota; Tennessee; Texas; Utah; Vermont; Virginia; Washington; West Virginia; Wisconsin; Wyoming. US Virgin Islands. British Virgin Islands."],
        BBOX[14.92,167.65,86.45,-40.73]],
    ID["EPSG",4269]]
Data axis to CRS axis mapping: 2,1
FID Column = fid
Geometry Column = geom
GEOID: String (5.0)
NAME: String (100.0)
LSAD: String (2.0)
LSAD_TYPE: String (30.0)
CLASSFP: String (2.0)
FUNCSTAT: String (1.0)
INTPTLAT: Real (0.0)
INTPTLON: Real (0.0)

$ ogrinfo -so data/boundaries.gpkg pa_mcd
INFO: Open of `data/boundaries.gpkg'
      using driver `GPKG' successful.

Layer name: pa_mcd
Geometry: Multi Polygon
Feature Count: 2573
Extent: (-80.519851, 39.719799) - (-74.689561, 42.516072)
Layer SRS WKT:
GEOGCRS["NAD83",
    DATUM["North American Datum 1983",
        ELLIPSOID["GRS 1980",6378137,298.257222101,
            LENGTHUNIT["metre",1]]],
    PRIMEM["Greenwich",0,
        ANGLEUNIT["degree",0.0174532925199433]],
    CS[ellipsoidal,2],
        AXIS["geodetic latitude (Lat)",north,
            ORDER[1],
            ANGLEUNIT["degree",0.0174532925199433]],
        AXIS["geodetic longitude (Lon)",east,
            ORDER[2],
            ANGLEUNIT["degree",0.0174532925199433]],
    USAGE[
        SCOPE["Geodesy."],
        AREA["North America - onshore and offshore: Canada - Alberta; British Columbia; Manitoba; New Brunswick; Newfoundland and Labrador; Northwest Territories; Nova Scotia; Nunavut; Ontario; Prince Edward Island; Quebec; Saskatchewan; Yukon. Puerto Rico. United States (USA) - Alabama; Alaska; Arizona; Arkansas; California; Colorado; Connecticut; Delaware; Florida; Georgia; Hawaii; Idaho; Illinois; Indiana; Iowa; Kansas; Kentucky; Louisiana; Maine; Maryland; Massachusetts; Michigan; Minnesota; Mississippi; Missouri; Montana; Nebraska; Nevada; New Hampshire; New Jersey; New Mexico; New York; North Carolina; North Dakota; Ohio; Oklahoma; Oregon; Pennsylvania; Rhode Island; South Carolina; South Dakota; Tennessee; Texas; Utah; Vermont; Virginia; Washington; West Virginia; Wisconsin; Wyoming. US Virgin Islands. British Virgin Islands."],
        BBOX[14.92,167.65,86.45,-40.73]],
    ID["EPSG",4269]]
Data axis to CRS axis mapping: 2,1
FID Column = fid
Geometry Column = geom
GEOID: String (10.0)
NAME: String (100.0)
CENSUSNAME: String (100.0)
LSAD: String (2.0)
LSAD_TYPE: String (30.0)
CO_NAME: String (100.0)
CO_FIPS: String (5.0)
CLASSFP: String (2.0)
FUNCSTAT: String (1.0)
INTPTLAT: Real (0.0)
INTPTLON: Real (0.0)
ALAND: Integer64 (0.0)
AWATER: Integer64 (0.0)

$ ogrinfo -so data/boundaries.gpkg pa_zcta
INFO: Open of `data/boundaries.gpkg'
      using driver `GPKG' successful.

Layer name: pa_zcta
Geometry: Multi Polygon
Feature Count: 1726
Extent: (-80.519497, 39.719816) - (-74.689561, 42.277725)
Layer SRS WKT:
GEOGCRS["NAD83",
    DATUM["North American Datum 1983",
        ELLIPSOID["GRS 1980",6378137,298.257222101,
            LENGTHUNIT["metre",1]]],
    PRIMEM["Greenwich",0,
        ANGLEUNIT["degree",0.0174532925199433]],
    CS[ellipsoidal,2],
        AXIS["geodetic latitude (Lat)",north,
            ORDER[1],
            ANGLEUNIT["degree",0.0174532925199433]],
        AXIS["geodetic longitude (Lon)",east,
            ORDER[2],
            ANGLEUNIT["degree",0.0174532925199433]],
    USAGE[
        SCOPE["Geodesy."],
        AREA["North America - onshore and offshore: Canada - Alberta; British Columbia; Manitoba; New Brunswick; Newfoundland and Labrador; Northwest Territories; Nova Scotia; Nunavut; Ontario; Prince Edward Island; Quebec; Saskatchewan; Yukon. Puerto Rico. United States (USA) - Alabama; Alaska; Arizona; Arkansas; California; Colorado; Connecticut; Delaware; Florida; Georgia; Hawaii; Idaho; Illinois; Indiana; Iowa; Kansas; Kentucky; Louisiana; Maine; Maryland; Massachusetts; Michigan; Minnesota; Mississippi; Missouri; Montana; Nebraska; Nevada; New Hampshire; New Jersey; New Mexico; New York; North Carolina; North Dakota; Ohio; Oklahoma; Oregon; Pennsylvania; Rhode Island; South Carolina; South Dakota; Tennessee; Texas; Utah; Vermont; Virginia; Washington; West Virginia; Wisconsin; Wyoming. US Virgin Islands. British Virgin Islands."],
        BBOX[14.92,167.65,86.45,-40.73]],
    ID["EPSG",4269]]
Data axis to CRS axis mapping: 2,1
FID Column = fid
Geometry Column = geom
ZCTA5CE: String (5.0)
PRIMARY_COUNTY_NAME: String (60.0)
PRIMARY_COUNTY_FIPS: String (5.0)
PRIMARY_STATE_FIPS: String (2.0)
REPPOINT_SOURCE: String (24.0)
ZCTA_CLASSFP: String (2.0)
INTPTLAT: Real (0.0)
INTPTLON: Real (0.0)
ZCTA_AREA_KM2: Real (0.0)
PA_AREA_KM2: Real (0.0)
PA_SHARE_PCT: Real (0.0)
PRIMARY_COUNTY_SHARE_PCT: Real (0.0)
PA_COUNTIES_TOUCHED: Integer (0.0)
INTPT_IN_PRIMARY: Integer (0.0)

```

### 7.2 `qa.py` — the checks the brief asked for, real output

```
=== 0. layers / CRS / geometry type
  pa_counties  features=67     geom=MultiPolygon EPSG:4269
  pa_mcd       features=2573   geom=MultiPolygon EPSG:4269
  pa_zcta      features=1726   geom=MultiPolygon EPSG:4269

=== 1. SELECT CO_FIPS, CO_NAME, COUNT(*) FROM pa_mcd GROUP BY ... for the 8 target counties
  42001 | Adams | 34
  42041 | Cumberland | 33
  42043 | Dauphin | 40
  42055 | Franklin | 22
  42067 | Juniata | 17
  42071 | Lancaster | 60
  42099 | Perry | 30
  42133 | York | 72
  TOTAL municipalities in the 8 target counties: 308
  TOTAL pa_mcd features (all 67 counties): 2573
  --- by type in the 8 counties
  township | 191
  borough | 114
  city | 3

=== 2. NULL / empty geometry
  pa_counties  geom IS NULL = 0 ; NULL-or-empty (GEOS) = 0
  pa_mcd       geom IS NULL = 0 ; NULL-or-empty (GEOS) = 0
  pa_zcta      geom IS NULL = 0 ; NULL-or-empty (GEOS) = 0

=== 3. does every pa_mcd feature in a target county fall inside exactly one county?
  pa_mcd features in the 8 target counties checked: 308
  features NOT inside exactly one county: 0

=== 4. pa_zcta sanity
  ZCTA polygons: 1726 ; PA area min 0.009 km2 max 632.9 km2
  clipped because part of the ZIP lies outside PA: 246
  ZIPs touching more than one PA county: 12
  representative point NOT inside the primary county: 48
  point_on_surface | 48
  tiger_intpt | 1678
  ZCTAs by primary county (8 targets)
  Adams | 12
  Cumberland | 16
  Dauphin | 23
  Franklin | 28
  Juniata | 12
  Lancaster | 51
  Perry | 13
  York | 41
  ZCTA_CLASSFP distribution (TIGER CLASSFP20)
  B5 | 1726
  ZCTAs without a representative point: 0

=== 5. spot checks (well-known places)
  Bloomsburg | town | Columbia
  Gettysburg | borough | Adams
  Hanover | township | Northampton
  Hanover | township | Washington
  Hanover | township | Lehigh
  Hanover | borough | York
  Hanover | township | Luzerne
  Hanover | township | Beaver
  Harrisburg | city | Dauphin
  Lancaster | township | Butler
  Lancaster | city | Lancaster
  Lancaster | township | Lancaster
  Mechanicsburg | borough | Cumberland
  Philadelphia | city | Philadelphia
  Pittsburgh | city | Allegheny
  York | city | York
  York | township | York
  17010 | Lebanon | 99.99999999999743 | tiger_intpt
  17036 | Dauphin | 99.99999999998958 | tiger_intpt
  17101 | Dauphin | 100.0 | tiger_intpt
  17323 | York | 100.0 | tiger_intpt
  17402 | York | 100.0 | tiger_intpt
  17601 | Lancaster | 99.99999999999558 | tiger_intpt
  18101 | Lehigh | 99.99999999995799 | tiger_intpt
  19522 | Berks | 100.0 | tiger_intpt

```

### 7.3 `qa_extra.py` — identifier formats, geometry validity, ZIP-inside-PA, point-in-own-polygon

```
=== identifier formats
  pa_counties GEOID not 42CCC: 0 []
  pa_mcd GEOID not 42CCCDDDDD or GEOID prefix != CO_FIPS: 0 []
  pa_zcta rows: 1726 ; distinct ZCTA5CE: 1726 ; not 5 digits: 0

=== geometry validity (GEOS IsValid)
  pa_counties  invalid: 0 []
  pa_mcd       invalid: 0 []
  pa_zcta      invalid: 0 []

=== every pa_zcta geometry lies inside Pennsylvania?
  ZIP polygons not fully inside PA (>0.1% outside): 0

=== ZCTA representative point is inside the stored (clipped) polygon?
  representative points outside their own polygon: 0 of 1726

```

### 7.4 ZCTA build statistics (from the build itself)

```
counties in PA+margin window: 243 | PA counties among them: 67
ZCTAs whose envelope hits the PA bbox and that touch a county: 2382
kept (primary county is a PA county): 1726
skipped (touches PA but primary county is another state): 516
representative point is not the Census internal point: 48
representative point sources: [('point_on_surface', 48), ('tiger_intpt', 1678)]
geometries repaired with Buffer(0): 12 ['18054', '18844', '18446', '16407', '17824', '16438', '19529', '18070', '18610', '17222', '15724', '18603']
ZCTAs where the counties in the window covered <99% of the ZCTA area: 313

```

## 8. Sanity against the brief's expected ballparks — two of them were wrong

* **County FIPS in the brief are wrong for two counties.** The brief lists Cumberland `031` and
  Dauphin `035`. Authoritative TIGER2024 `pa_counties`: **Cumberland = 42041, Dauphin = 42043**
  (`031` = Clarion, `035` = Clinton). The eight SMRA counties are Adams 42001, Cumberland 42041,
  Dauphin 42043, Franklin 42055, Juniata 42067, Lancaster 42071, Perry 42099, York 42133. WP-2/WP-4
  must use these, or the map will show Clarion and Clinton instead.
* **"PA has ~2,530 municipalities" and "8 counties ≈ 350-400" are both too high.** This file has
  2,573 PA county subdivisions (2,572 real municipalities + 1 "not defined" residual polygon), and
  the 8 counties hold **308** — independently confirmed 308 by PennDOT/PASDA (§6). Lancaster's 60
  matches its official municipal count. The 350-400 ballpark would have been a red flag for a
  *wrong* definition (e.g. counting census county divisions or school districts), not for this data.
* **ZCTA count**: 1,726 PA ZCTAs. Larger than the "~1,600 ZIP codes in PA" intuition because ZCTA
  geography is not ZIP codes: 2,382 ZCTA polygons touch PA at all and 516 of those belong mainly to
  another state. All 1,726 kept have `ZCTA_CLASSFP = 'B5'` (ZCTA active and in use) — no
  `B4`/`B7` (not assigned / area excluded) classes leaked in. Per target county: Adams 12,
  Cumberland 16, Dauphin 23, Franklin 28, Juniata 12, Lancaster 51, Perry 13, York 41.

## 9. Network fetch tally versus the 15-fetch budget

The budget is written for bulk fetches; taken literally it was exceeded by small metadata probes.
Honest count of HTTP requests made from this machine for WP-3:

* Census (www2.census.gov): **23 requests**, of which **5 were file downloads**
  (`tl_2024_us_county.zip` 80 MiB, `tl_2024_42_cousub.zip` 11 MiB, `tl_2024_us_zcta520.zip` 505 MiB,
  `tl_2020_42_cousub.zip` 10 MiB, `tl_2019_42_cousub.zip` 10 MiB = **625 MiB**) and 2 more full-file
  stream-hashes at 17:09 (613 MiB re-read purely to re-verify the two deleted zips). The rest were
  directory listings and `HEAD` calls used to discover the file naming (§2.1).
  The 505 MiB ZCTA download took **9.09 s** — nowhere near the 10-minute abandon threshold.
* OGC/verification (PASDA, PennDOT, USGS): **27 requests**, all small (largest 157 KiB GetMap).

If the 15 cap is meant strictly for bulk transfers, the count is 5 (+2 re-verifications). If it
means every request, it is 50 and this line is the disclosure.

## 10. What WP-4 / WP-5 should know before using this file

* Use `pa_mcd`, not an online municipal WMS, for anything printed; the online copy is decoration.
* `pa_zcta.INTPTLAT/INTPTLON` are guaranteed strictly inside `pa_zcta` geometry (0 exceptions in
  1,726) — safe for label placement and for point-in-polygon member assignment.
* 246 of the 1,726 ZIP polygons are clipped at the state line (`PA_SHARE_PCT < 100`); if a label is
  placed from the representative point it may sit visually close to the border. 12 ZIPs touch two PA
  counties — check `PA_COUNTIES_TOUCHED` before assuming one ZIP = one county.
* 313 of the 2,382 scanned ZCTAs had <99 % of their own area covered by the counties in the margin
  window; those are ZCTAs reaching outside the 1° buffer or over water. None of the kept PA ZCTAs
  leaks outside PA (QA 7.3: 0 exceptions), so the coverage figure is about the scan window, not
  about holes in the output.
* Counties and MCDs tile each other exactly in TIGER, so an MCD always falls in exactly one county
  (QA check 3: 0 exceptions out of 308 in the 8 target counties; slivers under 0.01 km² ignored).
* The whole point of the offline file: it opens with no network. Do not add an online layer to a
  print layout without a local fallback.

## Appendix A — `build_gpkg_counties_mcd.py` (pa_counties + pa_mcd)

```python
#!/usr/bin/env python3
"""WP-3: build data/boundaries.gpkg (pa_counties, pa_mcd) from TIGER/Line sources.

Sources (already downloaded to data/raw/, see gis/PROVENANCE.md):
  tl_2024_us_county   -> pa_counties (filtered STATEFP='42')
  tl_2024_42_cousub   -> pa_mcd      (all PA county subdivisions)
  tl_2020_42_cousub   -> CENSUSNAME  (name as recorded for the 2020 Census; joined on GEOID)

CRS: EPSG:4269 (NAD83, geographic) throughout - the TIGER source CRS, no reprojection.
"""
import os, sys
from osgeo import ogr, osr
ogr.UseExceptions()

ROOT = '/home/rick/data/research/smraMap'
RAW = os.path.join(ROOT, 'data', 'raw')
OUT = os.path.join(ROOT, 'data', 'boundaries.gpkg')
COUNTY_SHP = os.path.join(RAW, 'tl_2024_us_county', 'tl_2024_us_county.shp')
COUSUB_SHP = os.path.join(RAW, 'tl_2024_42_cousub', 'tl_2024_42_cousub.shp')
COUSUB20_SHP = os.path.join(RAW, 'tl_2020_42_cousub', 'tl_2020_42_cousub.shp')

SRS = osr.SpatialReference()
SRS.ImportFromEPSG(4269)


def s(v):
    return '' if v is None else str(v).strip()


def lsad_type(name, namelsad):
    """Legal-statistical area description text, e.g. 'township', from NAMELSAD."""
    if namelsad and name and namelsad.lower().startswith(name.lower()):
        t = namelsad[len(name):].strip()
        if t:
            return t
    return ''


def add_str(lyr, fld, width=100):
    fd = ogr.FieldDefn(fld, ogr.OFTString)
    fd.SetWidth(width)
    lyr.CreateField(fd)


def build():
    if os.path.exists(OUT):
        os.remove(OUT)
    drv = ogr.GetDriverByName('GPKG')
    ds = drv.CreateDataSource(OUT)

    # ---- county lookup (also used later by the ZCTA step) -------------------
    cds = ogr.Open(COUNTY_SHP)
    clay = cds.GetLayer(0)
    clay.SetAttributeFilter("STATEFP='42'")
    county_name = {}          # COUNTYFP -> NAME
    county_geom = {}          # COUNTYFP -> geom in EPSG:4269
    pa_bnds = []
    lay = ds.CreateLayer('pa_counties', SRS, ogr.wkbMultiPolygon)
    for fld, w in [('GEOID', 5), ('NAME', 100), ('LSAD', 2), ('LSAD_TYPE', 30),
                   ('CLASSFP', 2), ('FUNCSTAT', 1)]:
        add_str(lay, fld, w)
    for fld in ('INTPTLAT', 'INTPTLON'):
        lay.CreateField(ogr.FieldDefn(fld, ogr.OFTReal))
    lay.StartTransaction()
    n = 0
    for f in clay:
        cfp = s(f.GetField('COUNTYFP'))
        g = f.GetGeometryRef()
        county_name[cfp] = s(f.GetField('NAME'))
        county_geom[cfp] = g.Clone()
        nm = s(f.GetField('NAME'))
        nf = ogr.Feature(lay.GetLayerDefn())
        nf.SetField('GEOID', '42' + cfp)
        nf.SetField('NAME', nm)
        nf.SetField('LSAD', s(f.GetField('LSAD')))
        nf.SetField('LSAD_TYPE', lsad_type(nm, s(f.GetField('NAMELSAD'))))
        nf.SetField('CLASSFP', s(f.GetField('CLASSFP')))
        nf.SetField('FUNCSTAT', s(f.GetField('FUNCSTAT')))
        nf.SetField('INTPTLAT', float(s(f.GetField('INTPTLAT'))))
        nf.SetField('INTPTLON', float(s(f.GetField('INTPTLON'))))
        nf.SetGeometry(ogr.ForceToMultiPolygon(g.Clone()))
        lay.CreateFeature(nf)
        n += 1
    lay.CommitTransaction()
    print('pa_counties features:', n)

    # ---- 2020 Census names --------------------------------------------------
    name2020 = {}
    if os.path.exists(COUSUB20_SHP):
        s20 = ogr.Open(COUSUB20_SHP)
        l20 = s20.GetLayer(0)
        for f in l20:
            name2020[s(f.GetField('GEOID'))] = s(f.GetField('NAME'))
    print('2020 census names loaded:', len(name2020))

    # ---- pa_mcd -------------------------------------------------------------
    csds = ogr.Open(COUSUB_SHP)
    slyr = csds.GetLayer(0)
    mlyr = ds.CreateLayer('pa_mcd', SRS, ogr.wkbMultiPolygon)
    for fld, w in [('GEOID', 10), ('NAME', 100), ('CENSUSNAME', 100), ('LSAD', 2),
                   ('LSAD_TYPE', 30), ('CO_NAME', 100), ('CO_FIPS', 5),
                   ('CLASSFP', 2), ('FUNCSTAT', 1)]:
        add_str(mlyr, fld, w)
    for fld in ('INTPTLAT', 'INTPTLON'):
        mlyr.CreateField(ogr.FieldDefn(fld, ogr.OFTReal))
    f_aland = ogr.FieldDefn('ALAND', ogr.OFTInteger64); mlyr.CreateField(f_aland)
    f_awat = ogr.FieldDefn('AWATER', ogr.OFTInteger64); mlyr.CreateField(f_awat)

    mlyr.StartTransaction()
    n = renamed = nomatch = nogeom = 0
    for f in slyr:
        geoid = s(f.GetField('GEOID'))
        nm = s(f.GetField('NAME'))
        cfp = s(f.GetField('COUNTYFP'))
        cn20 = name2020.get(geoid, '')
        if not cn20:
            cn20 = nm
            nomatch += 1
        elif cn20 != nm:
            renamed += 1
        nf = ogr.Feature(mlyr.GetLayerDefn())
        nf.SetField('GEOID', geoid)
        nf.SetField('NAME', nm)
        nf.SetField('CENSUSNAME', cn20)
        nf.SetField('LSAD', s(f.GetField('LSAD')))
        nf.SetField('LSAD_TYPE', lsad_type(nm, s(f.GetField('NAMELSAD'))))
        nf.SetField('CO_NAME', county_name.get(cfp, ''))
        nf.SetField('CO_FIPS', '42' + cfp)
        nf.SetField('CLASSFP', s(f.GetField('CLASSFP')))
        nf.SetField('FUNCSTAT', s(f.GetField('FUNCSTAT')))
        nf.SetField('INTPTLAT', float(s(f.GetField('INTPTLAT')) or 0))
        nf.SetField('INTPTLON', float(s(f.GetField('INTPTLON')) or 0))
        nf.SetField('ALAND', int(s(f.GetField('ALAND')) or 0))
        nf.SetField('AWATER', int(s(f.GetField('AWATER')) or 0))
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            nogeom += 1
        else:
            nf.SetGeometry(ogr.ForceToMultiPolygon(g.Clone()))
        mlyr.CreateFeature(nf)
        n += 1
    mlyr.CommitTransaction()
    print('pa_mcd features:', n, '| CENSUSNAME!=NAME:', renamed,
          '| no 2020 match (fallback NAME):', nomatch, '| empty/NULL geom:', nogeom)

    ds = None
    print('written', OUT)


if __name__ == '__main__':
    build()

```

## Appendix B — `build_gpkg_zcta_v3.py` (pa_zcta)

```python
#!/usr/bin/env python3
"""WP-3 build, pa_zcta layer, v3.

v2 -> v3 changes (both found by QA in qa_extra.py, see gis/PROVENANCE.md):
  * representative point: v2 swapped X/Y in the PointOnSurface fallback, so 48 rows stored
    longitude in INTPTLAT and latitude in INTPTLON. Fixed, and every candidate point is now
    verified with Contains() before it is written.
  * geometry validity: 12 ZIPs that straddle two PA counties assembled into "bowtie"
    multipolygons that GEOS calls invalid. Now repaired with Buffer(0) when the repair
    changes area by less than 1e-6 relative, and the repaired ZIPs are listed.

Method (unchanged from v2), for one nationwide ZCTA:
  1. intersect it with every county whose envelope touches it (PA + a 1 degree margin,
     243 counties loaded from tl_2024_us_county.shp);
  2. areas of those intersections are compared in EPSG:5070 (Albers equal area), and the
     axis-order trap is avoided with SetAxisMappingStrategy(OAMS_TRADITIONAL_GIS_ORDER);
  3. PRIMARY county = largest-area county anywhere in the US. Keep the ZCTA as a PA ZCTA
     only when that county's STATEFP is 42 - one rule that fixes both directions of the
     cross-border problem (tiny PA tails of neighbouring-state ZIPs out, small but wholly
     PA ZIPs in);
  4. stored geometry = union of the per-county intersections restricted to PA counties.
     Because the 67 PA county polygons tile the state exactly, that union IS the ZCTA
     clipped to Pennsylvania, so no separate state outline is needed.
"""
import sys
from osgeo import ogr, osr

ogr.UseExceptions()

GPKG = '/home/rick/data/research/smraMap/data/boundaries.gpkg'
CTY_SHP = '/home/rick/data/research/smraMap/data/raw/tl_2024_us_county/tl_2024_us_county.shp'
ZCTA_SHP = '/home/rick/data/research/smraMap/data/raw/tl_2024_us_zcta520/tl_2024_us_zcta520.shp'
MARGIN = (-81.6, 38.7, -73.6, 43.6)          # PA bbox (-80.52 39.71 -74.68 42.52) + 1 degree

S4269 = osr.SpatialReference(); S4269.ImportFromEPSG(4269)
S5070 = osr.SpatialReference(); S5070.ImportFromEPSG(5070)
for s in (S4269, S5070):
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)   # lon,lat as stored in SHP
TO5070 = osr.CoordinateTransformation(S4269, S5070)


def area_km2(g):
    """Area in km2, or 0 for anything that is not a surface.

    TIGER ZCTA/county Intersection() returns 'Multi LineString' when a ZIP only touches a
    county border, and Geometry.Area() on a line makes GDAL warn and the later
    AddGeometry() fail with 'Unsupported geometry type'. Treating non-surfaces as 0 area
    is what keeps those contacts out of the layer.
    """
    if g is None or g.IsEmpty():
        return 0.0
    t = ogr.GeometryTypeToName(g.GetGeometryType())
    if 'Polygon' not in t and 'Surface' not in t:
        return 0.0
    gg = ogr.ForceToMultiPolygon(g.Clone())
    gg.Transform(TO5070)
    return gg.GetArea() / 1e6


def to_multipolygon(geoms):
    mp = ogr.Geometry(ogr.wkbMultiPolygon)
    for g in geoms:
        if g is None or g.IsEmpty():
            continue
        m = ogr.ForceToMultiPolygon(g.Clone())
        for i in range(m.GetGeometryCount()):
            mp.AddGeometry(m.GetGeometryRef(i))
    return mp


def repair(g):
    """Fix polygons GEOS rejects - typically two county pieces of one ZIP touching at a
    single point, which is an invalid 'bowtie'. Buffer(0) snaps them together without
    changing area. Returns (geometry, was_repaired); a repair that moved more than 1e-6 of
    the area is rejected, because a wrong polygon is worse than an invalid one."""
    if g.IsValid():
        return g, False
    fixed = g.Buffer(0)
    if fixed is None or fixed.IsEmpty():
        return g, False
    if fixed.GetGeometryName() != 'MULTIPOLYGON':
        fixed = to_multipolygon([fixed])
    a0, a1 = g.GetArea(), fixed.GetArea()
    if a0 and abs(a1 - a0) / a0 > 1e-6:
        return g, False
    return fixed, fixed.IsValid()


def choose_rep_point(clipped, tiger, primary_geom):
    """Return (lon, lat, source, tiger_point_inside_primary_county).

    Prefer the Census internal point (INTPTLON20/INTPTLAT20), which the Census guarantees is
    inside the unclipped ZCTA. It has to be dropped when it lands outside PA (ZIPs whose
    seat is in a neighbouring state) or exactly on the clipped boundary, because WP-4 places
    labels and hit-tests with it. Fallbacks are tried in order and each one is verified with
    Contains(), so the stored point is always strictly inside the stored polygon.
    """
    in_primary = 0
    if tiger is not None:
        tlon, tlat = tiger
        pt = ogr.Geometry(ogr.wkbPoint)
        pt.AddPoint_2D(tlon, tlat)
        if primary_geom.Contains(pt):
            in_primary = 1
        if clipped.Contains(pt):
            return tlon, tlat, 'tiger_intpt', in_primary
    parts = [clipped.GetGeometryRef(i).Clone() for i in range(clipped.GetGeometryCount())]
    parts.sort(key=lambda p: p.GetArea(), reverse=True)
    cands = [('point_on_surface', clipped)]
    if parts:
        cands += [('point_on_surface_part', parts[0]),
                  ('centroid_part', parts[0]),
                  ('shrunk_part_centroid', parts[0].Buffer(-1e-7))]
    for label, g in cands:
        if g is None or g.IsEmpty():
            continue
        pos = g.PointOnSurface() if 'surface' in label else g.Centroid()
        if pos is None or pos.IsEmpty():
            continue
        pt = ogr.Geometry(ogr.wkbPoint)
        pt.AddPoint_2D(pos.GetX(), pos.GetY())
        if clipped.Contains(pt):
            return pos.GetX(), pos.GetY(), label, in_primary
    return None, None, 'none', in_primary


def main():
    # ---- counties in the PA + 1 degree margin window -----------------------
    cds = ogr.Open(CTY_SHP)
    clay = cds.GetLayer(0)
    clay.SetSpatialFilterRect(*MARGIN)
    counties = []                        # fips, name, state, geom, env
    for c in clay:
        g = c.GetGeometryRef()
        if g is None or g.IsEmpty():
            continue
        g = g.Buffer(0) if not g.IsValid() else g.Clone()
        minx, maxx, miny, maxy = g.GetEnvelope()
        counties.append(dict(fips=c.GetField('GEOID'), name=c.GetField('NAME'),
                             state=c.GetField('STATEFP'), geom=g,
                             env=(minx, maxx, miny, maxy)))
    print('counties in PA+margin window:', len(counties),
          '| PA counties among them:', sum(1 for x in counties if x['state'] == '42'))

    # ---- output layer ------------------------------------------------------
    ds = ogr.Open(GPKG, 1)
    if ds.GetLayerByName('pa_zcta'):
        ds.DeleteLayer('pa_zcta')
    zlyr = ds.CreateLayer('pa_zcta', S4269, ogr.wkbMultiPolygon)
    for fld, w in [('ZCTA5CE', 5), ('PRIMARY_COUNTY_NAME', 60), ('PRIMARY_COUNTY_FIPS', 5),
                   ('PRIMARY_STATE_FIPS', 2), ('REPPOINT_SOURCE', 24), ('ZCTA_CLASSFP', 2)]:
        fd = ogr.FieldDefn(fld, ogr.OFTString); fd.SetWidth(w); zlyr.CreateField(fd)
    for fld in ('INTPTLAT', 'INTPTLON', 'ZCTA_AREA_KM2', 'PA_AREA_KM2', 'PA_SHARE_PCT',
                'PRIMARY_COUNTY_SHARE_PCT'):
        fd = ogr.FieldDefn(fld, ogr.OFTReal); fd.SetWidth(20); fd.SetPrecision(6)
        zlyr.CreateField(fd)
    for fld in ('PA_COUNTIES_TOUCHED', 'INTPT_IN_PRIMARY'):
        zlyr.CreateField(ogr.FieldDefn(fld, ogr.OFTInteger))

    # ---- scan the nationwide ZCTA layer ------------------------------------
    zds = ogr.Open(ZCTA_SHP)
    zsrc = zds.GetLayer(0)
    zsrc.SetSpatialFilterRect(-80.52, 39.71, -74.68, 42.52)   # PA bbox, small margin

    zlyr.StartTransaction()
    seen = kept = skipped = fallback = partial_cover = 0
    repaired, rep_sources = [], {}
    for f in zsrc:
        seen += 1
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            continue
        zminx, zmaxx, zminy, zmaxy = g.GetEnvelope()
        areas, parts = {}, {}
        for c in counties:
            cminx, cmaxx, cminy, cmaxy = c['env']
            if zmaxx < cminx or zminx > cmaxx or zmaxy < cminy or zminy > cmaxy:
                continue
            if not g.Intersects(c['geom']):
                continue
            inter = g.Intersection(c['geom'])       # once: area and clipped piece
            a = area_km2(inter)
            if a > 0:
                areas[c['fips']] = a
                parts[c['fips']] = (c, inter)
        if not areas:
            continue                               # boundary-only contact or outside PA
        zcta_area = area_km2(g)
        if zcta_area > 0 and sum(areas.values()) < 0.99 * zcta_area:
            partial_cover += 1
        primary_fips = max(areas, key=areas.get)
        c_primary, inter_primary = parts[primary_fips]
        if c_primary['state'] != '42':
            skipped += 1
            continue
        zcta_id = str(f.GetField('GEOID20') or f.GetField('ZCTA5CE20'))
        pa_area = sum(a for k, a in areas.items() if k.startswith('42'))
        clipped = to_multipolygon([parts[k][1] for k in areas if k.startswith('42')])
        clipped, was_repaired = repair(clipped)
        if was_repaired:
            repaired.append(zcta_id)

        ilat = str(f.GetField('INTPTLAT20') or '').strip()
        ilon = str(f.GetField('INTPTLON20') or '').strip()
        try:
            tiger = (float(ilon), float(ilat))
        except ValueError:
            tiger = None
        plon, plat, rep_src, in_primary = choose_rep_point(clipped, tiger, c_primary['geom'])
        if rep_src != 'tiger_intpt':
            fallback += 1
        rep_sources[rep_src] = rep_sources.get(rep_src, 0) + 1

        nf = ogr.Feature(zlyr.GetLayerDefn())
        nf.SetField('ZCTA5CE', zcta_id)
        nf.SetField('PRIMARY_COUNTY_NAME', c_primary['name'])
        nf.SetField('PRIMARY_COUNTY_FIPS', primary_fips)
        nf.SetField('PRIMARY_STATE_FIPS', c_primary['state'])
        nf.SetField('INTPTLAT', plat)
        nf.SetField('INTPTLON', plon)
        nf.SetField('ZCTA_AREA_KM2', zcta_area)
        nf.SetField('PA_AREA_KM2', pa_area)
        nf.SetField('PA_SHARE_PCT', min(100.0, 100.0 * pa_area / zcta_area if zcta_area else 0.0))
        nf.SetField('PRIMARY_COUNTY_SHARE_PCT',
                    min(100.0, 100.0 * areas[primary_fips] / sum(areas.values())))
        nf.SetField('PA_COUNTIES_TOUCHED', sum(1 for k in areas if k.startswith('42')))
        nf.SetField('INTPT_IN_PRIMARY', in_primary)
        nf.SetField('REPPOINT_SOURCE', rep_src)
        nf.SetField('ZCTA_CLASSFP', str(f.GetField('CLASSFP20') or ''))
        nf.SetGeometry(clipped)
        zlyr.CreateFeature(nf)
        nf = None
        kept += 1
    zlyr.CommitTransaction()
    zlyr.SyncToDisk()
    print('ZCTAs whose envelope hits the PA bbox and that touch a county:', seen)
    print('kept (primary county is a PA county):', kept)
    print('skipped (touches PA but primary county is another state):', skipped)
    print('representative point is not the Census internal point:', fallback)
    print('representative point sources:', sorted(rep_sources.items()))
    print('geometries repaired with Buffer(0):', len(repaired), repaired)
    print('ZCTAs where the counties in the window covered <99% of the ZCTA area:', partial_cover)


if __name__ == '__main__':
    main()

```

## Appendix C — QA scripts

```python
#!/usr/bin/env python3
"""WP-3 QA checks.  Prints paste-ready output for gis/PROVENANCE.md."""
from osgeo import ogr, osr
ogr.UseExceptions()

GPKG = '/home/rick/data/research/smraMap/data/boundaries.gpkg'
TARGETS = ['Adams', 'Cumberland', 'Dauphin', 'Franklin', 'Juniata', 'Lancaster', 'Perry', 'York']

S4269 = osr.SpatialReference(); S4269.ImportFromEPSG(4269)
S4269.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
S5070 = osr.SpatialReference(); S5070.ImportFromEPSG(5070)
S5070.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
TO5070 = osr.CoordinateTransformation(S4269, S5070)


def sql(ds, q):
    lyr = ds.GetLayerByName('pa_counties')          # any layer, we use full SQL below
    return ds.ExecuteSQL(q, None, 'SQLite')


def show(rs, cols):
    rs.ResetReading()
    for f in rs:
        print('  ' + ' | '.join(str(f.GetField(c)) for c in cols))


ds = ogr.Open(GPKG)

print('=== 0. layers / CRS / geometry type')
for i in range(ds.GetLayerCount()):
    ly = ds.GetLayer(i)
    srs = ly.GetSpatialRef()
    print('  %-12s features=%-6d geom=%-12s EPSG:%s' %
          (ly.GetName(), ly.GetFeatureCount(),
           ogr.GeometryTypeToName(ly.GetGeomType()).replace(' ', ''),
           srs.GetAuthorityCode(None) if srs else 'none'))

print()
print("=== 1. SELECT CO_FIPS, CO_NAME, COUNT(*) FROM pa_mcd GROUP BY ... for the 8 target counties")
rs = sql(ds, "SELECT CO_FIPS, CO_NAME, COUNT(*) AS n FROM pa_mcd "
             "WHERE CO_NAME IN ('Adams','Cumberland','Dauphin','Franklin','Juniata','Lancaster','Perry','York') "
             "GROUP BY CO_FIPS, CO_NAME ORDER BY CO_NAME;")
show(rs, ['CO_FIPS', 'CO_NAME', 'n'])
tot = sql(ds, "SELECT COUNT(*) AS t FROM pa_mcd WHERE CO_NAME IN "
              "('Adams','Cumberland','Dauphin','Franklin','Juniata','Lancaster','Perry','York');")
tot.ResetReading()
for f in tot:
    print('  TOTAL municipalities in the 8 target counties: %d' % f.GetField('t'))
allc = sql(ds, "SELECT COUNT(*) AS t FROM pa_mcd;")
allc.ResetReading()
for f in allc:
    print('  TOTAL pa_mcd features (all 67 counties): %d' % f.GetField('t'))
lst = sql(ds, "SELECT LSAD_TYPE, COUNT(*) AS n FROM pa_mcd WHERE CO_NAME IN "
              "('Adams','Cumberland','Dauphin','Franklin','Juniata','Lancaster','Perry','York') "
              "GROUP BY LSAD_TYPE ORDER BY n DESC;")
print('  --- by type in the 8 counties')
show(lst, ['LSAD_TYPE', 'n'])

print()
print('=== 2. NULL / empty geometry')
for ly in ('pa_counties', 'pa_mcd', 'pa_zcta'):
    rs = sql(ds, "SELECT COUNT(*) AS n FROM %s WHERE geom IS NULL;" % ly)
    rs.ResetReading()
    nulls = list(rs)[0].GetField('n')
    layer = ds.GetLayerByName(ly)
    layer.ResetReading()
    empty = 0
    for f in layer:
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            empty += 1
    print('  %-12s geom IS NULL = %d ; NULL-or-empty (GEOS) = %d' % (ly, nulls, empty))

print()
print('=== 3. does every pa_mcd feature in a target county fall inside exactly one county?')
cl = ds.GetLayerByName('pa_counties')
counties = []
for c in cl:
    g = c.GetGeometryRef()
    if not g.IsValid():
        g = g.Buffer(0)
    counties.append((c.GetField('GEOID'), c.GetField('NAME'), g.Clone(), g.GetEnvelope()))
by_name = dict((n, (fid, g, e)) for fid, n, g, e in counties if n in TARGETS)
ml = ds.GetLayerByName('pa_mcd')
exceptions = []
checked = 0
for m in ml:
    home = m.GetField('CO_NAME')
    if home not in TARGETS:
        continue
    g = m.GetGeometryRef()
    if g is None or g.IsEmpty():
        continue
    checked += 1
    minx, maxx, miny, maxy = g.GetEnvelope()
    hits = []
    for fid, cname, cg, (cminx, cmaxx, cminy, cmaxy) in counties:
        if maxx < cminx or minx > cmaxx or maxy < cminy or miny > cmaxy:
            continue
        if not g.Intersects(cg):
            continue
        inter = g.Intersection(cg)
        if inter is None or inter.IsEmpty():
            continue
        gg = ogr.ForceToMultiPolygon(inter.Clone())
        gg.Transform(TO5070)
        a = gg.GetArea() / 1e6
        if a > 0.01:                      # ignore hairline slivers < 1 hectare
            hits.append((cname, a))
    if len(hits) != 1 or hits[0][0] != home:
        exceptions.append((m.GetField('GEOID'), m.GetField('NAME'), home,
                           ', '.join('%s %.2f km2' % h for h in sorted(hits, key=lambda x: -x[1]))))
print('  pa_mcd features in the 8 target counties checked: %d' % checked)
print('  features NOT inside exactly one county: %d' % len(exceptions))
for e in exceptions[:25]:
    print('   %-12s %-28s home=%-12s %s' % e)

print()
print('=== 4. pa_zcta sanity')
rs = sql(ds, "SELECT COUNT(*) AS n, MIN(PA_AREA_KM2) AS mn, MAX(PA_AREA_KM2) AS mx FROM pa_zcta;")
rs.ResetReading()
for f in rs:
    print('  ZCTA polygons: %d ; PA area min %.3f km2 max %.1f km2' % (f.GetField('n'), f.GetField('mn'), f.GetField('mx')))
rs = sql(ds, "SELECT COUNT(*) AS n FROM pa_zcta WHERE PA_SHARE_PCT < 99.9;")
rs.ResetReading()
print('  clipped because part of the ZIP lies outside PA:', list(rs)[0].GetField('n'))
rs = sql(ds, "SELECT COUNT(*) AS n FROM pa_zcta WHERE PA_COUNTIES_TOUCHED > 1;")
rs.ResetReading()
print('  ZIPs touching more than one PA county:', list(rs)[0].GetField('n'))
rs = sql(ds, "SELECT COUNT(*) AS n FROM pa_zcta WHERE INTPT_IN_PRIMARY = 0;")
rs.ResetReading()
print('  representative point NOT inside the primary county:', list(rs)[0].GetField('n'))
rs = sql(ds, "SELECT REPPOINT_SOURCE, COUNT(*) AS n FROM pa_zcta GROUP BY REPPOINT_SOURCE;")
show(rs, ['REPPOINT_SOURCE', 'n'])
rs = sql(ds, "SELECT PRIMARY_COUNTY_NAME, COUNT(*) AS n FROM pa_zcta "
             "WHERE PRIMARY_COUNTY_NAME IN ('Adams','Cumberland','Dauphin','Franklin','Juniata','Lancaster','Perry','York') "
             "GROUP BY PRIMARY_COUNTY_NAME ORDER BY PRIMARY_COUNTY_NAME;")
print('  ZCTAs by primary county (8 targets)')
show(rs, ['PRIMARY_COUNTY_NAME', 'n'])
rs = sql(ds, "SELECT ZCTA_CLASSFP, COUNT(*) AS n FROM pa_zcta GROUP BY ZCTA_CLASSFP;")
print('  ZCTA_CLASSFP distribution (TIGER CLASSFP20)')
show(rs, ['ZCTA_CLASSFP', 'n'])
rs = sql(ds, "SELECT COUNT(*) AS n FROM pa_zcta WHERE INTPTLAT IS NULL OR INTPTLON IS NULL;")
rs.ResetReading()
print('  ZCTAs without a representative point:', list(rs)[0].GetField('n'))

print()
print('=== 5. spot checks (well-known places)')
rs = sql(ds, "SELECT NAME, LSAD_TYPE, CO_NAME FROM pa_mcd WHERE NAME IN "
             "('Philadelphia','Pittsburgh','Harrisburg','Lancaster','York','Gettysburg','Hershey','Hanover','Mechanicsburg','Bloomsburg') "
             "ORDER BY NAME;")
show(rs, ['NAME', 'LSAD_TYPE', 'CO_NAME'])
rs = sql(ds, "SELECT ZCTA5CE, PRIMARY_COUNTY_NAME, PA_SHARE_PCT, REPPOINT_SOURCE FROM pa_zcta "
             "WHERE ZCTA5CE IN ('17101','17010','17402','17601','17323','17036','19522','18101') ORDER BY ZCTA5CE;")
show(rs, ['ZCTA5CE', 'PRIMARY_COUNTY_NAME', 'PA_SHARE_PCT', 'REPPOINT_SOURCE'])

```

```python
#!/usr/bin/env python3
"""WP-3 extra QA: identifier formats, geometry validity, ZIP containment in PA."""
from osgeo import ogr, osr
ogr.UseExceptions()
GPKG = '/home/rick/data/research/smraMap/data/boundaries.gpkg'
S4269 = osr.SpatialReference(); S4269.ImportFromEPSG(4269)
S4269.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
S5070 = osr.SpatialReference(); S5070.ImportFromEPSG(5070)
S5070.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
TO = osr.CoordinateTransformation(S4269, S5070)
ds = ogr.Open(GPKG)


def km2(g):
    gg = ogr.ForceToMultiPolygon(g.Clone()); gg.Transform(TO); return gg.GetArea() / 1e6

print('=== identifier formats')
c = ds.GetLayerByName('pa_counties')
bad = [f.GetField('GEOID') for f in c if len(str(f.GetField('GEOID'))) != 5
       or not str(f.GetField('GEOID')).startswith('42')]
print('  pa_counties GEOID not 42CCC:', len(bad), bad[:5])
m = ds.GetLayerByName('pa_mcd')
bad = []
for f in m:
    g, cf = str(f.GetField('GEOID')), str(f.GetField('CO_FIPS'))
    if len(g) != 10 or not g.isdigit() or g[:5] != cf:
        bad.append((g, cf, f.GetField('NAME')))
print('  pa_mcd GEOID not 42CCCDDDDD or GEOID prefix != CO_FIPS:', len(bad), bad[:5])
z = ds.GetLayerByName('pa_zcta')
zc = [str(f.GetField('ZCTA5CE')) for f in z]
print('  pa_zcta rows: %d ; distinct ZCTA5CE: %d ; not 5 digits: %d'
      % (len(zc), len(set(zc)), sum(1 for x in zc if len(x) != 5 or not x.isdigit())))

print()
print('=== geometry validity (GEOS IsValid)')
for name in ('pa_counties', 'pa_mcd', 'pa_zcta'):
    ly = ds.GetLayerByName(name); ly.ResetReading()
    inv = [f.GetField(0) for f in ly if not f.GetGeometryRef().IsValid()]
    print('  %-12s invalid: %d %s' % (name, len(inv), inv[:5]))

print()
print('=== every pa_zcta geometry lies inside Pennsylvania?')
cl = ds.GetLayerByName('pa_counties')
cty = []
for c in cl:
    g = c.GetGeometryRef()
    cty.append((c.GetField('NAME'), g.Clone(), g.GetEnvelope()))
ly = ds.GetLayerByName('pa_zcta'); ly.ResetReading()
outside = []
for f in ly:
    g = f.GetGeometryRef()
    minx, maxx, miny, maxy = g.GetEnvelope()
    inter = None
    for name, cg, (a, b, c_, d_) in cty:
        if maxx < a or minx > b or maxy < c_ or miny > d_:
            continue
        piece = g.Intersection(cg)
        if piece is None or piece.IsEmpty():
            continue
        inter = piece if inter is None else inter.Union(piece)
    if inter is None:
        outside.append((f.GetField('ZCTA5CE'), 'no county overlap at all', 0.0))
        continue
    tot, inside = km2(g), km2(inter)
    if tot and inside / tot < 0.999:
        outside.append((f.GetField('ZCTA5CE'), 'leaks out of PA', 100.0 * (1 - inside / tot)))
print('  ZIP polygons not fully inside PA (>0.1%% outside): %d' % len(outside))
for o in outside[:10]:
    print('   ', o)

print()
print('=== ZCTA representative point is inside the stored (clipped) polygon?')
ly = ds.GetLayerByName('pa_zcta'); ly.ResetReading()
miss = 0
for f in ly:
    pt = ogr.Geometry(ogr.wkbPoint)
    pt.AddPoint_2D(f.GetField('INTPTLON'), f.GetField('INTPTLAT'))
    if not f.GetGeometryRef().Contains(pt):
        miss += 1
print('  representative points outside their own polygon: %d of %d' % (miss, ly.GetFeatureCount()))

```


---

# 11. WP-3b addendum — PennDOT municipality layer (`data/pa_municipalities.gpkg`)

Added 2026-11-25T21:05-22:40 -05:00 under `briefs/WP3B.md`. This section does not restate §1-§10;
it covers only the second municipality source and the Census-vs-PennDOT comparison.
`data/boundaries.gpkg` was opened **read-only** throughout (`ogr.Open(path, 0)`); nothing in this
work wrote to it. `data/smra_coverage.qgz` was never opened.

## 11.1 Sources

Primary (schema matches `briefs/WP3B.md`; this is the layer whose fields are the brief's names):

```
GET https://gis.penndot.pa.gov/arcgis/rest/services/opendata/municipalboundaries/MapServer/0
    ?where=FIPS_COUNTY_CODE='<ccc>'&outFields=*&returnGeometry=true&outSR=4326
    &resultRecordCount=2000&f=geoJSON          8 requests, all HTTP 200, 2026-11-25T21:51:00..05 -05:00
layer metadata: name "municipalboundaries", esriGeometryPolygon, spatialReference wkid 102100
                (latestWkid 3857), maxRecordCount 2000, objectIdField OBJECTID,
                supportedQueryFormats "JSON, geoJSON, PBF", statewide feature count 2567 (returnCountOnly)
```

| file (in `data/raw/penndot_municipalboundaries/`) | HTTP | bytes | features |
|---|---|---|---|
| `42001_Adams.geojson` | 200 | 1,406,531 | 34 |
| `42041_Cumberland.geojson` | 200 | 515,094 | 33 |
| `42043_Dauphin.geojson` | 200 | 483,650 | 40 |
| `42055_Franklin.geojson` | 200 | 887,532 | 22 |
| `42067_Juniata.geojson` | 200 | 279,067 | 17 |
| `42071_Lancaster.geojson` | 200 | 3,138,127 | 60 |
| `42099_Perry.geojson` | 200 | 334,112 | 30 |
| `42133_York.geojson` | 200 | 2,492,484 | 72 |

SHA-256 of what was ingested (`SHA256SUMS.txt` is stored next to the files):

```
291d5abf148d84d59ac4ee8ff6735c50031cd08402dff288730c6b1f2c2fa680  42001_Adams.geojson
68e97d32dd738da11c309086fd7e4e15ec1b21aed6188e924d0afec6a3f6cf87  42041_Cumberland.geojson
ea20a556190ed3d241b8e1044404bd599a4d77468682e41a09c9005ab088a6c9  42043_Dauphin.geojson
4295946bad96ffaf6aa6528d28ad10f837d6c0e04c78a3fbd13e8184c7580de7  42055_Franklin.geojson
52b42dcba07b596d17484e3c4482d7c6d7ea29bf2b422b7f076ba29e6a49d706  42067_Juniata.geojson
ff599fab858b1727025e9f9ed22b802ea6d39396f3014965943ecfa931fd3981  42071_Lancaster.geojson
f5f7c1d95c944db8c2be4ceb4326aeaa0dc5279644ae5161dc9ddacf2e341b6d  42099_Perry.geojson
49b50419da2e100c5eec3206d99c804e393b291fdb3dedb8527387f313452e0f  42133_York.geojson
```

Secondary/mirror, fetched at 21:15 before this brief arrived, same 308 features, **deleted** after
the primary set superseded it (schema differs: PASDA truncates names to
`MUNICIPAL1 / FIPS_MUN_C / COUNTY_NAM / CLASS_OF_M`), kept here so the mirror is byte-checkable:

```
GET https://mapservices.pasda.psu.edu/server/rest/services/pasda/PennDOT/MapServer/10/query
    ?where=FIPS_COUNTY_CODE='<ccc>'&outFields=*&returnGeometry=true&f=geoJSON   8 x HTTP 200, 9,258,135 B total
0283e9d5e1abaa6fbeddc6063d709b7cc3c572130fce5c508280ce085142c0b1  001_Adams.geojson      1371950 B
6ddddf4e02e1c9e4b05f29d8e79f2ffa64d4552cd7e207cfbf672d0b260e2eb8  041_Cumberland.geojson  508563 B
14e6f89d81ac8462e6820e3ec9b356c121266c2f5d11f5aa2609877cba9de54d  043_Dauphin.geojson     475553 B
8720fe31b428cdad5d7584e1b733097478bb013b5bd1ed3bf518b8396ddd7d06  055_Franklin.geojson    867756 B
8871b8492f70fdfb7c923a43962126e9afe37b13d64afadace021cc7651973f6  067_Juniata.geojson     240082 B
0dd0b58bd314aaba8986b6690251d44d2d82788aa477044c2a23233ea67ed168  071_Lancaster.geojson  3021564 B
b485e6a83c557fa2e5e4224daa235ae3c8b9bea526d993e9d1fd00e79b394f22  099_Perry.geojson       334761 B
987f70fd16065a0617b7000d7767e79e0ab105f201a6394f10e8869a3b90f326  133_York.geojson       2437906 B
```

Pagination: statewide count is 2,567 against `maxRecordCount` 2,000, so a single statewide query
**would** truncate. The per-county queries returned at most 72 features and no
`exceededTransferLimit` member, so no pagination was needed here; a future statewide pull must page
with `resultRecordCount`/`resultOffset`.

Attribution: the service's own metadata says `copyrightText: "Pennsylvania Department of
Transportation"` and describes the data as derived from the PennDOT Type 10 general highway map
series / PA Bureau of Municipal Services (see §6). Licence terms were not re-fetched. Use
`Municipal boundaries (labels/attributes): PennDOT / PASDA, Pa Municipalities 2026_07`.

## 11.2 Build commands (complete)

```bash
# per-county download loop (see 11.1 for the URL), then:
ogr2ogr -f GPKG -nln penndot_municipalities -nlt MULTIPOLYGON -a_srs EPSG:4269 \
        data/pa_municipalities.gpkg data/raw/penndot_municipalboundaries/42001_Adams.geojson
for f in data/raw/penndot_municipalboundaries/420[4-9]*.geojson data/raw/penndot_municipalboundaries/421*.geojson; do
  ogr2ogr -f GPKG -update -append -nln penndot_municipalities -nlt MULTIPOLYGON -a_srs EPSG:4269 \
          data/pa_municipalities.gpkg "$f"
done
# then the LABEL field (Appendix D.2) and the comparison (Appendix D.1)
ogrinfo -so data/pa_municipalities.gpkg penndot_municipalities
```

`-a_srs EPSG:4269` rationale: GeoJSON carries no CRS member; the numbers are WGS84 lon/lat because
`outSR=4326` was requested from an ESRI:102100 service. Declaring 4269 keeps every layer in this
project in one CRS; the NAD83/WGS84 realisation difference is sub-metre. Verified degrees, not
metres: first Cumberland feature spans x -77.2466..-77.1711, y 40.1807..40.2194.

## 11.3 Join and naming facts (measured, 2026-11-25)

* `GEOID` = `'42' || FIPS_COUNTY_CODE || FIPS_MUN_CODE`; join to `pa_mcd.GEOID`: **308/308, 100 %**,
  0 unmatched either side.
* `FIPS_COUNTY_CODE` is 3 chars. `where="FIPS_COUNTY_CODE='42041'"` returns **HTTP 200 + empty
  FeatureCollection** (42 bytes, identical SHA-256 `ed778c73ea51338d6576fb5992b189f2b94d9f3d5e199f46c1af520d6b0b3e6c`
  for all 8 queries) — a silent zero, not an error.
* `FIPS_MUN_CODE` is **not** unique across the AOI: `70352` appears in 42041 and 42055.
* Names: 308/308 raw strings differ (PennDOT ALL CAPS); **1** differs after case/period
  normalisation (GEOID `4207151656`: Census `Mount Joy` vs PennDOT `MT JOY`); **0** differ once
  `LABEL` expands `MT`→`Mount` / `ST`→`St.` and title-cases.
  `LABEL` is derived, in this file only; the source fields are untouched.
* Class: PennDOT `1TWP` 11 + `2TWP` 180 == Census `township` 191; `BORO` 114 == `borough` 114;
  `CITY` 3 == `city` 3.
* Gotcha (GDAL/SWIG, explains an earlier WP-3 note): `for f in ogr.Open(p).GetLayer('x')` raises
  `TypeError: in method 'Layer_ResetReading', argument 1 of type 'OGRLayerShadow *'` because the
  datasource object is garbage-collected while its layer is being iterated. Always bind the
  datasource to a name first.

## 11.4 Geometry agreement, measured in EPSG:5070

Total symmetric difference over the 308 joined pairs **143.0 km2 / 13,660.0 km2 union = 1.047 %**.
Per county (symdiff km2, union km2, %): Adams 7.6 / 1355.3 / 0.557 - Cumberland 17.0 / 1434.2 /
1.182 - Dauphin 19.4 / 1451.4 / 1.334 - Franklin 10.6 / 2006.7 / 0.527 - Juniata 6.6 / 1022.3 /
0.648 - Lancaster 18.3 / 2555.8 / 0.714 - Perry 33.3 / 1458.4 / 2.283 - York 30.4 / 2375.9 / 1.278.
Largest single pairs: Buffalo (Perry) 3.18 km2 of 52.24, Upper Paxton (Dauphin) 3.08 of 80.89,
Carroll (Perry) 2.43 of 89.45. Pairs above 5 km2: 0; above 1 km2: 33; median 0.2595 km2.
PennDOT/Census area ratio by class - 1TWP median 0.9992 (0.992..1.021), 2TWP median 0.9999
(0.969..1.043), BORO median 1.0002 (0.929..1.324), CITY median 0.9975 (0.982..1.001).

Operator-point test (`qrz_cache.json`, 279 entries, 278 with coordinates, 254 records / 235 distinct
positions inside the AOI bbox): 229 positions agree, **1 disagrees (3 operator records, all
`zip_centroid`)**, 3 positions are inside Census MCDs but outside the 8-county PennDOT extract
(Butler / Mifflin / Lebanon), 1 position is inside PennDOT Mechanicsburg and on a TIGER boundary
(distance 0.0 m to the nearest Census polygon edge, rounding at the 6th decimal flips it). The
disagreeing position is the ZIP-17050 centroid: 31.7 m inside Census Hampden Twp, 0.0 m from the
PennDOT Mechanicsburg borough boundary; Mechanicsburg symdiff 0.27 km2 = 4.2 % of that borough.
**0 of the 224 `exact_pin` operator records change municipality.**
Independent denser check with 196 `pa_zcta` representative points in the same 8 counties: 195 same
municipality, 1 differ and that difference is only the `MT JOY` spelling.

## 11.5 Decision recorded here

Polygon source stays `pa_mcd` (TIGER 2024, `data/boundaries.gpkg`); PennDOT supplies **labels and
municipal attributes** (`LABEL`, `CLASS_OF_MUNIC`, `PSD_CODE`, `DCED_ID`, `FIPS_MUN_POP_2020`)
joined on `GEOID`. Full reasoning in `gis/STATUS_WP3B.md`. Swapping geometry would move 3
ZIP-centroid operator records between Hampden Twp and Mechanicsburg boro and would break the
shared-vertex tiling between counties, MCDs and ZCTAs in the offline file.

## Appendix D - WP-3b scripts (verbatim)

### D.1 `analyze.py` - counts, join, names, symmetric difference

```python
#!/usr/bin/env python3
"""WP-3b cross-check: PennDOT municipality layer vs TIGER 2024 pa_mcd (READ-ONLY on
boundaries.gpkg) plus operator-point assignment agreement and symmetric-difference areas."""
import json, os, collections, re
from osgeo import ogr, osr
ogr.UseExceptions()

ROOT = '/home/rick/data/research/smraMap'
AOI = {'42001': 'Adams', '42041': 'Cumberland', '42043': 'Dauphin', '42055': 'Franklin',
       '42067': 'Juniata', '42071': 'Lancaster', '42099': 'Perry', '42133': 'York'}
WS = osr.SpatialReference(); WS.ImportFromEPSG(5070)
WS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
GS = osr.SpatialReference(); GS.ImportFromEPSG(4269)
GS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
XT = osr.CoordinateTransformation(GS, WS)


def area_m2(g):
    g = g.Clone(); g.Transform(XT); return g.GetArea()


def repair(g):
    if g.IsValid():
        return g
    f = g.Buffer(0)
    if f is None or area_m2(f) <= 0 or abs(area_m2(f) - area_m2(g)) / max(area_m2(g), 1.0) > 1e-6:
        return g
    return f


# ---------------------------------------------------------------- load PennDOT layer
pd_ds = ogr.Open(os.path.join(ROOT, 'data/pa_municipalities.gpkg'))
pd_ly = pd_ds.GetLayer('penndot_municipalities')
pendot = {}
pd_class = collections.Counter()
for f in pd_ly:
    county = '42' + (f.GetField('FIPS_COUNTY_CODE') or '').zfill(3)
    muni = (f.GetField('FIPS_MUN_CODE') or '').strip()
    geoid = (f.GetField('GEOID') or '').strip()
    key = geoid if geoid else county + muni
    g = f.GetGeometryRef().Clone()
    pd_class[f.GetField('CLASS_OF_MUNIC')] += 1
    pendot[key] = dict(feat=f, county=county, muni_code=muni, geoid=geoid,
                       name=(f.GetField('MUNICIPAL_NAME') or '').strip(),
                       cls=(f.GetField('CLASS_OF_MUNIC') or '').strip(),
                       cnty_name=(f.GetField('COUNTY_NAME') or '').strip(),
                       geom=repair(g), area=area_m2(g),
                       pop2020=f.GetField('FIPS_MUN_POP_2020'), dced=f.GetField('DCED_ID'),
                       ansi=f.GetField('ANSI_CODE'))
print('PennDOT features loaded: %d | distinct keys: %d' % (len(pendot), len(set(pendot))))
print('PennDOT CLASS_OF_MUNIC values:', dict(pd_class))
dupes = [k for k, v in collections.Counter(x['geoid'] for x in pendot.values()).items() if v > 1]
print('PennDOT duplicate GEOIDs:', dupes)

# ---------------------------------------------------------------- load pa_mcd (READ ONLY)
c_ds = ogr.Open(os.path.join(ROOT, 'data/boundaries.gpkg'), 0)   # 0 = read-only, cannot write
c_ly = c_ds.GetLayer('pa_mcd')
c_ly.SetAttributeFilter("CO_FIPS IN ('%s')" % "','".join(sorted(AOI)))
census = {}
c_class = collections.Counter()
for f in c_ly:
    g = f.GetGeometryRef().Clone()
    c_class[f.GetField('LSAD_TYPE')] += 1
    census[f.GetField('GEOID')] = dict(county=f.GetField('CO_FIPS'),
                                       name=(f.GetField('NAME') or '').strip(),
                                       lsad=(f.GetField('LSAD') or '').strip(),
                                       lsad_type=(f.GetField('LSAD_TYPE') or '').strip(),
                                       geom=repair(g), area=area_m2(g))
print('Census pa_mcd features in AOI: %d | distinct GEOIDs: %d' % (len(census), len(set(census))))
print('Census LSAD_TYPE values:', dict(c_class))

# ---------------------------------------------------------------- 1) counts per county
print('\n=== 1. FEATURE COUNTS PER COUNTY ===')
pn = collections.Counter(v['county'] for v in pendot.values())
cn = collections.Counter(v['county'] for v in census.values())
print('%-12s %-9s %-7s %s' % ('county', 'PennDOT', 'Census', 'diff'))
for k in sorted(AOI):
    print('%-12s %-9d %-7d %s' % (AOI[k], pn[k], cn[k], pn[k] - cn[k]))
print('%-12s %-9d %-7d %s' % ('TOTAL', sum(pn.values()), sum(cn.values()),
                              sum(pn.values()) - sum(cn.values())))

# ---------------------------------------------------------------- 2) join rate
print('\n=== 2. JOIN ===')
mcode_pairs = collections.Counter(v['muni_code'] for v in pendot.values())
print('FIPS_MUN_CODE values that repeat across the 8 counties (why the code alone is not a key):')
for mc, n in sorted(mcode_pairs.items()):
    if n > 1:
        cnts = sorted(v['county'] for v in pendot.values() if v['muni_code'] == mc)
        print('   %s x%d in %s' % (mc, n, cnts))
matched = [(k, v) for k, v in pendot.items() if k in census]
pd_only = [(k, v) for k, v in pendot.items() if k not in census]
c_only = [(k, v) for k, v in census.items() if k not in pendot]
print('joined on GEOID (== 42 + FIPS_COUNTY_CODE + FIPS_MUN_CODE): %d' % len(matched))
print('join rate vs PennDOT side: %.2f%%   vs Census side: %.2f%%' %
      (100.0 * len(matched) / len(pendot), 100.0 * len(matched) / len(census)))
print('PennDOT-only (no Census MCD): %d' % len(pd_only))
for k, v in sorted(pd_only, key=lambda x: x[1]['county']):
    print('   %s %-12s %-24s %-6s pop2020=%s' % (k, AOI.get(v['county'], v['county']), v['name'],
                                                 v['cls'], v['pop2020']))
print('Census-only (no PennDOT municipality): %d' % len(c_only))
for k, v in sorted(c_only, key=lambda x: x[1]['county']):
    print('   %s %-12s %-24s %s' % (k, AOI.get(v['county'], v['county']), v['name'], v['lsad_type']))

# ---------------------------------------------------------------- 3) name differences
def norm(s):
    s = s.upper()
    s = re.sub(r'\.', '', s)
    s = re.sub(r'\b(ST|STE)\b', 'ST', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


print('\n=== 3. NAME DIFFERENCES (joined pairs) ===')
diffs = []
for k, v in sorted(matched, key=lambda x: (x[1]['county'], x[1]['name'])):
    c = census[k]
    if norm(v['name']) != norm(c['name']):
        diffs.append((v['county'], c['name'], v['name'], v['cls'], c['lsad_type'], v['pop2020']))
print('differing names: %d of %d joined pairs' % (len(diffs), len(matched)))
print('%-12s %-26s %-26s %-7s %-9s %s' % ('county', 'Census pa_mcd NAME', 'PennDOT MUNICIPAL_NAME',
                                          'PennDOT class', 'Census LSAD', 'pop2020'))
for cty, cname, pname, cls, ls, pop in diffs:
    print('%-12s %-26s %-26s %-7s %-9s %s' % (AOI.get(cty, cty), cname, pname, cls, ls, pop))

# class agreement (Census township vs PennDOT 1TWP/2TWP is expected to differ in granularity)
print('\nclass agreement matrix (rows Census LSAD_TYPE, cols PennDOT CLASS_OF_MUNIC):')
cm = collections.Counter((census[k]['lsad_type'], pendot[k]['cls']) for k, v in matched)
for (a, b), n in sorted(cm.items()):
    print('   %-10s %-6s %d' % (a, b, n))

# ---------------------------------------------------------------- 4) symmetric difference
print('\n=== 4. GEOMETRY AGREEMENT (matched pairs, EPSG:5070) ===')
tot_sym = tot_union = 0.0
per_county = collections.defaultdict(lambda: [0.0, 0.0])
rows = []
for k, v in matched:
    c = census[k]
    try:
        sym = repair(v['geom']).SymmetricDifference(repair(c['geom']))
        u = repair(v['geom']).Union(repair(c['geom']))
    except RuntimeError as e:
        print('   pair failed %s: %s' % (k, e)); continue
    s, un = area_m2(sym), area_m2(u)
    tot_sym += s; tot_union += un
    per_county[v['county']][0] += s; per_county[v['county']][1] += un
    rows.append((100.0 * s / un if un else 0.0, AOI[v['county']], c['name'], v['name'],
                 c['area'] / 1e6, v['area'] / 1e6))
print('aggregate symmetric difference: %.1f km2 over %.1f km2 union (%.3f%% of AOI municipal area)' %
      (tot_sym / 1e6, tot_union / 1e6, 100.0 * tot_sym / tot_union))
print('%-12s %-11s %-10s %-9s' % ('county', 'symdiff km2', 'union km2', '%'))
for k in sorted(AOI):
    s, u = per_county[k]
    print('%-12s %-11.1f %-10.1f %-9.3f' % (AOI[k], s / 1e6, u / 1e6, 100.0 * s / u))
rows.sort(reverse=True)
print('\nworst 20 pairs by relative symmetric difference:')
print('%-6s %-12s %-24s %-24s %-10s %-10s' % ('%diff', 'county', 'Census name', 'PennDOT name',
                                              'census km2', 'penndot km2'))
for r in rows[:20]:
    print('%-6.2f %-12s %-24s %-24s %-10.2f %-10.2f' % r)

# ---------------------------------------------------------------- 5) operator assignment
print('\n=== 5. OPERATOR-POINT ASSIGNMENT AGREEMENT ===')
q = json.load(open(os.path.join(ROOT, 'qrz_cache.json')))
pts = []
for call, r in q.items():
    la, lo = r.get('lat'), r.get('lon')
    if not isinstance(la, (int, float)) or not isinstance(lo, (int, float)):
        continue
    if r.get('status') != 'ok':
        continue
    if -80.6 <= lo <= -75.8 and 39.7 <= la <= 40.75:
        pts.append((call, la, lo, r.get('county'), r.get('precision'), r.get('city')))
print('qrz_cache entries with coordinates inside the AOI bbox: %d (of %d entries)' % (len(pts), len(q)))
cnty_counts = collections.Counter(c for _, _, _, c, _, _ in pts)
print('by county field in the cache:', dict(cnty_counts))


def which(lyr, lon, lat, keyf, extra=None):
    pt = ogr.Geometry(ogr.wkbPoint); pt.AddPoint(lon, lat)
    lyr.SetSpatialFilter(pt)
    hits = []
    for f in lyr:
        g = f.GetGeometryRef()
        if g is None:
            continue
        if g.Contains(pt):
            hits.append(f)
    names = []
    for f in hits:
        if extra:
            names.append((f.GetField('NAME') if keyf == 'NAME' else f.GetField(keyf),
                          f.GetField(extra)))
        else:
            names.append(f.GetField(keyf))
    lyr.SetSpatialFilter(None)
    return names


c_all = c_ds.GetLayer('pa_mcd')
p_all = pd_ds.GetLayer('penndot_municipalities')
moved, same, none_pd, none_c, both_multi = 0, 0, 0, 0, 0
movelist = []
for call, la, lo, cty, prec, city in pts:
    a = which(c_all, lo, la, 'NAME', 'CO_FIPS')
    b = which(p_all, lo, la, 'MUNICIPAL_NAME', 'COUNTY_NAME')
    a = [x for x in a if x[1] in AOI]
    if not b:
        none_pd += 1
        movelist.append((call, AOI.get(cty, cty), 'NO PENNDOT POLYGON', str(a), prec))
        continue
    if not a:
        none_c += 1
        movelist.append((call, AOI.get(cty, cty), 'NO CENSUS POLYGON', str(b), prec))
        continue
    na = sorted({x[0] for x in a}); nb = sorted({x[0] for x in b})
    if len(na) > 1 or len(nb) > 1:
        both_multi += 1
    if norm(na[0]) == norm(nb[0]):
        same += 1
    else:
        moved += 1
        movelist.append((call, AOI.get(cty, cty), ' -> '.join(na), ' -> '.join(nb), prec))
print('operators with a polygon in both layers and the SAME municipality name: %d' % same)
print('operators whose municipality NAME DIFFERS between the two layers:       %d' % moved)
print('operators inside Census but not inside any PennDOT polygon:             %d' % none_pd)
print('operators inside PennDOT but not inside any Census MCD polygon:         %d' % none_c)
print('operators landing in >1 polygon of a layer (boundary overlap):          %d' % both_multi)
print('\ndisagreements (call, county, Census township -> PennDOT township, precision):')
for m in movelist:
    print('   %-9s %-12s %-46s %-30s %s' % m)
# sha256 analyze.py  11054 bytes

```

### D.2 `label_and_absdiff.py` - LABEL field + absolute symdiff ranking

```python
#!/usr/bin/env python3
"""WP-3b: add a map-ready LABEL field to data/pa_municipalities.gpkg and report the
absolute symmetric-difference ranking (the 'how badly' numbers)."""
import re, collections
from osgeo import ogr, osr
ogr.UseExceptions()
ROOT = '/home/rick/data/research/smraMap'
AOI = {'42001': 'Adams', '42041': 'Cumberland', '42043': 'Dauphin', '42055': 'Franklin',
       '42067': 'Juniata', '42071': 'Lancaster', '42099': 'Perry', '42133': 'York'}
SMALL = {'of', 'and', 'the', 'at'}
ABBREV = {'MT': 'Mount', 'ST': 'St.', 'HTS': 'Heights', 'CG': 'Crag', 'FLS': 'Falls'}


def title(s):
    out = []
    for w in s.upper().split():
        w = ABBREV.get(w, w)
        if w.lower() in SMALL and out:
            out.append(w.lower()); continue
        if w.startswith('MC') and len(w) > 2:
            out.append('Mc' + w[2:].capitalize()); continue
        out.append(w[0] + w[1:].lower())
    return ' '.join(out)


ds = ogr.Open(ROOT + '/data/pa_municipalities.gpkg', 1)
ly = ds.GetLayer('penndot_municipalities')
if ly.GetLayerDefn().GetFieldIndex('LABEL') < 0:
    ly.CreateField(ogr.FieldDefn('LABEL', ogr.OFTString))
for f in ly:
    f.SetField('LABEL', title(f.GetField('MUNICIPAL_NAME') or ''))
    ly.SetFeature(f)
ly.SyncToDisk()
print('LABEL written on %d features' % ly.GetFeatureCount())

# does LABEL now agree with the Census name?
c_ds = ogr.Open(ROOT + '/data/boundaries.gpkg', 0)
c = {f.GetField('GEOID'): f.GetField('NAME') for f in c_ds.GetLayer('pa_mcd') if f.GetField('CO_FIPS') in AOI}
bad = []
ly.ResetReading()
for f in ly:
    g = f.GetField('GEOID')
    if g in c and f.GetField('LABEL').upper().replace('.', '') != c[g].upper().replace('.', ''):
        bad.append((g, c[g], f.GetField('LABEL')))
print('LABEL vs Census NAME mismatches after normalisation: %d %s' % (len(bad), bad))

# absolute symmetric difference ranking
WS = osr.SpatialReference(); WS.ImportFromEPSG(5070); WS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
GS = osr.SpatialReference(); GS.ImportFromEPSG(4269); GS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
XT = osr.CoordinateTransformation(GS, WS)


def a_m2(g):
    g = g.Clone(); g.Transform(XT); return g.GetArea()


def rep(g):
    if g.IsValid():
        return g
    f = g.Buffer(0)
    return g if (f is None or f.IsEmpty() or abs(a_m2(f) - a_m2(g)) / max(a_m2(g), 1.0) > 1e-6) else f


rows = []
pdmap = {}
ly.ResetReading()
for f in ly:
    pdmap[f.GetField('GEOID')] = (f.GetField('LABEL'), f.GetGeometryRef().Clone())
for g, (nm, gp) in pdmap.items():
    cf = c_ds.GetLayer('pa_mcd')
    cf.SetAttributeFilter("GEOID='%s'" % g)
    f = cf.GetNextFeature()
    if f is None:
        continue
    a, b = rep(gp), rep(f.GetGeometryRef())
    s = a_m2(a.SymmetricDifference(b)) / 1e6
    rows.append((s, AOI[f.GetField('CO_FIPS')], f.GetField('NAME'), nm,
                 a_m2(f.GetGeometryRef()) / 1e6, a_m2(gp) / 1e6))
rows.sort(reverse=True)
print('\nlargest ABSOLUTE symmetric differences (km2):')
print('%-8s %-12s %-24s %-24s %-10s %-10s' % ('sym km2', 'county', 'Census name', 'PennDOT LABEL', 'census km2', 'penndot km2'))
for r in rows[:12]:
    print('%-8.2f %-12s %-24s %-24s %-10.2f %-10.2f' % r)
print('\npairs with symdiff > 5 km2: %d | > 1 km2: %d | > 0.1 km2: %d | of %d' %
      (sum(1 for r in rows if r[0] > 5), sum(1 for r in rows if r[0] > 1),
       sum(1 for r in rows if r[0] > 0.1), len(rows)))
print('median symdiff per municipality: %.4f km2' % rows[len(rows) // 2][0])
# sha256 label_and_absdiff.py  3487 bytes

```

### D.3 `followup.py` - operator precision breakdown and ZCTA-point cross-check

```python
#!/usr/bin/env python3
"""WP-3b follow-up: precision breakdown, boundary-gap measurement, borough size bias,
and an independent denser point set (pa_zcta representative points) for the same test."""
import json, collections
from osgeo import ogr, osr
ogr.UseExceptions()
ROOT = '/home/rick/data/research/smraMap'
AOI = {'42001': 'Adams', '42041': 'Cumberland', '42043': 'Dauphin', '42055': 'Franklin',
       '42067': 'Juniata', '42071': 'Lancaster', '42099': 'Perry', '42133': 'York'}
WS = osr.SpatialReference(); WS.ImportFromEPSG(5070); WS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
GS = osr.SpatialReference(); GS.ImportFromEPSG(4269); GS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
XT = osr.CoordinateTransformation(GS, WS)
pd_ds = ogr.Open(ROOT + '/data/pa_municipalities.gpkg')
c_ds = ogr.Open(ROOT + '/data/boundaries.gpkg', 0)
c_ly, p_ly = c_ds.GetLayer('pa_mcd'), pd_ds.GetLayer('penndot_municipalities')


def pt(lon, lat):
    g = ogr.Geometry(ogr.wkbPoint); g.AddPoint(lon, lat); return g


def hits(ly, lon, lat, name_f):
    q = pt(lon, lat); ly.SetSpatialFilter(q); out = []
    for f in ly:
        g = f.GetGeometryRef()
        if g is not None and g.Contains(q):
            out.append(f.GetField(name_f))
    ly.SetSpatialFilter(None); return out


def norm(s):
    return ' '.join((s or '').upper().replace('.', '').split())


# ---- 1. precision breakdown of the operator points
q = json.load(open(ROOT + '/qrz_cache.json'))
pts = [(c, r) for c, r in q.items()
       if isinstance(r.get('lat'), (int, float)) and isinstance(r.get('lon'), (int, float))
       and r.get('status') == 'ok' and -80.6 <= r['lon'] <= -75.8 and 39.7 <= r['lat'] <= 40.75]
inside = [(c, r) for c, r in pts if hits(p_ly, r['lon'], r['lat'], 'COUNTY_NAME') or hits(c_ly, r['lon'], r['lat'], 'CO_NAME')]
print('points in AOI bbox: %d | geometrically inside at least one AOI polygon: %d' % (len(pts), len(inside)))
byp = collections.Counter(r.get('precision') for c, r in inside)
mv = collections.Counter()
for c, r in inside:
    a = hits(c_ly, r['lon'], r['lat'], 'NAME'); b = hits(p_ly, r['lon'], r['lat'], 'MUNICIPAL_NAME')
    if a and b and norm(a[0]) != norm(b[0]):
        mv[r.get('precision')] += 1
print('precision breakdown of AOI operators:', dict(byp))
print('of which municipality NAME differs:', dict(mv))

# ---- 2. the operator that Census leaves uncovered
r = q['AA3HB']
p = pt(r['lon'], r['lat'])
best = (1e18, None)
for ly, nm in ((c_ly, 'pa_mcd'), (p_ly, 'penndot')):
    ly.ResetReading()
    for f in ly:
        g = f.GetGeometryRef()
        if g is None:
            continue
        d = g.Clone(); d.Transform(XT); pp = p.Clone(); pp.Transform(XT)
        dist = d.Distance(pp)
        if dist < best[0]:
            best = (dist, (nm, f.GetField('NAME') or f.GetField('MUNICIPAL_NAME')))
print('AA3HB (%.6f, %.6f): inside PennDOT=%s inside Census=%s nearest polygon edge %.1f m (%s / %s)' % (
    r['lon'], r['lat'], hits(p_ly, r['lon'], r['lat'], 'MUNICIPAL_NAME'),
    hits(c_ly, r['lon'], r['lat'], 'NAME'), best[0], best[1][0], best[1][1]))
for c in ('KD3CTJ', 'KD3CTQ', 'KD3DGQ'):
    rr = q[c]
    print('  %s (%.6f, %.6f) census=%s penndot=%s' % (c, rr['lon'], rr['lat'],
          hits(c_ly, rr['lon'], rr['lat'], 'NAME'), hits(p_ly, rr['lon'], rr['lat'], 'MUNICIPAL_NAME')))

# ---- 3. systematic size bias by class
cls = {}
for f in p_ly:
    cls[f.GetField('GEOID')] = (f.GetField('CLASS_OF_MUNIC'), f.GetGeometryRef().Clone())
ratio = collections.defaultdict(list)
c_ly.ResetReading()
for f in c_ly:
    g = f.GetField('GEOID')
    if g in cls and f.GetField('CO_FIPS') in AOI:
        a1 = cls[g][1].Clone(); a1.Transform(XT); a0 = f.GetGeometryRef().Clone(); a0.Transform(XT)
        if a0.GetArea() > 0:
            ratio[cls[g][0]].append(a1.GetArea() / a0.GetArea())
print('\nPennDOT area / Census area, by PennDOT class (median, n):')
for k, v in sorted(ratio.items()):
    v.sort()
    print('   %-6s median %.4f  n=%d  range %.3f..%.3f' % (k, v[len(v) // 2], len(v), v[0], v[-1]))

# ---- 4. denser independent point set: ZIP representative points in the AOI
z_ly = c_ds.GetLayer('pa_zcta')
z_ly.SetAttributeFilter("PRIMARY_COUNTY_FIPS IN ('%s')" % "','".join(sorted(AOI)))
n = same = diff = nc = np_ = 0
dl = []
for f in z_ly:
    la, lo = f.GetField('INTPTLAT'), f.GetField('INTPTLON')
    a = hits(c_ly, lo, la, 'NAME'); b = hits(p_ly, lo, la, 'MUNICIPAL_NAME')
    n += 1
    if not a:
        nc += 1
        dl.append((f.GetField('ZCTA5CE'), 'no census MCD', b)); continue
    if not b:
        np_ += 1
        dl.append((f.GetField('ZCTA5CE'), 'no PennDOT polygon', a)); continue
    if norm(a[0]) == norm(b[0]):
        same += 1
    else:
        diff += 1
        dl.append((f.GetField('ZCTA5CE'), 'census=' + a[0], 'penndot=' + b[0]))
print('\nZIP representative points in the 8 counties: %d | same municipality: %d | differ: %d | no census MCD: %d | no PennDOT polygon: %d' % (n, same, diff, nc, np_))
for d in dl[:15]:
    print('   ', d)
# sha256 followup.py  5021 bytes

```


---

# 12. WP-8 addendum — roster hygiene (private review file, public municipality summary)

Added 2026-11-26T00:10 -05:00 under `briefs/WP8.md` plus officer instructions relayed by the
supervisor (t1n) the same evening. **No network calls in this work package.** Inputs, all read-only:
`Membership20261124.csv` (311 rows), `qrz_cache.json` (279 entries, 278 with coordinates),
`data/boundaries.gpkg` layers `pa_counties` and `pa_mcd`.

Outputs:

| file | visibility | rows | proof |
|---|---|---|---|
| `data/roster_review_private.csv` | private | 123 rows / 111 distinct members | `git check-ignore -v` -> `.gitignore:26:*_private.*` |
| `data/municipality_summary_public.csv` | public | 308 municipalities | `git check-ignore` rc=1 (not ignored) |

Rule recorded for the project: **the polygon always beats the text field.** Coordinates decide where
a member is drawn and counted; a disagreeing county/city/ZIP/home-town string is a field to correct,
never a reason to move or delete a point.

Availability values: `resident` 246, `unknown` 63, `dual_residence` 1, `unavailable_assumed` 1
(= 311 roster rows). Issue row counts: `dual_residence` 1, `moved_out_of_area` 13,
`stale_county_text` 12, `out_of_state` 14, `no_position` 32, `class_upgrade_unrecorded` 51.
Full reasoning, the mismatch table, the two officer rulings and the address audit are in
`gis/STATUS_WP8.md`.

Two things this package corrected or caught that are worth keeping in the provenance record:

* `data/municipality_summary_public.csv` was already committed by another package; its one
  difference from the WP-8 derivation was `Hanover` (4213332448) carrying `Unlocated_members_in_town=1`
  derived from a roster home town of `Hanover, NH`. A New Hampshire string had been matched into
  Hanover borough, York County. WP-8 refuses that guess, so the value is 0. Left uncommitted.
* 6 members show the dual/seasonal signature (callbook profile last modified before 2024-11-25
  **and** the county text disagrees with the pin). They are flagged in `Notes` as
  `candidate dual_residence` and left `unknown`, on the officer's instruction not to guess.

## Appendix E - `wp8_final.py` (verbatim)

```python
#!/usr/bin/env python3
"""WP-8 final: roster hygiene, private review file, public municipality summary, address audit.

No network.  Reads only:
  Membership20261124.csv, qrz_cache.json, data/boundaries.gpkg (read-only)
Writes:
  data/roster_review_private.csv        private, must be git-ignored
  data/municipality_summary_public.csv  public, counts only

PROJECT RULE recorded by this work package:  **the polygon always beats the text field.**
Where a member's coordinates and a text field (county, city, ZIP, home town) disagree, the
coordinates decide where the member is drawn and counted; the text field is treated as a
field to be corrected, never as a reason to move or delete a point.
"""
from osgeo import ogr
import json, csv, re, collections, os, subprocess, sys

ROOT = '/home/rick/data/research/smraMap'
AOI = {'42001': 'Adams', '42041': 'Cumberland', '42043': 'Dauphin', '42055': 'Franklin',
       '42067': 'Juniata', '42071': 'Lancaster', '42099': 'Perry', '42133': 'York'}
AOI_NAMES = set(AOI.values())
CLASS_RANK = {'T': 1, 'G': 2, 'A': 3, 'E': 4}
CLASS_NAME = {'T': 'Technician', 'G': 'General', 'A': 'Advanced', 'E': 'Amateur Extra'}
ASK = 'we are asking the member, not asserting where they live'

cds = ogr.Open(os.path.join(ROOT, 'data/boundaries.gpkg'), 0)
if cds is None:
    sys.exit('cannot open data/boundaries.gpkg read-only')
l_cty, l_mcd = cds.GetLayer('pa_counties'), cds.GetLayer('pa_mcd')

def _hits(ly, pt, field):
    ly.SetSpatialFilter(pt)
    out = [f.GetField(field) for f in ly
           if f.GetGeometryRef() is not None and f.GetGeometryRef().Contains(pt)]
    ly.SetSpatialFilter(None)
    return out

def hit(ly, lon, lat, field):
    g = ogr.Geometry(ogr.wkbPoint); g.AddPoint(lon, lat)
    h = _hits(ly, g, field)
    return h[0] if h else None

def norm_county(s):
    s = re.sub(r'\s+county$', '', (s or '').strip().lower())
    return re.sub(r'[^a-z ]', '', s).strip()

STATES = {'al','ak','az','ar','ca','co','ct','de','fl','ga','id','il','in','ia','ks','ky','la','me','md',
          'ma','mi','mn','ms','mo','mt','ne','nv','nh','nj','nm','ny','nc','nd','oh','ok','or','pa','ri',
          'sc','sd','tn','tx','ut','vt','va','wa','wv','wi','wy','dc'}

def norm_place(s):
    """Return (key, two-letter state suffix or None).  A non-PA suffix must never match a PA town."""
    t = (s or '').strip().lower()
    m = re.search(r',\s*([a-z]{2})\.?$', t)
    suf = m.group(1) if m else None
    if suf and suf not in STATES:
        suf = None
    t = re.sub(r',\s*[a-z]{2}\.?$', '', t)
    t = re.sub(r'\bpennsylvania\b', '', t)
    t = re.sub(r'[^a-z0-9 ]', ' ', t.replace(',', ' '))
    return re.sub(r'\s+', ' ', t).strip(), suf

qrz = json.load(open(os.path.join(ROOT, 'qrz_cache.json')))
roster = list(csv.DictReader(open(os.path.join(ROOT, 'Membership20261124.csv'), newline='', encoding='utf-8-sig')))

mcds = {}
for f in l_mcd:
    if f.GetField('CO_FIPS') in AOI:
        mcds[f.GetField('GEOID')] = (f.GetField('NAME'), AOI[f.GetField('CO_FIPS')])
name_index = collections.defaultdict(list)
for g, (nm, co) in mcds.items():
    name_index[norm_place(nm)[0]].append(g)

def roster_callsign(row):
    raw = (row['Call Sign'] or '').strip()
    if not raw:
        return '', 'no call sign on roster'
    if re.match(r'^[A-Z0-9]{3,10}$', raw.upper()):
        return raw.upper(), ''
    if '@' in raw:
        return raw.split('@')[0].upper(), 'call sign field holds an e-mail address'
    if re.search(r'\bSK\b', raw, re.I):
        return re.sub(r'\s*-?\s*SK\b.*$', '', raw, flags=re.I).strip().upper(), \
               'call sign marked SK (silent key) on roster'
    return raw.upper(), 'call sign field not in standard format'

rows, issue_counts, flagged, avail_row = [], collections.Counter(), set(), {}
notes = collections.Counter()
mismatch_in_aoi, mismatch_other_pa, mismatch_out_state = [], [], []
no_pos, out_aoi, out_state, class_rows = [], [], [], []
county_no_mcd, text_pin_state_split = [], []
counts_by_mcd, prec_by_mcd = collections.Counter(), {}
seen = set()

def emit(rec, issue, action):
    key = (rec['CallSign'], issue)
    if rec['CallSign'] != '(none on roster)' and key in seen:
        notes['duplicate roster row for the same call sign (WD3WTF)'] += 1
        return
    seen.add(key)
    flagged.add(id(rec))
    avail_row[rec['CallSign'] if rec['CallSign'] != '(none on roster)' else id(rec)] = rec['Availability']
    rows.append({**rec, 'Issue': issue, 'Action': action})
    issue_counts[issue] += 1

for row in roster:
    call, defect = roster_callsign(row)
    if defect:
        notes[defect] += 1
    q = qrz.get(call)
    rec = dict(CallSign=call or '(none on roster)', FirstName=(row['First Name'] or '').strip(),
               Phone=(row['Phone'] or '').strip(), Email=(row['Email'] or '').strip(),
               RosterHomeTown=(row['Home Town'] or '').strip(),
               QRZ_city=(q or {}).get('city', ''), QRZ_state=(q or {}).get('state', ''),
               QRZ_zip=(q or {}).get('zip', ''), County_from_polygon='',
               County_from_qrz_text=(q or {}).get('county', ''), MCD_from_polygon='',
               Issue='', Action='', Contacted='', Availability='unknown', Notes='')
    lat, lon = (q or {}).get('lat'), (q or {}).get('lon')
    usable = isinstance(lat, (int, float)) and isinstance(lon, (int, float))

    mod_old = bool(q) and (q.get('moddate') or '') < '2024-11-25'
    if not usable:
        why = ('marked SK (silent key)' if defect and 'SK' in defect else
               'no call sign on roster, so no callbook lookup was possible' if defect else
               'callbook lookup returned no record' if not q or q.get('status') != 'ok' else
               'callbook record has no coordinates')
        act = ('confirm with the club whether this membership is still active before contacting, '
               'then remove from coverage map, keep as member' if defect and 'SK' in defect else
               'no call sign on roster - ask the member whether they hold a licence and obtain the '
               'call sign; keep as member, do not map until then' if defect else
               'no callbook record - call to confirm address (' + ASK + '); keep as member')
        no_pos.append((call, why))
        emit(rec, 'no_position', act)
        continue

    cf = hit(l_cty, lon, lat, 'NAME')
    mf = hit(l_mcd, lon, lat, 'GEOID')
    in_aoi = cf in AOI_NAMES
    poly_county = cf if in_aoi else (cf + ' (outside AOI)' if cf else 'not in PA')
    rec['County_from_polygon'] = poly_county
    rec['MCD_from_polygon'] = mcds[mf][0] if mf in mcds else ''
    txt = (q.get('county') or '').strip()

    # dual-residence candidate: stale callbook profile AND the text disagrees with the pin
    text_disagrees = bool(cf) and bool(norm_county(txt)) and norm_county(txt) != norm_county(cf)
    if text_disagrees and mod_old:
        notes['candidate dual_residence (callbook modified before 2024-11-25 and text disagrees with pin)'] += 1
        rec['Notes'] = ('candidate dual_residence: callbook last modified ' + (q.get('moddate') or '?') +
                        ', text says ' + (txt or '(blank)') + ' but the pin is in ' + cf +
                        ' - flag for a member conversation, do not reclassify here')
    elif text_disagrees:
        rec['Notes'] = ('callbook text disagrees with the pin but the profile was modified recently '
                        '(' + (q.get('moddate') or '?') + ') - read as a bad text field, not a second home')

    # resident = the pin is in an AOI municipality and nothing in the record contradicts it.
    # A wrong county string on a recently maintained profile is a bad field, not a second home;
    # a wrong county string on a profile nobody has touched in years is genuine doubt.
    if in_aoi and (not text_disagrees or not mod_old):
        rec['Availability'] = 'resident'
    if in_aoi and mf in mcds:
        counts_by_mcd[mf] += 1
        prec_by_mcd.setdefault(mf, collections.Counter())[q.get('precision') == 'exact_pin'] += 1
    elif in_aoi:
        county_no_mcd.append((call, cf, lon, lat))
        rec['Notes'] = (rec['Notes'] + ' | ' if rec['Notes'] else '') + \
            'pin is inside ' + cf + ' County but inside no TIGER municipality polygon '\
            '(boundary-coincident); counted in the county, not in any municipality total'

    # county text vs polygon, everywhere we have both
    if cf and norm_county(txt) and norm_county(txt) != norm_county(cf):
        (mismatch_in_aoi if in_aoi else mismatch_other_pa).append((call, cf, txt, rec['MCD_from_polygon']))

    if not cf:
        out_state.append((call, txt, q.get('city', ''), q.get('state', ''), lon, lat))
        if (q.get('state') or '').strip().upper() == 'PA':
            text_pin_state_split.append((call, txt or '(blank county)', q.get('city', '')))
        emit(rec, 'out_of_state',
             'call to confirm address (' + ASK + '); hold their coverage entry until they answer - '
             'a callbook pin can be a portable or contest location')
    elif not in_aoi:
        claims_aoi = norm_county(txt) in AOI_NAMES
        out_aoi.append((call, cf, txt))
        emit(rec, 'moved_out_of_area',
             ('call to confirm address (' + ASK + '): the pin is in ' + cf + ' County but the callbook '
              'text still says ' + txt + ' County') if claims_aoi else
             'remove from coverage map, keep as member')
    else:
        if not norm_county(txt):
            emit(rec, 'stale_county_text', 'fix field only - the callbook county field is empty; '
                 'the position is inside ' + cf + ' County and is not in question')
        elif norm_county(txt) != norm_county(cf):
            emit(rec, 'stale_county_text',
                 'fix field only - do not contact this member about their location; the map puts them '
                 'in ' + cf + ' County, the callbook text says ' + txt)

    rc = (row['License Class'] or '').strip().upper()
    qc = (q.get('class') or '').strip().upper()
    if qc in CLASS_RANK and rc in CLASS_RANK and CLASS_RANK[qc] > CLASS_RANK[rc]:
        class_rows.append((call, rc, qc))
        emit(rec, 'class_upgrade_unrecorded',
             'update licence class to ' + CLASS_NAME[qc] + ' after checking the FCC licence database '
             '(the callbook class is self-reported)')
    elif qc in CLASS_RANK and rc == '':
        class_rows.append((call, '(blank)', qc))
        emit(rec, 'class_upgrade_unrecorded',
             'update licence class to ' + CLASS_NAME[qc] + ' - the roster class field is empty')

# ---- officer rulings, 2026-11-25, passed from the club officer through the supervisor (t1n). ----
# These are decisions, not measurements, and not open questions.
RULINGS = {
    'K3ZR': dict(Issue='dual_residence', Availability='dual_residence',
                 Action='ask for a Carlisle-area location with consent; do not correct the QRZ pin, '
                        'it is right for where it points',
                 Notes='OFFICER DECISION 2026-11-25: splits the year between Carlisle and Cape Cod. '
                       'Genuinely a Carlisle-area operator part of the year, but the only coordinate we '
                       'hold is Cape Cod, so he stays off the map and out of every municipality total. '
                       'The pin is not wrong and must not be corrected to match the text.'),
    'WH6FPS': dict(Issue='moved_out_of_area', Availability='unavailable_assumed',
                   Action='exclude from coverage map per club officer decision 2026-11-25; no contact '
                          'required',
                   Notes='OFFICER ASSUMPTION 2026-11-25, NOT A VERIFIED RELOCATION: the officer has no '
                         'information and rules that he is not available for a Carlisle crisis. He stays '
                         'in the roster count. Callbook text says Carlisle Barracks, the pin is Honolulu, '
                         'the roster phone has a Hawaii area code, but nothing here proves a move.'),
}
for call, ruling in RULINGS.items():
    keep = [r for r in rows if r['CallSign'] == call]
    if not keep:
        raise SystemExit('ruling target missing from review rows: ' + call)
    for extra in keep[1:]:
        rows.remove(extra)
        issue_counts[extra['Issue']] -= 1
    issue_counts[keep[0]['Issue']] -= 1
    keep[0].update(ruling)
    issue_counts[ruling['Issue']] += 1
    avail_row[call] = ruling['Availability']

COLS = ['CallSign', 'FirstName', 'Phone', 'Email', 'RosterHomeTown', 'QRZ_city', 'QRZ_state', 'QRZ_zip',
        'County_from_polygon', 'County_from_qrz_text', 'MCD_from_polygon', 'Issue', 'Action', 'Contacted',
        'Availability', 'Notes']
order = {'dual_residence': 0, 'no_position': 1, 'out_of_state': 2, 'moved_out_of_area': 3,
         'stale_county_text': 4, 'class_upgrade_unrecorded': 5}
rows.sort(key=lambda r: (order[r['Issue']], r['CallSign']))
with open(os.path.join(ROOT, 'data/roster_review_private.csv'), 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=COLS)
    w.writeheader()
    w.writerows({c: r.get(c, '') for c in COLS} for r in rows)

# unlocated members: no usable coordinates at all -> home town text, unambiguous matches only
placed = {k for k, v in qrz.items() if isinstance(v.get('lat'), (int, float))}
unlocated = [x for x in roster if roster_callsign(x)[0] not in placed]
assign, refused = collections.Counter(), []
for x in unlocated:
    town = (x['Home Town'] or '').strip()
    key, suf = norm_place(town)
    if not key:
        refused.append((town, 'home town field is empty'))
    elif suf and suf != 'pa':
        refused.append((town, 'names a place in %s, not Pennsylvania' % suf.upper()))
    elif key in name_index and len(name_index[key]) == 1:
        assign[name_index[key][0]] += 1
    elif key in name_index:
        refused.append((town, 'name matches %d AOI municipalities (%s)' %
                        (len(name_index[key]), ', '.join(mcds[g][0] for g in name_index[key]))))
    else:
        refused.append((town, 'no AOI municipality of that name'))
with open(os.path.join(ROOT, 'data/municipality_summary_public.csv'), 'w', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    w.writerow(['GEOID', 'Municipality', 'County', 'Operators_exact_pin', 'Operators_low_precision',
                'Operators_total', 'Unlocated_members_in_town'])
    for g in sorted(mcds):
        nm, co = mcds[g]
        p = prec_by_mcd.get(g, {})
        w.writerow([g, nm, co, p.get(True, 0), p.get(False, 0), counts_by_mcd.get(g, 0), assign.get(g, 0)])

# ---------------- audit: street addresses must not appear in any tracked file ----------------
streets = sorted({v['addr1'].strip() for v in qrz.values() if v.get('addr1', '').strip()})
def squash(b):
    return re.sub(r'\s+', ' ', b.decode('utf-8', 'ignore').lower())
tracked = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True).stdout.decode().split()
public_extra = ['data/municipality_summary_public.csv', 'gis/STATUS_WP8.md']
hits = []
for rel in tracked + public_extra:
    p = os.path.join(ROOT, rel)
    if not os.path.isfile(p):
        continue
    hay = squash(open(p, 'rb').read())
    for s in streets:
        if s.lower() in hay:
            hits.append((rel, s))
print('=== ADDRESS AUDIT ===')
print('distinct street strings in qrz_cache.json: %d' % len(streets))
print('tracked files scanned: %d   (+ %d untracked public outputs)' % (len(tracked), len(public_extra)))
print('hits: %d' % len(hits))
for h in hits:
    print('   LEAK', h)
print('audit result: %s' % ('CLEAN - no street address from qrz_cache.json appears in any tracked file'
                            if not hits else 'FAILED'))

# ---------------- report ----------------
print()
print('=== ISSUE ROW COUNTS (rows; a member may appear under more than one Issue) ===')
for k in ('dual_residence', 'moved_out_of_area', 'stale_county_text', 'out_of_state', 'no_position',
          'class_upgrade_unrecorded'):
    print('   %-26s %3d' % (k, issue_counts[k]))
print('   %-26s %3d   distinct members %d' % ('TOTAL', sum(issue_counts.values()),
                                              len({r['CallSign'] for r in rows})))
print()
print('AVAILABILITY across all 311 roster rows (review rows + members with no issue):')
avail_rows = collections.Counter(avail_row.values())
n_clean = len(roster) - len(flagged)
print('   members in the review file (%d): %s' % (len(avail_row), dict(avail_rows)))
print('   roster rows with no issue raised (all placed in an AOI municipality with agreeing text): %d'
      % n_clean)
avail_all = collections.Counter(avail_rows)
avail_all['resident'] += n_clean
print('   whole roster: %s   (total %d)' % (dict(avail_all), sum(avail_all.values())))
print()
print('roster notes:', dict(notes))
print()
print('=== the two officer-ruling rows as written ===')
for r in rows:
    if r['CallSign'] in RULINGS:
        print(json.dumps({k: r[k] for k in ('CallSign', 'RosterHomeTown', 'QRZ_city', 'QRZ_state',
                                           'County_from_polygon', 'County_from_qrz_text', 'Issue',
                                           'Action', 'Availability')}, indent=1))
print()
print('=== county-text vs polygon, polygon inside an AOI county (%d) ===' % len(mismatch_in_aoi))
for c, cf, txt, m in sorted(mismatch_in_aoi, key=lambda x: (x[1], x[0])):
    print('   %-9s polygon=%-11s text=%-11s mcd=%s' % (c, cf, txt, m))
print('=== county-text vs polygon, pin in PA but outside the AOI (%d) ===' % len(mismatch_other_pa))
for c, cf, txt, m in sorted(mismatch_other_pa):
    print('   %-9s polygon=%-11s text=%r' % (c, cf, txt))
print('=== pins outside PA whose callbook STATE field still says PA (%d) ===' % len(text_pin_state_split))
for c, txt, city in sorted(text_pin_state_split):
    print('   %-9s text county=%-12r city=%r' % (c, txt, city))
print()
print('pin inside an AOI county but inside no municipality polygon: %d' % len(county_no_mcd), county_no_mcd)
print()
print('=== pins outside PA (%d) ===' % len(out_state))
for c, txt, city, st, lon, lat in sorted(out_state):
    print('   %-9s text: %s / %s / %s   pin (%.3f,%.3f)' % (c, txt, city, st, lon, lat))
print()
print('=== pins in PA outside the AOI (%d) ===' % len(out_aoi))
for c, cf, txt in sorted(out_aoi):
    print('   %-9s polygon=%-12s text=%r' % (c, cf, txt))
print()
print('operators counted into an AOI municipality: %d ; municipalities with >=1 operator: %d of %d'
      % (sum(counts_by_mcd.values()), len(counts_by_mcd), len(mcds)))
print()
print('unlocated (no usable coordinates): %d ; assigned by home town: %d ; refused: %d'
      % (len(unlocated), sum(assign.values()), len(refused)))
for t, why in sorted(refused):
    print('   refused: %-22r %s' % (t, why))
print('assigned:', sorted((mcds[g][0], mcds[g][1], n) for g, n in assign.items()))
sys.exit(1 if hits else 0)
# 18915 bytes
```


---

## 13. WP-9 - why `data/boundaries.gpkg` kept changing underneath people, and what stops it

**Verdict first: nobody edited a polygon.** The file every township, county and ZIP polygon on
this map comes from was byte-for-byte the same data the whole time. What moved was the SQLite
transaction counter in the file header, because `QgsVectorLayer` opens a GeoPackage read-write
and applying a subset string to it commits a transaction. The map is unchanged; the *evidence*
that it is unchanged was being destroyed by looking at it.

### 13.1 The signal that started it

WP-5's QA reported `data/boundaries.gpkg` moving `43bb3334...` -> `e261f256...` at 05:04 with row
counts unchanged, and it was not WP-5's own write. Both shas are real: `43bb3334` is the git blob
committed in `6a342f3`, `e261f256` is the working copy. Between those two states the file differs
in **2 bytes out of {LIVE_BYTES:,}**, at file offsets **27** and **95**:

| offset | SQLite header field | before | after |
|---|---|---|---|
| 24-27 | change counter | 86 | 130 (+44 write transactions) |
| 92-95 | version-valid-for | 86 | 130 (moves in lockstep) |
| 40-43 | schema cookie | 120 | 120 (unchanged: no DDL happened) |
| 28-31 | database size in pages | 12518 | 12518 (unchanged) |

A changed schema cookie would mean a table was altered. It was not. The database did work that
changed nothing.

### 13.2 Fingerprints - the lines `tools/qa_map.py` check 14 reads

Container bytes are a weak signal (they move when nothing moved). Per-layer **content** hashes
are the strong one: every feature, sorted by key, hashed as `key + WKB + all attributes`. The
`geometry=` hash is the same set as canonical WKT, so a mismatch can be classified - geometry
same but content different means the *container* was rewritten, geometry different means a
**polygon actually moved, stop and re-verify against TIGER before using any count off this file**.

```
data/boundaries.gpkg container sha256 e261f25626381db90b2158d2a06ebefee30140661c152a5d117c3b3dd5edf09c 51,273,728 bytes mode 0444 sqlite_change_counter 130
data/boundaries.gpkg layer pa_counties features 67 key GEOID content ee9098faa467f66638e5dd52f69175e144f1190da66d7e270124236aef77c03a geometry c373e381b2c42cb89fcb06c13e86ae022db5ff6045df3373ecc5ab695d237ec2
data/boundaries.gpkg layer pa_mcd features 2573 key GEOID content 5b047a97965f9452e9c3d8e8186f6046840a37c4a81f9ba3264030e31950acc6 geometry 79526664fc786bc7543fbb71d47a35595c55cc9e7d24f8596e649080833178df
data/boundaries.gpkg layer pa_zcta features 1726 key ZCTA5CE content 68ca496cb9488a42e0b290e1b200733c72268fae851b462b8333b8fa74c263f1 geometry a16a1d63c5d0ef8f4c530c7e2fa95d83459868974eeae31e20ae5dc497cb87ad
data/pa_municipalities.gpkg container sha256 d50b76efd8d3492f4ea91ff3bb4e1388fb8d51f0e77884f685e9018cf811dcf4 4,206,592 bytes mode 0444 sqlite_change_counter 980
```

Check it with `python3 tools/boundaries_checksum.py` (exit 0 all match, 1 something differs, 2
unreadable). It opens the file with `ogr.Open(path, 0)` so checking cannot itself dirty what it
measures. Verdict lines distinguish the two failure kinds:

```
verdict=pa_mcd match=NO container-rewrite-only geometry_unchanged   <- re-save/VACUUM, no data move
verdict=pa_mcd match=NO GEOMETRY_CHANGED                            <- a polygon moved: STOP
```

### 13.3 Forensics - every archived container, content-hash first

Every container this file has ever had, pulled out of git with
`git cat-file blob <commit>:data/boundaries.gpkg`, header fields and content hashes re-measured
when this section was written (these are sha256 prefixes, which is what the QA reports quote; the
8-character git blob ids are different strings):

| container | commit | committed | counter | cookie | pages | content vs the live file |
|---|---|---|---|---|---|---|
| `3780769a` | `06fa6a1` | 11-25 13:23 | 10 | 32 | 739 | only `pa_counties` (67) existed; no `pa_mcd`, no `pa_zcta` |
| `d17440c8` | `983e078` | 11-25 14:51 | 33 | 77 | 12,491 | counties + MCD identical, **`pa_zcta` differs** - the v1 ZIP layer whose features had attributes and NULL geometry |
| `0da8b578` | `3108042` | 11-25 16:06 | 41 | 98 | 12,528 | counties + MCD identical, **`pa_zcta` differs** - v2, before the `Buffer(0)` / representative-point repair |
| `113cca32` | `63a8b78` | 11-25 18:20 | 82 | 120 | 12,518 | all three identical |
| `43bb3334` | `6a342f3` | 11-25 23:38 | 86 | 120 | 12,518 | all three identical |
| `078b2970` | `d7e1691` | 11-26 02:04 | 90 | 120 | 12,518 | all three identical |
| `75d9c34b` | `794fc5a` | 11-26 03:54 | 122 | 120 | 12,518 | all three identical |
| `e261f256` | `f4da3c7` (HEAD) | 11-26 06:30 | 130 | 120 | 12,518 | the reference: 67 / 2,573 / 1,726 features |

That table is the whole answer. Since `63a8b78` the file has absorbed **48 write transactions**
(counter 82 -> 130) with **zero feature change**, and the jump WP-5 flagged - `43bb3334` to
`e261f256`, 44 of those transactions - is part of that noise. The two earlier rows *are* real data
changes (the NULL-geometry ZIP build, then the repaired rebuild), and the content hash reports
them exactly as loudly as it reports nothing for the last five. A fingerprint that cries wolf is
useless; this one distinguishes "somebody rebuilt the ZIP layer" from "somebody opened the map",

### 13.4 The writer

The session transcript for the WP-5 worker shows `python3 -u gis/wp5_build.py` starting at
**05:04:48**; the file mtime is **05:04:49.8**, and nothing else in the tree changed in that
minute. `strace -yy` on a sandbox run of the same script shows the mechanism:

```
openat(..., "boundaries.gpkg", O_RDWR)            = 4
pwrite64(5</.../boundaries.gpkg-journal>, ..., 512, 0)     <- journal header
pwrite64(5</.../boundaries.gpkg-journal>, ..., 4096, 516)  <- page 1 copy (holds the counter)
pwrite64(4</home/rick/.../boundaries.gpkg>, ..., 4096, 0)  <- commit: page 1 written back
```

Instrumenting the script phase by phase pins which statements cost a transaction:

| phase | change counter |
|---|---|
| after `QgsApplication` + `initQgis()` + `project.read()` | 130 (no change) |
| after `QgsVectorLayer('...|layername=pa_counties')` + `setSubsetString()` | 132 |
| after `QgsVectorLayer('...|layername=pa_mcd')` + `setSubsetString()` | 133 |
| after the plain `ogr.Open(GPKG)` bbox read | 133 (no change) |

So: opening the project is innocent, **creating a layer with a subset string is what writes**.
Two side effects made this look like corruption rather than noise. While the file is in WAL mode
(`openat` -> provider flips journal mode -> flips it back on close), every `nolock`/`immutable`
reader fails, and `gis/wp5_build.py` had already been hitting exactly that:

```
ERROR 1: In GetNextRawFeature(): sqlite3_step() : unable to open database file
Cannot open boundaries.gpkg in nolock mode because it is presumably in -wal mode   (x12 per run)
```

That error disappears once the file cannot be opened read-write. It was never a sandbox or
GDAL-version artefact - it was the provider tripping over its own `-wal`/`-shm` files.

Also disproved, so nobody re-investigates them: a `chmod`-protected open plus `os._exit(0)` (five
project scripts end that way, skipping GDAL destructors) does not leave a hot journal and does not
move the counter; `vl.setReadOnly(True)` does not help; a read-only open does not roll anything
forward.

### 13.5 What guards, measured on this machine (QGIS 3.44.7, GDAL 3.8.4)

| attempted guard | change counter after | usable? |
|---|---|---|
| `QgsVectorLayer(path, name, 'ogr')` (plain) | +2 | no - this is the bug |
| `+ vl.setReadOnly(True)` | +2 | **no**, editing UI only, handle is already `O_RDWR` |
| URI `\|nolock=1` | 0 | **no**, `isValid()` is False for every layer |
| 4th constructor arg (options dict) | - | does not exist: `TypeError`; `QgsProviderOptions` is absent from the 3.44.7 bindings |
| `ogr.Open(path, 0)` / `gdal.OpenEx(..., OF_READONLY)` | 0 | **yes**, for OGR code paths |
| `sqlite3.connect('file:...?mode=ro', uri=True)` | 0 | **yes**, for SQLite code paths |
| write bits cleared (`chmod 0444`) | **0** | **yes**, and the only one that also covers the QGIS provider |

`chmod 0444` makes GDAL print one line per open - `Warning 4: Failed to open ...: Permission
denied.` - then fall back to a read-only handle. Layer loads, feature count correct, subset
strings apply, renders identical. That warning is the guard working, not a fault.

### 13.6 Policy now in force

`tools/gpkg_readonly.py` is the switch (it has no heavy imports; every script can afford it):

| function | use it for |
|---|---|
| `ensure_read_only(path, why)` | clear all write bits; raise if the file stays writable |
| `protect_project_data(root, why)` | every `data/*.gpkg`, for scripts that only read a `.qgz` |
| `open_vector(path)` | `gdal.OpenEx(..., OF_VECTOR \| OF_READONLY)` |
| `sqlite_read_only(path, spatialite=)` | `mode=ro` URI connection |
| `qgs_layer(path, layer, name)` | protect, then build a `QgsVectorLayer`, then `setReadOnly(True)` |
| `status` / `protect` / `unprotect` | CLI, prints writable / wal / change counter |

Patched call sites:

| file | change |
|---|---|
| `gis/wp5_build.py` | protects both GeoPackages at the top of `main()`; the bbox read now uses `open_vector()` |
| `gis/wp5_render.py`, `gis/wp5_verify.py`, `gis/render_basemap.py` | `protect_project_data()` before `project.read()` |
| `tools/qa_map.py` | protects before reading the project; `boundary_proximity()` uses `qgs_layer()` |
| `tools/build_public_dataset.py` | `open_gpkg()` now opens `mode=ro` with SpatiaLite |
| `tools/build_municipality_summary.py` | `aoi_municipalities()` now opens `mode=ro` |

**A legitimate rebuild opts out explicitly**: `SMRA_GPKG_WRITABLE=1 python3 <script>`. With that
variable set the module leaves the file writable and prints that it did, instead of silently
protecting a file the run is meant to write. Never blanket-set it; it is per-command.

**For people using the QGIS GUI, this matters most.** `data/smra_coverage.qgz` stores its layers
as `./boundaries.gpkg|layername=pa_mcd|subset="CO_FIPS" IN (...)`, so opening the project in the
desktop - even just to look - takes the exact write path above. Both GeoPackages are therefore
left at mode `0444`. To edit: `python3 tools/gpkg_readonly.py unprotect data/boundaries.gpkg`,
do the edit, then `protect` it again and re-record the fingerprint
(`python3 tools/boundaries_checksum.py --record`) with a sentence in the commit message saying why
the geometry is trusted. `tools/watch_geopackage_writes.py` sits on the change counter and
snapshots `/proc` holders if anything writes again.

### 13.7 Proof the patch changes nothing you can see

Run in a disposable sandbox, same data, unpatched scripts vs patched:

| | unpatched | patched |
|---|---|---|
| `wp5_build.py` + `wp5_render.py` exit code | 0 | 0 |
| change counter after both | 130 -> 134 (+4) | 130 -> **130** |
| bytes differing from the pristine copy | 2 | **0** |
| proof images written | 27 deliverables | 27 deliverables |
| proof image sha256 | - | **all 27 byte-identical** |
| build log | `ERROR 1: In GetNextRawFeature(): sqlite3_step(): unable to open database file` | that error gone |

The generated `.qgz` differs only in layer UUIDs, Qt attribute ordering and `saveDateTime`
(normal per-build nondeterminism, unrelated to this change). Compared semantically instead of as
bytes: 11 map layers with identical `(type, name, datasource, CRS)` triples, 9 layer-tree entries
with identical names and checked states. The rendered pixels - the thing that actually gets
printed - are identical to the byte.
