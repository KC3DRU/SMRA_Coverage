#!/usr/bin/env python3
"""
build_public_dataset.py — WP-4: fuzzed, spatially-joined, publishable operator dataset.

WHAT THIS DOES
  Reads the PRIVATE roster (Membership20261124.csv) + the PRIVATE QRZ callbook cache
  (qrz_cache.json) + data/boundaries.gpkg (WP-3, EPSG:4269) and writes PUBLISHABLE
  artefacts:

    data/operators_public.csv        one row per living member with a call sign
    data/operators_public.geojson    the plotted subset only (rows with coordinates)
    data/mcd_operator_counts.csv     one row per AOI MCD, zeros included

RULES ENCODED HERE (binding, from briefs/WP4.md + supervisor addendum 2026-11-25)
  * QRZ is the SOLE location source. There is no HamQTH fallback anywhere in this file,
    and hamqth_cache.json is never opened. hamqth_cache.json is read by nobody here.
  * The placeholder centroid 40.72,-74.06 (HamQTH "United States") is never a location.
  * LocationSource is always "qrz". LocationPrecision is carried through and never upgraded:
    exact pin / ZIP centroid / coarse pin / 6-char grid.
  * Fuzz: deterministic pseudo-random offset from sha256(CallSign), 0-400 m, rounded to
    4 decimals. Re-runs give the same answer; two releases cannot be triangulated.
  * The fuzzed point must stay inside the MCD (else county) the TRUE point resolved to;
    resample with the next 4 hex digits, then retry at 500 m, else MCD centroid + report.
  * True (unfuzzed) coordinates are never written to a committed file.
  * Out-of-area operators (resolved position outside the 8 AOI counties) are dropped from
    the map: no point, no hollow symbol, no coordinates in the public CSV. They keep a row
    (county-level only) so the roster always reconciles.
  * County/MCD come from point-in-polygon on the true point. Polygon wins over any county
    STRING (QRZ or otherwise). If a point hits no polygon, fields stay empty — never forced.
  * MCD/MCDGEOID and FuzzLat/FuzzLon are only published for InAOI = yes rows: an
    out-of-area township identifier adds identifiability and zero map value.

NO NETWORK ACCESS. NO PACKAGE INSTALLS. Uses stdlib + Spatialite via sqlite3
(mod_spatialite), which is already installed. Deterministic: same inputs -> byte-identical
outputs.

USAGE
  python3 tools/build_public_dataset.py            # build everything
  python3 tools/build_public_dataset.py --report    # build + diff-able summary (stdout)
  python3 tools/build_public_dataset.py --privacy-guard   # scan git ls-files for leaks
"""

from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
import math
import os
import re
import sqlite3
import struct
import subprocess
import sys
from collections import Counter, OrderedDict, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROSTER_CSV = os.path.join(ROOT, "Membership20261124.csv")
QRZ_CACHE = os.path.join(ROOT, "qrz_cache.json")
GPKG = os.path.join(ROOT, "data", "boundaries.gpkg")
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gpkg_readonly                                # noqa: E402  WP-9: read-only guard
LEGACY_REPORT = os.path.join(ROOT, "data", "location_source_report.csv")
OUT_CSV = os.path.join(ROOT, "data", "operators_public.csv")
OUT_GEOJSON = os.path.join(ROOT, "data", "operators_public.geojson")
OUT_MCD = os.path.join(ROOT, "data", "mcd_operator_counts.csv")
AVAIL_CSV = os.path.join(ROOT, "data", "availability_overrides.csv")

# Area of interest: 8 south-central PA counties (FIPS verified against pa_counties by WP-3).
AOI_COUNTIES = OrderedDict([
    ("42001", "Adams"),
    ("42041", "Cumberland"),
    ("42043", "Dauphin"),
    ("42055", "Franklin"),
    ("42067", "Juniata"),
    ("42071", "Lancaster"),
    ("42099", "Perry"),
    ("42133", "York"),
])
EXPECTED_MCD_COUNTS = {"42001": 34, "42041": 33, "42043": 40, "42055": 22,
                       "42067": 17, "42071": 60, "42099": 30, "42133": 72}

CAPABILITIES = ["HF Equip", "DMR Radio", "WinLink", "NVIS Antenna", "GO Kit", "Portable Power"]

# Section 2 column order, verbatim from the brief. `InAOI` is defined by the brief but
# absent from its column list; it is appended last so the mandated 18-column prefix stays
# byte-exact for anything reading the header positionally. `Availability` (WP-4b, Rick's
# ruling 2026-11-25) is appended after it for the same reason.
PUBLIC_COLUMNS = (["CallSign", "FirstName", "LicenseClass", "FuzzLat", "FuzzLon",
                   "LocationSource", "LocationPrecision", "County", "CountyGEOID",
                   "MCD", "MCDGEOID", "On_Map"] + CAPABILITIES + ["InAOI", "Availability"])

# WP-4b: being on the map means "we hold a residence coordinate inside the eight counties".
# It does not mean the person can help during a Carlisle crisis. Availability is a separate
# answer, held by the club officer, recorded in data/availability_overrides.csv so a ruling
# survives a rebuild instead of being re-typed into the CSV by hand (and lost next run).
#
# WP-4d, after WP-10 (2026-11-26): the default used to be "resident". WP-10 confirmed that no
# member has ever been asked, so 309 people were asserted to live here year-round on the strength
# of a default value. A residence coordinate inside the eight counties is evidence about
# residence and says nothing at all about availability, so it must not launder into "resident".
# The default is now "unknown": the honest answer to a question nobody has asked. Only
# availability_overrides.csv can put anything else in the column, and every such value names the
# officer who decided it.
AVAIL_DEFAULT = "unknown"
# "unavailable_assumed" is OUR guess, made by an officer without a member's answer.
# "not_resident_self_reported" is THEIR answer: a member who says they spend most of the year
# elsewhere. The two are deliberately separate values, because filing a member's own answer under
# a label reserved for our guesses both disrespects the answer and teaches the next reader to
# treat assumptions and self-reports as the same kind of thing.
AVAIL_VALUES = ("resident", "dual_residence", "unavailable_assumed",
                "not_resident_self_reported", "unknown")

CLASS_LONG = {"T": "Technician", "G": "General", "E": "Amateur Extra", "A": "Amateur Extra"}

# QRZ precision token -> public legend wording (brief's four + coarse pin, which QRZ emits).
PRECISION_PUBLIC = {"exact_pin": "exact pin", "grid6": "6-char grid", "grid4": "4-char grid",
                    "zip_centroid": "ZIP centroid", "coarse_pin": "coarse pin"}
SOFT_PRECISION = {"zip_centroid", "coarse_pin"}   # township assignment is not reliable

FUZZ_RADIUS_M = 400.0        # Rick 2026-11-25: a quarter mile, not 2.5 km
FUZZ_FALLBACK_RADIUS_M = 500.0
FUZZ_TRIES = 20
PLACEHOLDER = (40.72, -74.06)   # HamQTH "United States" entity centre - never a location
PLACEHOLDER_TOL = 0.01


