#!/usr/bin/env python3
"""Keep readers from writing to the boundary GeoPackages.

WHY THIS EXISTS
---------------
On this machine (QGIS 3.44.7 + GDAL 3.8.4) `QgsVectorLayer(path, name, "ogr")` opens a GeoPackage
with `openat(..., O_RDWR)`.  While the handle is open the SQLite stack flips the database into WAL
mode and flips it back on close, and applying a subset string on that handle commits a transaction.
Each flip is a *committed write*: the SQLite change counter (header bytes 24-27) and its
version-valid-for mirror (bytes 92-95) move.  `gis/wp5_build.py` did this three times per run
without ever intending to write anything, which is what made `data/boundaries.gpkg` look like a
silently modified source of truth (43bb3334 -> e261f256 on 2026-11-26 05:04).

The write is harmless in content - feature data is untouched - but it destroys the file-level
integrity signal, and while the file is in WAL mode every `nolock`/`immutable` reader fails with
"unable to open database file" (a bug WP-5 had already hit and worked around).

WHAT IS AND IS NOT A GUARD (all measured, see gis/PROVENANCE.md section 13)
 * `vl.setReadOnly(True)`        NOT a guard.  Counter still moves (+2).  It only disables the
                                  editing UI; the provider already holds O_RDWR.
 * `|nolock=1` in the URI        NOT usable here.  The layer fails to load, and it refuses any
                                  file that is currently in WAL mode.
 * 4th `options` argument        Does not exist in these bindings (TypeError); QgsProviderOptions
                                  is absent from QGIS 3.44.7 entirely.
 * `ogr.Open(path, 0)`           A real guard for OGR/SQLite code paths.  Use `open_vector()` and
                                  `sqlite_read_only()` below instead of hand-rolling it.
 * clearing the write bits       The only guard that also covers the QGIS provider, so it is what
                                  every script does before it touches a layer.  GDAL falls back to
                                  a read-only handle transparently (it prints one `Warning 4:
                                  Failed to open ...: Permission denied.` per open, which is
                                  expected and non-fatal).

The write bits are the enforcement; this module is the switch.  Rebuilding the boundaries is still
possible - say so out loud with `SMRA_GPKG_WRITABLE=1`, which makes this module leave the file
alone and complain instead of silently protecting it.
"""

import os
import sqlite3
import sys

ENV_WRITABLE = "SMRA_GPKG_WRITABLE"
WAL_OFFSETS = (18, 19)          # SQLite header: write-version / read-version, 2 == WAL


class ReadOnlyViolation(Exception):
    """Raised when a file that must stay read-only is not, and no escape hatch was declared."""


def mode(path):
    """Return {'writable': bool, 'wal': bool, 'change_counter': int} for a SQLite/GeoPackage."""
    st = os.stat(path)
    with open(path, 'rb') as fh:
        head = fh.read(96)
    return {
        'writable': bool(st.st_mode & 0o222),
        'wal': list(head[WAL_OFFSETS[0]:WAL_OFFSETS[1] + 1]) == [2, 2],
        'change_counter': int.from_bytes(head[24:28], 'big'),
        'bytes': st.st_size,
    }


def ensure_read_only(path, why='', quiet=False):
    """Clear every write bit on `path`.  Returns True when the file is now write-protected.

    With SMRA_GPKG_WRITABLE set, does nothing and returns False: that variable is how a boundary
    rebuild declares itself, and it is deliberately loud.
    """
    if os.environ.get(ENV_WRITABLE):
        if not quiet:
            print("gpkg_readonly: %s set, leaving %s WRITABLE (%s)"
                  % (ENV_WRITABLE, os.path.basename(path), why or 'no reason given'))
        return False
    if not os.path.exists(path):
        raise ReadOnlyViolation("%s missing - WP-3 owns it; do not create it here" % path)
    before = os.stat(path).st_mode
    if before & 0o222:
        os.chmod(path, before & ~0o222)
    info = mode(path)
    if info['writable']:                        # e.g. a filesystem that ignores chmod
        raise ReadOnlyViolation("%s still writable after chmod; refusing to open it read-write"
                                % path)
    if info['wal'] and not quiet:
        print("gpkg_readonly: WARNING %s is in WAL mode right now - another process still holds it "
              "O_RDWR; this run cannot read it with nolock/immutable handles until that exits"
              % os.path.basename(path))
    return True


def protect_project_data(root, why=''):
    """Protect every *.gpkg under <root>/data.  Scripts that only read a QGIS project use this:
    the project file names its layers, so the caller does not know which GeoPackages it opens."""
    d = os.path.join(root, 'data')
    done = []
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if name.endswith('.gpkg'):
                p = os.path.join(d, name)
                if ensure_read_only(p, why=why, quiet=True):
                    done.append(name)
    return done


def sqlite_read_only(path, spatialite=False):
    """An sqlite3 connection that cannot write: mode=ro refuses writes and refuses to roll a
    journal forward rather than doing it silently.  Use this for every read of a boundary file."""
    uri = 'file:%s?mode=ro' % os.path.abspath(path)
    conn = sqlite3.connect(uri, uri=True)
    if spatialite:
        conn.enable_load_extension(True)
        for cand in ('mod_spatialite', 'mod_spatialite.so',
                     '/usr/lib/x86_64-linux-gnu/mod_spatialite.so'):
            try:
                conn.load_extension(cand)
                break
            except Exception:                   # noqa: BLE001 - try the next candidate
                continue
    return conn


def open_vector(path):
    """A strictly read-only OGR dataset.  Raises rather than falling back to a writable handle."""
    from osgeo import gdal, ogr                        # noqa: F401  (import only when used)
    gdal.UseExceptions()
    ogr.UseExceptions()
    ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY)
    return ds


def qgs_layer(path, layer_name, display_name):
    """A QgsVectorLayer that cannot write to `path`.

    Protection is applied first (the provider has no read-only open mode in QGIS 3.44), then the
    editing flag too, which costs nothing and stops an accidental startEditing() downstream.
    """
    from qgis.core import QgsVectorLayer
    ensure_read_only(path, why='QgsVectorLayer %s' % layer_name, quiet=True)
    vl = QgsVectorLayer('%s|layername=%s' % (path, layer_name), display_name, 'ogr')
    vl.setReadOnly(True)
    return vl


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('action', choices=['status', 'protect', 'unprotect'])
    ap.add_argument('files', nargs='+')
    a = ap.parse_args()
    rc = 0
    for f in a.files:
        if not os.path.exists(f):
            print('%-40s MISSING' % f)
            rc = 1
            continue
        if a.action == 'protect':
            os.environ.pop(ENV_WRITABLE, None)
            ensure_read_only(f, why='cli')
        elif a.action == 'unprotect':
            m = os.stat(f).st_mode
            os.chmod(f, m | 0o200)              # owner write only; group/other stay read-only
        i = mode(f)
        print('%-40s writable=%-5s wal=%-5s change_counter=%-6d bytes=%d'
              % (f, i['writable'], i['wal'], i['change_counter'], i['bytes']))
    return rc


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
