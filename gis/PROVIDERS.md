# Basemap providers — SMRA 6-county map (WP-2)

Measured **2026-11-25** from this workstation (`curl -sS -o /dev/null -w "%{http_code}"`, and
`curl -o <file> -w "http=%{http_code} bytes=%{size_download} type=%{content_type}"` for tiles).
QGIS on this box: **3.44.7-Solothurn**.

## TL;DR — the provider strings that work

QGIS here has **no `xyz`, `wmts` or `esririaster` raster provider** installed
(`/usr/lib/qgis/plugins` has only `libprovider_wms.so` + `libprovider_arcgismapserver.so`;
a `QgsRasterLayer(..., "xyz")` returns `Cannot instantiate the 'xyz' data provider`).
Both basemaps therefore use the **`wms` provider with `type=xyz`**, which *is* how QGIS ships
XYZ/OSM/ArcGIS tile layers. `format=image/png` is **required** — without it the layer is
`isValid() == True` but renders a fully transparent (black) image.

| Layer name | Provider key | Data source (exact) |
|---|---|---|
| `98 - Open Street Map` | `wms` | `type=xyz&format=image/png&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png` |
| `99 - USGS Topo` | `wms` | `type=xyz&format=image/png&url=https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D` |

Note the ArcGIS tile route is `{z}/{y}/{x}` (row before column), OSM is `{z}/{x}/{y}`.
`%7B`/`%7D` are the `{`/`}` that QGIS writes into the project XML; literal braces also load.

## 1. `98 - Open Street Map`

**Works.** OSM standard tiles.

```
$ curl -sS -A 'smraMap-WP2/1.0 (SMRA mapping project; contact: eoc)' \
    -o gis/proof/tile_osm.png \
    -w "http=%{http_code} bytes=%{size_download} type=%{content_type}\n" \
    "https://tile.openstreetmap.org/12/1169/1546.png"
http=200 bytes=24775 type=image/png
$ file gis/proof/tile_osm.png
GIS/proof/tile_osm.png: PNG image data, 256 x 256, 8-bit colormap, non-interlaced
```

* Provider string: `type=xyz&format=image/png&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png`
* Attribution set in the project: `© OpenStreetMap contributors`
* Use a real User-Agent when you bulk-fetch tiles — OSM's tile policy rejects the empty/default one.
* **Rejected:** none for this service. `https://tile.openstreetmap.org/{z}/{x}/{y}.png` is the only
  variant used and it returned 200 on the first try.

## 2. `99 - USGS Topo`

**Works via the ArcGIS MapServer tile route** (option (b) in the brief).

```
$ curl -sS -o gis/proof/tile_usgs.png -w "http=%{http_code} bytes=%{size_download} type=%{content_type}\n" \
    "https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/export?bbox=-8700000%2C4860000%2C-8680000%2C4880000&bboxSR=3857&imageSR=3857&size=256%2C256&format=png32&transparent=false&f=image"
http=200 bytes=160377 type=image/png          # 256x256, real topographic imagery over Harrisburg
```

Tile-route endpoint used inside the project (also measured):

```
$ curl -sS -o /tmp/t.jpg -w "http=%{http_code} bytes=%{size_download} type=%{content_type}\n" \
    "https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/12/1546/1169"
http=200 bytes=24667 type=image/jpeg
```

* Provider string: `type=xyz&format=image/png&url=https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D`
* Attribution set in the project: `USGS The National Map`
* Tiles come back as **JPEG** regardless of the `format=` value; QGIS decodes them fine.

### Option (a) WMTS — reachable, but unusable as a *layer* on this build

The WMTS endpoint itself is alive and is what the EOC should use if their QGIS has the WMTS
provider (any stock OSGeo4B / Debian `qgis-python3` install does):

```
$ curl -sS -o /tmp/usgs_wmts.xml -w "http=%{http_code} bytes=%{size_download} type=%{content_type}\n" \
    "https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/WMTS/1.0.0/WMTSCapabilities.xml"
http=200 bytes=17339 type=text/xml;charset=utf-8
```

