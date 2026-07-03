"""
NextCharts Pipeline — Stage 1d: Extraction (US Bureau of Labor Statistics).

BLS data is US Government public domain (no license restriction, no attribution
legally required — we still credit BLS as the source). Pulls the unemployment
rate for the US national series + all 50 states, so one indicator yields ~51
comparable series (good cross-entity diversity for the ranker).

API: https://api.bls.gov/publicAPI/v2/timeseries/data/  (POST JSON)
  - With a free registration key (BLS_API_KEY in .env): v2, 500 req/day, 20 yrs.
  - Without a key: falls back to v1 (25 req/day, 10 yrs, 25 series/request).
    Register: https://data.bls.gov/registrationEngine/

NOTE: monthly series are averaged to an annual value per year.

Run locally: python extract_bls.py
Requires: pip install requests pandas python-dotenv
Output: ./data/bls_raw.csv, ./data/bls_meta.csv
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

API_V2 = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
API_V1 = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
START_YEAR, END_YEAR = 2005, 2024

# State FIPS -> (postal code, name). BLS state unemployment-rate series id is
# LASST{fips}0000000000003 (Local Area Unemployment Statistics, statewide, rate).
STATES = {
    "01": ("AL", "Alabama"), "02": ("AK", "Alaska"), "04": ("AZ", "Arizona"),
    "05": ("AR", "Arkansas"), "06": ("CA", "California"), "08": ("CO", "Colorado"),
    "09": ("CT", "Connecticut"), "10": ("DE", "Delaware"), "12": ("FL", "Florida"),
    "13": ("GA", "Georgia"), "15": ("HI", "Hawaii"), "16": ("ID", "Idaho"),
    "17": ("IL", "Illinois"), "18": ("IN", "Indiana"), "19": ("IA", "Iowa"),
    "20": ("KS", "Kansas"), "21": ("KY", "Kentucky"), "22": ("LA", "Louisiana"),
    "23": ("ME", "Maine"), "24": ("MD", "Maryland"), "25": ("MA", "Massachusetts"),
    "26": ("MI", "Michigan"), "27": ("MN", "Minnesota"), "28": ("MS", "Mississippi"),
    "29": ("MO", "Missouri"), "30": ("MT", "Montana"), "31": ("NE", "Nebraska"),
    "32": ("NV", "Nevada"), "33": ("NH", "New Hampshire"), "34": ("NJ", "New Jersey"),
    "35": ("NM", "New Mexico"), "36": ("NY", "New York"), "37": ("NC", "North Carolina"),
    "38": ("ND", "North Dakota"), "39": ("OH", "Ohio"), "40": ("OK", "Oklahoma"),
    "41": ("OR", "Oregon"), "42": ("PA", "Pennsylvania"), "44": ("RI", "Rhode Island"),
    "45": ("SC", "South Carolina"), "46": ("SD", "South Dakota"), "47": ("TN", "Tennessee"),
    "48": ("TX", "Texas"), "49": ("UT", "Utah"), "50": ("VT", "Vermont"),
    "51": ("VA", "Virginia"), "53": ("WA", "Washington"), "54": ("WV", "West Virginia"),
    "55": ("WI", "Wisconsin"), "56": ("WY", "Wyoming"),
}

INDICATOR_CODE = "BLS_UNEMP_RATE"
INDICATOR_NAME = "Unemployment rate (%)"

# Each LAUS measure: state series id suffix + national CPS (LNS) series + labels.
MEASURES = [
    {"suffix": "003", "natl": "LNS14000000", "code": "BLS_UNEMP_RATE",
     "name": "Unemployment rate (%)"},
    {"suffix": "008", "natl": "LNS11300000", "code": "BLS_LFPR",
     "name": "Labor force participation rate (%)"},
    {"suffix": "007", "natl": "LNS12300000", "code": "BLS_EMP_POP",
     "name": "Employment-population ratio (%)"},
]


def build_series_map() -> dict[str, tuple[str, str, str]]:
    """series_id -> (indicator_code, entity_code, entity_name), across all measures
    for the US national series + every state."""
    series = {}
    for m in MEASURES:
        series[m["natl"]] = (m["code"], "USA", "United States")
        for fips, (postal, name) in STATES.items():
            series[f"LASST{fips}0000000000{m['suffix']}"] = (m["code"], postal, name)
    return series


INDICATOR_NAMES = {m["code"]: m["name"] for m in MEASURES}


def _post(url: str, payload: dict) -> dict:
    resp = requests.post(url, json=payload, timeout=60)
    resp.raise_for_status()
    return resp.json()


def fetch_batch(series_ids: list[str], key: str | None) -> tuple[dict, str | None]:
    """Returns (body, effective_key). If a key is supplied but rejected as
    invalid, fall back to the keyless v1 API (10-year window) rather than
    aborting — a bad key shouldn't drop BLS from the whole pipeline."""
    base = {"seriesid": series_ids, "startyear": str(START_YEAR), "endyear": str(END_YEAR)}
    if key:
        body = _post(API_V2, {**base, "registrationkey": key})
        msg = " ".join(body.get("message", []))
        if body.get("status") == "REQUEST_SUCCEEDED":
            return body, key
        if "invalid" in msg.lower() or "key" in msg.lower():
            print(f"     [WARN] BLS key rejected ({msg.strip()}); falling back to keyless v1.")
            key = None
        else:
            raise RuntimeError(f"BLS API: {body.get('status')} {msg}")
    body = _post(API_V1, base)
    if body.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError(f"BLS API: {body.get('status')} {body.get('message')}")
    return body, None


