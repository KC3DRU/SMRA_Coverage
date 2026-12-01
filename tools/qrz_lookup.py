#!/usr/bin/env python3
"""QRZ.com XML callbook lookups for the SMRA club coverage map (WP-1B).

Implements the QRZ XML Logbook Data Specification v1.34 (15 July 2020),
https://www.qrz.com/page/current_spec.html

Usage
    ./qrz_lookup.py --login                     print OK or a status word only
    ./qrz_lookup.py --dry-run --login           show the request, password = ***
    ./qrz_lookup.py K3RTK KC3PAP ...            look these up, cache, print table
    ./qrz_lookup.py --csv Membership20261124.csv   every "Call Sign" in a CSV
    ./qrz_lookup.py --selftest                  offline, no credentials, no network

Credentials (never argv, never printed, never logged, never cached):
    ~/.config/qrz/credentials   ini file, e.g.  [qrz]\nusername=..\npassword=..
    or the environment variables QRZ_USER / QRZ_PASS

Cache: qrz_cache.json at the repo root (git-ignored, private). One JSON object
per call sign, stripped of every address line before it is written.

The QRZ XML service is documented to return <Session><Error>text</Error> on
failure; the spec defines NO <Status> element and NO rate limit. Both facts are
handled explicitly below rather than assumed.  Data provided by QRZ.com.
"""

import argparse
import configparser
import csv
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SPEC_VERSION = "1.34"
BASE = "https://xmldata.qrz.com/xml/current/"
AGENT = "smra-club-map/1.0"
UA = "smra-club-map/1.0 (club EOC coverage map; contact: SMRA)"
CACHE = ROOT / "qrz_cache.json"
# Session key lives OUTSIDE the repo so it can never be committed by accident.
SESSION = Path.home() / ".cache" / "qrz_session.json"
TESTDATA = HERE / "testdata"
# Private run log: one line per request, timestamps only, no credentials, no
# addresses.  Lives under data/raw/, which .gitignore already excludes.
RUNLOG = ROOT / "data" / "raw" / "qrz_run_log.tsv"


def log_event(event, call="", status=""):
    RUNLOG.parent.mkdir(parents=True, exist_ok=True)
    with open(RUNLOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\t{event}"
                f"\t{call}\t{status}\n")

# Spec says the session key is reused until it expires; the session file holds
# the key only, never the password.
SESSION_TTL = 6 * 3600

# The spec does not state a minimum interval, a cache lifetime, or a daily cap
# (all NOT IN SPEC).  These are self-imposed limits, justified in QRZ_PLAN.md.
DEFAULT_DELAY = 5.0          # seconds between lookups
# Session/Count is the account's total lookups in the current 24 h period and
# already includes other apps (it read 4291 on a fresh login on 2026-11-25), so
# it is only a warning signal, never a stop signal.  What this tool bounds is
# its own work.
WARN_AT_COUNT = 8000         # print a caution once if the account total is high
MAX_RUN = 400                # lookups this run will perform (280 club members + slack)

# ---------------------------------------------------------------- credentials

def read_credentials(required=True):
    """Return (username, password). Values are never echoed anywhere."""
    user = (os.environ.get("QRZ_USER") or "").strip()
    pw = os.environ.get("QRZ_PASS") or ""
    if user and pw:
        return user, pw
    f = Path.home() / ".config" / "qrz" / "credentials"
    if f.exists():
        mode = f.stat().st_mode & 0o077
        if mode:
            print(f"warning: {f} is readable by group/other (mode "
                  f"{f.stat().st_mode & 0o777:o}); run chmod 600", file=sys.stderr)
        raw = f.read_text(encoding="utf-8", errors="replace")
        cp = configparser.ConfigParser()
        try:
            cp.read_string(raw)
        except configparser.MissingSectionHeaderError:
            cp.read_string("[qrz]\n" + raw)
        for sec in ("qrz", "QRZ", "DEFAULT"):
            if cp.has_section(sec) or sec == "DEFAULT":
                d = dict(cp[sec]) if cp.has_section(sec) or sec == "DEFAULT" else {}
                if "username" in d and "password" in d:
                    return d["username"].strip(), d["password"]
    if required:
        sys.exit("No QRZ credentials. Put [qrz] username/password in "
                 "~/.config/qrz/credentials (chmod 600) or set QRZ_USER/QRZ_PASS.")
    return "", ""

# ------------------------------------------------------------------ http bits

def retry_after(headers):
    v = headers.get("Retry-After") if headers else None
    try:
        return max(1, int(v))
    except (TypeError, ValueError):
        return 0


