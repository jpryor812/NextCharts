# NextCharts — data pipeline

A TikTok-style swipe feed of interesting data charts. This repo is the **data
pipeline** that produces `cards.json`: ranked, hook-written, properly attributed
chart cards sourced from commercial-safe open datasets.

## Pipeline stages

```
extract_worldbank.py ─┐
                      ├─> combine_and_rank.py ─> generate_cards.py ─> data/cards.json
extract_owid.py ──────┘
```

| Stage | Script | Output |
|-------|--------|--------|
| 1a. Extract World Bank | `pipeline/extract_worldbank.py` | `data/worldbank_raw.csv`, `data/worldbank_meta.csv` |
| 1b. Extract OWID | `pipeline/extract_owid.py` | `data/owid_raw.csv`, `data/owid_meta.csv` |
| 1c. Extract OECD | `pipeline/extract_oecd.py` | `data/oecd_raw.csv`, `data/oecd_meta.csv` |
| 1d. Extract BLS | `pipeline/extract_bls.py` | `data/bls_raw.csv`, `data/bls_meta.csv` |
| 1e. Extract EIA | `pipeline/extract_eia.py` | `data/eia_raw.csv`, `data/eia_meta.csv` |
| 2. Rank all sources | `pipeline/combine_and_rank.py` | `data/ranked_series.csv` |
| 3. Hooks + cards | `pipeline/generate_cards.py` | `data/cards.json` |

`rank_interestingness.py` holds the scoring math (`rank_dataframe`), imported by
`combine_and_rank.py`. Add a new source by writing an `extract_*.py` that emits
`<name>_raw.csv` + `<name>_meta.csv` in the shared schema, then adding one line
to the `SOURCES` list in `combine_and_rank.py`.

## Setup

```bash
python3 -m venv venv && source venv/bin/activate
pip install requests pandas numpy anthropic python-dotenv
# Put your key in .env:  ANTHROPIC_API_KEY=sk-ant-...
```

## Run it end to end

```bash
python pipeline/extract_worldbank.py     # ~111k rows, 14 indicators x ALL economies
python pipeline/extract_owid.py          # ~260k rows, 27 charts
python pipeline/extract_oecd.py          # ~2.5k rows (no API key needed)
python pipeline/extract_eurostat.py      # EU27/EFTA only (no key)
python pipeline/extract_cdc.py           # US life expectancy by race/sex (no key)
python pipeline/extract_bls.py           # US + 50 states unemployment (keyless = 10yr)
python pipeline/extract_eia.py           # state CO2 emissions (needs EIA_API_KEY)
python pipeline/extract_census.py        # state population (needs CENSUS_API_KEY)
python pipeline/extract_bea.py           # state per-capita income (needs BEA_API_KEY)
python pipeline/combine_and_rank.py      # scores ~7,400 series across all sources
python pipeline/generate_cards.py --limit 1000   # writes data/cards.json
```

Smoke-test Stage 3 cheaply first: `python pipeline/generate_cards.py --smoke 5`.

### Sources & API keys

| Source | License | API key | Notes |
|--------|---------|---------|-------|
| World Bank | CC BY 4.0 | none | per-indicator IEA/IRENA/WHO flagging |
| OWID | CC BY | none | live grapher embeds |
| OECD | CC BY 4.0 | none | SDMX-JSON; annual slice per indicator |
| Eurostat | CC BY 4.0 | none | **strips non-EU27/EFTA** for commercial reuse |
| CDC (NCHS) | US public domain | none | Socrata API; life-expectancy race/sex gaps, overdose by state |
| GSS | GSS/NORC (free) | none | 570 MB Stata cumulative; weighted social trends (religion/sex/happiness/trust/socializing) by age group |
| BLS | US public domain | optional | keyless v1 = 10yr; key (v2) = full range |
| EIA | US public domain | **required** | `EIA_API_KEY` |
| US Census | US public domain | **required** | `CENSUS_API_KEY`; ACS state population |
| BEA | US public domain | **required** | `BEA_API_KEY`; state per-capita income |

Keys live in `.env` (gitignored). Register (all free, instant): EIA
https://www.eia.gov/opendata/register.php · Census
https://api.census.gov/data/key_signup.html · BEA https://apps.bea.gov/API/signup/
· BLS (optional) https://data.bls.gov/registrationEngine/. Extractors without a
required key print a notice and no-op, so the pipeline still runs.

Gapminder was evaluated but deferred: its programmatic data (open-numbers DDF)
mixes many third-party sub-sources with their own licenses (the same trap as
OWID), so a license-clean extractor needs per-indicator source vetting first.

### Feed diversity (Stage 3 selection)

`select_diverse()` stops one source or indicator from dominating: it caps each
indicator to `--max-per-indicator` (default 40) of its best series, then
**round-robins across sources** so every source appears and they interleave in
the feed. Expanding World Bank from 25 → all economies plus this selection took
the feed from 972/28 (OWID/WB) to a balanced ~420/420/80/40/40 across all five
sources.

## License safety (built into the pipeline)

Every extractor checks each indicator's **source** field against a restricted-source
keyword list (`IEA`, `IRENA`, `WHO`) and **excludes flagged series from the data
that flows downstream** — they never reach a card. `generate_cards.py` also drops
any `license_risk == True` row as a belt-and-suspenders check.

