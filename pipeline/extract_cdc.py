"""
NextCharts Pipeline — Stage 1g: Extraction (US CDC / NCHS).
Pulls US life expectancy at birth (1900–present) from the CDC NCHS dataset via
the Socrata Open Data API (no API key needed for moderate use).

License: US Government public domain. We credit CDC/NCHS as the source.

To make this more than a single national line, we treat each demographic
breakdown (overall, by sex, and by race) as its own comparable "entity" — the
White vs. Black life-expectancy gap and the male/female gap are some of the
strongest stories in the dataset.

Run locally: python extract_cdc.py
Requires: pip install requests pandas
Output: ./data/cdc_raw.csv, ./data/cdc_meta.csv
"""

import requests
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

DATASET_URL = "https://data.cdc.gov/resource/w9j2-ggv5.json"
INDICATOR_CODE = "CDC_LIFE_EXP"
INDICATOR_NAME = "Life expectancy at birth (years)"

# (race, sex) breakdowns to keep, each becomes one series with a readable label.
BREAKDOWNS = [
    ("All Races", "Both Sexes", "US-ALL", "United States"),
    ("All Races", "Male", "US-M", "United States (male)"),
    ("All Races", "Female", "US-F", "United States (female)"),
    ("White", "Both Sexes", "US-WHITE", "United States (White)"),
    ("Black", "Both Sexes", "US-BLACK", "United States (Black)"),
]


# Drug-overdose deaths by state (VSRR). Monthly 12-month-ending rolling counts;
# we take December (= calendar-year total) as the annual value per state.
OVERDOSE_URL = "https://data.cdc.gov/resource/xkb8-kh2a.json"
OVERDOSE_CODE = "CDC_OVERDOSE"
OVERDOSE_NAME = "Drug overdose deaths (12-month total)"


def fetch_life_expectancy() -> list[dict]:
    resp = requests.get(DATASET_URL, params={"$limit": 50000}, timeout=60)
    resp.raise_for_status()
    wanted = {(r, s): (code, name) for r, s, code, name in BREAKDOWNS}
    rows = []
    for rec in resp.json():
        key = (rec.get("race"), rec.get("sex"))
        if key not in wanted:
            continue
        val = rec.get("average_life_expectancy")
        if val in (None, ""):
            continue
        code, name = wanted[key]
        rows.append({
            "indicator_code": INDICATOR_CODE, "country_code": code, "country_name": name,
            "year": int(rec["year"]), "value": float(val), "indicator_name": INDICATOR_NAME,
        })
    return rows


def fetch_overdose() -> list[dict]:
    """State drug-overdose deaths per year (December 12-month-ending total)."""
    resp = requests.get(OVERDOSE_URL, params={
        "$where": "indicator='Number of Drug Overdose Deaths' AND month='December'",
        "$limit": 50000,
    }, timeout=60)
    resp.raise_for_status()
    rows = []
    for rec in resp.json():
        val = rec.get("data_value")
        code = rec.get("state")
        if val in (None, "") or not code or code in ("US", "YC"):  # drop national + NYC dup
            continue
        rows.append({
            "indicator_code": OVERDOSE_CODE,
            "country_code": code,
            "country_name": rec.get("state_name", code),
            "year": int(rec["year"]),
            "value": float(str(val).replace(",", "")),
            "indicator_name": OVERDOSE_NAME,
        })
    return rows


def main():
    print("Fetching CDC/NCHS life expectancy + drug-overdose deaths by state...")
    rows = fetch_life_expectancy() + fetch_overdose()
    if not rows:
        print("No CDC data returned.")
        return

    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_DIR / "cdc_raw.csv", index=False)
    meta = [
        {"indicator_code": INDICATOR_CODE, "source": "CDC (NCHS)", "license": "US public domain",
         "license_risk": False,
         "attribution_string": "Source: U.S. CDC, National Center for Health Statistics.",
         "chart_url": "https://data.cdc.gov/NCHS/NCHS-Death-rates-and-life-expectancy-at-birth/w9j2-ggv5"},
        {"indicator_code": OVERDOSE_CODE, "source": "CDC (NCHS)", "license": "US public domain",
         "license_risk": False,
         "attribution_string": "Source: U.S. CDC, National Center for Health Statistics (VSRR).",
         "chart_url": "https://data.cdc.gov/NCHS/VSRR-Provisional-Drug-Overdose-Death-Counts/xkb8-kh2a"},
    ]
    pd.DataFrame(meta).to_csv(OUTPUT_DIR / "cdc_meta.csv", index=False)
    print(f"Saved {len(df):,} rows ({df['indicator_code'].nunique()} indicators, "
          f"{df['country_code'].nunique()} entities) to data/cdc_raw.csv")


if __name__ == "__main__":
    main()
