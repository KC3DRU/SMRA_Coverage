# QRZ data — licensing reality check (WP-1B)

Read on **2026-11-25** from:

- QRZ XML Interface Specification v1.34 — <https://www.qrz.com/page/current_spec.html>
- QRZ Terms of Use — <https://www.qrz.com/page/qrz_terms.html>
  (note: `/page/terms_conditions.html` returns "the requested page was not found")
- QRZ FAQ — <https://www.qrz.com/page/faq.html>

**Verdict up front: publishing our derived, fuzzed operator table in a public
GitHub repo is a licence problem on the wording of QRZ's own Terms of Use.
It is *blocking* for the public release. It is *not* blocking for the working
map the EOC uses internally. Nothing about that verdict should be smoothed over
by how good the map looks.**

---

## 1. What the XML spec says about rights — nothing

The specification is purely a wire format. It contains **no** clause about
caching, redistribution, derivative works, attribution or publication of the
data it returns. Searched and absent → **NOT IN SPEC**. So the governing text is
the Terms of Use, and the subscription purchase does not visibly buy a
publication right.

## 2. What the Terms of Use actually say (verbatim)

Ownership, broad:

> "The Website and its entire contents, features, and functionality (including
> but not limited to all information, software, text, displays, images, video,
> and audio, and the design, selection, and arrangement thereof) are owned by
> the Company, its licensors, or other providers of such material and are
> protected by United States and international copyright, trademark, patent,
> trade secret, and other intellectual property or proprietary rights laws."

The clause that decides our question:

> "These Terms of Use permit you to use the Website for your personal,
> non-commercial use only. You must not reproduce, distribute, modify, create
> derivative works of, publicly display, publicly perform, republish, download,
> store, or transmit any of the material on our Website, except as follows:"

The exceptions granted are narrow — and none of them is us:

> "• You may print or download one copy of a reasonable number of pages of the
> Website for your own personal, non-commercial use and not for further
> reproduction, publication, or distribution."

> "• Your computer may temporarily store copies of such materials in RAM
> incidental to your accessing and viewing those materials."

Automated access:

> "• Use any robot, spider, or other automatic device, process, or means to
> access the Website for any purpose, including monitoring or copying any of the
> material on the Website."

> "• Use any manual process to monitor or copy any of the material on the
> Website, or for any other purpose not expressly authorized in these Terms of
> Use, without our prior written consent."

Commercial use of services:

> "You must not access or use for any commercial purposes any part of the
> Website or any services or materials available through the Website."

Consequence of breaching, and the "destroy the copies" clause:

> "If you print, copy, modify, download, or otherwise use or provide any other
> person with access to any part of the Website in breach of the Terms of Use,
> your right to use the Website will stop immediately and you must, at our
> option, return or destroy any copies of the materials you have made. No right,
> title, or interest in or to the Website or any content on the Website is
> transferred to you, and all rights not expressly granted are reserved by the
> Company."

The subscription does not appear to change this — it is folded into the same
terms rather than replacing them:

> "Additional terms and conditions may also apply to specific portions,
> services, or features of the Website. All such additional terms and conditions
> are hereby incorporated by this reference into these Terms of Use."

No separate XML-service licence is published anywhere I could reach; if one
exists, **ask QRZ for it in writing** rather than assuming it.

Account-sharing clause, relevant because the club is using one member's account
for a club project:

> "You also acknowledge that your account is personal to you and agree not to
> provide any other person with access to this Website or portions of it using
> your username, password, or other security information."

Rick running the lookups himself and handing the club a derived internal file is
fine; handing out the credentials, or a script that uses them, is not.

## 3. Direct answers

**Is publishing a derived, fuzzed table of `callsign, first name, class,
approximate position` allowed?**
On this wording, **no — not without QRZ's written consent.** "Create derivative
works of", "reproduce", "distribute", "republish" and "publicly display" are all
listed as prohibited, and the only granted copy-exception is explicitly "not for
further reproduction, publication, or distribution". Fuzzing the coordinates
changes the *data quality*, not the *rights position*: it does not turn a
reproduction of QRZ's compilation into our own work. There is no attribution
clause that "makes it OK if we credit them" — attribution is not offered as a
licence anywhere in the text.

**Is bulk-looking-up 280 call signs of our own club members different from scraping?**
Yes, materially, and it is worth saying out loud:

- The XML service is a **purpose-built, documented, paid** programmatic
  interface. Using it programmatically is the authorized path, not the
  "robot, spider, or other automatic device… to access the Website" that the
  Prohibited Uses clause describes (that clause is about the Website).
- At 5 s intervals, 280 lookups in ~24 minutes is trivial load, and the account
  is already doing thousands of lookups a day (`Session/Count` was 4291 at login).
- We are asking for records about people who are in our own club roster, for a
  non-commercial emergency-planning purpose.

