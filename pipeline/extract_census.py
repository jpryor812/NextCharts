"""
NextCharts Pipeline — Stage 1i: Extraction (US Census Bureau).
Pulls total population by US state (annual, ACS 1-year) from the Census API.

License: US Government public domain. Credit the US Census Bureau.

API: https://api.census.gov/data/{year}/acs/acs1  (REQUIRES a free key)
  Register (instant): https://api.census.gov/data/key_signup.html
  Put it in .env as CENSUS_API_KEY.

The ACS API is organised one endpoint per year, so we loop years and stitch the
state series together. (ACS 1-year was not released for 2020, so that year is
skipped automatically.)

⚠️ UNVERIFIED: not yet run against the live API (no key at build time). The
variable code (B01003_001E = total population) and geography follow Census docs;
confirm on first run.

Run locally: python extract_census.py
Requires: pip install requests pandas python-dotenv
Output: ./data/census_raw.csv, ./data/census_meta.csv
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

INDICATOR_CODE = "CENSUS_POP"
INDICATOR_NAME = "Population, total"
POP_VAR = "B01003_001E"   # ACS total population
YEARS = range(2010, 2024)


class InvalidKey(Exception):
    pass


def fetch_year(year: int, key: str) -> list[dict]:
    url = f"https://api.census.gov/data/{year}/acs/acs1"
    params = {"get": f"NAME,{POP_VAR}", "for": "state:*", "key": key}
    resp = requests.get(url, params=params, timeout=60, allow_redirects=False)
    # Census redirects bad keys to /data/invalid_key.html instead of erroring.
    if resp.status_code in (301, 302) and "invalid_key" in resp.headers.get("Location", ""):
        raise InvalidKey()
    if resp.status_code != 200:
        # ACS1 not published for some years (e.g. 2020) -> skip quietly.
        return []
    table = resp.json()
    header, *data = table
    name_i, pop_i, fips_i = header.index("NAME"), header.index(POP_VAR), header.index("state")
    rows = []
    for r in data:
        try:
            value = float(r[pop_i])
        except (ValueError, TypeError):
            continue
        rows.append({
            "indicator_code": INDICATOR_CODE,
            "country_code": r[fips_i],          # state FIPS
            "country_name": r[name_i],
            "year": year,
            "value": value,
            "indicator_name": INDICATOR_NAME,
        })
    return rows


def main():
    key = os.environ.get("CENSUS_API_KEY")
    if not key:
        print("CENSUS_API_KEY not set. Register free at "
              "https://api.census.gov/data/key_signup.html and add it to .env.")
        return

    print("Fetching Census state population (ACS 1-year)...")
    rows = []
    try:
        for year in YEARS:
            got = fetch_year(year, key)
            if got:
                print(f"  {year}: {len(got)} states")
                rows.extend(got)
            time.sleep(0.3)
    except InvalidKey:
        print("  [ERROR] Census rejected the key (redirect to invalid_key.html). "
              "Activate it via the email link, then re-run. Skipping Census.")
        return

    if not rows:
        print("No Census data parsed — verify variable code / key.")
        return

    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_DIR / "census_raw.csv", index=False)
    pd.DataFrame([{
        "indicator_code": INDICATOR_CODE,
        "source": "US Census",
        "license": "US public domain",
        "license_risk": False,
        "attribution_string": "Source: U.S. Census Bureau, American Community Survey.",
        "chart_url": "https://www.census.gov/programs-surveys/acs",
    }]).to_csv(OUTPUT_DIR / "census_meta.csv", index=False)
    print(f"Saved {len(df):,} rows ({df['country_code'].nunique()} states, "
          f"{df['year'].min()}-{df['year'].max()}) to data/census_raw.csv")


if __name__ == "__main__":
    main()