def http(method, url, body=None, retries=4, timeout=45):
    """Return (status, headers, bytes). Never puts the URL in an error message."""
    for attempt in range(retries):
        req = urllib.request.Request(
            url, data=body.encode() if body else None, method=method,
            headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded",
                     "Accept": "application/xml"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code in (500, 502, 503, 504):
                wait = retry_after(e.headers) or 15 * (attempt + 1)
                print(f"    HTTP {e.code}, backing off {wait}s", flush=True)
                time.sleep(wait)
                continue
            try:
                payload = e.read()
            except Exception:
                payload = b""
            return e.code, e.headers, payload
        except Exception as ex:                      # network hiccup / DNS / TLS
            wait = 10 * (attempt + 1)
            print(f"    {type(ex).__name__}, backing off {wait}s", flush=True)
            time.sleep(wait)
    return 0, {}, b""

# -------------------------------------------------------------------- parsing

def txt(node, tag):
    """Tolerant child lookup: the spec promises new nodes may appear and order
    is arbitrary, so unknown nodes are ignored and missing ones are None."""
    if node is None:
        return None
    el = node.find(tag)
    if el is None or el.text is None:
        return None
    return el.text.strip()


def parse_xml(raw):
    if not raw:
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        # html= returns HTML, not XML; anything not XML is unusable here.
        return None
    # Real servers send xmlns="http://xmldata.qrz.com" as a default namespace
    # (the spec's printed examples do not). Strip it so every lookup below is
    # namespace-agnostic, as the spec's forward-compatibility clause requires.
    for el in root.iter():
        if isinstance(el.tag, str) and el.tag.startswith("{"):
            el.tag = el.tag.split("}", 1)[1]
    return root


def classify(root):
    """Normalise a QRZ reply to one status word.

    Spec-defined signals: <Session><Error>text</Error>, absence of <Key>,
    presence of <Callsign>.  A <Status> node is NOT defined by spec 1.34; if a
    server sends one we record it verbatim (the spec requires tolerating unknown
    nodes) but it never overrides the spec-defined logic.
    """
    if root is None:
        return "unparseable", "", ""
    sess = root.find("Session")
    err = (txt(sess, "Error") or "").strip()
    key = txt(sess, "Key") or ""
    status_node = (txt(sess, "Status") or "").strip()   # NOT IN SPEC
    cs = root.find("Callsign")
    low = err.lower()

    if cs is not None and (txt(cs, "call") or "").strip():
        code = "ok"
    elif "connection refused" in low:
        code = "connection_refused"        # spec: no login possible for >=24 h
    elif "not found" in low:
        code = "notfound"
    elif "restricted" in low or "not permitted" in low or "not authorized" in low:
        code = "restricted"
    elif "password incorrect" in low or "invalid" in low:
        code = "bad_credentials"
    elif not key:                          # spec: no Key => re-login required
        code = "need_login"
    elif err:
        code = "error"
    else:
        code = "empty"
    return code, err, status_node

# ----------------------------------------------------- precision of a position

GEOLOC_RANK = {                 # spec 1.34, "The geoloc field"
    "none": 0, "dxcc": 0, "state": 0, "zip": 1, "grid4": 2, "grid6": 3,
    "geocode": 4, "user": 4,
}


def precision_of(lat, lon, grid, geoloc):
    """Source precision of a coordinate pair.  `geoloc` is the spec's own field
    describing how QRZ obtained the coordinate, so it beats any guess from the
    number of decimal places; decimals are used only to downgrade an implausibly
    coarse pair that still claims geoloc=user/geocode."""
    if lat is None or lon is None:
        return "none"
    g = (geoloc or "").lower()
    if g == "user":
        p = "exact_pin"
    elif g == "geocode":
        p = "exact_pin"
    elif g == "grid":
        p = "grid6" if len(grid or "") >= 6 else "grid4"
    elif g == "zip":
        p = "zip_centroid"
    elif g == "state":
        p = "state_centroid"
    elif g == "dxcc":
        p = "country_centroid"
    else:                       # geoloc missing (older servers / non-USA record)
        p = "grid6" if len(grid or "") >= 6 else "unknown_source"
    if p == "exact_pin":
        def dp(v):
            s = repr(float(v)).split(".")[-1]
            return len(s.rstrip("0")) if s else 0
        if dp(lat) < 3 or dp(lon) < 3:
            p = "coarse_pin"
    return p


def rank(p):
    return {"none": 0, "country_centroid": 0, "state_centroid": 0, "zip_centroid": 1,
            "grid4": 2, "coarse_pin": 2, "grid6": 3, "unknown_source": 3,
            "exact_pin": 4}.get(p, 0)

# ------------------------------------------------------------- privacy filter

# Everything we are willing to put on disk.  addr1 (house # and street), attn,
# email, born, AreaCode, name (surname), image and url are deliberately absent.
STORE_KEYS = ("call", "fname", "class", "city", "state", "zip", "county",
              "lat", "lon", "grid", "geoloc", "precision", "rig_or_bio_hash",
              "moddate", "status", "status_detail", "addr1_present",
              "attn_present", "addr_present", "looked_up")
# Added only by --addresses, and only ever inside qrz_cache.json, which .gitignore
# excludes.  Keeping the full mailing address in the private master is Rick's
# standing decision (outreach); it must never reach any other file.
ADDRESS_KEYS = ("addr1", "attn")
ADDRESS_VERSION = 1

STREET_HINT = re.compile(r"\b(\d+\s+\S+\s+(ST|RD|ROAD|AVE|AV|LN|DR|DRIVE|BLVD|CT|CIR|"
                         r"WAY|PL|PKWY|HWY|TRL|LOOP|TER|PATH|ROW)|APT|SUITE|STE|#\s*\d+)\b",
                         re.I)


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def build_record(cs_node, status, err, status_node, allow_address=False):
    """Map a <Callsign> node onto our columns.

    Street text is dropped unless allow_address is set (--addresses, private
    outreach master only); city/state/ZIP are kept either way."""
    looked = time.strftime("%Y-%m-%d")
    if cs_node is None:
        return {"call": "", "status": status, "status_detail": (err or status_node)[:120],
                "precision": "none", "addr_present": False, "looked_up": looked}

    addr1 = txt(cs_node, "addr1") or ""
    attn = txt(cs_node, "attn") or ""
    lat, lon = to_float(txt(cs_node, "lat")), to_float(txt(cs_node, "lon"))
    grid = txt(cs_node, "grid") or ""
    geoloc = txt(cs_node, "geoloc") or ""
    bio = txt(cs_node, "bio") or ""
    biodate = txt(cs_node, "biodate") or ""
    # The XML spec has no rig/ant fields (NOT IN SPEC): <bio> is only a byte
    # count.  The hash is a change-detector, not equipment text.
    hsrc = f"{bio}|{biodate}|{txt(cs_node, 'moddate') or ''}"
    rec = {
        "call": txt(cs_node, "call"),
        "fname": txt(cs_node, "fname") or "",
        "class": txt(cs_node, "class") or "",
        "city": txt(cs_node, "addr2") or "",         # addr2 = city name per spec
        "state": txt(cs_node, "state") or "",
        "zip": txt(cs_node, "zip") or "",
        "county": txt(cs_node, "county") or "",
        "lat": lat,
        "lon": lon,
        "grid": grid,
        "geoloc": geoloc,
        "precision": precision_of(lat, lon, grid, geoloc),
        "rig_or_bio_hash": hashlib.sha256(hsrc.encode()).hexdigest()[:12],
        "moddate": txt(cs_node, "moddate") or "",
        "status": status if status != "ok" else (
            "ok" if lat is not None else "no_position"),
        "status_detail": (err or status_node)[:120],
        # booleans only, never the value.  addr1 is the street line, attn is the
        # "attention" line - kept separate because "does QRZ give us mailing
        # addresses" is a different question from "does this record carry any
        # address text at all".
        "addr1_present": bool(addr1.strip()),
        "attn_present": bool(attn.strip()),
        "addr_present": bool(addr1.strip() or attn.strip()),
        "looked_up": looked,
    }
    if allow_address and status == "ok":
        rec["addr1"] = addr1.strip()
        rec["attn"] = attn.strip()
        rec["addr_v"] = ADDRESS_VERSION
    return rec


def privacy_check(rec, allow_address=None):
    """Hard guarantee: no stored value may look like a street line, and no key
    outside the allowed set may exist (except a short detail string with no address).

    allow_address=None means 'judge this record against whatever it already
    declares': a record carrying addr1 was written by --addresses into the
    private outreach master, where the street line is allowed to exist.  In every
    other record it is not, and STREET_HINT still polices the other fields."""
    has_addr = ("addr1" in rec) if allow_address is None else allow_address
    keys = set(STORE_KEYS)
    if has_addr:
        keys |= set(ADDRESS_KEYS) | {"addr_v"}
    problems = [f"unexpected key {k}" for k in rec if k not in keys]
    for k, v in rec.items():
        if has_addr and k in ADDRESS_KEYS:
            continue
        if isinstance(v, str) and STREET_HINT.search(v):
            problems.append(f"{k} looks like a street address")
    if not has_addr and any(k in rec for k in ("addr1", "attn", "email", "born")):
        problems.append("PII field present")
    return problems

# ----------------------------------------------------------------- session I/O

def load_session():
    if SESSION.exists():
        try:
            d = json.loads(SESSION.read_text())
            if d.get("key") and time.time() - d.get("when", 0) < SESSION_TTL:
                return d["key"], d.get("count")
        except Exception:
            pass
    return None, None


def save_session(key, count):
    SESSION.parent.mkdir(parents=True, exist_ok=True)
    SESSION.write_text(json.dumps({"key": key, "count": count, "when": time.time()}))
    os.chmod(SESSION, 0o600)


def clear_session():
    if SESSION.exists():
        SESSION.unlink()

# ------------------------------------------------------------------ requests

def login_request(user, pw):
    """POST body (never the URL) so the password stays out of access logs,
    shell history and proxy logs.  Spec: 'either an HTTP GET or POST operation'."""
    body = urllib.parse.urlencode({"username": user, "password": pw, "agent": AGENT})
    return BASE, body


def login(user, pw, dry=False):
    url, body = login_request(user, pw)
    if dry:
        safe = re.sub(r"(password=)[^&]*", r"\1***", body)
        safe = re.sub(r"(username=)[^&]*", r"\1***", safe)
        print(f"POST {url}\n  Content-Type: application/x-www-form-urlencoded"
              f"\n  User-Agent: {UA}\n  body: {safe}\n"
              f"  (spec example form: GET {url}?username=***;password=***;agent={AGENT})")
        return "dry-run"
    st, _h, raw = http("POST", url, body)
    log_event("login", "", f"http_{st}" if st != 200 else "ok")
    if st != 200:
        return f"http_{st}"
    root = parse_xml(raw)
    code, err, _sn = classify(root)
    sess = root.find("Session") if root is not None else None
    key = txt(sess, "Key")
    if key and code in ("ok", "empty"):
        save_session(key, txt(sess, "Count"))
        return "OK"
    return code if code != "empty" else "no_key"


def lookup(call, key, dry=False, allow_address=False):
    q = urllib.parse.urlencode({"s": key, "callsign": call})
    url = f"{BASE}?{q}"
    if dry:
        print(f"GET {BASE}?s=***;callsign={call}")
        return None, None
    log_event("request", call)
    st, _h, raw = http("GET", url)
    if st != 200:
        root = parse_xml(raw)
        code, err, sn = classify(root) if root is not None else (f"http_{st}", "", "")
        return code, {"call": call, "status": code or f"http_{st}",
                      "status_detail": (err or sn or f"http {st}")[:120],
                      "precision": "none", "addr_present": False,
                      "looked_up": time.strftime("%Y-%m-%d")}
    root = parse_xml(raw)
    code, err, sn = classify(root)
    rec = build_record(root.find("Callsign") if root is not None else None, code, err, sn,
                       allow_address)
    rec["call"] = rec["call"] or call
    if code == "ok" and root is not None:            # refresh the session key
        sess = root.find("Session")
        newkey = txt(sess, "Key")
        if newkey:
            save_session(newkey, txt(sess, "Count"))
    return code, rec

# --------------------------------------------------------------------- lists

CALL_RE = re.compile(r"\b([A-Z0-9]{1,3}[0-9][A-Z0-9]{1,4}[A-Z]?)(/[A-Z]{1,3})?\b")


def norm_call(raw):
    s = (raw or "").strip().upper()
    if not s:
        return ""
    s = s.split("@")[0].strip()
    m = CALL_RE.search(s)
    return m.group(1) if m else re.sub(r"[^A-Z0-9]", "", s)


def read_calls(path):
    """Accepts a membership CSV (uses the 'Call Sign' column) or a plain list."""
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    out = []
    if "Call Sign" in text.splitlines()[0]:
        for row in csv.DictReader(text.splitlines()):
            blob = " ".join((row.get(k) or "") for k in
                            ("Call Sign", "Other Intrests", "Club Activities Intrests",
                             "Last Name"))
            if re.search(r"(^|[\s,/-])SK([\s,/-]|$)", blob, re.I):
                continue
            c = norm_call(row.get("Call Sign", ""))
            if c:
                out.append(c)
    else:
        for line in text.splitlines():
            c = norm_call(line)
            if c:
                out.append(c)
    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq

# ------------------------------------------------------------------- selftest

def selftest():
    """Runs entirely offline on tools/testdata/*.xml.  No credentials, no network."""
    rows = []

    def check(name, got, want):
        rows.append((name, got, want, "PASS" if got == want else "FAIL"))

    def load(fn):
        return parse_xml((TESTDATA / fn).read_bytes())

    # --- status classification -------------------------------------------
    check("login_ok -> OK", classify(load("login_ok.xml"))[0], "empty")
    check("login_ok has Key", bool(txt(load("login_ok.xml").find("Session"), "Key")), True)
    check("sample -> ok", classify(load("sample.xml"))[0], "ok")
    check("notfound -> notfound", classify(load("notfound.xml"))[0], "notfound")
    check("session_timeout -> need_login", classify(load("session_timeout.xml"))[0],
          "need_login")
    # live servers send a default namespace; the printed spec examples do not
    ns = load("namespaced_login.xml")
    check("namespaced login parses", ns is not None, True)
    check("namespaced login has Key",
          bool(txt(ns.find("Session"), "Key")), True)
    check("namespaced callsign -> ok",
          classify(load("namespaced_call.xml"))[0], "ok")
    check("hidden_location -> ok", classify(load("hidden_location.xml"))[0], "ok")

    # --- field mapping ---------------------------------------------------
    r = build_record(load("sample.xml").find("Callsign"), "ok", "", "")
    check("call", r["call"], "W1TEST")
    check("fname", r["fname"], "ALEX Q")
    check("class", r["class"], "E")
    check("city from addr2", r["city"], "FREDERICK")
    check("county", r["county"], "Frederick")
    check("zip", r["zip"], "21701")
    check("lat", r["lat"], 39.41426)
    check("lon", r["lon"], -77.41054)
    check("grid", r["grid"], "FN18dq")
    check("geoloc", r["geoloc"], "user")
    check("precision(geoloc=user)", r["precision"], "exact_pin")
    check("moddate", r["moddate"].startswith("2025-08-14"), True)
    check("rig_or_bio_hash is 12 hex", bool(re.fullmatch(r"[0-9a-f]{12}",
                                                         r["rig_or_bio_hash"])), True)
    check("addr_present flag only", r["addr_present"], True)
    check("addr1 split out, value not stored", r["addr1_present"], True)
    check("attn split out, value not stored", r["attn_present"], True)
    check("zip fixture has no street line", build_record(
        load("zipcentroid.xml").find("Callsign"), "ok", "", "")["addr1_present"], False)

    ra = build_record(load("sample.xml").find("Callsign"), "ok", "", "", True)
    check("--addresses stores the street line", bool(ra.get("addr1")), True)
    check("--addresses record passes the guard", privacy_check(ra), [])
    check("street text in city still trips the guard",
          bool(privacy_check(dict(ra, city="90210 SUNSET BLVD"))), True)
    check("default record carries no addr1 key", "addr1" in r, False)

    # --- privacy: the reason this test exists ----------------------------
    probs = privacy_check(r)
    check("no PII keys in record", probs, [])
    blob = json.dumps(r)
    check("street text absent", "123 MAIN ST" in blob.upper(), False)
    check("attn text absent", "c/o" in blob.lower() or "ALEX W1TEST" in blob, False)
    check("email absent", "@" in blob, False)
    check("surname absent", "EXAMPLE" in blob.upper(), False)
    check("born absent", "1970" in blob, False)
    check("session key absent from record", "deadbeef" in blob, False)

    nsr = build_record(load("namespaced_call.xml").find("Callsign"), "ok", "", "")
    check("namespaced city from addr2", nsr["city"], "GETTYSBURG")
    check("namespaced county", nsr["county"], "Adams")
    check("namespaced privacy", privacy_check(nsr), [])

    # --- precision ladder ------------------------------------------------
    z = build_record(load("zipcentroid.xml").find("Callsign"), "ok", "", "")
    check("precision(geoloc=zip)", z["precision"], "zip_centroid")
    check("zip city", z["city"], "HANCOCK")
    check("zip rank < exact", rank(z["precision"]) < rank("exact_pin"), True)
    h = build_record(load("hidden_location.xml").find("Callsign"), "ok", "", "")
    check("hidden -> no lat", h["lat"], None)
    check("hidden -> precision none", h["precision"], "none")
    check("hidden -> status no_position", h["status"], "no_position")
    check("hidden -> rank 0", rank(h["precision"]), 0)
    check("precision(grid)", precision_of(39.4, -77.4, "FN18dq", "grid"), "grid6")
    check("precision(grid4)", precision_of(39.4, -77.4, "FN18", "grid"), "grid4")
    check("precision(state)", precision_of(39.0, -77.0, "", "state"), "state_centroid")
    check("precision(dxcc)", precision_of(39.0, -77.0, "", "dxcc"), "country_centroid")
    check("coarse pin downgraded", precision_of(39.4, -77.4, "", "user"), "coarse_pin")

    # --- error record shape ---------------------------------------------
    n = build_record(None, "notfound", "Not found: w9zzzz", "")
    check("notfound status", n["status"], "notfound")
    check("notfound detail", n["status_detail"], "Not found: w9zzzz")
    check("notfound privacy", privacy_check(n), [])

    # --- dry run never leaks --------------------------------------------
    url, body = login_request("SAMPLEUSER", "hunter2SECRET")
    safe = re.sub(r"(password=)[^&]*", r"\1***", body)
    check("dry-run hides password", "hunter2SECRET" in safe, False)
    check("dry-run marks password", "password=***" in safe, True)
    check("login uses POST to bare endpoint", url, BASE)
    check("agent sent", "agent=smra-club-map" in body, True)

    # --- wire format matches the spec example ---------------------------
    q = urllib.parse.urlencode({"s": "SESSIONKEY", "callsign": "aa7bq"})
    check("lookup URL form", f"{BASE}?{q}",
          "https://xmldata.qrz.com/xml/current/?s=SESSIONKEY&callsign=aa7bq")

    width = max(len(n) for n, _g, _w, _s in rows)
    print(f"QRZ selftest (offline, fixtures in {TESTDATA})")
    print("-" * (width + 34))
    npass = 0
    for name, got, want, verdict in rows:
        npass += verdict == "PASS"
        print(f"{name:<{width}}  {verdict:<4}  got={got!r:<24} want={want!r}")
    print("-" * (width + 34))
    print(f"{npass}/{len(rows)} PASS")
    return 0 if npass == len(rows) else 1

# ----------------------------------------------------------------------- audit

TEXT_EXT = {".py", ".md", ".csv", ".txt", ".json", ".html", ".qgz", ".xml", ".tsv"}
SKIP_DIRS = {".git", "__pycache__", "node_modules"}
PRIVATE = {"qrz_cache.json", "hamqth_cache.json", ".hamqth_token.json"}

# ------------------------------------------------------------------ PII sweep
# The privacy guard that WP-4 shipped (tools/build_public_dataset.py
# --privacy-guard) checks streets, emails and grid squares.  This is the wider
# sweep: e-mail, phone, street, grid square and true (unfuzzed) coordinates,
# all driven from the private value sources, all run against `git ls-files`
# output so the answer is about what would actually be published.
#
# Two design rules, both earned rather than assumed:
#   * Never allow-list a whole domain.  A tolerated domain is a blind spot for every
#     address inside it, and one member's real address is enough to make that
#     expensive.  Only obviously synthetic LOCAL PARTS are tolerated.
#   * A guard that silently skips a missing input is worse than no guard.  If a
#     value source is absent, that is a failure, not a pass.

BIN_EXT = (".png", ".jpg", ".jpeg", ".gif", ".gpkg", ".db", ".sqlite3",
           ".gz", ".zip", ".pdf", ".qgz", ".shp", ".qtb", ".dbf")
# Local parts that are placeholders, not people.
SYNTHETIC_LOCAL = {"example", "examples", "test", "tests", "user", "callsign",
                   "n0call", "n1abc", "foo", "bar", "admin", "postmaster",
                   "abuse", "root", "privacy", "someone", "name", "email",
                   "you", "yourname", "first.last", "firstname", "a", "info"}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?!\d)")


