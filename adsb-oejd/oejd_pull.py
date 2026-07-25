#!/usr/bin/env python3
"""
Pull Israeli-operator ADS-B tracks over the Jeddah FIR (OEJD).

Primary source: the ADS-B Exchange free sample archive
(https://samples.adsbexchange.com/readsb-hist/YYYY/MM/DD/HHMMSSZ.json.gz),
which publishes a full 24 hours of global 5-second snapshots for the 1st of
each month, with no API key and no rate limit. Each snapshot already carries
resolved registration ("r") and type ("t"), so no separate registry join.

Aircraft are matched three independent ways -- callsign prefix, 4X-
registration, and Israeli ICAO24 hex block -- because they disagree in
practice (wet-leased jets fly Israeli callsigns on foreign registrations and
foreign hexes). Every hit records which rules fired so the disagreement stays
visible in the output instead of being silently collapsed.

Usage:
    python3 oejd_pull.py --dates 2026-07-01 --step 300
    python3 oejd_pull.py --all-months --step 600 --out tracks.csv
"""

import argparse
import csv
import gzip
import io
import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

BASE = "https://samples.adsbexchange.com/readsb-hist"
UA = {"User-Agent": "oejd-pull/1.0"}

# Israeli commercial/cargo operator callsign prefixes (ICAO three-letter).
# ELY El Al, AIZ Arkia, ISR Israir, ICL CAL Cargo Air Lines.
CALLSIGN_PREFIXES = ("ELY", "AIZ", "ISR", "ICL")

# Israel's ICAO 24-bit address block.
HEX_LO, HEX_HI = 0x738000, 0x73FFFF

# Jeddah FIR (OEJD). Saudi Arabia is a single FIR covering the kingdom plus a
# slice of the Red Sea out to the median line with Egypt/Sudan/Eritrea. This is
# a hand-built approximation of the published boundary -- good enough to
# separate "crossed Saudi airspace" from "routed around it", which is the
# question this answers. Override with --fir-geojson for the authoritative one.
#
# The northwest corner is the sensitive part: Saudi territory reaches lat 32.15
# only far inland at lon ~39, while on the coast it stops at the Gulf of Aqaba
# (~lat 29.5). Cutting that corner square pulls Israel itself into the polygon
# and floods the output with Israeli domestic GA. See CONTROL_POINTS.
OEJD_FIR = [
    (29.55, 34.95),                                  # Gulf of Aqaba, NW corner
    (30.15, 35.90), (31.15, 37.40), (32.15, 39.05),  # Jordan border, NE-bound
    (31.00, 41.00), (30.00, 44.00), (29.10, 46.50),  # Iraq border, SE-bound
    (28.54, 47.70), (28.54, 48.45),                  # Kuwait
    (27.70, 49.60), (26.60, 50.10), (25.55, 50.55),  # Gulf coast
    (24.10, 52.60), (22.60, 55.20),                  # UAE / Oman
    (19.00, 52.00), (17.50, 47.00), (16.50, 43.20),  # Yemen border, W-bound
    (16.40, 42.60),                                  # Red Sea coast, S end
    (17.50, 41.20), (19.50, 39.30), (21.50, 38.00),  # Red Sea median line,
    (23.50, 36.80), (25.50, 35.80), (27.00, 34.90),  # ...NW-bound, staying
    (28.00, 34.60), (28.80, 34.75),                  # east of Sinai
    (29.55, 34.95),
]

