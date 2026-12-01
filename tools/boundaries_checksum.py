#!/usr/bin/env python3
"""Content checksum for data/boundaries.gpkg - the source of truth for township assignment.

Why this exists
---------------
A GeoPackage is a SQLite database.  Its file-level SHA-256 is NOT an integrity signal here:
QGIS opens a GeoPackage read-write unless you hand it QgsProviderOptions saying otherwise, so
merely opening the project for a render can rewrite catalogue rows, update
gpkg_contents.last_change, rebuild a spatial index page or replay a rollback journal, all
without a single feature changing.  The file hash moves and nobody has actually edited a
boundary.  The opposite failure matters more: a real change to township polygons would silently
move operators between municipalities on the EOC map, and a metadata-only rewrite is exactly the
noise that would let a real change hide in a "the hash changed, oh well" shrug.

So this tool ignores every byte of bookkeeping and hashes only what the map is made of: for each
layer, every feature keyed by its identifier, sorted, over the geometry WKB and every attribute
value.  It also reports a second hash over canonical WKT plus attributes, which is invariant to
how the geometry blob was serialised (envelope present or not, blob header version).  Reading
both answers the only question that matters: did the map change, or did the container change?

Output, one line per layer, machine readable (key=value, parse with cut -d= -f2):

    layer=pa_counties features=67 key=GEOID content=<sha256> geometry=<sha256>

Modes
-----
    boundaries_checksum.py                     hash and verify against RECORDED below
    boundaries_checksum.py --record            print a RECORDED dict to paste back in
    boundaries_checksum.py --against FILE      hash another file (e.g. a blob from git) instead
    boundaries_checksum.py --dump-diff OTHER   name the keys whose content differs vs another file

The file is ALWAYS opened read-only (ogr.Open(path, update=0)) and SQLite is never opened in
write mode, so running this cannot itself dirty the thing it is measuring.  Exit status:
0 = every layer matches the recorded value, 1 = at least one layer differs, 2 = could not read.
"""

import argparse
import hashlib
import sys

from osgeo import gdal, ogr

gdal.UseExceptions()
ogr.UseExceptions()

DEFAULT_GPKG = 'data/boundaries.gpkg'

#: Identifier field used to sort and to name a differing feature.
KEY_FIELD = {'pa_counties': 'GEOID', 'pa_mcd': 'GEOID', 'pa_zcta': 'ZCTA5CE'}

#: Content hashes recorded in gis/PROVENANCE.md.  Update with --record, and say in the commit
#: message why the map itself changed (a metadata-only rewrite must never change these).
# Recorded 2026-11-26 by WP-9 from data/boundaries.gpkg as accepted after the TIGER2024 build
# (container sha256 e261f25626381db90b2158d2a06ebefee30140661c152a5d117c3b3dd5edf09c,
# 51273728 bytes, SQLite change counter 130).  These are CONTENT hashes: sorted per-feature
# key+WKB+attributes, so they survive a container rewrite and move only if a feature moves.
# If either dict stops matching, STOP: the polygons that decide which municipality an operator is
# counted into are not the ones this map was drawn and audited against.
RECORDED = {
    'pa_counties': 'ee9098faa467f66638e5dd52f69175e144f1190da66d7e270124236aef77c03a',
    'pa_mcd': '5b047a97965f9452e9c3d8e8186f6046840a37c4a81f9ba3264030e31950acc6',
    'pa_zcta': '68ca496cb9488a42e0b290e1b200733c72268fae851b462b8333b8fa74c263f1',
}

# Canonical-WKT geometry hashes of the same file.  Recorded alongside RECORDED so a mismatch can
# be classified: geometry same + content different means only the container was rewritten (a
# read-write open, a re-save, a VACUUM); geometry different means a polygon actually moved.
RECORDED_GEOMETRY = {
    'pa_counties': 'c373e381b2c42cb89fcb06c13e86ae022db5ff6045df3373ecc5ab695d237ec2',
    'pa_mcd': '79526664fc786bc7543fbb71d47a35595c55cc9e7d24f8596e649080833178df',
    'pa_zcta': 'a16a1d63c5d0ef8f4c530c7e2fa95d83459868974eeae31e20ae5dc497cb87ad',
}


def _canon(value):
    """Stable textual form of one attribute value; NULL must not collide with ''."""
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return 'T' if value else 'F'
    if isinstance(value, float):
        return '%.17g' % value
    if isinstance(value, (bytes, bytearray)):
        return 'x' + bytes(value).hex()
    return str(value)


def feature_rows(path, layer_name):
    """Return {key: (content_bytes, wkt_bytes)} for one layer, opened strictly read-only."""
    ds = ogr.Open(path, 0)                      # update=0: never a write handle
    if ds is None:
        raise RuntimeError('cannot open %s read-only' % path)
    try:
        lyr = ds.GetLayerByName(layer_name)
        if lyr is None:
            raise RuntimeError('layer %s not present' % layer_name)
        defn = lyr.GetLayerDefn()
        fields = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        key_field = KEY_FIELD.get(layer_name)
        if key_field not in fields:
            raise RuntimeError('%s has no key field %s' % (layer_name, key_field))
        rows = {}
        dup_keys = set()
        lyr.ResetReading()
        for feat in lyr:
            key = feat.GetField(key_field)
            if key is None:
                raise RuntimeError('%s: feature with NULL %s' % (layer_name, key_field))
            geom = feat.GetGeometryRef()
            wkb = geom.ExportToWkb() if geom is not None else b'NULL-GEOM'
            wkt = geom.ExportToWkt() if geom is not None else 'NULL-GEOM'
            attrs = '\x1f'.join('%s=%s' % (f, _canon(feat.GetField(f))) for f in fields)
            # A repeated key would be a data defect worth failing on: it makes "sorted by GEOID"
            # ambiguous and means a municipality is in the file twice.
            blob = ('%s\x1e' % feat.GetFID()).encode() + attrs.encode() + b'\x1e' + wkb
            if key in rows:
                dup_keys.add(key)
                rows[key] = (rows[key][0] + b'\x02' + blob, rows[key][1] + b'\x02' + wkt.encode())
            else:
                rows[key] = (blob, wkt.encode())
        return rows, dup_keys
    finally:
        lyr = None
        ds = None