- **World Bank** indicators are CC BY 4.0 *unless* the underlying source is
  restricted. Real example caught by the flag: `EN.GHG.CO2.PC.CE.AR5` (CO₂ per
  capita) is served by the World Bank but **sourced from IEA/EDGAR** — correctly
  flagged for review. Several WHO/UNICEF co-published health indicators are
  flagged too.
- **OWID** data is CC BY, but charts "based on" a third party keep that provider's
  license. The OWID extractor reads each chart's citation metadata and flags
  charts whose citation mentions a restricted source (e.g. `electric-car-sales-share`
  → IEA, `solar-pv-cumulative-capacity` → IRENA).

Attribution strings are generated per source in the format each provider requires
(World Bank: `The World Bank: <indicator>: <org> (CC BY 4.0).`; OWID: the full
`citationLong` + `Retrieved from <grapher URL>`).

## Licensing: `commercial_ok` and free vs. paid

Every chart carries a **`commercial_ok`** flag (in `*_meta.csv`, `ranked_series.csv`,
and each card in `cards.json`):

- `commercial_ok = True` — freely/permissively licensed (CC BY, CC0, US public
  domain). Safe to sell.
- `commercial_ok = False` — non-commercial-only source (WHO Global Health
  Observatory, IEA, IRENA — the `license_risk` sub-sources). Usable in a **free**
  app, not a paid one.

`generate_cards.py` includes everything by default and tags it (free-app mode).
Pass **`--commercial-only`** to keep just `commercial_ok = True` charts for a paid
build. This is the single column to filter on if the app ever monetizes.

Not unlocked even when free (proprietary / restrictive, excluded entirely):
Gallup World Poll (happiness/loneliness), V-Dem (democracy indices), Statista and
journalistic sources, and music/streaming data.

## Anti-hallucination guarantee (Stage 3)

The headline number in every hook is **computed in Python from the data**, never
written by the model. `generate_cards.py`:

1. Derives one defensible headline number (multiplier / % change / absolute end
   value) from the ranked series — and uses honest "reached X, up from near-zero"
   framing for series that start at zero, where a % change would be a meaningless
   artifact.
2. Passes that pre-formatted number to the model as a fixed token it must
   reproduce **verbatim**.
3. After generation, verifies the exact digits appear in the hook
   (`number_in_hook`). If the model alters the number or runs long, it retries,
   then falls back to a deterministic, number-correct sentence. No card ships
   with an unverified number.

## Bugs fixed running against real (vs. synthetic) API data

- **World Bank API flakiness** — intermittent read timeouts and bare `400`s on
  valid requests. Added a retrying `requests.Session` plus manual 400-retry.
- **Archived indicator** — `EN.ATM.CO2E.PC` was deleted/archived by the World
  Bank (now returns "indicator not found"); swapped to the current
  `EN.GHG.CO2.PC.CE.AR5`.
- **Near-zero denominator blowups** — series starting at ~0.0001 produced absurd
  "23,029,948% change" values. Floored the denominator at 1% of series peak.
- **Non-country-shaped OWID charts** — some OWID charts index `Entity` by
  category (e.g. technology names), not country, and have no ISO `Code` column.
  Detected and skipped rather than crashing.
- **Categorical indicator** — OWID's `political-regime` is an ordinal 0–3 code;
  %-change math on it is meaningless. Added a categorical-indicator detector.
- **Source-label merge bug** — `combine_and_rank.py` labeled OWID `"OWID"` while
  the meta CSV used `"Our World in Data"`, silently nulling all attribution.
  Standardized the labels.

## iOS app (SwiftUI swipe feed)

`NextCharts.xcodeproj` is a SwiftUI app that renders `cards.json` as a
TikTok-style vertical paging feed. Each card shows the live OWID grapher chart
(via `WKWebView`) with the hook, context line, and attribution overlaid; World
Bank cards (no web embed) get a native fallback card.

- Source: `NextCharts/` (`NextChartsApp`, `ContentView` feed, `CardView`,
  `ChartWebView`, `Card` model). Uses Xcode 16+ file-system-synchronized groups,
  so new files in `NextCharts/` are picked up automatically.
- The app reads a **bundled copy** at `NextCharts/cards.json`. After
  regenerating the pipeline output, refresh it: `cp data/cards.json NextCharts/cards.json`.

### Build & run on the simulator

```bash
# NOTE: the iPhone 16 simulators are on iOS 18.0, but "OS:latest" resolves to
# 26.5 (iPhone 17 only) — so you MUST pin OS=18.0 or the destination won't match.
xcodebuild -scheme NextCharts \
  -destination 'platform=iOS Simulator,name=iPhone 16,OS=18.0' \
  -configuration Debug build

DEV="iPhone 16"
xcrun simctl boot "$DEV"; open -a Simulator
APP=$(find ~/Library/Developer/Xcode/DerivedData -path '*Debug-iphonesimulator/NextCharts.app' | head -1)
xcrun simctl install "$DEV" "$APP"
xcrun simctl launch "$DEV" com.nextcharts.app
```

## Next sources (not yet wired)

OECD, Pew, Gapminder, US federal agencies (Census/BLS/BEA/EIA/CDC) — add as new
`extract_*.py` scripts following the same `*_raw.csv` + `*_meta.csv` +
license-flag pattern, then include them in `combine_and_rank.py`.