# Sanity anchors. The Israel/Jordan/Egypt entries are the ones that matter:
# they are what a sloppy bounding box gets wrong.
CONTROL_POINTS = [
    ("Jeddah OEJD",      21.68,  39.16, True),
    ("Riyadh OERK",      24.96,  46.70, True),
    ("Tabuk OETB",       28.37,  36.62, True),
    ("Dammam OEDF",      26.47,  49.80, True),
    ("Red Sea, Saudi side", 21.00, 38.60, True),
    ("Red Sea, Sudan side", 21.00, 37.20, False),
    ("Tel Aviv LLBG",    32.01,  34.88, False),
    ("Eilat LLER",       29.72,  35.01, False),
    ("Amman OJAI",       31.72,  35.99, False),
    ("Cairo HECA",       30.11,  31.41, False),
    ("Sharm HESH",       27.98,  34.39, False),
    ("Doha OTHH",        25.27,  51.61, False),
    ("Sanaa OYSN",       15.48,  44.22, False),
]


def self_test(poly):
    """Verify the FIR polygon before trusting a run against it."""
    bad = []
    for name, lat, lon, expected in CONTROL_POINTS:
        got = point_in_poly(lat, lon, poly)
        if got != expected:
            bad.append(f"{name} ({lat},{lon}): expected "
                       f"{'inside' if expected else 'outside'}, got "
                       f"{'inside' if got else 'outside'}")
    return bad


def point_in_poly(lat, lon, poly):
    """Ray casting. poly is a closed list of (lat, lon)."""
    inside = False
    n = len(poly)
    for i in range(n - 1):
        y1, x1 = poly[i]
        y2, x2 = poly[i + 1]
        if (x1 > lon) != (x2 > lon):
            t = (lon - x1) / (x2 - x1)
            if lat < y1 + t * (y2 - y1):
                inside = not inside
    return inside


def classify(ac):
    """Return the set of rules identifying this as an Israeli-operator aircraft."""
    rules = set()

    flight = str(ac.get("flight") or "").strip().upper()
    if flight[:3] in CALLSIGN_PREFIXES:
        rules.add("callsign")

    reg = str(ac.get("r") or "").strip().upper()
    if reg.startswith("4X-") or reg.startswith("4Z-"):
        rules.add("registration")

    hexid = str(ac.get("hex") or "").strip().lower()
    # A leading "~" marks a non-ICAO (TIS-B/ADS-R) address -- not a real
    # 24-bit country assignment, so the hex block test does not apply.
    if hexid and not hexid.startswith("~"):
        try:
            if HEX_LO <= int(hexid, 16) <= HEX_HI:
                rules.add("hex")
        except ValueError:
            pass

    return rules


