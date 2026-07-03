"""
NextCharts Pipeline — Stage 1e: Extraction (US Energy Information Administration).

EIA data is US Government public domain. Pulls annual energy-related CO2
emissions per US state, so one indicator yields ~50 comparable series.

API: https://api.eia.gov/v2/  (v2 REST, JSON). REQUIRES a free API key.
  Register (instant): https://www.eia.gov/opendata/register.php
  Put it in .env as EIA_API_KEY.

⚠️ UNVERIFIED: unlike the other extractors, this one has not been run against
the live API yet (no key was available at build time). The route and facet IDs
below follow EIA's v2 docs but should be confirmed on first run with a key —
if a facet id is wrong the API returns an empty data array rather than erroring.

Run locally: python extract_eia.py
Requires: pip install requests pandas python-dotenv
Output: ./data/eia_raw.csv, ./data/eia_meta.csv
"""

import os
import time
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

BASE = "https://api.eia.gov/v2"
START_YEAR, END_YEAR = 2000, 2022

# State-level energy-related CO2 emissions, all sectors + all fuels, annual.
# (sectorId "TT" = total of all sectors, fuelId "TO" = all fuels — confirm on
# first run; EIA's facet browser lists valid ids per route.)
INDICATOR = {
    "indicator_code": "EIA_CO2_STATE",
    "indicator_name": "Energy-related CO2 emissions (million metric tons)",
    "route": "co2-emissions/co2-emissions-aggregates/data/",
    "facets": {"sectorId": "TT", "fuelId": "TO"},
    "data_col": "value",
}

# US aggregate row EIA returns alongside states — keep it as its own series.
US_STATE_ID = "US"


def fetch_indicator(cfg: dict, key: str) -> pd.DataFrame:
    url = f"{BASE}/{cfg['route']}"
    rows, offset, length = [], 0, 5000
    while True:
        params = {
            "api_key": key,
            "frequency": "annual",
            "data[0]": cfg["data_col"],
            "start": str(START_YEAR),
            "end": str(END_YEAR),
            "offset": offset,
            "length": length,
        }
        for facet, val in cfg["facets"].items():
            params[f"facets[{facet}][]"] = val
        resp = requests.get(url, params=params, timeout=60)
        resp.raise_for_status()
        body = resp.json()
        data = body.get("response", {}).get("data", [])
        if not data:
            break
        for d in data:
            value = d.get(cfg["data_col"])
            state_id = d.get("stateId")
            if value is None or state_id is None:
                continue
            rows.append({
                "indicator_code": cfg["indicator_code"],
                "country_code": state_id,
                "country_name": d.get("stateDescription", state_id),
                "year": int(d["period"]),
                "value": float(value),
                "indicator_name": cfg["indicator_name"],
            })
        total = int(body["response"].get("total", 0))
        offset += length
        if offset >= total:
            break
        time.sleep(0.3)
    return pd.DataFrame(rows)


def main():
    key = os.environ.get("EIA_API_KEY")
    if not key:
        print("EIA_API_KEY not set. Register free at "
              "https://www.eia.gov/opendata/register.php and add it to .env.")
        return

    print(f"Fetching EIA: {INDICATOR['indicator_name']}...")
    df = fetch_indicator(INDICATOR, key)
    if df.empty:
        print("No EIA data returned — verify the route/facet ids in INDICATOR.")
        return

    df.to_csv(OUTPUT_DIR / "eia_raw.csv", index=False)
    pd.DataFrame([{
        "indicator_code": INDICATOR["indicator_code"],
        "source": "EIA",
        "license": "US public domain",
        "license_risk": False,
        "attribution_string": "Source: U.S. Energy Information Administration (EIA).",
        "chart_url": "https://www.eia.gov/environment/emissions/state/",
    }]).to_csv(OUTPUT_DIR / "eia_meta.csv", index=False)
    print(f"Saved {len(df):,} rows ({df['country_code'].nunique()} states) to data/eia_raw.csv")


if __name__ == "__main__":
    main()
