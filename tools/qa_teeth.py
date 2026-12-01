#!/usr/bin/env python3
"""Negative controls for the checks that police the other checks.

    python3 tools/qa_teeth.py            # ~40 s, exit 0 = every control still bites

Checks 8 and 12 adopt the privacy guard's verdict and check 14 certifies the polygons every
count on this map comes from, so those checks are load bearing.  A check that silently stopped
failing is worse than an absent check: it reports "verified" about something nobody looked at,
which is the same shape as a guard that prints leaks and exits 0.  Waiting for a real incident
to find out is not a test plan - so each failure path is provoked here, on a monkey-patched
copy of the module, in this process, and never on the repository:

  writable        a container still writable after arming must FAIL check 14
  envopt          SMRA_GPKG_WRITABLE=1 turns that into an acknowledged opt-out, not a pass-by-silence
  wal             a container held O_RDWR by another process must FAIL check 14
  autoarm         a fresh clone (unprotected on arrival) must PASS and must say AUTO-ARMED
  blind           a watchdog pointed at some other file must FAIL check 14
  selftest_timeout the guard's negative control timing out must not raise, and must not read clean
  guard_absent    check 15 must FAIL loudly when there is no gate to delegate to

Nothing here chmods, writes into data/, or plants a file in the working tree.  The one artifact
is cache/qa_gpkg_counters.json, which .gitignore already excludes.
"""

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qa_map as Q                                        # noqa: E402

# the geometry fingerprint opens 2 573 polygons through QGIS; the thing under test here is the
# verdict logic around it, so the measurement is replaced with a well-formed stub
Q.geometry_fingerprint = lambda proj: {"pa_counties": (67, "0" * 64),
                                       "pa_mcd": (2573, "0" * 64),
                                       "pa_zcta": (1726, "0" * 64)}
REAL_MODE = Q.gpkg_readonly.mode
REAL_WATCHDOG = Q.watchdog_state
REAL_GUARD = Q.privacy_guard


def run14(entry=None):
    """Returns (passed, summary line, full printed text).  The reason a check failed goes to the
    detail lines, not the summary, so a predicate that only reads the summary would accept a
    failure for the wrong reason - which is exactly the thing being tested."""
    import io
    import contextlib
    Q.RESULTS = []
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        Q.check_boundaries_integrity(None, Q.raw_fingerprint(),
                                     entry if entry is not None else Q.gpkg_guard_state())
    ok, _name, val = Q.RESULTS[-1]
    return ok, val, buf.getvalue()


def scenario(name):
    """Each control starts from the real module: a patch that leaks into the next control would
    make a blunt check look sharp."""
    Q.gpkg_readonly.mode = REAL_MODE
    Q.watchdog_state = REAL_WATCHDOG
    Q.privacy_guard = REAL_GUARD
    Q.subprocess.run = subprocess.run
    os.environ.pop(Q.gpkg_readonly.ENV_WRITABLE, None)
    Q.SELFTEST.clear()
    Q.csv_rows = REAL_CSV_ROWS
    Q.availability_artifacts = REAL_AVAIL_ART

    if name == "writable":
        Q.gpkg_readonly.mode = lambda p: dict(REAL_MODE(p), writable=True)
        ok, val, text = run14()
        return (not ok) and "is writable" in text and "WHY FAIL" in text, val
    if name == "envopt":
        os.environ[Q.gpkg_readonly.ENV_WRITABLE] = "1"
        Q.gpkg_readonly.mode = lambda p: dict(REAL_MODE(p), writable=True)
        ok, val, text = run14()
        return ok and "acknowledged opt-out" in text, val
    if name == "wal":
        Q.gpkg_readonly.mode = lambda p: dict(REAL_MODE(p), wal=True)
        ok, val, text = run14()
        return (not ok) and "WAL HELD OPEN" in val and "in WAL mode" in text, val
    if name == "autoarm":
        entry = [dict(g, writable=True) for g in Q.gpkg_guard_state()]   # a fresh clone
        ok, val, text = run14(entry=entry)
        return ok and val.startswith("[AUTO-ARMED]") and "AUTO-ARMED on this run" in text, val
    if name == "blind":
        Q.watchdog_state = lambda: dict(
            procs=[dict(pid="99999", targets=["some_other.gpkg"], stdout="/tmp/nowhere.log",
                        up=120)],
            log="gis/wp9_watch.log", age=5.0, last="WATCH START targets=data/some_other.gpkg",
            last_start="", last_write="", starts=1, stops=0, writes=0,
            targets={"some_other.gpkg"}, exists=True)
        ok, val, text = run14()
        return ((not ok) and "is not watching" in text and "/tmp/nowhere.log" in text), val
    if name == "selftest_timeout":
        real = Q.subprocess.run

        def fake(cmd, *a, **k):
            if "--selftest" in cmd:
                raise subprocess.TimeoutExpired(cmd, 900)
            return real(cmd, *a, **k)
        Q.subprocess.run = fake
        try:
            r = Q.guard_selftest()
        finally:
            Q.subprocess.run = real
        return r["rc"] is None and "timed out" in r["tail"][0], r["tail"][0]
    if name.startswith(("avail_", "geojson_only", "override_stray", "flag_")):
        return scenario16(name)
    if name == "guard_absent":
        Q.privacy_guard = lambda: (None, None)
        Q.RESULTS = []
        Q.check_gate_provenance()
        ok, _n, val = Q.RESULTS[-1]
        return (not ok) and "ABSENT" in val, val
    raise SystemExit("no such scenario: %s" % name)