# --------------------------------------------------------------------------- helpers
def norm_callsign(raw: str) -> str:
    """CALLSIGN@ARRL.NET -> CALLSIGN ; 'W3SMF - SK' -> W3SMF ; Kc3RBW -> KC3RBW.

    The first example is a pattern, not a real address: a member's ARRL mail-forwarding
    address is personal data and must never appear in a tracked file.
    """
    c = (raw or "").strip().upper()
    c = c.split("@")[0].strip()
    c = re.sub(r"[\s\-]*\bSK\b[\s.\-]*$", "", c).strip()
    return re.sub(r"[^A-Z0-9/]", "", c)


def is_deceased(raw: str) -> bool:
    """Roster marks silent keys as 'W3SMF - SK'. Word-bounded, so KG3SKY stays alive."""
    return bool(re.search(r"\bSK\b", (raw or "").upper()))


def hex_tokens(callsign: str):
    """Deterministic stream of 4-hex tokens derived only from the call sign.

    Token 0/1 are sha256(CallSign)[0:4]/[4:8] exactly as the brief specifies; if a row
    needs more than 8 tries the stream is extended with sha256(CallSign + '#n')."""
    n = 0
    while True:
        seed = callsign if n == 0 else f"{callsign}#{n}"
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        for i in range(0, len(digest), 4):
            yield digest[i:i + 4]
        n += 1


def offset_point(lat: float, lon: float, bearing_deg: float, dist_m: float):
    """Local-flat offset. At 400 m and 40 deg N the error is far below rounding (11 m)."""
    brg = math.radians(bearing_deg)
    d_lat = dist_m * math.cos(brg) / 111320.0
    d_lon = dist_m * math.sin(brg) / (111320.0 * math.cos(math.radians(lat)))
    return round(lat + d_lat, 4), round(lon + d_lon, 4)


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ---------------------------------------------------------------------- geometry core
#
# Containment is computed here rather than inside Spatialite loaded straight from python:
# mod_spatialite 5.1 opened on this GDAL-written GPKG parses the MULTIIPOLYGON blobs but
# returns nonsense for ST_Contains/ST_Within (the NAD83 definition GDAL stores declares
# lat-before-long axes, and Spatialite then reads the stored lon/lat the other way round).
# GDAL's own `ogrinfo -dialect SQLite` is not affected, so every join this script publishes
# is re-verified with ST_Contains through ogrinfo (see verify_with_spatialite) and any
# disagreement is reported loudly instead of shipped.
#
# The layers are EPSG:4269 (NAD83); QRZ gives WGS84. NAD83(2011) and WGS84 differ by well
# under a metre here, so the coordinates are compared as-is. That error is three orders of
# magnitude smaller than the 400 m fuzz.

EPS = 1e-9


def parse_gpkg_blob(buf):
    """GPKG geometry blob -> list of polygons; each polygon = list of rings (x, y) tuples."""
    if buf[:2] != b"GP":
        raise ValueError("not a GPKG geometry blob")
    flags = buf[3]
    little = bool(flags & 0x01)
    env_ind = (flags >> 1) & 0x07
    env_len = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[env_ind]
    off = 8 + env_len
    endian = "<" if little else ">"
    return _parse_wkb(buf, off, endian)[0]


def _parse_wkb(buf, off, endian):
    bo = buf[off]
    if bo == 1:
        endian = "<"
    elif bo == 0:
        endian = ">"
    wkb_type = _u32(buf, off + 1, endian)
    base = wkb_type & 0x000000FF
    off += 5
    if base == 3:                                     # POLYGON
        n = _u32(buf, off, endian); off += 4
        rings = []
        for _ in range(n):
            k = _u32(buf, off, endian); off += 4
            pts = []
            for _ in range(k):
                x = _f64(buf, off, endian); y = _f64(buf, off + 8, endian); off += 16
                pts.append((x, y))
            rings.append(pts)
        return [rings], off
    if base == 6:                                     # MULTIPOLYGON
        n = _u32(buf, off, endian); off += 4
        polys = []
        for _ in range(n):
            p, off = _parse_wkb(buf, off, endian)
            polys.extend(p)
        return polys, off
    raise ValueError(f"unsupported WKB type {wkb_type} (polygon layers only)")


def _u32(buf, off, endian):
    return struct.unpack(endian + "I", buf[off:off + 4])[0]


def _f64(buf, off, endian):
    return struct.unpack(endian + "d", buf[off:off + 8])[0]


def ring_bbox(ring):
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def point_on_segment(x, y, x1, y1, x2, y2):
    cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
    if abs(cross) > EPS:
        return False
    return (min(x1, x2) - EPS <= x <= max(x1, x2) + EPS and
            min(y1, y2) - EPS <= y <= max(y1, y2) + EPS)


