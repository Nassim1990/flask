# Israeli-operator ADS-B over the Jeddah FIR (OEJD)

What each of the four candidate sources can actually deliver, measured from this
environment rather than from documentation, plus a working puller for the one
that survives contact.

## Source assessment (probed, not assumed)

| Source | Live | Historical | Verdict |
|---|---|---|---|
| **ADS-B Exchange sample archive** | n/a | **HTTP 200, no key** | **Use this.** |
| OpenSky Network | HTTP 200 anon | HTTP **403** | Live only without an account |
| adsb.lol | HTTP 200 | archive unreachable here | **Coverage gap over OEJD** |
| Flightradar24 | HTTP **401** | HTTP 401 | Business tier, as you said |

### ADS-B Exchange — the one that works, but not via the API

The documented API returns **HTTP 402 Payment Required**. The *sample archive*
is a separate, unauthenticated host and it is wide open:

```
https://samples.adsbexchange.com/readsb-hist/YYYY/MM/DD/HHMMSSZ.json.gz
```

Measured properties:

- **5-second resolution**, full 24 h (`000005Z`, `000010Z`, `235955Z` all 200).
- **1st of each month only** — `2025/01/02` returns 404. Confirmed present for
  every month from **2025-01 through 2026-07**, i.e. **19 sample days**.
- Global, ~10,151 aircraft per snapshot, ~4.6 MB each.
- Registration (`r`) and type (`t`) already resolved — no registry join needed.

The monthly-only cadence rules out the continuous month-long window you had in
mind. For a *trend* question ("when did routings change") 19 evenly spaced days
at 5 s beats one contiguous month; for "how many crossings in March" it cannot
answer at all. Full 24 h at native 5 s is ~80 GB/day, so `--step` subsamples.

### adsb.lol — the one that fails, and why it matters

The API is healthy but the feeder network does not see this airspace. Aircraft
returned within a 250 nm radius:

| Point | Aircraft |
|---|---|
| Jeddah (21.7, 39.2) | **0** |
| Riyadh (24.9, 46.7) | 8 |
| Tabuk (28.4, 36.6) | 23 |
| London (51.5, −0.45) | 432 |

Zero over Jeddah against 432 over London is a receiver-density gap, not an
outage. adsb.lol is community-fed and the Arabian Peninsula is thin. **Absence
of an aircraft in adsb.lol over OEJD is not evidence it wasn't there** — this is
the source most likely to produce a confidently wrong negative result.

### OpenSky

`/states/all` works anonymously — 92 aircraft in the OEJD box on a live probe,
including a real Arkia hit (`AIZ1846`, hex `738485`). All historical endpoints
(`/flights/all`, `/tracks`) return **403**; they need a free account, now via
OAuth2 client credentials rather than basic auth. The Trino/Impala bulk
interface also 403s and needs a separate application. **If you register, OpenSky
becomes the best answer to your original question** — it is the only one of the
four offering genuinely continuous historical coverage for free.

## The matching problem

Callsign prefix and `4X-` registration **disagree**, in both directions. From
176 position reports over three sample days:

| Matched by | Reports |
|---|---|
| callsign + hex + registration | 141 |
| callsign only (non-Israeli airframe) | 18 |
| hex + registration only (no callsign) | 17 |

**Wet-leased aircraft flying Israeli callsigns on foreign registrations** — a
`4X-` filter misses these entirely:

```
AIZ592/605/606   4L-MWB   B772   (Georgian)
ICL850           OE-LRI   B744   (Austrian)
```

**Israeli airframes with no callsign transmitted** — a callsign filter misses
these:

```
738050  4X-EHA  B739     738284  4X-ABF  A320
738061  4X-EKT  B738     7380cc  4X-EDN  B789
```

So the tool applies three independent rules — callsign prefix
(`ELY`/`AIZ`/`ISR`/**`ICL`**, CAL Cargo, which your list omits), `4X-`
registration, and the Israeli ICAO24 block `738000–73FFFF` — and records which
fired in a `matched_by` column rather than collapsing them.

## The FIR polygon is the easy thing to get wrong

A first pass using a lat/lon bounding box returned **303 "Israeli aircraft over
Saudi Arabia" on a single day**. Nearly all were Israeli light aircraft over
Israel: the box's northwest corner reached lat 32.15 at lon 34.6, which is the
Tel Aviv coast. Saudi territory only reaches lat 32.15 far inland near lon 39;
on the coast it stops at the Gulf of Aqaba around lat 29.5. A second pass ran
the Red Sea boundary west of the Gulf of Aqaba and swallowed Sinai.

With the corrected polygon the same three days give **11–18** aircraft. The
script now refuses to run unless the polygon passes 13 control points
(Jeddah/Riyadh/Tabuk/Dammam inside; Tel Aviv/Eilat/Amman/Cairo/Sharm/Doha/Sanaa
outside). Supply the authoritative boundary with `--fir-geojson` — the built-in
outline is hand-built and approximate.

## Usage

```bash
python3 oejd_pull.py --dates 2026-07-01 --step 300
python3 oejd_pull.py --all-months --step 600 --out tracks.csv
```

No dependencies beyond the standard library. `--step` is the seconds between
snapshots (rounded to a multiple of 5); 600 over 3 days is 432 requests and
takes a few minutes at `--workers 14`.

## What the demonstration run shows

Three days (2025-01-01, 2026-01-01, 2026-07-01) at 600 s → `sample_3day.csv`,
176 position reports, 0 fetch errors. Two route bands appear:

- **Trans-kingdom**: entering around lon 38 and exiting around lon 49–54 at
  FL320–370 — El Al `ELY971–974`, Israir `ISR661–664`, Arkia `AIZ603–606`, CAL
  `ICL101`. This is the Saudi overflight corridor toward the Gulf and Far East.
- **Northwest edge**: a tight lon 36.2–36.6 / lat 27–30 band near Tabuk, mostly
  El Al's `ELY081–088` Far East numbers.

Aircraft-days by band: 10 / 6 on 2025-01-01, 12 / 6 on 2026-01-01, but **1 / 10
on 2026-07-01**.

**Do not read that last figure as a finding yet.** Two confounds: at 600 s
spacing a fast crossing can yield a single sample, and single-sample aircraft
land in the "edge" bucket by construction (several rows show `span 0.0, n=1`);
and it is one day. It is a lead worth re-running at `--step 30` across all 19
sample days before anyone characterises it as a routing change.

## Recommendation

1. Run `--all-months --step 30` for the 19-day trend — free, no account, today.
2. In parallel, register a free OpenSky account. If continuous coverage matters
   more than resolution, OpenSky's historical API is the real answer and the
   only blocker is the signup.
3. Do not use adsb.lol for this FIR.
