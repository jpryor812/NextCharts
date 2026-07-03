"""
NextCharts Pipeline — Stage 1h: Extraction (US Bureau of Economic Analysis).
Pulls per-capita personal income by US state (annual) from the BEA Regional API.

License: US Government public domain. Credit BEA as source.

API: https://apps.bea.gov/api/data  (REQUIRES a free key, BEA_API_KEY in .env)
  Register (instant): https://apps.bea.gov/API/signup/

⚠️ UNVERIFIED: not yet run against the live API (no key at build time). The
dataset/table/line-code below follow BEA's Regional API docs; confirm on first
run — BEA returns an error object (not an HTTP error) if a parameter is off.

Run locally: python extract_bea.py
Requires: pip install requests pandas python-dotenv
Output: ./data/bea_raw.csv, ./data/bea_meta.csv
"""

import os
import requests
import pandas as pd
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

BASE = "https://apps.bea.gov/api/data"
INDICATOR_CODE = "BEA_PCPI"
INDICATOR_NAME = "Per capita personal income (US$)"

# BEA Regional dataset: SAINC1 table, LineCode 3 = per-capita personal income.
PARAMS = {
    "method": "GetData",
    "datasetname": "Regional",
    "TableName": "SAINC1",
    "LineCode": "3",
    "GeoFips": "STATE",      # all states
    "Year": "ALL",
    "ResultFormat": "JSON",
}


def main():
    key = os.environ.get("BEA_API_KEY")
    if not key:
        print("BEA_API_KEY not set. Register free at https://apps.bea.gov/API/signup/ "
              "and add it to .env.")
        return

    print("Fetching BEA per-capita personal income by state...")
    params = {"UserID": key, **PARAMS}
    resp = requests.get(BASE, params=params, timeout=60)
    resp.raise_for_status()
    body = resp.json()

    results = body.get("BEAAPI", {}).get("Results", {})
    if "Error" in results or "Data" not in results:
        print(f"BEA API error: {results.get('Error', results)}")
        return

    rows = []
    for rec in results["Data"]:
        geofips = rec.get("GeoFips", "")
        raw_val = (rec.get("DataValue") or "").replace(",", "")
        if not raw_val.replace(".", "").isdigit():
            continue
        # Keep only the 50 states + DC. BEA state GeoFips are SS000 (01000=Alabama
        # … 56000=Wyoming); the US total is 00000 and BEA regions are 90000+.
        if not (geofips.isdigit() and 1000 <= int(geofips) <= 56999):
            continue
        value = float(raw_val)
        # BEA encodes "no data" (e.g. Alaska/Hawaii pre-statehood) as 0; drop those
        # so they don't show up as a false zero baseline on the chart.
        if value <= 0:
            continue
        # GeoName carries footnote markers like "Alaska *" — strip them.
        name = rec.get("GeoName", geofips).replace(" *", "").strip()
        rows.append({
            "indicator_code": INDICATOR_CODE,
            "country_code": geofips,
            "country_name": name,
            "year": int(rec["TimePeriod"]),
            "value": value,
            "indicator_name": INDICATOR_NAME,
        })

    if not rows:
        print("No BEA data parsed — key may still be activating; re-run shortly.")
        return

    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_DIR / "bea_raw.csv", index=False)
    pd.DataFrame([{
        "indicator_code": INDICATOR_CODE,
        "source": "BEA",
        "license": "US public domain",
        "license_risk": False,
        "attribution_string": "Source: U.S. Bureau of Economic Analysis.",
        "chart_url": "https://www.bea.gov/data/income-saving/personal-income-by-state",
    }]).to_csv(OUTPUT_DIR / "bea_meta.csv", index=False)
    print(f"Saved {len(df):,} rows ({df['country_code'].nunique()} states) to data/bea_raw.csv")


if __name__ == "__main__":
    main()