def run16():
    Q.RESULTS = []
    Q.check_availability_is_a_ruling()
    return Q.RESULTS[-1]


def patched_csv(target_suffix, mutate):
    """Mutate one CSV's rows in memory only.  Nothing on disk is touched: a control that edits
    data/members_private.csv to prove a check works would be its own incident."""
    real = Q.csv_rows

    def wrapper(path):
        rows = real(path)
        if path.endswith(target_suffix):
            mutate(rows)
        return rows
    Q.csv_rows = wrapper


def geojson_says(value):
    """Inject a fabricated value into the GeoJSON artifact only - the file QGIS actually loads.
    Without this control, 16a could pass by sweeping the CSVs and never reading the JSON."""
    real = Q.availability_artifacts

    def wrapper():
        art = real()
        out = []
        for label, pairs in art:
            if label.endswith(".geojson") and pairs:
                rid, cs, _v = pairs[0]
                pairs = [(rid, cs, value)] + pairs[1:]
            out.append((label, pairs))
        return out
    Q.availability_artifacts = wrapper


def scenario16(name):
    Q.csv_rows = REAL_CSV_ROWS
    Q.availability_artifacts = REAL_AVAIL_ART

    if name == "avail_default":          # a ruling-shaped value with no ruling behind it
        patched_csv("operators_public.csv", lambda rows: rows[5].__setitem__("Availability",
                                                                            "resident"))
        ok, val, text = run16_text()
        return (not ok) and "came from a default or an edit" in text, val
    if name == "avail_blank":            # blank is not `unknown`
        patched_csv("members_private.csv", lambda rows: rows[7].__setitem__("Availability", ""))
        ok, val, text = run16_text()
        return (not ok) and "an empty cell is not" in text, val
    if name == "avail_vocab":            # someone invented a category
        patched_csv("operators_public.csv", lambda rows: rows[3].__setitem__("Availability",
                                                                            "volunteer"))
        ok, val, text = run16_text()
        return (not ok) and "not in the documented vocabulary" in text, val
    if name == "avail_noruling":         # the override loses its DecidedBy
        patched_csv("availability_overrides.csv", lambda rows: rows[0].__setitem__("DecidedBy", ""))
        ok, val, text = run16_text()
        return (not ok) and "no owner" in text, val
    if name == "geojson_only":           # the fabrication is only in the file QGIS loads
        geojson_says("resident")
        ok, val, text = run16_text()
        return (not ok) and "geojson" in text, val
    if name == "override_stray":         # a dead ruling warns, and must not fail the check
        patched_csv("availability_overrides.csv",
                    lambda rows: rows.append(dict(CallSign="QA-NOSUCH", Availability="resident",
                                                  DecidedBy="Rick", DecidedOn="2026-11-26",
                                                  Note="control")))
        ok, val, text = run16_text()
        return ok and "QA-NOSUCH" in text and "silently doing nothing" in text, val
    if name == "flag_gone":              # 16b must not pass by the column disappearing
        patched_csv("members_private.csv", lambda rows: [r.pop("ClassDisagrees") for r in rows])
        ok, val, text = run16b_text()
        return (not ok) and "is gone from members_private.csv" in text, val
    if name == "flag_clean":             # and must not be hard-wired red either
        keep = Q.DERIVED_FLAGS
        Q.DERIVED_FLAGS = (("Deceased", ("FirstName",), "control: every row has a name"),)
        try:
            ok, val, text = run16b_text()
        finally:
            Q.DERIVED_FLAGS = keep
        return ok and "0 derived flag(s)" in val, val
    raise SystemExit("no such 16 control: %s" % name)


def run16_text():
    import io
    import contextlib
    Q.RESULTS = []
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        Q.check_availability_is_a_ruling()
    ok, _n, val = Q.RESULTS[-1]
    return ok, val, buf.getvalue()


def run16b_text():
    import io
    import contextlib
    Q.RESULTS = []
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        Q.check_derived_flags()
    ok, _n, val = Q.RESULTS[-1]
    return ok, val, buf.getvalue()


REAL_CSV_ROWS = Q.csv_rows
REAL_AVAIL_ART = Q.availability_artifacts
NAMES = ["writable", "envopt", "wal", "autoarm", "blind", "selftest_timeout", "guard_absent",
         "avail_default", "avail_blank", "avail_vocab", "avail_noruling", "geojson_only",
         "override_stray", "flag_gone", "flag_clean"]

if __name__ == "__main__":
    bad = 0
    for n in NAMES:
        try:
            bit, val = scenario(n)
        except Exception as exc:
            bit, val = False, "raised %s: %s" % (type(exc).__name__, exc)
        print("%-4s  control %-17s %s" % ("BITES" if bit else "BLUNT", n, str(val)[:110]))
        bad += 0 if bit else 1
    print("\n%d/%d controls bite" % (len(NAMES) - bad, len(NAMES)))
    if bad:
        print("A blunt control means the check can no longer fail, so its PASS lines from here "
              "on are unverifiable. Fix the check before trusting the audit.")
    sys.exit(bad)