def layer_hash(path, layer_name):
    """(content_sha, geometry_sha, n_features, n_duplicate_keys) for one layer."""
    rows, dup_keys = feature_rows(path, layer_name)
    ch = hashlib.sha256()
    gh = hashlib.sha256()
    dupes = 0
    for key in sorted(rows):
        blob, wkt = rows[key]
        ch.update(key.encode())
        ch.update(b'\x1f')
        ch.update(blob)
        ch.update(b'\n')
        gh.update(key.encode())
        gh.update(b'\x1f')
        gh.update(wkt)
        gh.update(b'\n')
        if key in dup_keys:
            dupes += 1
    return ch.hexdigest(), gh.hexdigest(), len(rows), dupes


def all_layers(path):
    out = {}
    for name in ('pa_counties', 'pa_mcd', 'pa_zcta'):
        out[name] = layer_hash(path, name)
    return out


def diff_keys(path_a, path_b, layer_name):
    """Keys whose bytes differ, split into geometry-only and attribute differences."""
    a = feature_rows(path_a, layer_name)[0]
    b = feature_rows(path_b, layer_name)[0]
    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    geom_diff, attr_diff = [], []
    for k in sorted(set(a) & set(b)):
        same_wkt = a[k][1] == b[k][1]
        if a[k][0] != b[k][0]:
            (attr_diff if same_wkt else geom_diff).append(k)
    return only_a, only_b, geom_diff, attr_diff


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('gpkg', nargs='?', default=DEFAULT_GPKG)
    ap.add_argument('--record', action='store_true', help='print a RECORDED dict and exit 0')
    ap.add_argument('--against', metavar='FILE', help='hash FILE instead of the live file')
    ap.add_argument('--dump-diff', metavar='FILE', help='name differing keys vs FILE')
    ap.add_argument('--layer', choices=sorted(KEY_FIELD), help='limit to one layer')
    args = ap.parse_args()

    target = args.against or args.gpkg
    layers = [args.layer] if args.layer else ['pa_counties', 'pa_mcd', 'pa_zcta']

    if args.dump_diff:
        rc = 0
        for name in layers:
            only_a, only_b, geom_diff, attr_diff = diff_keys(target, args.dump_diff, name)
            print('layer=%s keys_only_in_first=%d keys_only_in_second=%d geometry_changed=%d '
                  'attributes_changed_only=%d'
                  % (name, len(only_a), len(only_b), len(geom_diff), len(attr_diff)))
            if geom_diff:
                print('  GEOMETRY_CHANGED %s' % ' '.join(geom_diff[:200]))
            if attr_diff:
                print('  ATTRIBUTES_CHANGED %s' % ' '.join(attr_diff[:200]))
            if only_a:
                print('  MISSING_IN_SECOND %s' % ' '.join(only_a[:200]))
            if only_b:
                print('  NEW_IN_SECOND %s' % ' '.join(only_b[:200]))
            rc = rc or (1 if (only_a or only_b or geom_diff or attr_diff) else 0)
        return rc

    try:
        results = {n: layer_hash(target, n) for n in layers}
    except Exception as exc:                       # noqa: BLE001 - report and fail closed
        print('error=%s' % exc, file=sys.stderr)
        return 2

    for name in layers:
        content, geom, n, dupes = results[name]
        print('layer=%s features=%d key=%s content=%s geometry=%s%s'
              % (name, n, KEY_FIELD[name], content, geom,
                 ' duplicate_keys=%d' % dupes if dupes else ''))

    if args.record:
        for title, idx in (('RECORDED', 0), ('RECORDED_GEOMETRY', 1)):
            print("%s = {" % title)
            for name in layers:
                print("    %r: %r," % (name, results[name][idx]))
            print("}")
        return 0

    if args.against:
        return 0

    rc = 0
    for name in layers:
        want, want_geom = RECORDED.get(name), RECORDED_GEOMETRY.get(name)
        have, have_geom = results[name][0], results[name][1]
        if want in (None, 'RECORDED_PLACEHOLDER'):
            print('verdict=%s recorded=no' % name, file=sys.stderr)
            rc = 2
        elif want == have:
            print('verdict=%s match=yes' % name, file=sys.stderr)
        elif want_geom and want_geom == have_geom:
            # polygons identical, bytes not: the container was rewritten, nothing moved
            print('verdict=%s match=NO container-rewrite-only geometry_unchanged '
                  'recorded=%s actual=%s' % (name, want, have), file=sys.stderr)
            rc = 1
        else:
            print('verdict=%s match=NO GEOMETRY_CHANGED recorded=%s actual=%s'
                  % (name, want, have), file=sys.stderr)
            rc = 1
    return rc


if __name__ == '__main__':
    sys.exit(main())