def point_in_ring(x, y, ring, strict=False):
    """Even-odd ray casting. `strict=True` follows DE-9IM `ST_Contains`: a point sitting on a
    boundary is NOT inside. That is the semantics used for municipality attribution, because
    assigning a boundary point to one of the two townships it touches is a guess, and a guess
    published as a count is worse than a county-only count (AA3HB, 0.0 m off the
    Hampden/Mechanicsburg line). `strict=False` counts an on-edge point as inside, which is what
    you want when you only need to know whether the point is anywhere in the parent area."""
    on_edge = False
    inside = False
    n = len(ring)
    for i in range(n - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        if point_on_segment(x, y, x1, y1, x2, y2):
            if strict:
                return False
            on_edge = True
            break
        if (y1 > y) != (y2 > y):
            xint = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xint:
                inside = not inside
    return inside or on_edge


def polygon_contains(pol, x, y, strict=False):
    if not point_in_ring(x, y, pol[0], strict):
        return False
    for hole in pol[1:]:
        if point_in_ring(x, y, hole, strict=False):   # on a hole edge is still outside
            return False
    return True


def ring_centroid(ring):
    """Shoelace centroid of a closed ring -> (lon, lat, |area| in deg^2)."""
    a = cx = cy = 0.0
    n = len(ring)
    for i in range(n - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        cr = x1 * y2 - x2 * y1
        a += cr
        cx += (x1 + x2) * cr
        cy += (y1 + y2) * cr
    if abs(a) < 1e-15:
        xs = [p[0] for p in ring]; ys = [p[1] for p in ring]
        return sum(xs) / len(xs), sum(ys) / len(ys), 0.0
    a /= 2.0
    return cx / (6 * a), cy / (6 * a), abs(a)


class PolygonIndex:
    """bbox-prefiltered point-in-polygon over a GPKG layer, in pure Python."""

    def __init__(self, conn, table, attrs):
        self.table = table
        self.attrs = attrs
        self.records = {}          # fid -> dict(attrs=..., polys=..., ring_bboxes=..., bbox=...)
        rows = conn.execute(f"SELECT fid, {attrs}, geom FROM {table}").fetchall()
        for fid, *rest in rows:
            geom = rest[-1]
            values = rest[:-1]
            if geom is None:
                continue
            polys = parse_gpkg_blob(bytes(geom))
            polys = [p for p in polys if len(p) >= 1 and len(p[0]) >= 4]
            if not polys:
                continue
            rb = [[ring_bbox(r) for r in p] for p in polys]
            gx0 = min(b[0] for pr in rb for b in pr)
            gy0 = min(b[1] for pr in rb for b in pr)
            gx1 = max(b[2] for pr in rb for b in pr)
            gy1 = max(b[3] for pr in rb for b in pr)
            self.records[fid] = {"attrs": values, "polys": polys, "rb": rb,
                                 "bbox": (gx0, gy0, gx1, gy1)}

    def _contains(self, rec, x, y, strict=False):
        gx0, gy0, gx1, gy1 = rec["bbox"]
        if not (gx0 - EPS <= x <= gx1 + EPS and gy0 - EPS <= y <= gy1 + EPS):
            return False
        for pol, boxes in zip(rec["polys"], rec["rb"]):
            bx0, by0, bx1, by1 = boxes[0]
            if not (bx0 - EPS <= x <= bx1 + EPS and by0 - EPS <= y <= by1 + EPS):
                continue
            if polygon_contains(pol, x, y, strict):
                return True
        return False

    def hit(self, lat, lon, fid=None, strict=False):
        """Attributes of the containing feature, or None. Never force a match."""
        if fid is not None:
            rec = self.records.get(fid)
            if rec and self._contains(rec, lon, lat, strict):
                return rec["attrs"]
            return None
        hits = [rec for rec in self.records.values()
                if self._contains(rec, lon, lat, strict)]
        if not hits:
            return None
        if len(hits) > 1:            # shared border / sliver: smallest polygon wins
            hits.sort(key=lambda r: (r["bbox"][2] - r["bbox"][0]) * (r["bbox"][3] - r["bbox"][1]))
        return hits[0]["attrs"]

    def centroid(self, fid):
        rec = self.records[fid]
        ax = ay = a = 0.0
        for pol in rec["polys"]:
            cx, cy, w = ring_centroid(pol[0])
            ax += cx * w; ay += cy * w; a += w
        if a == 0:
            b = rec["bbox"]
            return round((b[1] + b[3]) / 2, 4), round((b[0] + b[2]) / 2, 4)
        return round(ay / a, 4), round(ax / a, 4)


def open_gpkg(path):
    if not os.path.exists(path):
        sys.exit(f"FATAL: {path} missing - WP-3 owns boundaries. Report PART-WP4-DONE.")
    # mode=ro: this builder only reads polygons.  A plain sqlite3.connect() takes the file
    # read-write, and a stray write here would move the QA fingerprint for no reason (WP-9).
    gpkg_readonly.ensure_read_only(path, why="build_public_dataset reads it", quiet=True)
    conn = gpkg_readonly.sqlite_read_only(path, spatialite=True)
    try:
        conn.execute("SELECT spatialite_version()").fetchone()
    except sqlite3.OperationalError:
        sys.exit("FATAL: mod_spatialite not loadable")
    for layer in ("pa_counties", "pa_mcd"):
        n = conn.execute(f"SELECT COUNT(*) FROM {layer}").fetchone()[0]
        if not n:
            sys.exit(f"FATAL: layer {layer} empty/missing - report PART-WP4-DONE")
    return conn


# --------------------------------------------------------------------------- the build
def load_inputs():
    roster = list(csv.DictReader(open(ROSTER_CSV, newline="", encoding="utf-8-sig")))
    qrz = json.load(open(QRZ_CACHE, encoding="utf-8"))
    if len(qrz) < 279:
        sys.exit(f"FATAL: qrz_cache.json has {len(qrz)} records (<279) - report PART-WP4-DONE, "
                 "do not paper over the gap with HamQTH.")
    return roster, qrz


def load_availability():
    """{call sign: availability} from data/availability_overrides.csv. Absent file or absent
    call sign => `AVAIL_DEFAULT`, which is `unknown`: nobody has ever been asked (WP-10 found zero
    member-answered availability values), and a residence coordinate is not an offer to help. The
    optimistic default of `resident` was removed in WP-4d for that reason."""
    out = {}
    if not os.path.exists(AVAIL_CSV):
        return out
    with open(AVAIL_CSV, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            cs = norm_callsign((r.get("CallSign") or "").strip())
            val = (r.get("Availability") or "").strip()
            if not cs:
                continue
            if val not in AVAIL_VALUES:
                sys.exit(f"FATAL: {AVAIL_CSV}: {cs}: Availability {val!r} is not one of "
                         f"{AVAIL_VALUES}")
            # WP-4d, after WP-10: a value that is not the honest default is an officer's ruling, and
            # a ruling with no name behind it is indistinguishable from the fabricated 309 this
            # column used to carry. Refusing to build is deliberate - it names the line here, at the
            # file where the edit was made, instead of leaving it for a QA report someone reads in
            # 2027. Delete the row instead, and let the honest default stand.
            if val != AVAIL_DEFAULT and not (r.get("DecidedBy") or "").strip():
                sys.exit(f"FATAL: {AVAIL_CSV}: {cs}: Availability {val!r} names no DecidedBy. "
                         f"Put the deciding officer in DecidedBy, or drop the row and leave this "
                         f"member at {AVAIL_DEFAULT!r}.")
            out[cs] = val
    return out


def usable_position(rec):
    """(lat, lon) or None. Rejects missing coords and the HamQTH US placeholder."""
    if not rec:
        return None
    lat, lon = rec.get("lat"), rec.get("lon")
    if lat in (None, "") or lon in (None, ""):
        return None
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if abs(lat) < 1e-9 and abs(lon) < 1e-9:
        return None
    if abs(lat - PLACEHOLDER[0]) < PLACEHOLDER_TOL and abs(lon - PLACEHOLDER[1]) < PLACEHOLDER_TOL:
        return None
    return lat, lon


def build():
    roster, qrz = load_inputs()
    avail = load_availability()
    conn = open_gpkg(GPKG)
    counties = PolygonIndex(conn, "pa_counties", "fid, GEOID, NAME")
    mcds = PolygonIndex(conn, "pa_mcd", "fid, GEOID, NAME, CO_FIPS")

    stats = Counter()
    joined_points = []          # (callsign, true lat, true lon) - cross-checked with ST_Contains
    fuzz_points = []            # (callsign, fuzz lat, fuzz lon, mcd fid, county fid)
    rows_by_callsign = OrderedDict()
    order = []
    centroided = []
    county_no_mcd = []
    out_of_area = []
    unlocated = []
    no_county = []
    class_disagree = []
    distances = []

    for idx, r in enumerate(roster):
        raw_cs = r.get("Call Sign", "")
        cs = norm_callsign(raw_cs)
        if not cs:
            stats["row_no_callsign"] += 1
            continue
        if is_deceased(raw_cs):
            stats["row_deceased"] += 1
            continue
        if cs in rows_by_callsign:
            stats["row_duplicate_callsign"] += 1
            continue

        rec = qrz.get(cs)
        first = (r.get("First Name") or "").strip()
        roster_cls = (r.get("License Class") or "").strip().upper()[:1]
        qrz_cls = ((rec or {}).get("class") or "").strip().upper()[:1]
        pub_cls = CLASS_LONG.get(qrz_cls) or CLASS_LONG.get(roster_cls) or ""
        if qrz_cls and roster_cls and qrz_cls != roster_cls:
            class_disagree.append((cs, roster_cls or "(blank)", qrz_cls))

        pos = usable_position(rec)
        prec_raw = (rec or {}).get("precision") or ""
        entry = {
            "CallSign": cs,
            "FirstName": first,
            "LicenseClass": pub_cls,
            "FuzzLat": "", "FuzzLon": "",
            "LocationSource": "qrz" if pos else "",
            "LocationPrecision": PRECISION_PUBLIC.get(prec_raw, ""),
            "County": "", "CountyGEOID": "", "MCD": "", "MCDGEOID": "",
            "On_Map": "no",
            **{c: "" for c in CAPABILITIES},
            "InAOI": "no",
            "Availability": avail.get(cs, AVAIL_DEFAULT),
        }
        stats["availability_" + avail.get(cs, AVAIL_DEFAULT)] += 1
        if cs in avail:
            stats["availability_ruled"] += 1
        # private side-channel for the master build / QA (never published)
        meta = {"qrz_county": (rec or {}).get("county") or "",
                "qrz_state": ((rec or {}).get("state") or "").strip().upper(),
                "precision_raw": prec_raw,
                "true": pos, "roster_class": roster_cls, "qrz_class": qrz_cls,
                "row_index": idx, "status": (rec or {}).get("status") or "absent"}

        if pos is None:
            stats["unlocated_no_position"] += 1
            unlocated.append(cs)
            rows_by_callsign[cs] = (entry, meta)
            order.append(cs)
            continue

        # STRICT containment (ST_Contains semantics) at both levels: a point that sits on a
        # boundary belongs to neither side, and inventing a parent for it is how a count becomes
        # a guess. County and municipality are resolved independently so a township-line point
        # can still be counted in its county.
        chit = counties.hit(pos[0], pos[1], strict=True)
        joined_points.append((cs, pos[0], pos[1]))
        if chit is None:
            stats["no_polygon_hit"] += 1
            no_county.append(cs)
            rows_by_callsign[cs] = (entry, meta)
            order.append(cs)
            continue
        c_fid, c_geoid, c_name = chit[0], chit[1], chit[2]
        entry["County"] = c_name
        entry["CountyGEOID"] = c_geoid
        in_aoi = c_geoid in AOI_COUNTIES
        entry["InAOI"] = "yes" if in_aoi else "no"

        mhit = mcds.hit(pos[0], pos[1], strict=True)
        if mhit:
            m_fid, m_geoid, m_name, m_cofips = mhit[0], mhit[1], mhit[2], mhit[3]
            meta.update({"mcd_fid": m_fid})
            if in_aoi and m_cofips != c_geoid:
                stats["mcd_county_mismatch"] += 1
        else:
            m_geoid = m_name = m_fid = None

        if not in_aoi:
            stats["dropped_out_of_area"] += 1
            out_of_area.append((cs, c_name, c_geoid, "no MCD" if m_fid is None else "MCD"))
            if m_fid is None:
                stats["out_of_area_no_mcd"] += 1
            rows_by_callsign[cs] = (entry, meta)
            order.append(cs)
            continue

        if m_fid is not None:
            entry["MCD"] = m_name
            entry["MCDGEOID"] = m_geoid
        else:
            # In the AOI, in a county, on a township line: still a member of the county and still
            # mapped, but attributed to no municipality. WP-8 and the supervisor, 2026-11-26:
            # "counted at county level only, nobody nudges the point".
            stats["in_aoi_county_no_mcd"] += 1
            county_no_mcd.append((cs, c_name, prec_raw))

        # ---- fuzz, with push-back into the MCD (county-only containment if MCD unknown)
        def inside(lat4, lon4):
            if counties.hit(lat4, lon4, fid=c_fid, strict=True) is None:
                return False
            if m_fid is None:
                return True
            return mcds.hit(lat4, lon4, fid=m_fid, strict=True) is not None

        meta.update({"county_fid": c_fid})
        fuzz = None
        used_radius = None
        for radius in (FUZZ_RADIUS_M, FUZZ_FALLBACK_RADIUS_M):
            it = hex_tokens(cs if radius == FUZZ_RADIUS_M else f"{cs}@500")
            for _ in range(FUZZ_TRIES):
                b_tok = next(it)
                d_tok = next(it)
                bearing = int(b_tok, 16) / 0x10000 * 360.0
                dist = int(d_tok, 16) / 0x10000 * radius
                cand = offset_point(pos[0], pos[1], bearing, dist)
                if inside(*cand):
                    fuzz = cand
                    used_radius = radius
                    break
            if fuzz:
                break
        if fuzz is None:
            fuzz = mcds.centroid(m_fid) if m_fid is not None else counties.centroid(c_fid)
            centroided.append((cs, m_name, c_name))
            stats["centroided"] += 1
        elif used_radius == FUZZ_FALLBACK_RADIUS_M:
            stats["needed_500m_retry"] += 1

        entry["FuzzLat"], entry["FuzzLon"] = f"{fuzz[0]:.4f}", f"{fuzz[1]:.4f}"
        fuzz_points.append((cs, fuzz[0], fuzz[1], m_fid, c_fid))
        entry["On_Map"] = "yes"
        stats["plotted_in_aoi"] += 1
        distances.append((haversine_m(pos[0], pos[1], fuzz[0], fuzz[1]), cs))
        if prec_raw in SOFT_PRECISION:
            stats[f"plotted_soft_{prec_raw}"] += 1
        elif prec_raw == "exact_pin":
            stats["plotted_exact_pin"] += 1
        rows_by_callsign[cs] = (entry, meta)
        order.append(cs)

    conn.close()
    return dict(stats=stats, rows=rows_by_callsign, order=order, joined_points=joined_points,
                fuzz_points=fuzz_points, centroided=centroided,
                county_no_mcd=county_no_mcd, out_of_area=out_of_area, unlocated=unlocated,
                no_county=no_county, class_disagree=class_disagree, distances=distances,
                availability=avail,
                roster_rows=len(roster), qrz_records=len(qrz))


# --------------------------------------------------- authoritative ST_Contains re-check
def spatialite_batch(points, layer, rtree="", chunk=120, pred="ST_Contains"):
    """Resolve (label, lat, lon) -> set(geoids) with real Spatialite ST_Contains through
    `ogrinfo -dialect SQLite` (the only Spatialite on this box that reads these GDAL-written
    blobs correctly). The R*Tree is joined in so each subquery only tests a few polygons.
    Runs in chunks to keep the statement a sane size."""
    results = defaultdict(set)
    for i in range(0, len(points), chunk):
        part = points[i:i + chunk]
        pieces = []
        for label, lat, lon in part:
            wkt = f"GeomFromText('POINT({lon:.9f} {lat:.9f})',4269)"
            if rtree:
                pieces.append(
                    f"SELECT '{label}' AS lbl, t.GEOID AS geoid FROM {layer} t, {rtree} r "
                    f"WHERE r.id=t.fid AND r.minx<={lon:.6f} AND r.maxx>={lon:.6f} "
                    f"AND r.miny<={lat:.6f} AND r.maxy>={lat:.6f} "
                    f"AND {pred}(t.geom, {wkt})=1")
            else:
                pieces.append(f"SELECT '{label}' AS lbl, t.GEOID AS geoid FROM {layer} t "
                              f"WHERE {pred}(t.geom, {wkt})=1")
        sql = " UNION ALL ".join(pieces)
        p = subprocess.run(["ogrinfo", "-q", "-dialect", "SQLite", "-sql", sql, GPKG],
                           capture_output=True, text=True)
        if p.returncode != 0:
            raise RuntimeError(f"ogrinfo failed: {p.stderr[:400]}")
        lbl = None
        for line in p.stdout.splitlines():
            line = line.strip()
            m = re.match(r"OGRFeature\(SELECT\):(\d+)", line)
            if m:
                lbl = None
                continue
            m = re.match(r"lbl \(String\) = (.*)", line)
            if m:
                lbl = m.group(1).strip()
                continue
            m = re.match(r"geoid \(String\) = (.*)", line)
            if m and lbl is not None:
                results[lbl].add(m.group(1).strip())
    return results


def crosscheck(b):
    """Compare the published join with ST_Contains, for the true points and for the fuzzed
    points that went into the file. Returns lines for the report; a disagreement is a bug."""
    lines = []
    county_sc = spatialite_batch(b["joined_points"], "pa_counties", "rtree_pa_counties_geom")
    mcd_sc = spatialite_batch(b["joined_points"], "pa_mcd", "rtree_pa_mcd_geom")
    bad = 0
    boundary = []
    for cs, lat, lon in b["joined_points"]:
        e, _ = b["rows"][cs]
        want_c = {e["CountyGEOID"]} if e["CountyGEOID"] else set()
        if county_sc.get(cs, set()) != want_c:
            bad += 1
            lines.append(f"    COUNTY MISMATCH vs ST_Contains {cs}: python={e['CountyGEOID'] or '(none)'} "
                         f"spatialite={sorted(county_sc.get(cs, set())) or '(none)'}")
        if e["InAOI"] == "yes" and e["MCDGEOID"]:
            if mcd_sc.get(cs, set()) != {e["MCDGEOID"]}:
                boundary.append((cs, lat, lon, e))
    # A point sitting exactly on a shared township line gives ST_Contains=0/ST_Touches=1.
    # That is not a wrong join; classify it instead of calling it a mismatch.
    touch = spatialite_batch([(cs, lat, lon) for cs, lat, lon, _ in boundary],
                             "pa_mcd", "rtree_pa_mcd_geom", pred="ST_Touches") if boundary else {}
    for cs, lat, lon, e in boundary:
        if e["MCDGEOID"] in touch.get(cs, set()):
            lines.append(f"    ON-BOUNDARY {cs}: true point sits on the {e['MCD']} township line "
                         f"(ST_Contains=0, ST_Touches=1); deterministic smallest-area pick kept, "
                         f"the published fuzzed point is fully inside it")
        else:
            bad += 1
            lines.append(f"    MCD MISMATCH vs ST_Contains {cs}: python={e['MCDGEOID']} "
                         f"spatialite={sorted(mcd_sc.get(cs, set())) or '(none)'}")
    fuzz_pts = [(cs, lat, lon) for cs, lat, lon, m_fid, c_fid in b["fuzz_points"]]
    fuzz_sc = spatialite_batch(fuzz_pts, "pa_mcd", "rtree_pa_mcd_geom")
    fuzz_cc = spatialite_batch(fuzz_pts, "pa_counties", "rtree_pa_counties_geom")
    fuzz_lines = []
    fuzz_bad = 0
    for cs, lat, lon, m_fid, c_fid in b["fuzz_points"]:
        e = b["rows"][cs][0]
        if e["CountyGEOID"] not in fuzz_cc.get(cs, set()):
            fuzz_bad += 1
            fuzz_lines.append(f"    FUZZ LEFT THE COUNTY (per ST_Contains): {cs} "
                              f"want={e['CountyGEOID']} got={sorted(fuzz_cc.get(cs, set())) or '(none)'}")
        want = e["MCDGEOID"]
        if not want:
            continue          # county-only row: attributed to no municipality, nothing to check
        if want not in fuzz_sc.get(cs, set()):
            fuzz_bad += 1
            fuzz_lines.append(f"    FUZZ LEFT THE MCD (per ST_Contains): {cs} want={want} "
                              f"got={sorted(fuzz_sc.get(cs, set())) or '(none)'}")
    # Rows inside the AOI that strict containment attributes to no municipality at all. These are
    # the operators missing from municipality totals while present in county totals; they must be
    # explained in the data dictionary, not hunted for.
    county_only = [(cs, lat, lon) for cs, lat, lon in b["joined_points"]
                   if b["rows"][cs][0]["InAOI"] == "yes" and not b["rows"][cs][0]["MCDGEOID"]]
    if county_only:
        touch = spatialite_batch(county_only, "pa_mcd", "rtree_pa_mcd_geom", pred="ST_Touches")
        lines.append(f"  county-only inside the AOI (strict ST_Contains finds no municipality): "
                     f"{len(county_only)}")
        for cs, lat, lon in sorted(county_only):
            e = b["rows"][cs][0]
            lines.append(f"    {cs}: inside {e['County']} County, touching municipality GEOIDs "
                         f"{sorted(touch.get(cs, set())) or '(none)'} but inside none "
                         f"(ST_Contains=0, ST_Touches=1) -> counted at county level only, point not moved")
    n_county_checked = len(b["joined_points"])
    n_mcd_checked = sum(1 for cs, *_ in b["joined_points"]
                        if b["rows"][cs][0]["InAOI"] == "yes" and b["rows"][cs][0]["MCDGEOID"])
    head = [f"  ST_Contains cross-check (GDAL SQLite dialect, EPSG:4269): "
            f"counties checked={n_county_checked}; mcds checked={n_mcd_checked}; "
            f"real mismatches={bad}; on-boundary cases={len(boundary)}; fuzz points still "
            f"inside their assigned area={len(b['fuzz_points']) - fuzz_bad}/{len(b['fuzz_points'])}"]
    return head + lines + fuzz_lines


# ------------------------------------------------------------------------- artefacts
def write_outputs(b):
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=PUBLIC_COLUMNS, lineterminator="\n")
        w.writeheader()
        for cs in b["order"]:
            entry, _ = b["rows"][cs]
            w.writerow({k: entry[k] for k in PUBLIC_COLUMNS})

    feats = []
    for cs in b["order"]:
        entry, _ = b["rows"][cs]
        if entry["On_Map"] != "yes":
            continue
        props = {k: entry[k] for k in PUBLIC_COLUMNS if k not in ("FuzzLat", "FuzzLon")}
        feats.append({"type": "Feature",
                      "geometry": {"type": "Point",
                                   "coordinates": [float(entry["FuzzLon"]), float(entry["FuzzLat"])]},
                      "properties": props})
    prec_counts = Counter(f["properties"]["LocationPrecision"] for f in feats)
    gj = {"type": "FeatureCollection",
          "name": "operators_public",
          "description": ("SMRA club amateur radio operators inside the 8-county area of interest. "
                          f"{len(feats)} points plotted. Every position is FUZZED by a deterministic "
                          "0-400 m offset derived from the call sign, then rounded to 4 decimals "
                          "(~11 m): a point is a neighbourhood, never an address. Precision of the "
                          f"underlying QRZ fix: {prec_counts.get('exact pin', 0)} exact pins, "
                          f"{prec_counts.get('ZIP centroid', 0)} ZIP centroids and "
                          f"{prec_counts.get('coarse pin', 0)} coarse pins - the last two are soft "
                          "township assignments (a ZIP can straddle townships) and must be shown as "
                          "such in the legend. Locations sourced from QRZ.com via the club officer's "
                          "account; internal use only, not redistributed. A point here means the "
                          "club holds a residence coordinate for that operator inside the eight "
                          "counties; it does NOT mean the operator is available in an emergency - "
                          "see the Availability field and data/README_DATA.md."),
          "metadata": {
              "generated_by": "tools/build_public_dataset.py (WP-4)",
              "location_source": "qrz",
              "fuzz_meters_max": FUZZ_RADIUS_M,
              "coordinate_precision_deg": 4,
              "points_plotted": len(feats),
              "points_exact_pin": prec_counts.get("exact pin", 0),
              "points_zip_centroid": prec_counts.get("ZIP centroid", 0),
              "points_coarse_pin": prec_counts.get("coarse pin", 0),
              "aoi_county_fips": list(AOI_COUNTIES),
              "availability_meaning": ("map point = residence coordinate inside the eight counties, "
                                       "nothing more. Availability has never been asked of members, "
                                       "so it defaults to 'unknown'; any other value is a named "
                                       "officer ruling in data/availability_overrides.csv. Do not "
                                       "read 'unknown' as 'unavailable'."),
              "availability_default": AVAIL_DEFAULT,
              "availability_counts": {v: sum(1 for f in feats
                                             if f["properties"]["Availability"] == v)
                                      for v in AVAIL_VALUES},
          },
          "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
          "features": feats}
    with open(OUT_GEOJSON, "w", encoding="utf-8") as fh:
        json.dump(gj, fh, indent=1, sort_keys=False)
        fh.write("\n")

    write_mcd_counts()


def write_mcd_counts():
    """Left-join operator counts onto the FULL AOI MCD list. Zero is meaningful, NULL is not."""
    conn = open_gpkg(GPKG)
    ph = ",".join("?" * len(AOI_COUNTIES))
    mcds = conn.execute(
        f"SELECT GEOID, NAME, CO_FIPS FROM pa_mcd WHERE CO_FIPS IN ({ph}) ORDER BY CO_FIPS, NAME",
        list(AOI_COUNTIES)).fetchall()

    counts = Counter()
    mapped = 0
    with open(OUT_CSV, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["On_Map"].strip() == "yes":
                mapped += 1
            g = row["MCDGEOID"].strip()
            if g:
                counts[g] += 1

    # Share of every operator drawn in the AOI, including the ones strict containment cannot put
    # in a municipality (on a township line). So the column sums to slightly under 100 % and the
    # gap is the county-only operator documented in data/README_DATA.md - not a lost member.
    total = mapped or 1
    seen = set()
    rows = []
    for geoid, name, co in mcds:
        seen.add(geoid)
        n = counts.get(geoid, 0)
        share = f"{(100.0 * n / total):.2f}" if total else "0.00"
        rows.append([geoid, name, co, AOI_COUNTIES[co], n, share])
    orphans = sorted(set(counts) - seen)
    conn.close()

    with open(OUT_MCD, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["MCDGEOID", "MCD", "CountyGEOID", "County", "OpCount", "SharePct"])
        w.writerows(rows)
    return rows, total, orphans


def quantiles(vals):
    v = sorted(vals)
    if not v:
        return {}
    def q(p):
        if len(v) == 1:
            return float(v[0])
        i = p * (len(v) - 1)
        lo, hi = math.floor(i), math.ceil(i)
        return v[lo] + (v[hi] - v[lo]) * (i - lo)
    return {"n": len(v), "min": v[0], "q1": round(q(0.25), 3), "median": round(q(0.5), 3),
            "q3": round(q(0.75), 3), "max": v[-1]}


# ----------------------------------------------------------------------------- report
def report(b):
    rows_by = set(b["order"])
    rows = [b["rows"][cs][0] for cs in b["order"]]
    plotted = [r for r in rows if r["On_Map"] == "yes"]
    out = []
    a = out.append
    a("=== WP-4 build_public_dataset.py report ===")
    a(f"input_roster_rows={b['roster_rows']}")
    a(f"qrz_cache_records={b['qrz_records']}")
    a(f"rows_written={len(rows)}")
    a(f"excluded_no_callsign={b['stats']['row_no_callsign']}")
    a(f"excluded_deceased={b['stats']['row_deceased']}")
    a(f"excluded_duplicate_callsign_rows={b['stats']['row_duplicate_callsign']} (WD3WTF, kept one)")
    a("")
    a("--- reconciliation of the roster ---")
    total = b["roster_rows"]
    parts = [("rows with no call sign", b["stats"]["row_no_callsign"]),
             ("rows deceased (SK)", b["stats"]["row_deceased"]),
             ("rows duplicate call sign (folded)", b["stats"]["row_duplicate_callsign"]),
             ("operators unlocated (QRZ no position)", b["stats"]["unlocated_no_position"]),
             ("operators hitting no PA county polygon", b["stats"]["no_polygon_hit"]),
             ("operators dropped out of area", b["stats"]["dropped_out_of_area"]),
             ("operators plotted in AOI", b["stats"]["plotted_in_aoi"])]
    for k, v in parts:
        a(f"  {k}: {v}")
    a(f"  SUM={sum(v for _, v in parts)} (must equal input_roster_rows={total})")
    a(f"  of the {b['stats']['plotted_in_aoi']} plotted, {b['stats']['in_aoi_county_no_mcd']} sit on a "
      f"township line and resolve to no municipality: counted in the county, absent from every "
      f"municipality total (see the ST_Contains cross-check). Not a second bucket - no double count.")
    a("")
    a("--- per-county counts (rows in operators_public.csv, by joined county) ---")
    per = Counter((r["CountyGEOID"] or "(none)", r["County"] or "(none)") for r in rows)
    for (geoid, name), n in sorted(per.items()):
        aoiflag = "AOI" if geoid in AOI_COUNTIES else "   "
        a(f"  {aoiflag} {geoid:6} {name:12} rows={n}")
    a("")
    a("--- plotted rows per AOI county ---")
    pp = Counter((r["CountyGEOID"], r["County"]) for r in plotted)
    for geoid in AOI_COUNTIES:
        n = pp.get((geoid, AOI_COUNTIES[geoid]), 0)
        a(f"  {geoid} {AOI_COUNTIES[geoid]:12} plotted={n}")
    a(f"  total plotted={len(plotted)}  (county totals add up: "
      f"{sum(pp.get((g, n), 0) for g, n in AOI_COUNTIES.items()) == len(plotted)})")
    a("")
    a("--- location precision of plotted rows (legend input) ---")
    a(f"  exact pin        = {b['stats']['plotted_exact_pin']}")
    a(f"  ZIP centroid     = {b['stats']['plotted_soft_zip_centroid']}  (soft: a ZIP can straddle townships)")
    a(f"  coarse pin       = {b['stats']['plotted_soft_coarse_pin']}  (soft: user pin, no grid)")
    a(f"  other            = {len(plotted) - b['stats']['plotted_exact_pin'] - b['stats']['plotted_soft_zip_centroid'] - b['stats']['plotted_soft_coarse_pin']}")
    a("")
    a("--- rows dropped and why ---")
    a(f"  dropped out of area (position resolves outside the 8 AOI counties): {b['stats']['dropped_out_of_area']}")
    for cs, cname, cgeoid, _ in sorted(b["out_of_area"]):
        a(f"    {cs:9} -> {cname} ({cgeoid})")
    a(f"  no PA county polygon hit at all: {len(b['no_county'])}")
    a(f"    {', '.join(sorted(b['no_county']))}")
    a(f"  QRZ returned no position (notfound): {len(b['unlocated'])}")
    a(f"    {', '.join(sorted(b['unlocated']))}")
    a(f"  in an AOI county but inside no municipality polygon (mapped, counted at county level "
      f"only, NOT dropped): {len(b['county_no_mcd'])}")
    for cs, cname, prec in sorted(b["county_no_mcd"]):
        a(f"    {cs:9} {cname} ({prec})")
    a("")
    a("--- fuzz QA ---")
    if b["distances"]:
        b["distances"].sort(reverse=True)
        dmax, who = b["distances"][0]
        ds = [d for d, _ in b["distances"]]
        qn = quantiles(ds)
        a(f"  true->published distance over {len(ds)} plotted points: "
          f"max={dmax:.1f} m ({who}), mean={sum(ds)/len(ds):.1f} m, median={qn['median']:.1f} m")
        a(f"  limit 2600 m: {'PASS' if dmax <= 2600 else 'FAIL'}")
    a(f"  centroided because fuzz could not stay inside the MCD: {len(b['centroided'])}")
    for cs, m, c in sorted(b["centroided"]):
        a(f"    {cs:9} {m} ({c})")
    a(f"  needed the 500 m second pass: {b['stats']['needed_500m_retry']}")
    a("")
    a("--- ST_Contains cross-check of this build (GDAL SQLite dialect) ---")
    for line in crosscheck(b):
        a(line)
    a("")
    a("--- licence class ---")
    a(f"  roster vs QRZ disagreements: {len(b['class_disagree'])} (QRZ is primary in the public file)")
    for cs, rc, qc in sorted(b["class_disagree"]):
        a(f"    {cs:9} roster={rc:8} qrz={qc}")
    a(f"  public LicenseClass blank: {sum(1 for r in rows if not r['LicenseClass'])}")
    a("")
    a("--- mcd_operator_counts.csv ---")
    mcd_rows, total_ops, orphans = write_mcd_counts()
    a(f"  mcd rows={len(mcd_rows)} (expected 308) operators counted={total_ops}")
    byco = Counter(r[2] for r in mcd_rows)
    for geoid in AOI_COUNTIES:
        exp = EXPECTED_MCD_COUNTS[geoid]
        got = byco.get(geoid, 0)
        a(f"  {geoid} {AOI_COUNTIES[geoid]:12} mcds={got} expected={exp} "
          f"{'OK' if got == exp else 'MISMATCH'}")
    zeros = sum(1 for r in mcd_rows if r[4] == 0)
    dist = quantiles([r[4] for r in mcd_rows])
    a(f"  OpCount distribution over all AOI MCDs: n={dist['n']} min={dist['min']} "
      f"q1={dist['q1']} median={dist['median']} q3={dist['q3']} max={dist['max']}")
    a(f"  MCDs with zero operators: {zeros} ({100.0*zeros/len(mcd_rows):.1f}%)")
    if zeros < len(mcd_rows):
        nonzero = quantiles([r[4] for r in mcd_rows if r[4] > 0])
        a(f"  OpCount distribution over non-zero MCDs: n={nonzero['n']} min={nonzero['min']} "
          f"q1={nonzero['q1']} median={nonzero['median']} q3={nonzero['q3']} max={nonzero['max']}")
    a(f"  counts with no matching MCD polygon (orphans): {len(orphans)} {orphans}")
    a("")
    a("--- county cross-check: QRZ county STRING vs joined county POLYGON ---")
    # A county NAME is only comparable when both sides are in the same state. 'Cumberland' exists
    # in Pennsylvania and Maryland; 'York', 'Bedford', 'Lancaster', 'Franklin', 'Wayne' and more
    # exist in several. Comparing bare names can therefore print a FALSE AGREEMENT (a Maryland
    # Cumberland counted as agreeing with ours) exactly as easily as a false disagreement, and the
    # Hanover NH defect at municipality level was this same shortcut. Only rows whose callbook
    # state is PA are compared; the rest are listed as not comparable.
    dis, not_comparable = [], []
    for cs in b["order"]:
        e, m = b["rows"][cs]
        qc = (m["qrz_county"] or "").strip()
        jc = (e["County"] or "").strip()
        if not (qc and jc):
            continue
        if m["qrz_state"] not in ("", "PA"):
            not_comparable.append((cs, jc, qc, m["qrz_state"]))
            continue
        if qc.lower() != jc.lower():
            dis.append((cs, jc, qc, e["CountyGEOID"]))
    a(f"  disagreements: {len(dis)} (polygon wins; string kept for humans)")
    for cs, jc, qc, gid in sorted(dis):
        a(f"    {cs:9} polygon={jc or '(none)':14} qrz_string={qc}")
    a(f"  NOT compared, callbook state is not PA (a county name across a state line means "
      f"something else): {len(not_comparable)}")
    for cs, jc, qc, st in sorted(not_comparable):
        a(f"    {cs:9} qrz_state={st:3} qrz_string={qc:14} "
          f"pa_polygon={jc or 'no PA county polygon contains this point'}")
    # the mirror image of the Hanover NH defect: the coordinate says Pennsylvania, the text field
    # says another state.  The polygon wins (they are mapped), but the pair is a question for a
    # human and it must never be resolved by assuming the text is right.
    stated_elsewhere = [(cs, m["qrz_state"], e["County"], e["On_Map"]) for cs in b["order"]
                        for e, m in [b["rows"][cs]]
                        if e["County"] and m["qrz_state"] not in ("", "PA")]
    a(f"  pin lands in a PA county but the callbook STATE field says otherwise (polygon wins, "
      f"they stay mapped; text is for a human to fix): {len(stated_elsewhere)}")
    for cs, st, jc, on in sorted(stated_elsewhere):
        a(f"    {cs:9} callbook_state={st:3} pinned_in={jc:12} On_Map={on}")
    a("")
    a("--- county cross-check: legacy HamQTH county, from the read-only QA artifact ---")
    legacy_dis, legacy_outside = legacy_crosscheck(b)
    a(f"  (data/location_source_report.csv is a closed, git-ignored artifact; hamqth_cache.json "
      f"was NOT opened in this build)")
    a(f"  legacy county NAME disagreements (same state, different county): {len(legacy_dis)}")
    for cs, jc, hc in sorted(legacy_dis)[:400]:
        a(f"    {cs:9} polygon={jc or '(none)':14} hamqth={hc}")
    a(f"  legacy placed the member outside Pennsylvania entirely, the polygon places them in a PA "
      f"county: {len(legacy_outside)}")
    a("    (not a county-name comparison - 'outside_pa' is a verdict, not a name - so it is counted "
      "separately and kept visible: this is the AOI-line error the map exists to fix)")
    for cs, jc, st in sorted(legacy_outside)[:400]:
        a(f"    {cs:9} polygon={jc:14} callbook_state={st or '(blank)'}")
    a("")
    a("--- availability (WP-4b: a map point is a residence, not an offer to help) ---")
    counts = Counter(r["Availability"] for r in rows)
    a(f'  default for a member nobody has asked = "{AVAIL_DEFAULT}" (WP-10: member-answered '
      "availability values in the club's records = 0)")
    a("  a coordinate inside an AOI county is evidence of residence only; it is never promoted to"
      " an availability value, so this column says 'unknown' for everyone except the rulings below.")
    for v in AVAIL_VALUES:
        a(f"  {v:26} = {counts.get(v, 0)}")
    a(f"  other / outside the allowed set = {sum(v for k, v in counts.items() if k not in AVAIL_VALUES)}")
    ruled = [(cs, b["availability"][cs]) for cs in b["order"] if cs in b["availability"]]
    a(f"  officer rulings applied from data/availability_overrides.csv: {len(ruled)}")
    for cs, v in sorted(ruled):
        e, m = b["rows"][cs]
        a(f"    {cs:9} {v:26} County={e['County'] or '(none)':12} On_Map={e['On_Map']} "
          f"coords_moved=no")
    stray = [cs for cs in b["availability"] if cs not in rows_by]
    a(f"  rulings for call signs not in the roster (typo, or removed member): {len(stray)} {stray}")
    a("  availability never moves a point and never enters a municipality total; a member with")
    a("  no in-AOI coordinate was never in one. mcd_operator_counts.csv is unaffected by this field.")
    a("")
    a("--- coverage ---")
    a(f"  rows with a County: {sum(1 for r in rows if r['County'])} / {len(rows)}")
    a(f"  rows with an MCD:   {sum(1 for r in rows if r['MCD'])} / {len(rows)}")
    a(f"  rows On_Map=yes:    {len(plotted)}")
    return "\n".join(out)


def legacy_crosscheck(b):
    """Compare joined polygon county against the LEGACY HamQTH county column that WP-1B
    already extracted into the git-ignored QA artifact. Read-only; not an input to the build.

    Two different questions, kept apart:
      dis    - legacy named a county, we joined a county, same state, different names.
      outside- legacy said the member is not in Pennsylvania at all while a Pennsylvania county
               polygon contains them. That is not a name comparison and needs no state guard;
               it is the AOI-boundary error this whole rebuild exists to correct.
    A legacy county name is only compared when the state agrees, because county names repeat
    across state lines ('Cumberland' in PA and MD, 'York', 'Franklin', 'Wayne', ...)."""
    dis, outside = [], []
    if not os.path.exists(LEGACY_REPORT):
        return dis, outside
    with open(LEGACY_REPORT, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            cs = row["CallSign"].strip()
            if cs not in b["rows"]:
                continue
            hc = (row.get("Legacy_County") or "").strip()
            e, m = b["rows"][cs]
            jc = (e["County"] or "").strip()
            if not (hc and jc):
                continue
            if "outside" in hc.lower() or "none" in hc.lower():
                outside.append((cs, jc, m["qrz_state"]))
                continue
            lst = (row.get("Legacy_State") or m["qrz_state"] or "").strip().upper()
            if lst not in ("", "PA"):
                continue
            if hc.lower() != jc.lower():
                dis.append((cs, jc, hc))
    return dis, outside


# ------------------------------------------------------------------------ privacy guard
# This used to carry its own needle list, its own e-mail allow-list and its own idea of
# what a coordinate leak is.  Two guards with two opinions is how a file can report
# "clean" over a tree that still holds unfuzzed coordinates: one matched a single axis,
# one matched a pair, one tolerated a domain another did not, and all of them waved past
# the binary containers.  The rules live in exactly one place now,
# tools/privacy_guard.py, and this is a thin caller that adopts that exit code.
# Add no privacy logic here.

def privacy_guard(include_legacy=False):
    """Run the canonical privacy guard over `git ls-files` and adopt its verdict."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import privacy_guard as canonical
    guard = canonical.Guard(include_legacy=include_legacy)
    try:
        fails, notes, files = guard.run()
        print("\n".join(guard.report_lines(files, show_containers=True)))
        return 2 if guard.src.missing else (1 if fails else 0)
    finally:
        guard.src.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--report", action="store_true", help="print diff-able build summary")
    ap.add_argument("--privacy-guard", action="store_true",
                    help="scan tracked files for private strings and exit non-zero on a hit")
    ap.add_argument("--include-legacy", action="store_true",
                    help="with --privacy-guard: also scan legacy HamQTH addresses "
                         "(off by default; hamqth_cache.json is not to be read this round)")
    a = ap.parse_args()
    if a.privacy_guard:
        sys.exit(privacy_guard(include_legacy=a.include_legacy))
    b = build()
    write_outputs(b)
    if a.report:
        print(report(b))
    else:
        plotted = sum(1 for cs in b["order"] if b["rows"][cs][0]["On_Map"] == "yes")
        print(f"wrote {OUT_CSV} ({len(b['order'])} rows), {OUT_GEOJSON} ({plotted} features), "
              f"{OUT_MCD}")


if __name__ == "__main__":
    main()