But: **the fetching question and the publishing question are separate.** Legitimate
*access* does not license *redistribution* — the ownership clause covers "any
services or materials available through the Website", and the derivative-works
prohibition sits in the same sentence as the access limits. Also honest: QRZ's
compilation is built from operator-submitted profiles and FCC data; individual
facts (a callsign's licence class) are not QRZ's invention, but the selection and
arrangement are, and *our* dataset is a systematic copy of 280 of their records,
not a few incidental facts.

**What attribution does QRZ require, and what is the safest wording?**
**NOT IN SPEC and NOT IN THE TERMS** — no attribution requirement exists to
satisfy, which is itself the warning: there is no "credit us and publish freely"
option on offer. If we publish anything with permission, our own proposed wording
(this is *our* wording, not a quote from them):

> Callsign and licence-class data provided by QRZ.com under permission granted to
> the Smith Ridge Radio Amateur club on <date>. Positions are approximate and
> randomly offset by up to 400 m; source precision is shown per row. All QRZ.com
> data remains the property of QRZ LLC and is not redistributed with this project.
> hamqth.com data provided by HamQTH.com.

**Recommendation — one answer, with a reason, not a hedge:**

**Use QRZ as primary for everything internal, keep its raw payloads out of the
repo permanently, and get written permission from QRZ before anything
QRZ-derived goes into the public repository.** Concretely, in this order:

1. **Now:** QRZ is primary (Rick's decision 2026-11-25). `qrz_cache.json` stays
   git-ignored (verified: `.gitignore:30`). The EOC map, the printed briefing
   copy, and the county-level coverage analysis are all internal, non-commercial
   use of "one copy… for your own personal, non-commercial use" — build them and
   ship them to the EOC. **Do not wait for permission to finish the map.**
2. **Before the repo goes public:** Rick (the account holder, personally) emails
   the QRZ help desk. One page, specific: who the club is, that the input is 280
   members' own call signs, that the output is fuzzed by 400 m with names reduced
   to first names, that the repo is non-commercial, and asking for a written OK
   (or their licence terms for the XML/Logbook subscription). Keep the reply in
   the repo as `docs/qrz-permission.txt`. The ask costs an evening and it is the
   only thing that makes publication clean.
3. **If QRZ says no, or does not answer:** do **not** publish the per-operator
   table from QRZ. Publish instead (a) the method and the code, (b) aggregate
   outputs that do not reproduce their records — per-county member counts,
   coverage polygons, "how many operators sit in each km² band", (c) a note that
   interested parties may rebuild the point layer themselves with their own QRZ
   account, which is a legitimate way to hand out capability without handing out
   data.
4. **Do not** use HamQTH as the public-data loophole until someone reads
   HamQTH's own terms — I did **not** check them in this session, and "the other
   vendor did not notice" is not a licence.

## 4. Two exposures that are ours, not QRZ's

1. **`data/location_source_report.csv` holds ~280 real operator coordinates with no
   fuzz.** Flagged by this worker on 2026-11-25 while it was still tracked;
   the lead has since added it (and `data/raw/callsigns.txt`) to `.gitignore`.
   `python3 tools/qrz_lookup.py --audit` now reports it as ignored. It stays a
   working artifact: **any committed version of that table must be the fuzzed or
   aggregate form only.** Same rule for `hamqth_cache.json` and `qrz_cache.json`.
2. **Consent is a separate axis from licence.** The club already holds these
   members' home towns and phones; a public map of where 280 named club members
   live is a bigger privacy step than anything QRZ's terms cover, and it is the
   part we control. A one-line question in the club newsletter ("OK to show your
   approximate location on the county EOC map and our public site?") settles it.
   Until then, internal-only is the defensible setting.

## 5. Attribution wording — review of the lead's proposed footer

Proposed: *“Locations from QRZ.com, used under the account holder's personal
non-commercial terms. Not redistributed with this project.”*

**Comfortable with it for an internal / EOC-displayed map, with one change.** Two
problems with the sentence as written:

1. *“used under the … personal non-commercial terms”* asserts an entitlement the
   Terms do not actually grant in those words. §2 quotes the prohibition (no
   reproducing, distributing, modifying, creating derivative works of, publicly
   displaying or republishing) and the only carve-out is *personal, non-commercial
   use* of material on QRZ's own site. Saying “under … terms” out loud on a map
   that QRZ may never see is harmless; saying it on a **public** artefact invites
   the exact question we cannot answer. Safer: *“Locations sourced from QRZ.com via
   the club officer's account. Internal use only; not redistributed.”*
2. The second sentence, *“Not redistributed with this project”*, is a factual claim
   that becomes false the moment any location-bearing layer is published — and a
   fuzzed map layer is still a derivative display of their data. So the footer must
   only appear on artefacts that are genuinely not being published.

Recommended, in order:

| artefact | footer |
|---|---|
| EOC / club-internal map, printouts | “Locations sourced from QRZ.com via the club officer's account. Internal use only; not redistributed.” |
| anything public, including a fuzzed layer in the public repo | no attribution that implies a licence; ask QRZ in writing first (§3). If QRZ says no, publish club-supplied locations only (members opt in via the newsletter question), which needs no QRZ licence at all |

Dropping the HamQTH attribution is correct and has no licence consequence: we no
longer consume HamQTH data, and its “Data provided by HamQTH.com” requirement only
attached to data we actually show.
