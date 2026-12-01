#!/usr/bin/env python3
"""Catch whoever writes to a GeoPackage, with a name.

tools/boundaries_checksum.py proves whether content changed; this proves who touched the file.
It watches the SQLite change counter (bytes 24-27 of the database header) rather than the file
mtime, because the counter only moves on a committed write transaction - which is the event that
matters.  When it moves, it snapshots every process holding the file open plus a `ps` listing of
recently started processes, so the next 43bb3334 -> e261f256 comes with a culprit attached.

Run it in the background for as long as the workers are active:

    nohup python3 tools/watch_geopackage_writes.py data/boundaries.gpkg > gis/wp9_watch.log 2>&1 &

Only the first 96 bytes are ever read, through a read-only, immutable, non-locking SQLite URI
handle, so the watchdog cannot itself dirty the file it is watching.
"""
import datetime
import os
import subprocess
import sys
import time

HEADER = 96


def counter(path):
    with open(path, 'rb') as fh:          # read(96): no locking, no writes
        return int.from_bytes(fh.read(HEADER)[24:28], 'big')


def stamp():
    return datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')


def holders(path):
    """Processes with the file open, from /proc, no external tools required."""
    out = []
    target = os.path.realpath(path)
    for pid in filter(str.isdigit, os.listdir('/proc')):
        try:
            for fd in os.listdir('/proc/%s/fd' % pid):
                try:
                    if os.path.realpath('/proc/%s/fd/%s' % (pid, fd)) == target:
                        cmd = open('/proc/%s/cmdline' % pid, 'rb').read().replace(b'\0', b' ').decode(errors='replace').strip()
                        out.append('pid=%s fd=%s cmd=%s' % (pid, fd, cmd[:200]))
                        break
                except OSError:
                    pass
        except OSError:
            continue
    return out


def main():
    targets = sys.argv[1:] or ['data/boundaries.gpkg']
    interval = float(os.environ.get('WATCH_INTERVAL', '1'))
    state = {}
    for t in targets:
        state[t] = counter(t)
    print('%s WATCH START interval=%.1fs targets=%s counters=%s'
          % (stamp(), interval, ' '.join(targets), state), flush=True)
    while True:
        for t in targets:
            try:
                now = counter(t)
            except OSError as exc:
                print('%s ERROR %s %s' % (stamp(), t, exc), flush=True)
                continue
            if now != state[t]:
                print('%s WRITE-TRANSACTION file=%s change_counter %d -> %d (+%d)'
                      % (stamp(), t, state[t], now, now - state[t]), flush=True)
                hs = holders(t)
                print('   holders now: %s' % ('; '.join(hs) if hs else 'none still holding it'),
                      flush=True)
                try:
                    ps = subprocess.run(['ps', '-eo', 'pid,etimes,comm,args', '--sort=etimes'],
                                        capture_output=True, text=True, timeout=10).stdout.splitlines()
                    newest = [l for l in ps[1:] if any(
                        k in l for k in ('python', 'qgis', 'ogr', 'sqlite', 'gdal'))][:12]
                    print('   youngest python/gdal processes (etimes = seconds alive):', flush=True)
                    for l in newest:
                        print('      ' + l[:180], flush=True)
                except Exception as exc:                     # noqa: BLE001
                    print('   ps snapshot failed: %s' % exc, flush=True)
                state[t] = now
        time.sleep(interval)


if __name__ == '__main__':
    main()