def snapshot_urls(date, step):
    """5-second archive; step is in seconds and is rounded down to a multiple of 5."""
    step = max(5, (step // 5) * 5)
    t = datetime(date.year, date.month, date.day, tzinfo=timezone.utc)
    end = t + timedelta(days=1)
    out = []
    while t < end:
        out.append((t, f"{BASE}/{t:%Y/%m/%d}/{t:%H%M%S}Z.json.gz"))
        t += timedelta(seconds=step)
    return out


def fetch(url, retries=3):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as r:
                raw = r.read()
            # The server may or may not have already decoded the gzip layer.
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if attempt == retries - 1:
                raise
        except Exception:
            if attempt == retries - 1:
                raise
    return None


def scan_snapshot(args_tuple):
    ts, url, poly = args_tuple
    try:
        doc = fetch(url)
    except Exception as e:
        return ts, None, str(e)
    if doc is None:
        return ts, None, "404"

    rows = []
    for ac in doc.get("aircraft", []):
        lat, lon = ac.get("lat"), ac.get("lon")
        if lat is None or lon is None:
            continue
        if not point_in_poly(lat, lon, poly):
            continue
        rules = classify(ac)
        if not rules:
            continue
        alt = ac.get("alt_baro")
        rows.append({
            "time_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "hex": ac.get("hex", ""),
            "callsign": str(ac.get("flight") or "").strip(),
            "registration": str(ac.get("r") or "").strip(),
            "type": str(ac.get("t") or "").strip(),
            "lat": lat,
            "lon": lon,
            "alt_baro_ft": "" if alt == "ground" else (alt if alt is not None else ""),
            "on_ground": "yes" if alt == "ground" else "no",
            "gs_kt": ac.get("gs", ""),
            "track_deg": ac.get("track", ""),
            "matched_by": "+".join(sorted(rules)),
        })
    return ts, rows, None


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dates", nargs="*", default=[],
                   help="YYYY-MM-DD. Archive only holds the 1st of each month.")
    p.add_argument("--all-months", action="store_true",
                   help="Every 1st-of-month present in the archive.")
    p.add_argument("--step", type=int, default=300,
                   help="Seconds between snapshots (min/rounded to 5). Default 300.")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--out", default="oejd_israeli_tracks.csv")
    p.add_argument("--fir-geojson",
                   help="GeoJSON Polygon file overriding the built-in OEJD outline.")
    a = p.parse_args()

    poly = OEJD_FIR
    if a.fir_geojson:
        with open(a.fir_geojson) as f:
            gj = json.load(f)
        geom = gj.get("geometry", gj)
        ring = geom["coordinates"][0]
        poly = [(c[1], c[0]) for c in ring]
        if poly[0] != poly[-1]:
            poly.append(poly[0])
        print(f"FIR polygon: {len(poly) - 1} vertices from {a.fir_geojson}")

    failures = self_test(poly)
    if failures:
        print("FIR polygon failed its control points:", file=sys.stderr)
        for f in failures:
            print(f"  {f}", file=sys.stderr)
        if not a.fir_geojson:
            sys.exit(1)
        print("  (custom polygon -- continuing, but check the boundary)",
              file=sys.stderr)
    else:
        print(f"FIR polygon OK ({len(CONTROL_POINTS)} control points)",
              file=sys.stderr)

    dates = [datetime.strptime(d, "%Y-%m-%d").date() for d in a.dates]
    if a.all_months:
        d = datetime(2025, 1, 1, tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        while d <= now:
            dates.append(d.date())
            d = datetime(d.year + (d.month == 12), (d.month % 12) + 1, 1,
                         tzinfo=timezone.utc)
    dates = sorted(set(dates))
    if not dates:
        p.error("give --dates or --all-months")

    tasks = []
    for d in dates:
        tasks.extend((ts, url, poly) for ts, url in snapshot_urls(d, a.step))
    print(f"{len(dates)} day(s), {len(tasks)} snapshots @ {a.step}s, "
          f"{a.workers} workers", file=sys.stderr)

    all_rows, missing, errors, done = [], 0, 0, 0
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for ts, rows, err in ex.map(scan_snapshot, tasks):
            done += 1
            if err == "404":
                missing += 1
            elif err:
                errors += 1
            else:
                all_rows.extend(rows)
            if done % 50 == 0 or done == len(tasks):
                print(f"  {done}/{len(tasks)} snapshots | {len(all_rows)} hits "
                      f"| {missing} absent | {errors} errors",
                      end="\r", file=sys.stderr)
    print(file=sys.stderr)

    all_rows.sort(key=lambda r: (r["time_utc"], r["hex"]))
    cols = ["time_utc", "hex", "callsign", "registration", "type", "lat", "lon",
            "alt_baro_ft", "on_ground", "gs_kt", "track_deg", "matched_by"]
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(all_rows)

    print(f"\nwrote {len(all_rows)} rows -> {a.out}")
    if missing:
        print(f"note: {missing} snapshots absent from the archive (404)")
    if errors:
        print(f"note: {errors} snapshots failed after retries -- "
              f"gaps are undersampling, not absence of traffic")

    if all_rows:
        by_day = {}
        for r in all_rows:
            day = r["time_utc"][:10]
            by_day.setdefault(day, set()).add(
                (r["callsign"] or r["hex"], r["registration"]))
        print("\ndistinct Israeli-operator aircraft inside OEJD per sample day:")
        for day in sorted(by_day):
            print(f"  {day}: {len(by_day[day]):3}  "
                  f"{sorted(c for c, _ in by_day[day])[:8]}")


if __name__ == "__main__":
    main()