Contents (from that capabilities document, not guessed): layer `USGSTopo`, format
`image/jpgpng`, TileMatrixSets `default028mm` and `GoogleMapsCompatible`, KVP endpoint
`https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/WMTS?`, REST tile template
`https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/WMTS/tile/1.0.0/USGSTopo/{Style}/{TileMatrixSet}/{TileMatrix}/{TileRow}/{TileCol}`.

Rejected on **this** machine:

| Attempt | Result (measured) |
|---|---|
| `QgsRasterLayer(<capabilities url>, name, "wmts")` | `isValid()=False`, `Raster layer: Cannot instantiate the 'wmts' data provider` |
| `QgsRasterLayer(<mapserver url>, name, "esririaster")` | `isValid()=False`, `Cannot instantiate the 'esririaster' data provider` |
| `QgsRasterLayer(..., name, "xyz")` | `isValid()=False`, `Cannot instantiate the 'xyz' data provider` |
| `type=xyz` without `format=image/png` (either service) | layer loads but renders a fully transparent image (see `basemap_preview.png` history) |

`libprovider_wmts.so` exists only as a **QGIS Server** module (`/usr/lib/qgis/server/libwmts.so`),
not as a raster provider — installing packages is out of scope for WP-2, so option (b) is what the
shipped project uses.

## 3. WMTS connections snippet for the EOC

Drop this in the EOC's QGIS profile settings file
(`~/.config/QGIS/QGIS3.conf` on Linux, or `~/.config/QGIS/QGIS3/profiles/default/QGIS/QGIS3.ini`;
on Windows `%APPDATA%\QGIS\QGIS3\profiles\default\QGIS\QGIS3.ini`). Merge into the existing
`[WMTS]`/`[WMS]` groups rather than replacing the file.

```ini
[WMTS]
connections\USGS_Topo\authcfg=
connections\USGS_Topo\url=https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/WMTS/1.0.0/WMTSCapabilities.xml
connections\USGSTopo\username=
connections\USGSTopo\password=

[WMS]
connections\USGS_Topo_MapServer\authcfg=
connections\USGS_Topo_MapServer\url=https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer
connections\OSM_Standard\authcfg=
connections\OSM_Standard\url=https://tile.openstreetmap.org/
```

Equivalent GUI route: *Layer ▸ Data Source Manager ▸ WMTS ▸ New*, Name `USGS Topo`,
URL `https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/WMTS/1.0.0/WMTSCapabilities.xml`
→ Connect → add the `USGSTopo` layer (TileMatrix `GoogleMapsCompatible`).

If the EOC's QGIS also lacks the WMTS provider, add the layer as **XYZ tiles** with
`https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}` —
this is what `data/basemap_smra_6co.qgz` contains.

## 4. OFFLINE FALLBACK — local tile cache for the AOI

**Not executed by WP-2.** Do this only when the EOC asks for an offline kit.
AOI in EPSG:3857: `-8721882.103653 4822442.387443 -8471413.249368 4990241.810616`
(lon/lat `-78.35, 39.70, -76.10, 40.85`), zooms **8–13**.

### 4a. QGIS "Make XYZ tiles" (preferred — it is what the project expects)

GUI: *Layer ▸ Data Source Manager ▸ Tile Players / Processing ▸ "Generate XYZ tiles (Directory)"*,
or headless:

```bash
export QT_QPA_PLATFORM=offscreen
# 1. a scratch project holding just the online layer
python3 - <<'PY'
import os
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer
app = QgsApplication([], False); app.initQgis()
p = QgsProject.instance()
for name, url in (("osm", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
                  ("usgs", "https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}")):
    lyr = QgsRasterLayer("type=xyz&format=image/png&url=" + url.replace("{", "%7B").replace("}", "%7D"), name, "wms")
    p.addMapLayer(lyr)
p.setCrs("EPSG:3857")
p.write("/tmp/tilecache_project.qgz")
PY

# 2. run the native algorithm twice, once per layer (MULITILE / EXTENT flags per --help)
qgis_process help native:makexyztiles   # confirm parameter names on your build first
qgis_process run native:makexyztiles \
  --PROJECT_PATH=/tmp/tilecache_project.qgz --EXTENT='-8721882.103653,4822442.387443,-8471413.249368,4990241.810616' \
  --EXTENT_CRS=EPSG:3857 --ZOOM_MIN=8 --ZOOM_MAX=13 --TILESIZE=256 \
  --OUTPUT=/home/rick/data/research/smraMap/data/tilecache/osm

qgis_process run native:makexyztiles \
  --PROJECT_PATH=/tmp/tilecache_project.qgz --EXTENT='-8721882.103653,4822442.387443,-8471413.249368,4990241.810616' \
  --EXTENT_CRS=EPSG:3857 --ZOOM_MIN=8 --ZOOM_MAX=13 --TILESIZE=256 \
  --OUTPUT=/home/rick/data/research/smraMap/data/tilecache/usgs
```

