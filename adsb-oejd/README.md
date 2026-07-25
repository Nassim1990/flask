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

### Are Israeli airliners overflying Saudi Arabia?

Yes. Counting only aircraft tracked past **lon 42°E** — deep in the interior,
far from any FIR-edge ambiguity:

| Sample day | Deep crossings | Total in FIR |
|---|---|---|
| 2025-01-01 | 11 | 16 |
| 2026-01-01 | 14 | 18 |
| 2026-07-01 | **1** (cargo only) | 13 |

The January crossings are scheduled service, not one-offs: the same reciprocal
flight-number pairs appear a year apart — El Al `ELY971/972`, `ELY973/974`,
Israir `ISR661/662`, `ISR663/664`, Arkia `AIZ603/604`, `AIZ605/606` — entering
near 38°E on the Jordan border and exiting 49–54°E over the Gulf at FL320–370.

### The 2026-07-01 drop is real, not undersampling

`sample_3day.csv` was first read as a possible artifact. That was wrong: all
three days used identical 600 s sampling, and the January days resolved their
aircraft at 5–13 hits each. Re-running 2026-07-01 at **60 s**
(`d_2026_07.csv`, 201 reports) confirms it — 13 aircraft, 18–23 samples each,
and still only one deep crossing:

```
DEEP  ICL101  4X-IAJ  lon 37.5->54.6  lat 22.8-31.2  FL355-410  n=41
      ELY082  4X-ERA  lon 36.3->37.8  lat 24.5-30.2  FL379-380  n=22
      ISR912  4X-ABI  lon 36.2->36.6  lat 27.5-30.3  FL348-380  n=23
```

The passenger flights fly a north–south corridor down **western Saudi Arabia at
36.2–36.6°E** over the Tabuk region — inland, inside OEJD, but descending the
western edge rather than crossing east. Only CAL Cargo flew trans-kingdom.

### Coverage control — the confound that had to be excluded

Feeder coverage of this airspace is **not** constant between sample days, so a
raw month-to-month count is not comparable. `coverage_control.py` counts *all*
operators inside the polygon over 24 hourly snapshots as a denominator:

| Day | All-operator in FIR | Deep (>42°E) | Israeli deep crossings |
|---|---|---|---|
| 2025-01-01 | 1356 | 1060 | **11** |
| 2026-01-01 | 747 | 615 | **14** |
| 2026-05-01 | 525 | 425 | 0 |
| 2026-06-01 | 515 | 385 | 0 |
| 2026-07-01 | 1348 | 1044 | **1** |

(Denominator is aircraft-per-snapshot instances over 24 hourly samples;
the Israeli column is distinct aircraft per day at 60 s. The units differ —
the denominator is a *relative* coverage proxy between days, not a rate.)

Two conclusions:

- **The 2026-05-01 and 2026-06-01 zeros prove little.** Coverage on those days
  ran ~40% of peak. They are consistent with a routing change but do not
  establish one.
- **The 2026-07-01 comparison holds.** Its coverage is within 1% of
  2025-01-01 (1348 vs 1356 in-FIR; 1044 vs 1060 deep), and against that matched
  denominator Israeli deep crossings fell **11 → 1**. 2026-01-01 independently
  shows these flights surface reliably in a thinner feed, registering 14
  crossings on 60% of the coverage.

So the trans-kingdom passenger corridor is genuinely near-empty on
2026-07-01 while ordinary traffic through the same airspace is undiminished.

**It remains one day per month.** A NOTAM closure or a schedule change could
still produce that single column, and a benign reading exists: `ELY081–088` are
the Far East services, which can reach Asia down the Red Sea and Gulf of Aden
instead — consistent with the first snapshot probed, which caught `ELY087` and
`ELY083` over the Arabian Sea at 59°E and 63°E. The remaining months of the
archive (2025-02 … 2026-04) would settle whether the change is sustained and
when it began; each costs one `--step 60` run.

## Recommendation

1. Run `--all-months --step 30` for the 19-day trend — free, no account, today.
2. In parallel, register a free OpenSky account. If continuous coverage matters
   more than resolution, OpenSky's historical API is the real answer and the
   only blocker is the signup.
3. Do not use adsb.lol for this FIR.