def main():
    key = os.environ.get("BLS_API_KEY") or None
    series_map = build_series_map()
    ids = list(series_map.keys())

    # Probe the key with a single series first; fetch_batch downgrades to keyless
    # if it's rejected. This fixes the batch size (keyless v1 caps at 25/request)
    # before we start the real run.
    if key:
        _, key = fetch_batch(ids[:1], key)
    batch_size = 50 if key else 25
    print(f"Fetching BLS unemployment for {len(ids)} series "
          f"({'v2 with key' if key else 'v1 keyless — 25 series/request, 10yr'})...")

    rows = []
    for i in range(0, len(ids), batch_size):
        batch = ids[i:i + batch_size]
        body, _ = fetch_batch(batch, key)
        for s in body["Results"]["series"]:
            code, entity_code, entity_name = series_map[s["seriesID"]]
            # Average the monthly observations within each year.
            by_year: dict[int, list[float]] = {}
            for obs in s["data"]:
                if obs.get("period", "").startswith("M") and obs["period"] != "M13":
                    by_year.setdefault(int(obs["year"]), []).append(float(obs["value"]))
            for year, vals in by_year.items():
                rows.append({
                    "indicator_code": code,
                    "country_code": entity_code,
                    "country_name": entity_name,
                    "year": year,
                    "value": round(sum(vals) / len(vals), 2),
                    "indicator_name": INDICATOR_NAMES[code],
                })
        time.sleep(0.5)

    if not rows:
        print("No BLS data returned.")
        return

    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_DIR / "bls_raw.csv", index=False)
    pd.DataFrame([{
        "indicator_code": m["code"],
        "source": "BLS",
        "license": "US public domain",
        "license_risk": False,
        "attribution_string": "Source: U.S. Bureau of Labor Statistics.",
        "chart_url": "https://www.bls.gov/cps/",
    } for m in MEASURES]).to_csv(OUTPUT_DIR / "bls_meta.csv", index=False)
    print(f"Saved {len(df):,} rows ({df['indicator_code'].nunique()} indicators, "
          f"{df['country_code'].nunique()} entities) to data/bls_raw.csv")


if __name__ == "__main__":
    main()