(`qgis_process algorithms | grep -i tile` returned **nothing** on this workstation, so the
`native:makexyztiles` id above is *not* verified here — it is the documented QGIS name and must be
confirmed with `qgis_process help` on the EOC machine. The GUI dialog is the reliable route.)

### 4b. `gdal2tiles.py` from a warped mosaic

```bash
# one mosaic covering the AOI at z13 pixel size, then tile it
ogr2ogr -a_srs EPSG:4326 /tmp/aoi.geojson <<'J' 2>/dev/null || true
{"type":"Polygon","coordinates":[[[-78.35,39.70],[-76.10,39.70],[-76.10,40.85],[-78.35,40.85],[-78.35,39.70]]]}
J
gdalwarp -te -8721882.103653 4822442.387443 -8471413.249368 4990241.810616 \
         -tr 30 30 -r bilinear /tmp/usgs_src.tif /tmp/aoi.tif      # /tmp/usgs_src.tif = downloaded export
gdal2tiles.py -z 8-13 -w none --tmscompatible /tmp/aoi.tif data/tilecache/usgs_tms
```

(`gdal2tiles.py` is present at `/usr/bin/gdal2tiles.py`; `/tmp/usgs_src.tif` is not provided by
WP-2 — build it with the `.../MapServer/export?...&f=image` URL of §2 or `gdal_translate` on a
large `export` request.)

### 4c. Point the layer at the local cache instead of the network

XYZ providers accept `file://` templates — verified: the following layer reports
`isValid() = True` against a hand-made `/tmp/wp2cache/12/1169/1546.png` tree.

```
type=xyz&format=image/png&url=file:///home/rick/data/research/smraMap/data/tilecache/osm/%7Bz%7D/%7Bx%7D/%7By%7D.png
type=xyz&format=image/png&url=file:///home/rick/data/research/smraMap/data/tilecache/usgs/%7Bz%7D/%7By%7D/%7Bx%7D.png
```

Headless swap, then re-save the project:

```bash
export QT_QPA_PLATFORM=offscreen
python3 - <<'PY'
from qgis.core import QgsApplication, QgsProject
app = QgsApplication([], False); app.initQgis()
p = QgsProject.instance(); p.read("/home/rick/data/research/smraMap/data/basemap_smra_6co.qgz")
for l in p.mapLayers().values():
    if l.name().startswith("98"):
        l.setDataSource("type=xyz&format=image/png&url=file:///home/rick/data/research/smraMap/data/tilecache/osm/%7Bz%7D/%7Bx%7D/%7By%7D.png",
                        l.name(), "wms")
    elif l.name().startswith("99"):
        l.setDataSource("type=xyz&format=image/png&url=file:///home/rick/data/research/smraMap/data/tilecache/usgs/%7Bz%7D/%7By%7D/%7Bx%7D.png",
                        l.name(), "wms")
p.write("/home/rick/data/research/smraMap/data/basemap_smra_6co_offline.qgz")
PY
```

Caveat found in testing: the `file://` layer *loads*, but a single-tile test render at the tile's
own extent came back flat, so confirm the cache layout (`z/x/y.png`, QGIS style, **not** TMS) by
eyeballing it in the GUI before shipping an offline kit. A `.mbtiles` package or the GUI's
"Make XYZ tiles" output opened directly is the safer offline path if `file://` misbehaves.