def roster_path():
    """Newest git-ignored membership roster in the repo root, or None."""
    cands = sorted(ROOT.glob("Membership*.csv"))
    return cands[-1] if cands else None


def private_values(csv_path=None):
    """Build the needle tables from the private sources.

    Returns (needles, coords, sources) where
      needles[label][value_lower] = [who it belongs to]
      coords[value_str] = set(call signs)   # true, unfuzzed, >= 4 decimals
    """
    needles = {"email": {}, "phone": {}, "street": {}, "name": {}, "grid": {}}
    coords = {}
    sources = {}

    csv_path = Path(csv_path) if csv_path else roster_path()
    sources["roster"] = str(csv_path) if csv_path and csv_path.exists() else None
    if sources["roster"]:
        with open(csv_path, newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                cs = (row.get("Call Sign") or "").strip()
                who = cs or (row.get("Last Name") or "?").strip()
                e = (row.get("Email") or "").strip()
                if e:
                    needles["email"].setdefault(e.lower(), []).append(who)
                ph = (row.get("Phone") or "").strip()
                digits = re.sub(r"\D", "", ph)
                if len(digits) == 11:
                    digits = digits[1:]
                if len(digits) == 10:
                    for form in (ph, digits,
                                 f"{digits[:3]}-{digits[3:6]}-{digits[6:]}",
                                 f"({digits[:3]}) {digits[3:6]}-{digits[6:]}",
                                 f"{digits[:3]}.{digits[3:6]}.{digits[6:]}"):
                        needles["phone"].setdefault(form.lower(), []).append(who)
                g = (row.get("HamQTH_Grid") or "").strip()
                if len(g) >= 6:
                    needles["grid"].setdefault(g.upper(), []).append(who)
                for col in ("HamQTH_Lat", "HamQTH_Lon"):
                    v = (row.get(col) or "").strip()
                    if not v:
                        continue
                    try:
                        f = float(v)
                    except ValueError:
                        continue
                    if abs(f - 40.72) < 0.01 and abs(f + 74.06) < 0.01:
                        continue          # HamQTH "United States" placeholder
                    if len(v.split(".")[-1]) >= 4:
                        coords.setdefault(v, set()).add(who)

    if CACHE.exists():
        sources["qrz_cache"] = str(CACHE)
        cache = json.loads(CACHE.read_text())
        for cs, rec in cache.items():
            for key in ("addr1", "addr2"):
                s = (rec.get(key) or "").strip()
                if len(s) >= 5 and re.search(r"\d", s):
                    needles["street"].setdefault(s.lower(), []).append(cs)
            attn = (rec.get("attn") or "").strip()
            if len(attn) >= 6:             # full name line, not just a first name
                needles["name"].setdefault(attn.lower(), []).append(cs)
            g = (rec.get("grid") or "").strip()
            if len(g) >= 6:
                needles["grid"].setdefault(g.upper(), []).append(cs)
            lat, lon = rec.get("lat"), rec.get("lon")
            for v in (lat, lon):
                if v in (None, ""):
                    continue
                s = str(v)
                if len(s.split(".")[-1]) >= 4:
                    coords.setdefault(s, set()).add(cs)
    else:
        sources["qrz_cache"] = None
    return needles, coords, sources


def legacy_hamqth_values():
    """Opt-in only: hamqth_cache.json is retired and must not be read by the
    shipping pipeline.  Use this once, for a historical sweep."""
    out = {"street": {}, "name": {}}
    p = ROOT / "hamqth_cache.json"
    if not p.exists():
        return out
    data = json.loads(p.read_text())
    items = data.values() if isinstance(data, dict) else data
    for rec in items:
        for key in ("street", "addr", "address", "qth"):
            s = str(rec.get(key) or "").strip()
            if len(s) >= 7 and re.search(r"\d", s):
                out["street"].setdefault(s.lower(), []).append(str(rec.get("call", "?")))
        n = str(rec.get("name") or rec.get("fname") or "").strip()
        if len(n) >= 6:
            out["name"].setdefault(n.lower(), []).append(str(rec.get("call", "?")))
    return out


def tracked_text_files():
    import subprocess
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return [], []
    text, binary = [], []
    for rel in r.stdout.split():
        p = ROOT / rel
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        if b"\0" in raw[:4096] or rel.lower().endswith(BIN_EXT):
            binary.append(rel)
        else:
            text.append(rel)
    return text, binary


# ------------------------------------------------------------- tracked-file PII sweep
# This is where a second sweep used to live, with its own needles and its own idea of
# when a coordinate counts as a leak.  It now defers to tools/privacy_guard.py, the one
# canonical guard, so --pii-sweep, --audit, build_public_dataset.py --privacy-guard and
# qa_map.py check 8 cannot disagree about what "clean" means.  Add no privacy logic here.

def _canonical():
    import privacy_guard as canonical          # tools/ is importable alongside this file
    return canonical


def pii_sweep(csv_path=None, include_legacy=False, verbose=True):
    """Run the canonical privacy guard.  Returns (failures, notes)."""
    import sys as _sys
    here = str(Path(__file__).resolve().parent)
    if here not in _sys.path:
        _sys.path.insert(0, here)
    canonical = _canonical()
    g = canonical.Guard(csv_path, include_legacy=include_legacy)
    try:
        fails, notes, files = g.run()
        if verbose:
            print("\n".join(g.report_lines(files, show_containers=True)))
        return [str(f) for f in fails], list(notes)
    finally:
        g.src.close()


def emit_replacements(out_path):
    """Write the git-ignored needle file for a history rewrite (canonical guard owns it)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    return _canonical().emit_replacements(out_path)


def audit(cache_path):
    """Offline hygiene report: what the run did, and proof nothing private leaked."""
    import subprocess
    cache = json.loads(Path(cache_path).read_text()) if Path(cache_path).exists() else {}
    print(f"AUDIT  qrz_lookup.py  {time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())}")
    print("=" * 68)

    print("\n1. CACHE")
    print(f"   records ............................. {len(cache)}")
    for label, key in (("status", "status"), ("precision", "precision")):
        c = Counter(v.get(key, "?") for v in cache.values())
        print(f"   {label:26s} " + "  ".join(f"{k}={v}" for k, v in c.most_common()))
    a1 = sum(1 for v in cache.values() if v.get("addr1_present"))
    at = sum(1 for v in cache.values() if v.get("attn_present"))
    ct = sum(1 for v in cache.values() if (v.get("county") or "").strip())
    print(f"   street line (addr1) present ......... {a1}")
    print(f"   attention line present .............. {at}")
    print(f"   county present ...................... {ct}")
    oob = [k for k, v in cache.items()
           if v.get("lat") is not None and not (38.0 < v["lat"] < 43.5
                                               and -81.0 < v["lon"] < -74.5)]
    print(f"   out-of-state coordinates (Q4 drops these) {len(oob)} {oob[:8]}")

    print("\n2. PRIVACY GUARD")
    allowed = set(STORE_KEYS) | set(ADDRESS_KEYS) | {"addr_v"}
    bad_keys = {k for v in cache.values() for k in v if k not in allowed}
    print(f"   unexpected keys in cache ............ {sorted(bad_keys) or 'none'}")
    probs = [f"{k}:{p}" for k, v in cache.items() for p in privacy_check(v)]
    print(f"   street text outside the addr fields . {probs[:5] or 'none'}")
    av = sum(1 for v in cache.values() if v.get("addr_v") == ADDRESS_VERSION)
    n_a1 = sum(1 for v in cache.values() if (v.get("addr1") or "").strip())
    n_city = sum(1 for v in cache.values() if (v.get("city") or "").strip())
    n_zip = sum(1 for v in cache.values() if (v.get("zip") or "").strip())
    n_ok = sum(1 for v in cache.values() if v.get("status") == "ok")
    print(f"   outreach master: {av} records fetched in address mode out of "
          f"{n_ok} ok; street {n_a1} / city {n_city} / ZIP {n_zip}")

    pw = read_credentials(required=False)[1]
    hits_creds, hits_member, hits_bulk = [], [], []
    streets = {(v.get("addr1") or "").strip().lower() for v in cache.values()} - {""}
    cities = {(v.get("city") or "").strip().lower() for v in cache.values()
              if len((v.get("city") or "").strip()) > 3} - {""}
    nfiles = 0
    for p in sorted(ROOT.rglob("*")):
        if any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts):
            continue
        if not p.is_file() or p.suffix.lower() not in TEXT_EXT:
            continue
        if p.name in PRIVATE:
            continue
        nfiles += 1
        try:
            body = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if pw and pw in body:
            hits_creds.append(f"{p.relative_to(ROOT)} (password)")
        low = body.lower()
        leaked = sorted(s for s in streets if len(s) > 5 and s in low)
        if leaked:
            hits_member.append(f"{p.relative_to(ROOT)}: {leaked[:2]}")
        if p.suffix.lower() in (".csv", ".md", ".geojson", ".qgz") \
           and "_private" not in p.name and "raw/" not in str(p.relative_to(ROOT)):
            hit_c = [s for s in cities if s in low]
            if len(hit_c) > 40:
                hits_bulk.append(f"{p.relative_to(ROOT)} ({len(hit_c)} member town names)")
    print(f"   files scanned (caches excluded) ..... {nfiles}")
    print(f"   credential strings in repo .......... {hits_creds or 'NONE (good)'}")
    print(f"   member STREET text outside the cache  {hits_member or 'NONE (good)'}")
    print(f"   bulk member town names in shippable files  {hits_bulk or 'none'}")

    print("\n3. REQUEST PACING (from the private run log)")
    if not RUNLOG.exists():
        print(f"   no run log at {RUNLOG}")
    else:
        req, login, other = [], [], []
        for line in RUNLOG.read_text().splitlines():
            f = line.split("\t")
            if len(f) < 2:
                continue
            if f[1] == "request":
                req.append(f[0])
            elif f[1] == "login":
                login.append((f[0], f[3] if len(f) > 3 else ""))
            else:
                other.append((f[1], f[0], f[3] if len(f) > 3 else ""))
        stamps = [time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
                  for s in req]
        gaps = sorted(b - a for a, b in zip(stamps, stamps[1:]))
        print(f"   lookups logged .................... {len(req)}")
        print(f"   logins ............................ {len(login)} "
              f"({', '.join(v for _s, v in login[:6])})")
        print(f"   other events ...................... "
              f"{Counter(e for e, _s, _d in other).most_common()}")
        if gaps:
            print(f"   interval min / median / max ....... "
                  f"{gaps[0]:.0f}s / {gaps[len(gaps)//2]:.0f}s / {gaps[-1]:.0f}s")
            print(f"   intervals under 4 s ............... "
                  f"{sum(1 for g in gaps if g < 4)} (self-imposed floor, not a QRZ rule)")
            span = (stamps[-1] - stamps[0]) / 60 if stamps else 0
            print(f"   wall time of request stream ....... {span:.1f} min")
        print("   QRZ spec-stated minimum interval ... NOT IN SPEC (v1.34 states none;")
        print("   only 'Connection refused' => no login for >=24 h). Our 5 s is our own.")

    print("\n4. GIT HYGIENE")
    for f in ("qrz_cache.json", "data/location_source_report.csv",
              "data/raw/callsigns.txt", "data/raw/qrz_run_log.tsv",
              "Membership20261124.csv"):
        r = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", f],
                           capture_output=True, text=True)
        state = "ignored" if r.returncode == 0 else "NOT IGNORED"
        print(f"   {f:44s} {state}")
    st = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"],
                        capture_output=True, text=True).stdout.splitlines()
    priv = [l for l in st if any(x in l for x in ("qrz_cache", "location_source_report",
                                                 "callsigns.txt", "qrz_run_log"))]
    print(f"   private artifacts in git status ..... {priv or 'none (good)'}")

    print("\n5. TRACKED-FILE PII SWEEP  (e-mail / phone / street / grid / true coords)")
    fails, warns = pii_sweep()
    print(f"   leaks ......................... {len(fails)}")
    print(f"   notes (non-blocking) ........... {len(warns)}")
    return 1 if fails else 0


# ----------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="QRZ.com XML callbook lookup (WP-1B)")
    ap.add_argument("calls", nargs="*", help="call signs to look up")
    ap.add_argument("--csv", help="membership CSV or plain list of call signs")
    ap.add_argument("--login", action="store_true", help="session handshake; prints OK/status")
    ap.add_argument("--selftest", action="store_true", help="offline parser test")
    ap.add_argument("--audit", action="store_true",
                    help="offline run-hygiene report: pacing, privacy guard, git state, "
                         "tracked-file PII sweep (exits 1 on any leak)")
    ap.add_argument("--pii-sweep", action="store_true",
                    help="run only the tracked-file PII sweep; exits 1 on a leak")
    ap.add_argument("--include-legacy", action="store_true",
                    help="with --pii-sweep: also sweep retired hamqth_cache.json addresses")
    ap.add_argument("--emit-replacements", metavar="FILE",
                    help="write git-ignored rewrite rules for a history rewrite "
                         "(values never printed)")
    ap.add_argument("--dry-run", action="store_true", help="print the request, password ***")
    ap.add_argument("--delay", type=float, default=DEFAULT_DELAY,
                    help=f"seconds between lookups (default {DEFAULT_DELAY}; "
                         "no minimum is stated in the spec)")
    ap.add_argument("--refresh", action="store_true",
                    help="re-query call signs already cached with a non-ok status")
    ap.add_argument("--addresses", action="store_true",
                    help="re-query records that lack the address fields and store "
                         "addr1/attn in the private cache (outreach master). "
                         "This DOES issue new network requests; the raw payloads "
                         "of earlier passes were parsed and discarded.")
    ap.add_argument("--cache", default=str(CACHE))
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())

    if args.emit_replacements:
        sys.exit(emit_replacements(args.emit_replacements))
    if args.pii_sweep:
        f, w = pii_sweep(include_legacy=args.include_legacy)
        sys.exit(1 if f else 0)
    if args.audit:
        sys.exit(audit(args.cache))

    cache_path = Path(args.cache)
    if args.dry_run:
        user, pw = read_credentials(required=False)
        login(user, pw, dry=True)
        calls = list(args.calls)
        if args.csv:
            calls += read_calls(args.csv)
        for c in calls[:3]:
            lookup(c, "SESSION_KEY_FROM_LOGIN", dry=True)
        if len(calls) > 3:
            print(f"... and {len(calls) - 3} more of {len(calls)} total")
        print(f"cache file: {cache_path} (written only on a real run)")
        return

    user, pw = read_credentials()

    if args.login:
        print(login(user, pw))
        return

    key, count = load_session()
    if not key:
        r = login(user, pw)
        if r != "OK":
            print(r)
            sys.exit(2)
        key, count = load_session()

    calls = list(args.calls)
    if args.csv:
        calls += read_calls(args.csv)
    calls = [norm_call(c) for c in calls]
    calls = [c for c in calls if c]
    seen, todo = set(), []
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    for c in calls:
        if c in seen:
            continue
        seen.add(c)
        rec = cache.get(c)
        prev = (rec or {}).get("status", "")
        if prev.startswith(("error", "need_login")):
            todo.append(c)          # transient failures are always retried
        elif args.addresses:
            # address mode: only a record fetched with the address fields is
            # complete.  A notfound record has no address to fetch, so it is left
            # alone rather than re-queried on every future pass.
            if prev == "ok" and (rec or {}).get("addr_v") != ADDRESS_VERSION:
                todo.append(c)
        elif c not in cache or (args.refresh and prev != "ok"):
            todo.append(c)
    if not todo:
        print(f"nothing to do ({len(cache)} cached)")
        return

    print(f"{len(todo)} to look up, {len(cache)} cached, {args.delay}s apart "
          f"(~{len(todo) * args.delay / 60:.1f} min), Session/Count={count}", flush=True)

    fatal = {"need_login", "bad_credentials", "connection_refused"}
    warned = False
    for i, c in enumerate(todo, 1):
        status, rec = lookup(c, key, allow_address=args.addresses)
        if status in ("need_login", "no_key"):
            clear_session()
            key, count = load_session()
            if not key:
                r = login(user, pw)
                if r != "OK":
                    print(f"{c}: {r}; stopped cleanly (not hammering the server)")
                    sys.exit(2)
                key, count = load_session()
            status, rec = lookup(c, key, allow_address=args.addresses)
        cache[c] = rec
        probs = privacy_check(rec)
        if probs:
            print(f"  PRIVACY GUARD {c}: {probs}", file=sys.stderr)
            sys.exit(3)
        print(f"[{i}/{len(todo)}] {c:10s} {rec['status']:14s} "
              f"{rec['precision']:15s} county={rec.get('county') or '-':14s} "
              f"class={rec.get('class') or '-':3s} "
              f"{'address present' if rec.get('addr_present') else 'no address'}",
              flush=True)
        if i % 10 == 0:
            cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True))
        _st, cnt = load_session()
        if cnt and int(cnt) >= WARN_AT_COUNT and not warned:
            print(f"caution: Session/Count={cnt} lookups on this account in the "
                  f"current 24h period (the spec states no cap; this is judgement).",
                  flush=True)
            warned = True
        if i >= MAX_RUN:
            print(f"this run performed its own cap of {MAX_RUN} lookups; "
                  f"re-run to resume", flush=True)
            break
        if status in fatal:
            log_event("stop", c, status)
            print(f"stopped cleanly on {status} (fix credentials, re-run to resume)")
            break
        if i < len(todo):
            time.sleep(args.delay)

    cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True))
    log_event("cache_write", "", str(len(cache)))
    ok = sum(1 for v in cache.values() if v.get("status") == "ok")
    pos = sum(1 for v in cache.values() if v.get("lat") is not None)
    a1 = sum(1 for v in cache.values() if (v.get("addr1") or "").strip())
    cit = sum(1 for v in cache.values() if (v.get("city") or "").strip())
    zp = sum(1 for v in cache.values() if (v.get("zip") or "").strip())
    av = sum(1 for v in cache.values() if v.get("addr_v") == ADDRESS_VERSION)
    print(f"\ncached {len(cache)} call signs in {cache_path.name}: "
          f"{ok} found, {pos} with a position")
    print(f"outreach master fields: {av} fetched in address mode, street {a1}, "
          f"city {cit}, ZIP {zp} (qrz_cache.json only; nothing else carries them)")


if __name__ == "__main__":
    main()
