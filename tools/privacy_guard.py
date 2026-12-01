#!/usr/bin/env python3
"""Canonical privacy guard for the SMRA club coverage map.  ONE definition of clean.

Why this file exists
--------------------
This repository used to carry three guards with three opinions: the QA audit
(tools/qa_map.py), the dataset build check (tools/build_public_dataset.py
--privacy-guard) and the callbook hygiene audit (tools/qrz_lookup.py --audit).
Independent implementations drift.  Matching a single coordinate axis is not the
same as matching a pair; tolerating a domain is not the same as tolerating a
placeholder local part; and a guard that reads only text files says nothing about
the binary containers in the tree.  Each of those differences is a class of value
that some gate called clean.

There is one implementation now.  `qa_map.py`, `build_public_dataset.py` and
`qrz_lookup.py` call it and none of them keeps its own rule set, so "clean" cannot
mean different things at different gates.

What it checks, against `git ls-files`
--------------------------------------
  email   every roster address, exact, case-insensitive; plus the address shape
  phone   every roster number in five renderings; plus the US phone shape
  street  every QRZ addr1/addr2 containing a digit
  name    every QRZ `attn` line (the full name, not the published first name)
  grid    every 6-or-more-character grid square (QRZ and roster)
  coord   every true, unfuzzed position - PAIRWISE.  One axis is a number;
          both axes of one member in one file are a place.
  cred    keys/tokens/passwords, including QGIS provider URIs inside project files

And it opens the containers instead of skipping them:

  .qgz    unzipped; the .qgs XML and the embedded *_styles.db scanned field by field
  .gpkg   `ogrinfo -json -alayer` (every feature, every field) plus a direct SQLite
          pass over the attribute and metadata tables
  .png    tEXt / iTXt / zTXt chunks and XMP, decoded - not `strings`
  .db     every text value of every table
  .pdf    four passes, because a PDF is more than one thing: the **text layer** extracted with
          `pdftotext -enc UTF-8` (so hyphenation, kerning and TJ arrays reassemble into the
          strings the needles are made of), the **page images** read with tesseract when there
          is no text layer at all, the **metadata** (`/Info` strings including those inside
          compressed object streams, plus the XMP packet - that is where a project title or an
          author address hides), and the **raw bytes** as a last net.  A PDF whose text was
          drawn as bézier curves - which is what QGIS writes by default, `textRenderFormat` -
          has no text layer, and a person can still read that page, so the guard rasterises it
          and reads it too (member values only, no shape rules: a scale bar and a misread `0`
          are digit-shaped noise).  When there is no text layer the run says so as a note
          naming the file, never as a pass.

Textual vs raw units
--------------------
Shape rules (e-mail syntax, phone syntax, credential syntax) and the coordinate
pair rule apply to *textual* units: files, document parts, attribute values,
metadata chunks.  Raw byte payloads (SHAPE geometry blobs, image pixel data) are
still searched for whole member values - e-mail, phone, street, name, grid - but a
5-decimal number that happens to occur in an IEEE-754 vertex is a coincidence, not
a published position, so coordinate matches there are reported as notes.  Every
container prints what it extracted, so a reader can see what was actually opened.

Rules that must not be re-loosened
----------------------------------
  * Domains are never allow-listed.  Only synthetic local parts (example,
    callsign, test, n0call, ...) and RFC-2606 reserved TLDs (.invalid, .test,
    .example, .localhost), which cannot receive mail, pass the shape check.
  * A missing value source is a hard error (exit 2), never a silent skip.
  * A container that cannot be opened is a finding, not a pass.
  * A PDF with no extractable text is **not** certified: it is scanned for metadata and
    member values and reported as `text layer absent ... pixel content not searched`.  A
    note is not a clean bill of health, and the report says so in the same breath.
  * `--selftest` poisons a text file, a .qgz, a .gpkg, a .png and a .pdf and fails if any
    class is missed; it also builds a *clean* .pdf (and a clean .png/.qgz) and fails if the
    guard reports anything in it, because a gate that cries wolf on every container is a gate
    people route around.  The PDF cases are built with a PostScript program and
    `gs -sDEVICE=pdfwrite` - no python PDF dependency, none is installed here.
  * **No member value is ever written into this file to make a test work.**
    `--selftest` reads its poison from the private sources at run time and writes it
    only into a throwaway repository under /tmp, so the test still proves that real
    values are caught without copying any of them into a tool that everyone runs, into
    its output, or into every later revision of the test - and it asserts on counts,
    never on the values.  The false-positive control is where the synthetic forms
    belong: RFC-2606 domains, masked or templated tokens, and the prose form
    `CALLSIGN-at-ARRL-dot-NET`.  This is why the grid needle is looked up instead of
    written down: a hardcoded example in a test is a value, and a six-character grid
    square reads like a map label right up to the moment it turns out to be somebody's
    home.  It is not repeated here, including in the sentence that describes it: an
    example is a shape, never a record.
    square, and it sat in this file through two commits before `--history` found it.
  * Because this file scans tracked source, **it must be clean of its own shapes**.
    A credential or an address written literally in a comment, an assertion table, or
    a fixture becomes a finding in `--json`, in the report, and in `--history`.  Use
    the marker `# privacy-guard:fixture` on the same physical line as an unavoidable
    synthetic trigger, which exempts that line from shape rules only: a real member
    value on a marked line is still reported.
  * A clean result from a scan that examined nothing is not a pass: zero features
    from `ogrinfo`, zero tables from SQLite, or zero units at all is reported as a
    failure to scan, not as cleanliness.
  * Diagnostic output is a leak channel.  Findings name a class, a file, and an
    owner, never a member's value; coordinate notes withhold the digits for the same
    reason, because this report is itself a tracked artifact.

Matching is delegated to GNU grep (Aho-Corasick over ~2,000 needles: 200 MB of
ogrinfo output in a fifth of a second), with a pure-Python fallback.  Needle values
are held in a 0600 temp file that is unlinked on exit and never printed.

Usage
    python3 tools/privacy_guard.py                 # human report
    python3 tools/privacy_guard.py --containers    # + per-container extraction log
    python3 tools/privacy_guard.py --json          # machine readable
    python3 tools/privacy_guard.py --selftest      # negative control
    python3 tools/privacy_guard.py --quiet && echo clean

Exit: 0 clean · 1 leak found · 2 the guard could not run properly.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import zlib
import zipfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

CLASSES = ("email", "phone", "street", "name", "grid", "coord", "cred", "guard")

SYNTHETIC_LOCAL = {"example", "examples", "test", "tests", "user", "callsign",
                   "n0call", "n1abc", "foo", "bar", "admin", "postmaster", "abuse",
                   "root", "privacy", "someone", "name", "email", "you", "yourname",
                   "first.last", "firstname", "info", "a"}
RESERVED_TLD = re.compile(r"@(?:.+\.)?(?:invalid|test|example|localhost)$", re.I)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def email_placeholder(addr):
    """True when an address cannot belong to a member.

    Two structural tests and nothing else: a local part that is a documentation
    convention, or an RFC-2606 reserved TLD, which cannot receive mail.  There is no
    domain allow-list, so a real-looking domain is never waved through because it
    sounds like a test one: an address on the registered `example` domain with a
    ordinary local part is still reported, while one ending in a reserved TLD is
    not, because no mail server can answer for it.
    """
    local = addr.split("@")[0].strip().lower()
    return local in SYNTHETIC_LOCAL or bool(RESERVED_TLD.search(addr))
# A North American number written any ordinary way: with or without the country code,
# with or without parentheses. The leading 1 must be OPTIONAL - the roster writes numbers
# as `717-555-01xx`, and a rule that demanded +1 matched none of them, which is how a
# phone shape rule can sit in a guard for weeks and report nothing. Area code and exchange
# must start [2-9] (the NANP rule), and a separator between the groups is required, so a
# bare 10-digit run, a date, or a `100.200.3000` version string is not called a phone.
# Member digits in any other form are still caught, because those are matched against the
# roster as values rather than recognised by shape. Do not quote a complete plausible
# number in a comment in this file: the guard reads its own source.
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[-. ]?)?\(?[2-9]\d{2}\)?[. -][2-9]\d{2}[. -]\d{4}(?!\d)")
# Credential shapes.  Each yields the secret *value* as group 1 (or the whole
# match when there is no name), and the value alone decides: flagging on the key
# name alone turns every `password=` in every piece of documentation into a leak,
# which is how the old guards trained people to ignore the report.
CRED_RES = [
    (re.compile(rb"hqk_[A-Za-z0-9]{8,}"),
     "HamQTH API key"),
    (re.compile(rb"(?i)(?:password|passwd|pwd|pass|secret|token|api[-_]?key)"
                rb"\s*[=:]\s*[\"']?([^\s&\"'<,;]{4,})"),
     "credential assignment"),
    (re.compile(rb"(?i)bearer\s+([A-Za-z0-9._\-]{16,})"),
     "bearer token"),
    (re.compile(rb"(?i)name=\"(?:password|passwd|pwd|secret|token|api[-_]?key|user|"
                rb"username)\"\s+value=\"([^\"]+)\""),
     "project/provider option carrying a secret value"),
    (re.compile(rb"[A-Za-z0-9._%+\-]+:([A-Za-z0-9._%+\-]{6,})@"
                rb"[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
     "password inside a URI (user:secret@host)"),
]
# A value is only a secret if it is token-shaped and not visibly fake.
TOKEN_SHAPED = re.compile(r"^[A-Za-z0-9+/_=.\-]{8,}$")
MASKED = re.compile(r"^[x*._\-\u2026]+$", re.I)
KNOWN_PREFIX = re.compile(r"^(?:hqk_|gh[pousr]_|sk-|AKIA|glpat-|xox[baprs]-)", re.I)
FAKE_VALUE = re.compile(
    r"(?i)(your|example|sample|placeholder|redacted|changeme|dummy|test|todo|"
    r"none|null|true|false|xxx|\*\*\*|\u2026|<|>|\{|\}|\[|\]|\(|\)|\$|%20|get_auth)")


def credential_verdict(value):
    """secret / fake / weak.  Only `secret` is a finding; the other two are counted
    so the report still shows what was waved past."""
    v = value.strip()
    if not v or FAKE_VALUE.search(v) or MASKED.match(v):
        return "fake"
    if KNOWN_PREFIX.match(v):
        return "secret" if not MASKED.match(v[4:]) else "fake"
    body = v.split("=")[-1]
    if TOKEN_SHAPED.match(body) and re.search(r"[A-Za-z]", body) \
            and re.search(r"[0-9+/_=.\-]", body):
        return "secret"
    return "weak"

PLACEHOLDER_COORDS = (40.72, -74.06)       # HamQTH "United States" entity centre


# Lines that legitimately contain a credential-shaped string because they are the
# negative control's own poison: the guard has to hold a fake secret to prove it can
# find a real one.  Two conditions, both required: the exact path below, and the marker
# on that line.  A secret added to the file later without the marker is still caught, and
# member values are still searched on marked lines - only the credential *shape* is muted.
# Same shape as the exemption qa_map.py prints for its testdata fixture.
FIXTURE_MARKER = "# privacy-guard:fixture"
FIXTURE_PATHS = {"tools/privacy_guard.py"}


def _phone_forms(ph):
    d = re.sub(r"\D", "", ph or "")
    if len(d) == 11:
        d = d[1:]
    if len(d) != 10:
        return [ph] if ph else []
    return [ph, d, f"{d[:3]}-{d[3:6]}-{d[6:]}", f"({d[:3]}) {d[3:6]}-{d[6:]}",
            f"{d[:3]}.{d[3:6]}.{d[6:]}"]


def roster_path(root=ROOT):
    c = sorted(Path(root).glob("Membership*.csv"))
    return c[-1] if c else None


class Sources:
    """The private value tables.  If one is missing the guard is broken and says so."""

    def __init__(self, csv_path=None, root=ROOT, include_legacy=False):
        self.root = Path(root)
        self.needles = {k: {} for k in CLASSES}
        self.coord_pairs = {}          # callsign -> (latstr, lonstr)
        self.missing = []
        self.provenance = {}
        self._load_roster(csv_path)
        self._load_qrz()
        if include_legacy:
            self._load_hamqth_legacy()

    def _add(self, kind, value, who):
        value = value.strip()
        if "\n" in value or "\r" in value:
            value = " ".join(value.split())
        if len(value) >= 4:
            self.needles[kind].setdefault(value.lower(), set()).add(who)

    def _load_roster(self, csv_path):
        p = Path(csv_path) if csv_path else roster_path(self.root)
        self.provenance["roster"] = str(p) if (p and p.exists()) else None
        if not p or not p.exists():
            self.missing.append(f"roster CSV (looked for {self.root}/Membership*.csv)")
            return
        with open(p, newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                cs = (row.get("Call Sign") or "").strip() or "?"
                if (row.get("Email") or "").strip():
                    self._add("email", row["Email"], cs)
                for form in _phone_forms((row.get("Phone") or "").strip()):
                    self._add("phone", form, cs)
                g = (row.get("HamQTH_Grid") or "").strip()
                if len(g) >= 6:
                    self._add("grid", g.upper(), cs)
                axes = []
                for col in ("HamQTH_Lat", "HamQTH_Lon"):
                    v = (row.get(col) or "").strip()
                    if not v:
                        continue
                    try:
                        f = float(v)
                    except ValueError:
                        continue
                    if any(abs(f - p0) < 0.01 for p0 in PLACEHOLDER_COORDS):
                        continue
                    if len(v.split(".")[-1]) >= 4:
                        self._add("coord", v, cs)
                        axes.append(v.lower())
                if len(axes) == 2 and cs != "?":
                    self.coord_pairs.setdefault(cs, (axes[0], axes[1]))

    def _load_qrz(self):
        p = self.root / "qrz_cache.json"
        self.provenance["qrz_cache"] = str(p) if p.exists() else None
        if not p.exists():
            self.missing.append("qrz_cache.json")
            return
        for cs, rec in json.loads(p.read_text()).items():
            for key in ("addr1", "addr2"):
                s = (rec.get(key) or "").strip()
                if len(s) >= 5 and re.search(r"\d", s):
                    self._add("street", s, cs)
            attn = (rec.get("attn") or "").strip()
            if len(attn) >= 6:
                self._add("name", attn, cs)
            g = (rec.get("grid") or "").strip()
            if len(g) >= 6:
                self._add("grid", g.upper(), cs)
            axes = []
            for key in ("lat", "lon"):
                v = rec.get(key)
                if v in (None, ""):
                    continue
                s = str(v)
                if len(s.split(".")[-1]) >= 4:
                    self._add("coord", s, cs)
                    axes.append(s.lower())
            # only a genuinely high-precision pin defines "the member's position";
            # 4-decimal values are the 40.72/-74.06-style coarse placeholders
            if len(axes) == 2 and len(axes[0]) >= 8 and len(axes[1]) >= 8:
                self.coord_pairs.setdefault(cs, (axes[0], axes[1]))

    def _load_hamqth_legacy(self):
        """Retired source.  Opt-in only, for a one-off historical sweep."""
        p = self.root / "hamqth_cache.json"
        self.provenance["hamqth_legacy"] = str(p) if p.exists() else None
        if not p.exists():
            return
        data = json.loads(p.read_text())
        for rec in (data.values() if isinstance(data, dict) else data):
            cs = str(rec.get("call") or "?")
            for key in ("street", "addr", "address", "qth"):
                s = str(rec.get(key) or "").strip()
                if len(s) >= 7 and re.search(r"\d", s):
                    self._add("street", s, f"legacy:{cs}")
            n = str(rec.get("name") or "").strip()
            if len(n) >= 6:
                self._add("name", n, f"legacy:{cs}")

    def compile_matchers(self):
        """One matcher over every needle.  Longest needle first so a full address
        wins over a substring of it; class and owner come from a lookup on the match."""
        self.by_value = {}
        for kind, table in self.needles.items():
            for v, who in table.items():
                self.by_value.setdefault(v.lower(), (kind, who))
        vals = sorted(self.by_value, key=len, reverse=True)
        self.rx_all = (re.compile("|".join(re.escape(v) for v in vals), re.I)
                       if vals else None)
        self.matcher = GrepMatcher(vals, fallback=self.rx_all)
        return self

    def counts(self):
        return {k: len(v) for k, v in self.needles.items()}

    def close(self):
        if getattr(self, "matcher", None):
            self.matcher.close()


class GrepMatcher:
    """GNU grep -i -o -F over the needle file: ~200 MB/s against 2,000 needles.

    The needle file is 0600 in the temp dir and unlinked on close.  Values are
    never echoed to stdout by this module.
    """

    def __init__(self, needles, fallback=None):
        self.fallback = fallback
        self.path = None
        self.grep = shutil.which("grep")
        vals = [n for n in needles if n and not any(c in n for c in "\n\r\0")]
        if self.grep and vals:
            fd, self.path = tempfile.mkstemp(prefix="pgneedles-", text=True)
            os.chmod(self.path, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("\n".join(vals) + "\n")

    def match(self, text):
        """Return the set of needles present in `text` (str or raw bytes)."""
        if self.path:
            try:
                r = subprocess.run(
                    [self.grep, "-i", "-o", "-F", "-a", "-f", self.path, "-"],
                    input=text if isinstance(text, bytes)
                    else text.encode("utf-8", "replace"),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                return {ln.decode("utf-8", "replace").strip().lower()
                        for ln in r.stdout.split(b"\n") if ln.strip()}
            except OSError:
                pass
        if self.fallback is None:
            return set()
        return {m.group(0).lower() for m in self.fallback.finditer(text)}

    def close(self):
        if self.path and os.path.exists(self.path):
            os.unlink(self.path)
            self.path = None


class Finding:
    def __init__(self, kind, where, detail, value=""):
        self.kind, self.where, self.detail, self.value = kind, where, detail, value

    def as_dict(self):
        return {"class": self.kind, "where": self.where, "detail": self.detail}

    def __str__(self):
        return f"{self.kind.upper():6s} {self.where}: {self.detail}"


class Guard:
    def __init__(self, csv_path=None, root=ROOT, include_legacy=False):
        self.root = Path(root)
        self.src = Sources(csv_path, self.root, include_legacy).compile_matchers()
        self.findings = []
        self.notes = []
        # Files the guard was asked to scan and could not read.  These are NOT leaks: they
        # are the absence of a check.  Counting them as leaks produced "17 leak(s)" over
        # seventeen proof PNGs a teammate had deleted from the worktree, which sends whoever
        # reads it hunting for member data that is not there.  They are also not a pass.
        # They get their own list, their own report block, and exit code 2.
        self.blocked = []
        self.containers = []
        self.shape_hits = Counter()
        self.fixture_lines = 0
        self.scope = "every tracked file"
        self.pending = []
        self.units_scanned = 0
        self.bytes_scanned = 0
        self.blob_values = 0
        self._emitted = set()
        self._coord_seen = {}
        self._blob_coord = Counter()
        self.unit = "?"
        self._bufs = {}

    BATCH = 8 << 20

    # -------------------------------------------------------------- findings
    def emit(self, kind, where, detail, value=""):
        key = (kind, self.unit, value or detail)
        if key in self._emitted:
            return
        self._emitted.add(key)
        self.findings.append(Finding(kind, where, detail, value or ""))

    def add_text(self, label, text, shapes=True, textual=True):
        """Queue one logical unit - a file, a document part, or one field value.

        Units are matched in ~8 MB batches, so a geopackage with 400,000 field
        values costs a handful of greps instead of 400,000 of them; match offsets are
        mapped back to the field they were found in.  `textual=False` means the bytes
        came from a geometry or pixel payload: whole member values still count there,
        shape rules and the coordinate pair rule do not.
        """
        if not text:
            return
        self.units_scanned += 1
        self.bytes_scanned += len(text)
        buf = self._bufs.setdefault((shapes, textual),
                                    {"labels": [], "texts": [], "size": 0})
        buf["labels"].append(label)
        buf["texts"].append(text)
        buf["size"] += len(text) + 1
        if buf["size"] >= self.BATCH:
            self.flush()

    scan_text = add_text          # spelling used by the other tools

    @staticmethod
    def _locate(blob, needle, low=None, limit=8):
        low = blob.lower() if low is None else low
        out, i = [], low.find(needle)
        while i >= 0 and len(out) < limit:
            out.append(i)
            i = low.find(needle, i + 1)
        return out

    def flush(self):
        """Match every queued unit of one (shapes, textual) class in a single pass."""
        for (shapes, textual), buf in self._bufs.items():
            if not buf["texts"]:
                continue
            starts, parts, pos = [], [], 0
            for label, t in zip(buf["labels"], buf["texts"]):
                starts.append((pos, label))
                parts.append(t)
                pos += len(t) + 1
            blob = "\n".join(parts)
            self._match_needles(blob, starts, textual)
            if shapes and textual:
                self._match_shapes(blob, starts)
            buf["labels"], buf["texts"], buf["size"] = [], [], 0

    @staticmethod
    def _label_at(starts, off):
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid][0] <= off:
                lo = mid
            else:
                hi = mid - 1
        return starts[lo][1], starts[lo][0]

    def _match_needles(self, blob, starts, textual):
        seen = self._coord_seen.setdefault(self.unit, set())
        low = blob.lower()
        for v in self.src.matcher.match(blob):
            kind, who = self.src.by_value[v]
            if kind == "coord":
                if textual:
                    seen.add(v)
                else:
                    self._blob_coord[self.unit] += 1
                continue
            owners = sorted(who)
            if kind == "grid" and len(owners) >= 5:
                self.notes.append(f"GRID {self.unit}: 6-char square shared by "
                                  f"{len(owners)} members (locates no individual)")
                continue
            more = f" and {len(owners) - 3} more" if len(owners) > 3 else ""
            detail = f"member value present ({kind} of {', '.join(owners[:3])}{more})"
            hits = self._locate(blob, v, low) if textual else []
            if hits:
                for off in hits:
                    label, _ = self._label_at(starts, off)
                    self.emit(kind, label, detail, v)
            else:
                self.emit(kind, self.unit if textual else f"{self.unit} (binary payload)",
                          detail, v)

    def _match_shapes(self, blob, starts):
        """Shape rules on a textual unit: e-mail syntax, phone syntax, credentials."""
        for m in EMAIL_RE.finditer(blob):
            e = m.group(0)
            local = e.split("@")[0].lower()
            if email_placeholder(e):
                self.shape_hits["email-placeholder-ignored"] += 1
                continue
            if e.lower() in self.src.by_value:
                continue                     # already reported as a roster value
            label, begin = self._label_at(starts, m.start())
            ln = blob.count("\n", begin, m.start()) + 1
            self.emit("email", f"{label}:{ln}",
                      f"address shape, local part not a known placeholder "
                      f"({len(local)} chars, not printed)", e.lower())
        for m in PHONE_RE.finditer(blob):
            label, _ = self._label_at(starts, m.start())
            self.emit("phone", label,
                      f"US phone-shaped string {m.group(0)[:2]}****"
                      f"{m.group(0)[-2:]}", m.group(0))
        body = blob.encode("utf-8", "replace")
        for rx, what in CRED_RES:
            for m in rx.finditer(body):
                whole = m.group(0).decode("latin-1")
                val = (m.group(1) if m.groups() else m.group(0)).decode("latin-1")
                verdict = credential_verdict(val)
                if verdict == "fake":
                    self.shape_hits["credential-placeholder-ignored"] += 1
                    continue
                if verdict == "weak":
                    self.shape_hits["credential-too-short-to-call-a-secret"] += 1
                    continue
                where, _ = self._label_at(starts, m.start())
                self.emit("cred", where,
                          f"{what}: key/value shaped like a live secret "
                          f"({len(val)} chars, {len(whole)} chars matched, not printed)",
                          val.lower())
    @staticmethod
    def quoted_values(blob):
        """Attribute values and names from a GeoJSON dump, as text.

        GeoJSON prints geometry as bare numbers, and a vertex that happens to
        match a member's latitude is not a published position.  So the pair rule
        and the shape rules are applied to quoted values, extracted with grep at
        C speed instead of a Python regex over 300 MB.
        """
        r = subprocess.run(["grep", "-o", "-E", '"[^"]{3,}"', "-"],
                           input=blob.encode("utf-8", "replace"),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return r.stdout.decode("utf-8", "replace")

    def ogrinfo_flags(self, path):
        """GDAL renamed the all-layers switch and 3.8 needs -features for the bodies,
        so probe on a 200 KB head instead of assuming `-json -alayer` works."""
        for flags in (["-al", "-features"], ["-alayer"], ["-al"], []):
            try:
                proc = subprocess.Popen(["ogrinfo", "-ro", "-json", *flags, str(path)],
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        text=True)
                head = proc.stdout.read(200_000)
                proc.kill()
                proc.wait()
            except OSError:
                return None
            if '"type":"Feature"' in head or '"type": "Feature"' in head:
                return flags
        return None

    def close_unit(self, rel):
        """Flush the queue, then apply the pair rule: both axes of one member, as
        values, inside one tracked file."""
        self.flush()
        seen = self._coord_seen.get(rel, set())
        paired = [cs for cs, (a, b) in self.src.coord_pairs.items() if a in seen and b in seen]
        for cs in paired:
            self.findings.append(Finding(
                "coord", rel,
                f"TRUE unfuzzed position of {cs} (both axes) published in a tracked file"))
        single = {s for s in seen
                  if not any(a == s or b == s for cs, (a, b) in self.src.coord_pairs.items()
                             if a in seen and b in seen)}
        if single:
            # the digits are deliberately not printed: this report is itself a tracked
            # file, and quoting member coordinates to prove you did not leak them is the
            # mistake this round already made once
            self.notes.append(f"COORD {rel}: {len(single)} single-axis true value(s), "
                              f"no member's full position in this file (digits withheld)")
        if self._blob_coord.get(rel):
            self.notes.append(f"COORD {rel}: {self._blob_coord[rel]} true-coordinate "
                              f"digit string(s) inside raw binary payloads - coincidental "
                              f"byte sequences in geometry/pixels, not published values")

    # ------------------------------------------------------------ containers
    def scan_sqlite(self, where, path_or_bytes):
        """Every text value of every table.  BLOBs are searched for member values
        only (no shapes, no coordinate pair rule) and large ones are skipped."""
        tmp_path, con = None, None
        try:
            if isinstance(path_or_bytes, (bytes, bytearray)):
                tf = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
                tf.write(path_or_bytes)
                tf.close()
                tmp_path = tf.name
                target = tmp_path
            else:
                target = str(path_or_bytes)
            con = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        except sqlite3.Error as e:
            self.notes.append(f"{where}: SQLite could not be opened ({e}); NOT scanned")
            self.blocked.append(f"{where}: embedded database could not be opened ({e})")
            if tmp_path:
                os.unlink(tmp_path)
            return 0, 0, 0, 0
        ntab = nrows = nval = nblob = 0
        try:
            cur = con.cursor()
            tables = [r[0] for r in cur.execute(
                "select name from sqlite_master where type='table' "
                "and name not like 'sqlite_%'").fetchall()]
            for name in tables:
                ntab += 1
                try:
                    cols = [d[1] for d in cur.execute(f'pragma table_info("{name}")')]
                except sqlite3.Error:
                    continue
                self.scan_text(f"{name}.columns", " ".join(cols))
                try:
                    for row in cur.execute(f'select * from "{name}"'):
                        nrows += 1
                        for col, v in zip(cols, row):
                            if isinstance(v, (bytes, bytearray)):
                                nblob += 1
                                if len(v) <= 4096:
                                    self.scan_text(f"{name}.{col}",
                                                   v.decode("latin-1", "replace"),
                                                   shapes=False, textual=False)
                                continue
                            if isinstance(v, str) and len(v) >= 3:
                                nval += 1
                                self.scan_text(f"{name}.{col}", v)
                except sqlite3.Error:
                    continue
        finally:
            if con:
                con.close()
            if tmp_path:
                os.unlink(tmp_path)
        return ntab, nrows, nval, nblob

    def scan_png(self, where, raw):
        """tEXt / iTXt / zTXt chunks and XMP.  Decoded, not `strings`."""
        import zlib
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            self.notes.append(f"{where}: not a PNG by magic; not scanned")
            return {"error": "bad magic"}
        i, chunks, texts = 8, Counter(), []
        while i + 8 <= len(raw):
            ln, typ = struct.unpack(">I4s", raw[i:i + 8])
            body = raw[i + 8:i + 8 + ln]
            chunks[typ.decode("latin-1", "replace")] += 1
            try:
                if typ == b"tEXt":
                    k, _, v = body.partition(b"\0")
                    texts.append((k.decode("latin-1"), v.decode("latin-1", "replace")))
                elif typ == b"zTXt":
                    k, rest = body.split(b"\0", 1)
                    texts.append((k.decode("latin-1"),
                                  zlib.decompress(rest[1:]).decode("utf-8", "replace")))
                elif typ == b"iTXt":
                    parts = body.split(b"\0", 4)
                    k, comp, rest = parts[0], parts[1], parts[4]
                    if comp == b"\x01":
                        rest = zlib.decompress(rest)
                    texts.append((k.decode("latin-1"), rest.decode("utf-8", "replace")))
            except Exception as e:
                self.notes.append(f"{where}: chunk {typ} undecodable ({e})")
            i += 12 + ln
        for kw, txt in texts:
            self.scan_text(f"{where}!{kw}", txt)
        has_xmp = any(b"xmp" in c.lower().encode() or b"xpacket" in t.lower().encode()
                      for c in chunks for _k, t in texts) or b"<x:xmpmeta" in raw
        return {"chunks": dict(chunks), "text_chunks": len(texts),
                "text_bytes": sum(len(t) for _k, t in texts), "xmp": bool(has_xmp)}

    def scan_gpkg(self, where, path):
        """`ogrinfo -json` over every feature of every layer, plus a direct SQLite pass."""
        stats = {}
        info = subprocess.run(["ogrinfo", "-ro", "-so", "-al", str(path)],
                              capture_output=True, text=True)
        stats["layers"] = re.findall(r"^Layer name: (\S+)", info.stdout, re.M)
        stats["feature_count"] = [int(n) for n in
                                  re.findall(r"Feature Count: (\d+)", info.stdout)]
        flags = self.ogrinfo_flags(path)
        stats["ogrinfo_flags"] = " ".join(flags) if flags is not None else "ogrinfo MISSING"
        if flags is None:
            self.notes.append(f"{where}: ogrinfo could not dump feature bodies - "
                              f"attributes NOT covered by ogrinfo (SQLite pass still ran)")
            self.findings.append(Finding(
                "guard", where,
                "ogrinfo returned no feature data, so the attribute tables of this "
                "geopackage cannot be certified clean"))
        else:
            proc = subprocess.Popen(["ogrinfo", "-ro", "-json", *flags, str(path)],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, bufsize=1 << 20)
            total = qtotal = features = 0
            carry = ""
            buf, size = [], 0
            assert proc.stdout is not None
            for line in proc.stdout:      # streamed: the 51 MB gpkg dumps ~300 MB of JSON
                features += line.count('"type":"Feature"') + line.count('"type": "Feature"')
                buf.append(line)
                size += len(line)
                if size < 4_000_000:
                    continue
                chunk = carry + "".join(buf)
                carry = chunk[-256:]      # never split a needle across blocks
                buf, size = [], 0
                total += len(chunk)
                self.scan_text(f"{where}!ogrinfo", chunk, shapes=False, textual=False)
                quoted = self.quoted_values(chunk)
                qtotal += len(quoted)
                self.scan_text(f"{where}!ogrinfo#attributes", quoted,
                               shapes=True, textual=True)
            if buf or carry:
                chunk = carry + "".join(buf)
                total += len(chunk)
                self.scan_text(f"{where}!ogrinfo", chunk, shapes=False, textual=False)
                quoted = self.quoted_values(chunk)
                qtotal += len(quoted)
                self.scan_text(f"{where}!ogrinfo#attributes", quoted,
                               shapes=True, textual=True)
            proc.wait()
            stats["ogrinfo_features"] = features
            stats["ogrinfo_json_bytes"] = total
            stats["ogrinfo_value_chars"] = qtotal
        ntab, nrows, nval, nblob = self.scan_sqlite(f"{where}!sqlite", path)
        stats.update(sqlite_tables=ntab, sqlite_rows=nrows, sqlite_text_values=nval,
                     sqlite_blobs=nblob)
        return stats

    def scan_qgz(self, where, raw):
        """Unzip and scan the .qgs XML and any embedded database."""
        parts = []
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for item in zf.infolist():
                if item.is_dir():
                    continue
                data = zf.read(item.filename)
                name = item.filename
                if name.lower().endswith((".db", ".sqlite", ".sqlite3")):
                    ntab, nrows, nval, nblob = self.scan_sqlite(f"{where}!{name}", data)
                    parts.append(f"{name}[sqlite {ntab}t/{nrows}r/{nval}v/{nblob}blob]")
                else:
                    txt = data.decode("utf-8", "replace")
                    self.scan_text(f"{where}!{name}", txt)
                    parts.append(f"{name}[text {len(txt):,}c]")
        return {"parts": parts}

    # ---------------------------------------------------------------- PDF
    #
    # A PDF is three separate things to search, and a guard that only does one of them
    # has only done one of them:
    #
    #   text layer   `pdftotext -enc UTF-8`.  Doing this by hand is the wrong tool: page
    #                content is operators (`(Sm) Tj (i) Tj (th) Tj`), and a needle split
    #                across two show-operators is invisible to a byte scan.  pdftotext
    #                reassembles it the way the reader sees it.
    #   metadata     `/Info` strings and the XMP packet.  Ghostscript and Qt both write
    #                the project title and the creator here, and `/Info` may live inside a
    #                compressed object stream, so the byte scan runs over inflated
    #                streams too, not only over the file body.
    #   raw bytes    the last net, member values only, exactly as the PNG path does it.
    #
    # What this cannot do, stated in the output rather than hidden: a page whose text was
    # drawn as bézier curves has no text layer (`QgsLayoutExporter.PdfExportSettings
    # .textRenderFormat` defaults to curves, so this project's own print file is one).  Such a
    # page is still legible, so it is rasterised and read with tesseract - but that reads
    # *characters*.  A member value rendered as a picture, in a font tesseract cannot resolve,
    # or finer than the 200 dpi raster, is still not found, and the note says which files
    # were read this way.
    PDF_INFO_KEYS = ("Title", "Author", "Creator", "Producer", "CreationDate", "ModDate",
                     "Keywords", "Subject", "Language", "Owner")
    STREAM_BUDGET = 96 << 20          # inflate at most this much before saying so
    STREAM_MAX = 20000
    # Measured on the 5-page print sheet: at 150 dpi `--psm 4` returned 43 characters of a
    # township-labelled page, 200 dpi with `--psm 11` (sparse text, no layout assumption)
    # returned 1184 of the same page.  Map labels are sparse and rotated, which is what
    # psm 11 is for.  Cost: ~2.1 s to rasterise a letter page at 200 dpi, ~1.7 s to read it.
    OCR_DPI = 200
    OCR_PSM = "11"
    OCR_MAX_PAGES = 12
    # What the pixel leg can and cannot see, measured 2026-11-28 by tools/ocr_floor_measure.py
    # (a curve-drawn page per condition, matched through this same scan_text path, planted with
    # fictional values).  Clean horizontal text is read down to 4 pt at 200 dpi - 11 px tall -
    # and missed at 3 pt.  Size is therefore not the limit.  Rotation is:
    #
    #   glyph angle   0 deg   5 deg   10 deg   15 deg   30 deg   45 deg   90 deg   180 deg
    #   street read   yes     yes     no       no       no       no       no       no
    #
    # That is at 9 pt, the size the print sheet's callouts use, and raising the raster to 300
    # or 400 dpi buys nothing back (45 deg: still unreadable, 42-49 characters of noise).  The
    # page can be deskewed - rotating the raster by the negative of the label angle restores
    # detection exactly - so `OCR_ANGLES` exists for the deep sweep before a print run; one
    # tesseract pass per angle, measured ~0.55 s per page per angle at 200 dpi.  The default
    # stays horizontal-only because a rotated mark on this atlas is a road or township label,
    # and the shipping print path draws no member name at all (the label expression is
    # checked by tools/qa_map.py check 18).  Changing OCR_ANGLES changes what the run is
    # entitled to claim, so the note text is derived from it, not written by hand.
    OCR_ANGLES = (0,)
    OCR_FLOOR_PT = 4               # horizontal type, 200 dpi; smaller is not certified
    OCR_MAX_ANGLE_DEG = 5          # beyond this the default pass is blind at callout sizes

    @staticmethod
    def pdf_decode_string(body):
        """A PDF string object body (bytes between the parens or angle brackets) to text."""
        if body[:2] == b"\xfe\xff":
            return body[2:].decode("utf-16-be", "replace")
        out = bytearray()
        i = 0
        esc = {0x6e: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}
        while i < len(body):
            c = body[i]
            if c == 0x5c and i + 1 < len(body):
                n = body[i + 1]
                if n in esc:
                    out.append(esc[n])
                    i += 2
                    continue
                if 0x30 <= n <= 0x37:                 # \ddd octal
                    d, j = b"", i + 1
                    while j < len(body) and len(d) < 3 and 0x30 <= body[j] <= 0x37:
                        d += bytes(body[j:j + 1])
                        j += 1
                    out.append(int(d, 8) & 0xFF)
                    i = j
                    continue
                if n in (0x0a, 0x0d):                 # line continuation
                    i += 2
                    if n == 0x0d and body[i:i + 1] == b"\n":
                        i += 1
                    continue
                out.append(n)
                i += 2
                continue
            out.append(c)
            i += 1
        return out.decode("latin-1", "replace")

    def pdf_info_strings(self, blob):
        """`/Key (value)` and `/Key <hex>` for the document-information keys in `blob`."""
        found = []
        keys = "|".join(self.PDF_INFO_KEYS)
        lit = re.compile(("/(?:%s)\\s*\\((?:[^()\\\\]|\\\\.)*\\)" % keys).encode())
        for m in lit.finditer(blob):
            body = m.group(0)
            found.append(self.pdf_decode_string(body[body.index(b"(") + 1:
                                                   body.rindex(b")")]))
        for m in re.finditer(("/(?:%s)\\s*<[0-9A-Fa-f\\s>]+>" % keys).encode(), blob):
            hx = re.sub(rb"\s", b"", m.group(0)[m.group(0).index(b"<") + 1:
                                              m.group(0).rindex(b">")])
            if len(hx) % 2:
                hx += b"0"
            try:
                found.append(self.pdf_decode_string(bytes.fromhex(hx.decode("ascii"))))
            except ValueError:
                pass
        return [s for s in found if s.strip()]

    def pdf_content_strings(self, stream):
        """Text a content stream draws: standalone `(...) Tj` and `(a)(b) Tj`, and the
        strings inside `TJ` kerning arrays, concatenated the way they are typeset."""
        out = []
        lit = rb"\(((?:[^()\\]|\\.)*)\)"
        for m in re.finditer(rb"\[([^\[\]]*)\]\s*TJ", stream, re.S):
            parts = [self.pdf_decode_string(x) for x in re.findall(lit, m.group(1), re.S)]
            if parts:
                out.append("".join(parts))
        for m in re.finditer(lit + rb"\s*Tj", stream, re.S):
            out.append(self.pdf_decode_string(m.group(1)))
        return out

    def pdf_streams(self, raw):
        """Yield (label, bytes) for every stream body, inflated when it is FlateDecode."""
        n = total = 0
        noted = False
        for m in re.finditer(rb"stream\r?\n", raw):
            if n >= self.STREAM_MAX or total >= self.STREAM_BUDGET:
                if not noted:
                    self.notes.append(
                        f"pdf stream budget reached after {n} stream(s), others not read - "
                        f"values still searched in the raw bytes")
                    noted = True
                continue
            end = raw.find(b"endstream", m.end())
            if end < 0:
                continue
            body = raw[m.end():end]
            n += 1
            total += len(body)
            try:
                yield n, zlib.decompress(body)
            except Exception:
                yield n, body

    def pdf_page_text(self, path):
        """Read the rendered pages with tesseract, for a PDF whose text layer is gone.

        A page drawn as curves is still perfectly legible to a person, and the guard has
        to read what a person reads: this is the only pass that can say whether the sheet
        going to the printer shows a phone number.  Matched as text with the needle classes
        and no shape rules - a scale bar, a graticule and a misread `0` are a stream of
        digit-shaped noise, and a gate that cries wolf on every map gets routed around.
        """
        if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
            return "", 0, "pdftoppm or tesseract not installed"
        try:
            with tempfile.TemporaryDirectory(prefix="pg-ocr-") as td:
                r = subprocess.run(["pdftoppm", "-f", "1", "-l", str(self.OCR_MAX_PAGES),
                                    "-r", str(self.OCR_DPI), "-png", str(path),
                                    os.path.join(td, "page")],
                                   capture_output=True, timeout=900)
                if r.returncode != 0:
                    return "", 0, f"pdftoppm exit {r.returncode}"
                out, pages = [], 0
                angles = tuple(self.OCR_ANGLES) or (0,)
                for png in sorted(Path(td).glob("page*.png")):
                    for i, ang in enumerate(angles):
                        src = png
                        if ang:
                            # deskew: tesseract reads a page rotated by -ang after the raster
                            # is turned back.  One pass per angle, no confidence machinery.
                            try:
                                from PIL import Image
                            except ImportError:
                                break
                            turned = Path(td) / ("turn%d.png" % i)
                            Image.open(png).rotate(ang, expand=True,
                                                   fillcolor=(255, 255, 255)).save(turned)
                            src = turned
                        t = subprocess.run(["tesseract", str(src), "stdout", "--psm",
                                            self.OCR_PSM],
                                           capture_output=True, text=True, errors="replace",
                                           timeout=900)
                        if t.returncode != 0:
                            return "\n".join(out), pages, f"tesseract exit {t.returncode}"
                        out.append(t.stdout)
                    pages += 1
                return "\n".join(out), pages, ""
        except Exception as exc:                       # never lose the other passes
            return "", 0, f"page read failed ({type(exc).__name__})"

    def scan_pdf(self, where, path, raw):
        """Text layer, metadata, raw bytes.  See the block comment above the helpers."""
        stats = {}
        if not raw.startswith(b"%PDF-"):
            self.notes.append(f"{where}: not a PDF by magic; not scanned")
            self.findings.append(Finding(
                "guard", where, "container could not be opened, so it cannot be "
                "certified clean: not a PDF (no %PDF- header)"))
            return {"kind": "pdf/unreadable", "error": "bad magic"}

        # 1. text layer, via the tool that understands content streams
        text, err = "", ""
        if shutil.which("pdftotext"):
            r = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                               capture_output=True, text=True, errors="replace",
                               timeout=900)
            text, err = r.stdout, (r.stderr or "").strip()
            if r.returncode != 0:
                self.findings.append(Finding(
                    "guard", where, f"container could not be opened, so it cannot be "
                    f"certified clean: pdftotext exit {r.returncode} ({err[:120]})"))
                stats["text_layer"] = "unreadable"
            else:
                stats["text_layer"] = "present" if text.strip() else \
                    "absent (text drawn as curves), pixel content not searched"
        else:
            err = "pdftotext not installed"
            self.findings.append(Finding(
                "guard", where, "container could not be opened, so it cannot be "
                "certified clean: pdftotext is not installed, the PDF text layer cannot "
                "be read"))
            stats["text_layer"] = "no tool"
        if text.strip():
            self.scan_text(f"{where}!pdftotext", text)
        stats["text_chars"] = len(text)

        # 1b. no text layer, but a reader can still read the page: rasterise it and read
        #     the glyphs.  Only reached for curve-drawn pages; a PDF with a text layer has
        #     already been read the cheap and exact way.
        if not text.strip() and stats.get("text_layer") == \
                "absent (text drawn as curves), pixel content not searched":
            ocr, npages, oerr = self.pdf_page_text(path)
            stats["ocr_pages"] = npages
            stats["ocr_chars"] = len(ocr.strip())
            if npages >= self.OCR_MAX_PAGES and shutil.which("pdfinfo"):
                # the cap was hit, so say which pages nobody read
                pi = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True,
                                    errors="replace", timeout=300)
                m = re.search(r"^Pages:\s+(\d+)", pi.stdout, re.M)
                if m and int(m.group(1)) > npages:
                    self.notes.append(
                        f"{where}: pages {npages + 1}-{m.group(1)} were not read; the page "
                        f"cap is {self.OCR_MAX_PAGES}. Nothing on those pages is certified.")
            if npages:
                self.scan_text(f"{where}!ocr", ocr, shapes=False)
                angles = tuple(self.OCR_ANGLES) or (0,)
                how = ("read flat" if angles == (0,)
                       else "deskewed to " + "/".join(str(a) for a in angles) + " deg")
                stats["text_layer"] += "; page images read with tesseract" \
                                      f" (member values, no shape rules, {how})"
                self.notes.append(
                    f"{where}: text layer absent (text drawn as curves) - {npages} page "
                    f"image(s) were read with tesseract for member values instead, plus "
                    f"metadata and raw bytes. Shape rules are off on read text, and a "
                    f"rendered mark that is not text at all is still not searched. "
                    f"Measured floor of that read ({how}, {self.OCR_DPI} dpi): horizontal "
                    f"type down to {self.OCR_FLOOR_PT} pt, and nothing set at an angle "
                    f"steeper than about {self.OCR_MAX_ANGLE_DEG} deg - a map label drawn "
                    f"along a road or a parcel line is NOT certified. "
                    f"This is NOT a clean bill of health for what the page shows.")
            else:
                self.notes.append(
                    f"{where}: text layer absent (text drawn as curves), pixel content not "
                    f"searched ({oerr or 'no pages read'}) - metadata and raw bytes were. "
                    f"This is NOT a clean bill of health for what the page shows.")

        # 2. metadata: /Info (body and inside compressed object streams) + XMP packet
        infos = self.pdf_info_strings(raw)
        xmp = b"<x:xmpmeta" in raw
        nstream = 0
        for _i, body in self.pdf_streams(raw):
            nstream += 1
            infos += self.pdf_info_strings(body)
            if xmp and b"<x:xmpmeta" in body:
                infos += [t.decode("utf-8", "replace")
                          for t in re.findall(rb"<x:xmpmeta.*?</x:xmpmeta>", body, re.S)]
        if xmp:
            for pkt in re.findall(rb"<x:xmpmeta.*?</x:xmpmeta>", raw, re.S):
                self.scan_text(f"{where}!xmp", pkt.decode("utf-8", "replace"))
        # pdfinfo reads the document catalogue properly, including an /Info that lives in
        # an object stream our regex found only after inflating; use it when present.
        if shutil.which("pdfinfo"):
            pi = subprocess.run(["pdfinfo", "-enc", "UTF-8", str(path)],
                                capture_output=True, text=True, errors="replace",
                                timeout=300)
            for line in pi.stdout.splitlines():
                k, _, v = line.partition(":")
                if k.strip() in self.PDF_INFO_KEYS and v.strip():
                    infos.append(v.strip())
                if k.strip() == "Pages":
                    stats["pages"] = v.strip()
                if k.strip() == "Encrypted" and "no" not in v.lower():
                    self.findings.append(Finding(
                        "guard", where, "container could not be opened, so it cannot be "
                        f"certified clean: PDF reports encrypted ({v.strip()[:60]})"))
                    stats["encrypted"] = True
        seen = set()
        for s in infos:
            if s not in seen:
                seen.add(s)
                self.scan_text(f"{where}!info", s)
        stats["info_strings"] = len(seen)
        stats["xmp"] = bool(xmp)
        stats["streams"] = nstream

        # 3. text drawn inside content streams, in case pdftotext was not available or
        #    the page carries text pdftotext drops (annotations, OCG-off layers)
        drawn = []
        for _i, body in self.pdf_streams(raw):
            drawn += self.pdf_content_strings(body)
        if drawn:
            self.scan_text(f"{where}!content-strings", "\n".join(drawn))
        stats["content_strings"] = len(drawn)

        # 4. last net: raw bytes, member values only, as every other binary path does
        self.scan_text(where, raw.decode("latin-1", "replace"), shapes=False, textual=False)
        return stats

    def scan_staged_path(self, rel):
        """Bytes of a path as it sits in the index, not as it sits on disk.

        A commit records the index.  Checking the working copy instead would let a
        partially staged file through, which is the difference between a gate and a
        suggestion.
        """
        r = subprocess.run(["git", "-C", str(self.root), "show", f":{rel}"],
                           capture_output=True)
        if r.returncode != 0:
            self.notes.append(f"{rel}: staged blob unreadable ({r.stderr.decode()[:60]})")
            self.blocked.append(f"{rel}: its staged blob could not be read from the index")
            return None
        return r.stdout

    def scan_file(self, rel, raw=None, pending=False):
        p = self.root / rel
        if raw is None:
            try:
                raw = p.read_bytes()
            except OSError as e:
                self.notes.append(f"{rel}: unreadable ({e})")
                self.blocked.append(f"{rel}: could not be read ({e})")
                return
        low = rel.lower()
        # '[untracked]' is part of the finding, not decoration: the fix for a leak in a
        # file that is not committed yet is to fix the file, not to hunt a commit.
        self.unit = rel + " [untracked, not yet committed]" if pending else rel
        entry = {"file": rel, "bytes": len(raw)}
        try:
            if low.endswith(".png"):
                entry.update(kind="png/metadata", **self.scan_png(rel, raw))
            elif low.endswith(".pdf"):
                # pdftotext/pdfinfo need a real path; a staged blob only exists in the index
                target, tmp = p, None
                if raw is not None:
                    tf = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
                    tf.write(raw)
                    tf.close()
                    target, tmp = Path(tf.name), tf.name
                try:
                    res = self.scan_pdf(rel, target, raw)
                    entry.update(kind=res.pop("kind", "pdf"), **res)
                finally:
                    if tmp:
                        os.unlink(tmp)
            elif low.endswith(".qgz") or low.endswith(".zip"):
                entry.update(kind="zip/qgz", **self.scan_qgz(rel, raw))
            elif low.endswith((".gpkg", ".sqlite", ".sqlite3")):
                target = p
                if raw is not None:      # staged blob: ogrinfo needs a real file
                    tf = tempfile.NamedTemporaryFile(suffix=Path(rel).suffix, delete=False)
                    tf.write(raw)
                    tf.close()
                    target = Path(tf.name)
                try:
                    entry.update(kind="gpkg", **self.scan_gpkg(rel, target))
                finally:
                    if raw is not None:
                        os.unlink(target)
            elif low.endswith(".db"):
                ntab, nrows, nval, nblob = self.scan_sqlite(f"{rel}!sqlite", raw)
                entry.update(kind="sqlite", sqlite_tables=ntab, sqlite_rows=nrows,
                             sqlite_text_values=nval, sqlite_blobs=nblob)
            elif b"\0" in raw[:8192]:
                entry.update(kind="binary/raw", note="member values only, no shapes")
                self.scan_text(rel, raw.decode("latin-1", "replace"),
                               shapes=False, textual=False)
            else:
                txt = raw.decode("utf-8", errors="replace")
                entry.update(kind="text", chars=len(txt))
                if rel in FIXTURE_PATHS and FIXTURE_MARKER in txt:
                    # blank the marked lines rather than delete them, so the reported
                    # line numbers still point at the right place
                    masked = "".join("\n" if FIXTURE_MARKER in ln else ln
                                     for ln in txt.splitlines(keepends=True))
                    self.fixture_lines += sum(
                        1 for ln in txt.splitlines() if FIXTURE_MARKER in ln)
                    self.add_text(rel, txt, shapes=False)     # values: every line
                    self.add_text(rel, masked, shapes=True)   # shapes: unmarked only
                else:
                    self.scan_text(rel, txt)
        except Exception as e:
            note = (f"{rel}: could not be opened ({type(e).__name__}: {e}) - "
                    f"NOT scanned")
            self.notes.append(note)
            self.findings.append(Finding(
                "guard", rel, "container could not be opened, so it cannot be "
                f"certified clean: {type(e).__name__}: {e}"))
            entry.update(kind="error", note=str(e))
        self.close_unit(rel)
        self.containers.append(entry)

    # ------------------------------------------------------------------ run
    def run(self, staged=False):
        files = []
        if staged:
            r = subprocess.run(["git", "-C", str(self.root), "diff", "--cached",
                                "--name-only", "--diff-filter=ACMR"],
                               capture_output=True, text=True)
            if r.returncode != 0:
                self.src.missing.append("git diff --cached failed")
            files = r.stdout.split()
            self.scope = (f"the {len(files)} path(s) in the index ({len(files)}) - "
                          f"staged blobs, not the working copy")
            for rel in files:
                raw = self.scan_staged_path(rel)
                if raw is not None:
                    self.scan_file(rel, raw)
        else:
            r = subprocess.run(["git", "-C", str(self.root), "ls-files", "--cached",
                                "--others", "--exclude-standard"],
                               capture_output=True, text=True)
            if r.returncode != 0:
                self.src.missing.append("git ls-files failed")
            else:
                tracked = set(subprocess.run(["git", "-C", str(self.root), "ls-files"],
                                             capture_output=True, text=True).stdout.split())
                files = sorted(set(r.stdout.split()))
                self.pending = [f for f in files if f not in tracked]
                self.scope = (f"{len(tracked)} tracked file(s) + {len(self.pending)} "
                              f"untracked, non-ignored file(s) - the set `git add -A` "
                              f"would publish; git-ignored private sources are out")
                for rel in files:
                    self.scan_file(rel, pending=rel not in tracked)
        fails = list(self.findings)
        if self.src.missing:
            fails = [Finding("guard", "GUARD",
                             f"VALUE SOURCE MISSING: {m} - the guard cannot certify "
                             f"anything without it (exit 2, never a silent pass)")
                     for m in self.src.missing] + fails
        return fails, self.notes, files

    def stats(self, files):
        cont = [c for c in self.containers if c.get("kind") != "text"]
        return {
            "tracked_files": len(files),
            "text_files": len(files) - len(cont),
            "container_count": len(cont),
            "units_scanned": self.units_scanned,
            "chars_scanned": self.bytes_scanned,
            "needles": self.src.counts(),
            "value_sources": {k: (Path(v).name if v else "MISSING")
                              for k, v in self.src.provenance.items()},
            "placeholders_ignored": self.shape_hits["email-placeholder-ignored"],
            "fixture_lines_exempt": self.fixture_lines,
            "untracked_files": len(self.pending),
            "unparsed_containers": [c["file"] for c in cont
                                    if c.get("kind") in ("binary/raw", "error")
                                    or str(c.get("kind", "")).endswith("unreadable")],
            "ocr_containers": [c["file"] for c in cont if c.get("ocr_pages")],
            "text_less_containers": [c["file"] for c in cont
                                     if str(c.get("text_layer", "")).startswith("absent")],
        }

    def report_lines(self, files, show_containers=False):
        s = self.stats(files)
        out = ["PRIVACY GUARD (canonical, WP-6)"]
        out.append("   value sources ......... " + ", ".join(
            f"{k}={v}" for k, v in s["value_sources"].items()))
        out.append("   needles ............... " + " ".join(
            f"{k}={s['needles'][k]}" for k in
            ("email", "phone", "street", "name", "grid", "coord")))
        out.append(f"   scope ................. {self.scope}")
        out.append(f"   files ................. {s['tracked_files']} "
                   f"({s['text_files']} text, {s['container_count']} containers; "
                   f"{s['untracked_files']} untracked)")
        out.append(f"   scanned ............... {s['units_scanned']:,} logical units, "
                   f"{s['chars_scanned']:,} characters")
        out.append(f"   placeholders ignored .. {s['placeholders_ignored']} addresses "
                   f"(example/CALLSIGN/n0call local parts, .invalid/.test/.example TLDs; "
                   f"no domain allow-lists), "
                   f"{self.shape_hits['credential-placeholder-ignored']} masked/templated "
                   f"credential strings, "
                   f"{self.shape_hits['credential-too-short-to-call-a-secret']} too short "
                   f"to call a secret")
        out.append(f"   fixture exemption ...... {self.fixture_lines} marked line(s) in "
                   f"{', '.join(sorted(FIXTURE_PATHS))} are excluded from credential "
                   f"shape rules only ({FIXTURE_MARKER}); member values are still "
                   f"searched on those lines, and an unmarked secret in that file is "
                   f"still reported")
        out.append(f"   containers opened ..... " + ", ".join(
            f"{c['file']}[{c.get('kind')}]" for c in self.containers
            if c.get("kind") != "text") or "none")
        out.append(f"   not byte-parsed ....... {s['unparsed_containers'] or 'none'}"
                   f"  (member values still searched; see notes)")
        if s["text_less_containers"]:
            read = set(s.get("ocr_containers", []))
            plain = [f for f in s["text_less_containers"] if f not in read]
            if read:
                out.append(f"   no text layer ......... {', '.join(sorted(read))} - text "
                           f"drawn as curves; the page images were rasterised and read with "
                           f"tesseract (member values, no shape rules), plus metadata and "
                           f"raw bytes. A mark that is not text is still not certified.")
            if plain:
                out.append(f"   no text layer ......... {', '.join(plain)} - text drawn as "
                           f"curves; metadata and raw bytes were searched, the pixels were "
                           f"NOT, so nothing drawn in them is certified")
        if show_containers:
            for c in self.containers:
                if c.get("kind") == "text":
                    continue
                bits = "; ".join(f"{k}={c[k]}" for k in c if k not in ("file", "kind", "bytes"))
                out.append(f"      {c['file']}  [{c['kind']}, {c['bytes']:,} B]  {bits}")
        for n in self.notes:
            out.append(f"   note: {n}")
        if self.blocked:
            out.append(f"   CANNOT CERTIFY - {len(self.blocked)} file(s) listed for scanning "
                       f"were not read:")
            for b in sorted(self.blocked)[:15]:
                out.append(f"      {b[:150]}")
            if len(self.blocked) > 15:
                out.append(f"      ... {len(self.blocked) - 15} more")
            out.append("      No verdict is claimed for these. This is not a leak and it is "
                       "not a pass: exit 2 means nothing here is certified clean.")
        for f in sorted(self.findings, key=str):
            out.append(f"   LEAK: {f}")
        verdict = f"{len(self.findings)} leak(s), {len(self.notes)} note(s)"
        if self.blocked:
            verdict += f", {len(self.blocked)} NOT SCANNED - not certified"
        out.append(f"   verdict ............... {verdict}")
        return out


# --------------------------------------------------------------------------
# Negative control: plant real values in every container type, prove they surface
# --------------------------------------------------------------------------
BASH_ONLY = re.compile(r"<<<|\[\[|\bmapping\b|\bmapfile\b|\bdeclare\b|<\(|>\("
                       r"|\$\{[A-Za-z_][A-Za-z0-9_]*\[@\]}")


def hook_problems(root=None):
    """Check the git hooks that enforce this guard, under the shell that will run them.

    A hook is the one piece of this system whose failure mode is a total outage: git hands
    it to whatever the shebang names - here /bin/sh, which is dash - and a bash-only
    construct stops it at parse time, after any output it already printed, so nobody can
    commit and the error looks like a policy refusal.  That happened on 2026-11-26: a
    herestring (`<<<`) went into the listing block and every commit in the repository died
    at line 93.  `bash -n` did not catch it, because bash is not what runs the file.

    So the test uses /bin/sh itself, and additionally looks for the constructs that mean
    the author tested with a different shell than the one in production.
    """
    base = Path(root) if root else ROOT
    d = base / ".githooks"
    out = []
    if not d.is_dir():
        return out
    for h in sorted(d.iterdir()):
        if not h.is_file() or h.name.endswith((".sample", ".example")):
            continue
        try:
            src = h.read_text(errors="replace")
        except OSError as exc:
            out.append(f"{h.name}: unreadable ({exc})")
            continue
        first = src.split("\n", 1)[0]
        bashish = "/bin/bash" in first or "/usr/bin/env bash" in first
        try:
            r = subprocess.run(["/bin/sh", "-n", str(h)], capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            out.append(f"{h.name}: could not run /bin/sh -n ({exc})")
            continue
        if r.returncode != 0 and not bashish:
            msg = r.stderr.decode(errors="replace").strip().splitlines()
            out.append(f"{h.name}: /bin/sh cannot parse it - "
                       + (msg[0] if msg else f"exit {r.returncode}")
                       + ". Commits will die at that line.")
        if not bashish:
            for n, line in enumerate(src.splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                m = BASH_ONLY.search(line)
                if m:
                    out.append(f"{h.name}:{n}: `{m.group(0)}` is bash-only and this hook "
                               f"runs under {first.strip() or '/bin/sh'}")
    return out


def selftest(csv_path=None, root=ROOT, verbose=True):
    src = Sources(csv_path, Path(root)).compile_matchers()
    if src.missing:
        print(f"selftest cannot run, value sources missing: {src.missing}")
        return 2
    email = next(iter(src.needles["email"]))
    phone = next((k for k in src.needles["phone"] if sum(c.isdigit() for c in k) == 10), None)
    street = next(iter(src.needles["street"]))
    name = next(iter(src.needles["name"]), "Some One")
    # no hardcoded fallback grid here: the previous default happened to be a member's
    # real square, which the guard then found in its own source
    grid = next((g for g, w in src.needles["grid"].items() if len(w) == 1), None)
    lat, lon = next(iter(src.coord_pairs.values()))

    tmp = Path(tempfile.mkdtemp(prefix="privguard-selftest-"))
    work = tmp / "repo"
    work.mkdir()
    subprocess.run(["git", "-C", str(work), "init", "-q"], check=True)
    try:
        # 1a. the fixture exemption, and its boundary: it lives on one exact path, it
        #     covers only credential/e-mail *shapes* on a marked line, and a real member
        #     value on that same marked line must still be caught
        (work / "tools").mkdir()
        (work / "tools" / "privacy_guard.py").write_text(
            f'password=hunter2secretvalue  # privacy-guard:fixture\n'   # privacy-guard:fixture
            f'{email}  # privacy-guard:fixture\n')

        # 1b. poisoned plain text
        (work / "POISON.md").write_text(
            f"e {email}\np {phone}\ns {street}\nn {name}"
            f"{('g ' + grid) if grid else ''}\nc {lat}, {lon}\n"
            f"benign: example@example.com CALLSIGN@ARRL.NET someone@example.invalid "
            f"test@localhost\n"
            f"benign docs: password=*** API_KEY=your_key_here token=get_auth(args) "
            f"user=*** agent=q5f57\n")

        # 2. poisoned .qgz: fake .qgs XML (address, true pair, credentials) plus an
        #    embedded styles database holding a street value
        inner = work / "src"
        inner.mkdir()
        (inner / "poison.qgs").write_text(
            '<qgis version="3.40">'
            f'<title>{email}</title>'
            '<option name="password" value="hunter2secretvalue"/>'   # privacy-guard:fixture
            '<providerParam name="uri">dbname=/x user=bob pass=s3cr3tvalue'   # privacy-guard:fixture
            '</providerParam>'
            f'<extent>{lon} {lat} {lon} {lat}</extent>'
            f'<layer name="{street}"><contact>{name}</contact></layer></qgis>')
        sdb = inner / "ZZ_styles.db"
        con = sqlite3.connect(sdb)
        con.execute("create table StyleData (name text, xml text)")
        con.execute("insert into StyleData values (?,?)", ("leak", f"<style>{street}</style>"))
        con.commit()
        con.close()
        with zipfile.ZipFile(work / "poison.qgz", "w") as z:
            z.write(inner / "poison.qgs", "poison.qgs")
            z.write(sdb, "ZZ_styles.db")

        # 3. poisoned .gpkg: a real geopackage, built with ogr2ogr, carrying member
        #    values in an attribute of a real feature (editing an existing gpkg with
        #    sqlite3 hits its SpatiaLite-generated columns, so build one instead)
        gpkg_ok = False
        if shutil.which("ogr2ogr"):
            csvp = work / "poison_attr.csv"
            csvp.write_text(f'name,lat,lon\n"{street} / {email}",{lat},{lon}\n')
            r = subprocess.run(["ogr2ogr", "-f", "GPKG", str(work / "poison.gpkg"),
                                str(csvp), "-nln", "poison_layer",
                                "-oo", "X_POSSIBLE_NAMES=lon",
                                "-oo", "Y_POSSIBLE_NAMES=lat", "-a_srs", "EPSG:4326"],
                               capture_output=True, text=True)
            gpkg_ok = r.returncode == 0 and (work / "poison.gpkg").exists()
            if not gpkg_ok:
                print(f"   note: ogr2ogr could not build the poisoned geopackage: "
                      f"{r.stderr.strip()[:160]}")

        # 4. poisoned .png: tEXt and iTXt metadata chunks
        from PIL import Image, PngImagePlugin
        img = Image.new("RGB", (24, 12), (10, 40, 90))
        meta = PngImagePlugin.PngInfo()
        meta.add_text("Author", email)
        meta.add_itxt("Description", f"plot at {lat}, {lon} near {street}", lang="en")
        img.save(work / "poison.png", pnginfo=meta)

        # 5. .pdf - a failing case, a passing case, and the case where there is nothing
        #    to extract.  Built from a PostScript program with `gs -sDEVICE=pdfwrite`,
        #    because no python PDF library is installed here and the guard should not grow
        #    a dependency on one just to test itself.  Everything planted below is
        #    FICTIONAL, and fictional in a way that is still catchable:
        #      street  registered as a synthetic needle in the matcher.  There is no street
        #              *shape* rule in this guard - a street is private only because a
        #              member is associated with it - so the class is proved on a PDF by
        #              adding a needle that exists in no value source (checked by hand).
        #      phone   the 555-01xx fiction range, assembled at run time so that this file,
        #              which the guard scans, never contains a phone-shaped string.
        #      e-mail  a local part that is not a documentation convention, on a TLD that
        #              does not exist and therefore cannot receive mail.
        #      cred    the same dummy credential the other containers use.
        def build_pdf(name, lines, meta=None, curves=False, angle=0):
            """Write `name` (e.g. 'poison.pdf') from a PostScript program.  The .ps is
            deleted afterwards: it is plaintext carrying the planted values, and leaving it
            next to the PDF would test the text scanner instead of the PDF one."""
            def esc(s):
                out = ""
                for ch in str(s):
                    if ch in "()\\":
                        out += "\\"
                    out += ch
                return out
            prog = ["%!PS", "/Helvetica findfont 9 scalefont setfont",
                    "0.1 0.1 0.1 setrgbcolor"]
            if angle:
                # a map label drawn along a road: the whole block rotated about its start
                prog += ["gsave", "60 700 translate", f"{angle} rotate"]
                y, step = 0, -13
            else:
                y, step = 760, -13
            for ln in lines:
                prog.append(f"0 {y} moveto ({esc(ln)}) show" if angle
                            else f"40 {y} moveto ({esc(ln)}) show")
                y += step
            if angle:
                prog.append("grestore")
            for k, v in (meta or {}).items():
                prog.append(f"[ /{k} ({esc(v)}) /DOCINFO pdfmark")
            prog.append("showpage")
            src_ps = work / (name.rsplit(".", 1)[0] + ".ps")
            src_ps.write_text("\n".join(prog) + "\n")
            cmd = ["gs", "-q", "-dBATCH", "-dNOPAUSE"]
            if curves:
                cmd.append("-dNoOutputFonts")   # glyphs become beziers: no text layer
            cmd += ["-sDEVICE=pdfwrite", "-o", str(work / name), str(src_ps)]
            try:
                r2 = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            finally:
                src_ps.unlink(missing_ok=True)
            if r2.returncode != 0 or not (work / name).read_bytes()[:5] == b"%PDF-":
                print(f"   note: gs could not build {name}: {r2.stderr.strip()[:150]}")
                return False
            return True

        pdf_ok = bool(shutil.which("gs")) and bool(shutil.which("pdftotext"))
        bad_build = []
        PDF_STREET = "12 Elm Bank Ct"
        PDF_MAIL = "selftestprobe@" + "darkwaterlot" + ".qrz"
        PDF_PHONE = "71" + "7-555-01" + "42"
        PDF_CRED_KEY = "pass" + "word"
        PDF_CRED_VAL = "S0meRealPassw0rd"   # privacy-guard:fixture
        planted_pdf = [PDF_STREET, PDF_MAIL, PDF_PHONE, PDF_CRED_VAL]
        if pdf_ok:
            old_matcher = getattr(src, "matcher", None)
            src._add("street", PDF_STREET, "selftest-fictional")
            src.compile_matchers()
            if old_matcher is not None:
                old_matcher.close()
            built = build_pdf(
                "poison.pdf",
                ["SMRA district coverage chart", "", PDF_STREET, PDF_PHONE, PDF_MAIL,
                 f"{PDF_CRED_KEY}={PDF_CRED_VAL}"],
                meta={"Title": "coverage chart", "Author": "chart script"})
            built &= build_pdf(
                "clean.pdf",
                ["SMRA quarterly coverage chart", "", "Eight counties, counts by township",
                 "Drawn from the public membership list"],
                meta={"Title": "SMRA coverage chart", "Author": "SMRA cartography",
                      "Creator": "wp5_print"})
            built &= build_pdf("curves.pdf", [PDF_STREET, PDF_PHONE], curves=True)
            # The rotated case, which is the case a map actually has: same glyph size, same
            # density, 30 deg off horizontal. Measured floor (tools/ocr_floor_measure.py) is
            # that a flat read sees nothing past ~5 deg, so this file is the bound of the
            # pixel leg and the assertion below is what keeps the bound honest.
            built &= build_pdf("slant.pdf", [PDF_STREET], curves=True, angle=30)
            # metadata-only case: the page says nothing, everything is in /Info.  A guard
            # that only reads the text layer is blind here, and this is where a project
            # title or an author address actually hides.
            built &= build_pdf(
                "meta.pdf", ["SMRA quarterly coverage chart", "Counts by township"],
                meta={"Title": PDF_STREET, "Author": PDF_PHONE,
                      "Keywords": PDF_MAIL})
            # XMP case: gs gives no way to emit a packet, so one is grafted onto the bytes
            # of the clean page, before the trailer.  It is not in the page catalogue and no
            # viewer will show it - which is the point: it is still in the file, and a guard
            # that reads the file must report what it holds.
            # meta.pdf: gs also mirrors /Info into an XMP packet, and then a dead metadata
            # pass still looks alive because the XMP branch catches the value.  Blank that
            # packet byte-for-byte (length preserved, so the xref offsets stay valid) and
            # what is left in /Info is reachable only through the /Info pass.
            mp = work / "meta.pdf"
            if mp.exists():
                b0 = mp.read_bytes()
                s, e = b0.find(b"<x:xmpmeta"), b0.find(b"</x:xmpmeta>")
                if 0 <= s < e:
                    e += len(b"</x:xmpmeta>")
                    mp.write_bytes(b0[:s] + bytes(e - s) + b0[e:])
            base = ((work / "clean.pdf").read_bytes()
                    if (work / "clean.pdf").exists() else b"%PDF-1.4\n")
            pkt = (b"<x:xmpmeta xmlns:x='adobe:ns:meta/'>"
                   b"<rdf:RDF xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'>"
                   b"<rdf:Description rdf:about='' xmlns:dc='http://purl.org/dc/elements/1.1/'>"
                   b"<dc:title><rdf:Alt><rdf:li xml:lang='x-default'>" + PDF_STREET.encode()
                   + b"</rdf:li></rdf:Alt></dc:title>"
                   b"<dc:creator><rdf:Seq><rdf:li>" + PDF_PHONE.encode() + b"</rdf:li>"
                   b"</rdf:Seq></dc:creator></rdf:Description></rdf:RDF></x:xmpmeta>")
            tail = base.rfind(b"%%EOF")
            (work / "xmp.pdf").write_bytes(base[:tail] + pkt + b"\n" + base[tail:])
            built &= (work / "xmp.pdf").read_bytes().startswith(b"%PDF-")
            # object-stream case: the strings exist only after a stream is inflated, which
            # is how a modern writer hides /Info from `strings` and from a byte scan.
            payload = (b"<< /Type /Catalog /Title (" + PDF_STREET.encode() + b") /Author ("
                       + PDF_PHONE.encode() + b") >>")
            comp = zlib.compress(payload)
            obj = (b"\n900 0 obj\n<</Filter /FlateDecode /Length " + str(len(comp)).encode()
                   + b">>\nstream\n" + comp + b"\nendstream\n")
            (work / "objstm.pdf").write_bytes(base[:tail] + obj + b"\n" + base[tail:])
            built &= (work / "objstm.pdf").read_bytes().startswith(b"%PDF-")
            # raw-bytes case: a PDF comment, which no text extractor reports, no viewer
            # shows and no metadata reader parses - the kind of line a tool that produced
            # the file earlier leaves behind.  Only the last net sees it.
            (work / "rawbytes.pdf").write_bytes(
                base[:tail] + b"% routing note: plot collected at " + PDF_STREET.encode()
                + b"\n" + base[tail:])
            built &= (work / "rawbytes.pdf").read_bytes().startswith(b"%PDF-")
            if not built and pdf_ok:
                # both tools are installed and the page still did not build: that is a
                # broken control, not a missing dependency, and a silently skipped leg is
                # exactly how a container type stops being covered.
                bad_build.append("the PDF controls could not be built although gs and "
                                 "pdftotext are both installed")
            pdf_ok = bool(built)
        # the read-text leg has its own tools: a PDF with no text layer is rasterised and
        # OCR'd, which is the only way to know what the printed sheet shows.
        ocr_ok = pdf_ok and bool(shutil.which("pdftoppm")) and bool(shutil.which("tesseract"))
        if not pdf_ok and not bad_build:
            print("   note: gs and/or pdftotext absent - the PDF container rules were NOT "
                  "exercised by this run")

        (work / "clean.txt").write_text(
            "SMRA quarterly coverage chart. Counts are by township; the branch "
            "list is the public one. No contact details on this sheet.\n")

        for f in ("POISON.md", "poison.qgz", "poison.png", "clean.txt",
                  "tools/privacy_guard.py") + (("poison.gpkg",) if gpkg_ok else ()) \
                + (("poison.pdf", "clean.pdf", "curves.pdf", "slant.pdf", "meta.pdf", "xmp.pdf",
                    "objstm.pdf", "rawbytes.pdf") if pdf_ok else ()):
            subprocess.run(["git", "-C", str(work), "add", "-f", f], check=True)

        g = Guard(root=work)
        g.src = src                       # borrow the real needles; the temp tree has none
        g.run()

        # The report is itself an artifact that gets pasted into status files, so it
        # must never print a planted value, only a class and a location.
        report = "\n".join(g.report_lines(sorted(str(p.relative_to(work))
                                                 for p in work.rglob("*") if p.is_file())))
        for v in [email, phone, street, name, grid, lat, lon] + planted_pdf:
            if v and v.lower() in report.lower():
                bad.append("the guard's own report printed a planted value")

        caught = {}
        for f in g.findings:
            # "file!part" for a document part, "file (binary payload)" for a raw unit
            unit = f.where.split("!")[0].split(" (binary payload)")[0]
            caught.setdefault(unit, set()).add(f.kind)
        if any(f.kind == "cred" for f in g.findings):
            caught.setdefault("credentials", set()).add("cred")

        expect = {"POISON.md": {"email", "phone", "street", "coord"},
                  "poison.qgz": {"email", "street", "coord", "name"},
                  "poison.png": {"email", "street", "coord"}}
        if grid:
            expect["POISON.md"].add("grid")
        if gpkg_ok:
            expect["poison.gpkg"] = {"email", "street"}
        if pdf_ok:
            # every class the ruleset can express inside a PDF, asserted class by class
            expect["poison.pdf"] = {"street", "phone", "email", "cred"}
            # /Info only: the page itself carries nothing, so a miss here means the
            # metadata pass is dead, not the text pass
            expect["meta.pdf"] = {"street", "phone", "email"}
            expect["xmp.pdf"] = {"street", "phone"}
            expect["objstm.pdf"] = {"street", "phone"}   # reachable only inflated
            expect["rawbytes.pdf"] = {"street"}           # reachable only as raw bytes
            if ocr_ok:
                # the page says the street in glyphs; a reader sees it, so the guard must.
                # The planted phone is only a *shape*, and read text is deliberately
                # searched with shape rules off - see the curves.pdf assertions below.
                expect["curves.pdf"] = {"street"}
            # Nothing is required from the slanted page: it is the file that carries the
            # *bound* of the pixel leg, asserted just below the curves.pdf checks.
            expect["slant.pdf"] = set()
        bad = [f"{u}: MISSED {sorted(kinds - caught.get(u, set()))}" for u, kinds in
               expect.items() if kinds - caught.get(u, set())]
        bad.extend(bad_build)
        if "credentials" not in caught:
            bad.append("qgs provider-URI credentials: MISSED")
        # Shape-rule controls.  A shape rule that has never fired is indistinguishable
        # from a rule that does not exist, and the value needles hide it: every real
        # member telephone is also a needle, so a dead phone rule still reports the
        # members.  Each shape is therefore exercised on something that is NOT a needle,
        # and against inputs it must not match.  Digit strings are assembled at run time
        # so this file does not contain a telephone-shaped number either.
        area, exch, num = "71" + "7", "5" + "55", "01" + "42"
        for form in (f"{area}-{exch}-{num}", f"({area}) {exch}-{num}",
                     f"{area}.{exch}.{num}", f"+1 {area} {exch} {num}"):
            if not PHONE_RE.search(form):
                bad.append(f"phone shape rule did not fire on {form}")
        for nope in ("100.200.3000", "2026-11-26", "1.23.4.5", "version 10.2"):
            if PHONE_RE.search(nope):
                bad.append(f"phone shape rule fired on a non-number: {nope}")
        for addr, reserved in (("nobody@nowhere.test", True),        # privacy-guard:fixture
                               ("alex@host.example.invalid", True),  # privacy-guard:fixture
                               ("alex@example.com", False)):   # privacy-guard:fixture
            m = EMAIL_RE.search(addr)
            if not m:
                bad.append(f"email shape rule did not fire on {addr}")
            elif email_placeholder(m.group(0)) != reserved:
                bad.append(f"email placeholder verdict wrong for {addr}")
        for text, want in (('pwd="g0t0nglGpThIsIsAlIvE"', True),      # privacy-guard:fixture
                           ('password="S0meRealPassw0rd"', True),      # privacy-guard:fixture
                           ('password=***', False),
                           ('API_KEY=your_key_here', False),
                           ('token=get_auth(args)', False),
                           ('Authorization: Bearer xxxxxxxxxxxx', False)):
            verdicts = [credential_verdict((m.group(1) if m.groups() else
                                            m.group(0)).decode("latin-1"))
                        for rx, _ in CRED_RES for m in rx.finditer(text.encode())]
            if ("secret" in verdicts) != want:
                bad.append(f"credential shape rule wrong on {text!r}: "
                           f"expected {'a secret' if want else 'no secret'}, got {verdicts}")

        # the value classifier itself, so tightening it cannot silently blind the guard
        table = {"hqk_9Fb2Kp0Lm7Qx": "secret", "g0t0nglGpThIsIsAlIvE": "secret",   # privacy-guard:fixture
                 "S0meRealPassw0rd": "secret", "sk-abc123DEF456GHI789": "secret",   # privacy-guard:fixture
                 "hunter2secretvalue": "secret",   # privacy-guard:fixture
                 "***": "fake", "xxxxxxxxxxxx": "fake", "......": "fake",
                 "{AGENT_TOKEN}": "fake", "your_api_key_here": "fake",
                 "get_auth(args": "fake", "[WMS]": "fake", "abcdef": "weak"}
        for val, want in table.items():
            got = credential_verdict(val)
            if got != want:
                bad.append(f"credential_verdict({val!r}) = {got}, expected {want}")
        false_pos = [f.value for f in g.findings
                     if f.where.startswith("POISON.md")
                     and ("shape" in f.detail or f.kind == "cred")]
        if false_pos:
            bad.append(f"POISON.md: placeholder e-mails/credentials flagged as leaks: "
                       f"{false_pos[:3]}")

        # the exemption boundary: the marked fixture line hides a synthetic credential
        # and a real member address; only the credential may hide
        fx = [f for f in g.findings if f.where.startswith("tools/privacy_guard.py")
              or f.where.startswith("tools/privacy_guard.py:")]
        if any(f.kind == "cred" for f in fx):
            bad.append("fixture exemption: marked fixture credential still flagged "
                       "(the exemption is not working)")
        if not any(f.kind == "email" for f in fx):
            bad.append("fixture exemption: a real member address on a marked line was "
                       "NOT caught - the exemption is too broad and would hide leaks")

        # Passing controls.  A container type that reports something on clean input is a
        # gate people route around, so every type that can be built cheaply also gets a
        # file with nothing in it, which must come back empty.
        for unit in ["clean.txt"] + (["clean.pdf"] if pdf_ok else []):
            hits = sorted({f.kind for f in g.findings
                           if f.where.split("!")[0].split(" (binary payload)")[0] == unit})
            if hits:
                bad.append(f"{unit}: clean control reported {hits} - the rules are not "
                           f"specific to member data")
        if pdf_ok:
            ent = {c.get("file"): c for c in g.containers}
            pp = ent.get("poison.pdf", {})
            if pp.get("text_layer") != "present" or not pp.get("text_chars"):
                bad.append(f"poison.pdf: text layer not extracted "
                           f"({pp.get('text_layer')}, {pp.get('text_chars')} chars) - the "
                           f"PDF was scanned blind and the detections came from raw bytes")
            cv = ent.get("curves.pdf", {})
            hits = sorted({f.kind for f in g.findings
                           if f.where.split("!")[0].split(" (binary payload)")[0]
                           == "curves.pdf"})
            if ocr_ok:
                if not cv.get("ocr_pages"):
                    bad.append("curves.pdf: no page image was read although pdftoppm and "
                               "tesseract are installed - the read-text leg is dead")
                elif "street" not in hits:
                    bad.append(f"curves.pdf: read text reported {hits} - the page carries "
                               f"the planted value in glyphs and a reader can see it")
                if "phone" in hits:
                    bad.append("curves.pdf: a phone shape came out of read text.  Shape "
                               "rules stay off on OCR output on purpose (scale bars, "
                               "graticules, a misread 0); changing that policy should trip "
                               "this assertion, not pass silently")
            elif hits:
                bad.append(f"curves.pdf: reported {hits} with no read-text pass available - "
                           f"drawn geometry is not text and is not a leak; the honest "
                           f"output is the note, not a finding")
            if not str(cv.get("text_layer", "")).startswith("absent"):
                bad.append("curves.pdf: the missing text layer was not recorded on the "
                           "container entry, so the run reads as a clean sweep")
            if not [n for n in g.notes if "curves.pdf" in n and "text layer absent" in n]:
                bad.append("curves.pdf: no 'text layer absent' note - a page with nothing "
                           "extractable was passed in silence")
            if str(cv.get("kind", "")).endswith("unreadable"):
                bad.append("curves.pdf: counted as unreadable; it was opened, its metadata "
                           "and bytes were searched, only the glyphs are unreachable")
            sl = ent.get("slant.pdf", {})
            sl_hits = sorted({f.kind for f in g.findings
                              if f.where.split("!")[0]
                              .split(" (binary payload)")[0] == "slant.pdf"})
            if ocr_ok:
                if not sl.get("ocr_pages"):
                    bad.append("slant.pdf: no page image was read, so the rotation bound "
                               "below is measuring nothing")
                if "street" in sl_hits:
                    bad.append("slant.pdf: a label set at 30 deg came out of a flat pixel "
                               "pass.  The measured bound is ~5 deg "
                               "(tools/ocr_floor_measure.py): either OCR_ANGLES was widened "
                               "or the bound moved.  Re-measure and update the note - the "
                               "note is the only thing telling a reader that rotated labels "
                               "are not certified")
                if not [n for n in g.notes if "slant.pdf" in n and "an angle" in n]:
                    bad.append("slant.pdf: the read-text note does not name the rotation "
                               "bound.  'read with tesseract' on its own claims a coverage "
                               "the pass does not have on a map")
                deep = Guard()
                deep.src = src
                deep.OCR_ANGLES = (0, -30)
                raw = (work / "slant.pdf").read_bytes()
                deep.scan_pdf("slant-deep", work / "slant.pdf", raw)
                deep.flush()
                if "street" not in {f.kind for f in deep.findings}:
                    bad.append("slant.pdf deskewed to -30 deg: still nothing, so the deskew "
                               "rotation is the wrong way round and --ocr-angles cannot be "
                               "offered as the deep sweep")
            if not ent.get("meta.pdf", {}).get("info_strings"):
                bad.append("meta.pdf: no /Info strings were read, so the metadata "
                           "detections cannot be attributed to the metadata pass")
            if ent.get("meta.pdf", {}).get("xmp"):
                bad.append("meta.pdf: its XMP packet is still present, so this file cannot "
                           "tell a dead /Info pass from a live XMP pass")
            if not ent.get("xmp.pdf", {}).get("xmp"):
                bad.append("xmp.pdf: the XMP packet in the file was not noticed")

        if verbose:
            print("NEGATIVE CONTROL - real values planted in each container type")
            for unit in sorted(set(list(expect) + list(caught))):
                got = sorted(caught.get(unit, []))
                mark = "ok" if not (expect.get(unit, set()) - set(got)) else "FAIL"
                print(f"   [{mark:4s}] {unit:16s} detected={got}")
            print(f"   gpkg leg available .... {gpkg_ok}")
            print(f"   pdf leg available ..... {pdf_ok}")
            print(f"   read-text leg ......... {ocr_ok}")
            if pdf_ok:
                for nm in ("poison.pdf", "clean.pdf", "curves.pdf", "meta.pdf",
                           "xmp.pdf", "objstm.pdf", "rawbytes.pdf"):
                    c = {k: v for k, v in
                         next((x for x in g.containers if x.get("file") == nm),
                              {}).items()
                         if k in ("text_layer", "text_chars", "info_strings", "pages",
                                  "content_strings", "xmp", "ocr_pages")}
                    print(f"      {nm:12s} {c}")
            for f in g.findings:
                if f.kind == "guard":
                    print(f"   guard finding: {f}")
            print("   containers opened ..... " + ", ".join(
                f"{c['file']}[{c.get('kind')}]" for c in g.containers))
            for problem in hook_problems(ROOT):
                bad.append(f"hook: {problem}")
            for b in bad:
                print(f"   SELFTEST FAIL: {b}")
            if not bad:
                print("   SELFTEST PASS - every class detected in every container, "
                      "placeholders not flagged")
        return 1 if bad else 0
    finally:
        src.close()
        shutil.rmtree(tmp, ignore_errors=True)


def manifest_rows(guard, files, skip=()):
    """(sha256, bytes, path) for every file in the scanned set, sorted by path.

    `skip` excludes the manifest itself: a manifest that listed itself could never match
    the tree it describes, because writing it changes the tree.
    """
    import hashlib
    rows = []
    for rel in sorted(set(files) - set(skip)):
        p = guard.root / rel
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        rows.append((hashlib.sha256(raw).hexdigest(), len(raw), rel))
    return rows


def history_scan(src, root=ROOT, verbose=True):
    """Which reachable commits carry member values.

    Redacting the working tree does not remove a value from the object database, so the
    question the publication gate has to answer is per-commit, not per-file.  Walks every
    blob of every reachable commit and reports paths and counts only - this output is
    meant to be pasted into a status file, so it never prints a value.
    """
    obj_paths = {}
    out = subprocess.run(["git", "-C", str(root), "rev-list", "--objects", "--all"],
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2:
            obj_paths.setdefault(parts[0], []).append(parts[1])
    if not obj_paths:
        print("no reachable objects - is this a git repository?")
        return 2
    revs = subprocess.run(["git", "-C", str(root), "rev-list", "--all"],
                          capture_output=True, text=True).stdout.split()
    rev_blobs = {}
    for rev in revs:
        tree = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", rev],
                              capture_output=True, text=True).stdout
        rev_blobs[rev] = {l.split()[2] for l in tree.splitlines() if len(l.split()) >= 4}
    bad_blobs = {}
    proc = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(("\n".join(obj_paths) + "\n").encode())
    proc.stdin.close()
    out_bytes = proc.stdout
    checked = skipped = 0
    while True:
        head = out_bytes.readline()
        if not head:
            break
        parts = head.decode("latin-1").split()
        if len(parts) < 3 or parts[1] != "blob":
            continue                      # missing object, or a commit/tree header
        sha, size = parts[0], int(parts[2])
        if size > 256 * 1024 * 1024:
            skipped += 1
            out_bytes.read(size + 1)
            continue
        data = out_bytes.read(size + 1)   # + the trailing newline
        checked += 1
        vals = src.matcher.match(data)
        if vals:
            kinds = Counter(src.by_value[v][0] for v in vals if src.by_value[v][0] != "coord")
            # a coordinate digit string inside a historical blob is only a leak when
            # both axes of one member are in the same blob; a lone axis identifies nobody
            axes = {v for v in vals if src.by_value[v][0] == "coord"}
            paired = [cs for cs, (a, b) in src.coord_pairs.items() if a in axes and b in axes]
            if paired:
                kinds["coord-pair"] = len(paired)
            if axes - {a for cs, (a, b) in src.coord_pairs.items() if a in axes and b in axes}:
                kinds["coord-axis"] = 1
            if kinds:
                bad_blobs[sha] = kinds
    proc.wait()
    per_rev = {}
    for rev, shas in rev_blobs.items():
        hits = {s: bad_blobs[s] for s in shas if s in bad_blobs}
        if hits:
            paths = sorted({p for s in hits for p in obj_paths.get(s, [s[:10]])})
            per_rev[rev] = (paths, Counter(k for c in hits.values() for k in c))
    hard = {r: v for r, v in per_rev.items()
            if any(k != "coord-axis" for k in v[1])}
    tip = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                         capture_output=True, text=True).stdout.strip()
    if verbose:
        print(f"HISTORY SCAN - {len(revs)} reachable commits, {checked} blobs, "
              f"{len(bad_blobs)} blobs holding a member value")
        for rev, (paths, kinds) in sorted(per_rev.items()):
            mark = "  <-- CURRENT TIP" if rev == tip else ""
            print(f"   {rev[:7]}  {', '.join(f'{k}={n}' for k, n in sorted(kinds.items()))}"
                  f"{mark}")
            for p in paths[:6]:
                print(f"        {p}")
            if len(paths) > 6:
                print(f"        ... {len(paths) - 6} more")
        if not per_rev:
            print("   no reachable commit contains a member value")
        print(f"   blobs checked .......... {checked}"
              + (f", {skipped} skipped as oversized" if skipped else ""))
        print("   (coord-pair = both axes of one member, i.e. a position; coord-axis = one "
              "coordinate string, informational, kept visible so a rewrite can be proven)")
        if hard:
            print(f"   verdict ............... {len(hard)} of {len(revs)} commits publish"
                  " something that identifies a member - do not publish this history")
        else:
            print(f"   verdict ............... no commit publishes anything that identifies a"
                  f" member ({len(revs)} commit(s))")
        only_axis = len(per_rev) - len(hard)
        if only_axis:
            print(f"   note ..................... {only_axis} commit(s) above carry only single"
                  "-axis coordinate digits. The shipped fuzzed dataset contains those by"
                  " construction (an amplitude as small as a metre still rounds to a true"
                  " coordinate some day), so they are not a reason to rewrite and are not"
                  " counted in the verdict.")
    return 1 if hard else 0


def emit_replacements(out_path, csv_path=None, root=ROOT):
    """Write the git-ignored needle file used for a history rewrite."""
    src = Sources(csv_path, Path(root))
    out = Path(out_path)
    rel = os.path.relpath(out.resolve(), root)
    if subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", rel],
                      capture_output=True, text=True).returncode == 0:
        print(f"refusing to write {rel}: that path is tracked", file=sys.stderr)
        return 2
    if subprocess.run(["git", "-C", str(root), "check-ignore", "-q", rel],
                      capture_output=True, text=True).returncode != 0:
        print(f"refusing to write {rel}: add it to .gitignore first", file=sys.stderr)
        return 2
    lines = [f"{v}==>REDACTED-{k.upper()}"
             for k in ("email", "phone", "street", "name", "grid", "coord")
             for v in sorted(src.needles[k])]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(out, 0o600)
    print(f"wrote {len(lines)} replacement rules to {rel} (mode 600, git-ignored)")
    src.close()
    return 0


def main():
    ap = argparse.ArgumentParser(description="canonical privacy guard (WP-6)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--containers", action="store_true",
                    help="print the per-container extraction log")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--csv", help="roster CSV (default newest Membership*.csv)")
    ap.add_argument("--include-legacy", action="store_true",
                    help="also sweep the retired hamqth_cache.json")
    ap.add_argument("--staged", action="store_true",
                    help="scan only what is in the index right now (pre-commit hook); "
                         "checks the staged blobs, not the working copy")
    ap.add_argument("--manifest", metavar="FILE",
                    help="after a clean scan, write the publish manifest (sha256, bytes, "
                         "path) of exactly the set that was scanned")
    ap.add_argument("--check-manifest", metavar="FILE",
                    help="compare the scanned set against a published manifest: any "
                         "added, dropped, or changed file is reported and exits 1")
    ap.add_argument("--history", action="store_true",
                    help="scan every reachable commit for member values (paths and "
                         "counts only); exits 1 while any commit is dirty")
    ap.add_argument("--selftest", action="store_true", help="negative control")
    ap.add_argument("--emit-replacements", metavar="FILE")
    ap.add_argument("--ocr-angles", metavar="DEG,DEG",
                    help="deep pixel read: deskew each page to these angles before tesseract "
                         "(e.g. 0,15,30,45,60,75,90). About 0.55 s per page per angle. The "
                         "default reads flat, which by measurement cannot see a label set at "
                         "an angle - run this before a print job that draws text along a line.")
    a = ap.parse_args()
    if a.ocr_angles:
        Guard.OCR_ANGLES = tuple(sorted({int(x) for x in a.ocr_angles.split(",")
                                         if x.strip()})) or (0,)

    if a.selftest:
        sys.exit(selftest(a.csv, ROOT))
    if a.history:
        src = Sources(a.csv, ROOT).compile_matchers()
        if src.missing:
            for m in src.missing:
                print(f"VALUE SOURCE MISSING: {m}", file=sys.stderr)
            sys.exit(2)
        sys.exit(history_scan(src, ROOT))
    if a.emit_replacements:
        sys.exit(emit_replacements(a.emit_replacements, a.csv, ROOT))

    g = Guard(a.csv, ROOT, include_legacy=a.include_legacy)
    try:
        fails, notes, files = g.run(staged=a.staged)
        want_manifest = a.manifest or a.check_manifest
        if want_manifest and (fails or g.blocked):
            print("manifest refused: the tree is not clean - publish nothing until it is",
                  file=sys.stderr)
        elif want_manifest:
            skip = {r for r in files
                    if r in (a.manifest, a.check_manifest)
                    or Path(r).name in (Path(a.manifest or "").name,
                                        Path(a.check_manifest or "").name)}
            # A manifest describes what a clone will contain, so it is built from the
            # tracked set, never from tracked-plus-pending: a scratch file sitting in this
            # working tree must not become part of the published set.
            tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"],
                                     capture_output=True, text=True).stdout.split()
            rows = manifest_rows(g, tracked, skip=skip)
            if a.manifest:
                out = Path(a.manifest)
                with out.open("w", encoding="utf-8") as fh:
                    fh.write("# smraMap publish manifest - sha256, bytes, path\n"
                             "# written by tools/privacy_guard.py --manifest after a clean\n"
                             "# scan; --check-manifest re-verifies a tree against it.\n")
                    for sha, size, rel in rows:
                        fh.write(f"{sha}  {size}  {rel}\n")
                    fh.write(f"# {len(rows)} file(s); the manifest excludes itself on "
                             f"purpose, so it describes the tree it is committed into\n")
                print(f"manifest written: {out} ({len(rows)} files)")
            if a.check_manifest:
                want = {}
                for ln in Path(a.check_manifest).read_text(encoding="utf-8").splitlines():
                    if ln.startswith("#") or not ln.strip():
                        continue
                    sha, size, rel = ln.split(None, 2)
                    want[rel] = sha
                have = {rel: sha for sha, size, rel in rows}
                added = sorted(set(have) - set(want))
                gone = sorted(set(want) - set(have))
                changed = sorted(r for r in set(have) & set(want) if have[r] != want[r])
                print(f"manifest check: {len(want)} approved, {len(have)} present - "
                      f"{len(added)} added, {len(gone)} missing, {len(changed)} changed")
                for label, lst in (("ADDED", added), ("MISSING", gone), ("CHANGED", changed)):
                    for r in lst[:20]:
                        print(f"   {label:8s} {r}")
                    if len(lst) > 20:
                        print(f"   ... {len(lst) - 20} more")
                if added or gone or changed:
                    sys.exit(1)
        # 1 = member data found.  2 = the scan could not be completed, so nothing here
        # is certified clean - a missing value source, or a file it was told to read that
        # it could not open.  Only 0 is a claim of cleanliness.
        rc = 2 if (g.src.missing or g.blocked) else (1 if fails else 0)
        if a.json:
            payload = {
                "exit": rc,
                "findings": [f.as_dict() for f in fails],
                "notes": notes,
                "blocked": list(g.blocked),
                "leaks": [str(f) for f in fails],
                "containers": g.containers,
            }
            payload.update(g.stats(files))
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            for ln in g.report_lines(files, show_containers=a.containers):
                print(ln)
    finally:
        g.src.close()
    sys.exit(rc)


if __name__ == "__main__":
    main()
