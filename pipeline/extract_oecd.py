"""
NextCharts Pipeline — Stage 1c: Extraction (OECD).
Pulls annual time series from the OECD SDMX-JSON API (no API key required).

OECD Data Explorer / SDMX docs: https://sdmx.oecd.org/public/rest/
License: OECD data is CC BY 4.0. OECD compiles its own statistics, so unlike
World Bank/OWID there's no third-party sub-source license to flag here — but we
keep the same license_risk column (always False) so the schema matches the
other extractors and combine_and_rank.py can merge uniformly.

The SDMX-JSON format is fiddly: observations are keyed by ":"-joined dimension
indices, and dimension labels live in a separate structures block. We fetch the
full series with dimensionAtObservation=AllDimensions and filter in Python to
one clean annual slice per indicator (so each country has a single series),
which is more robust than hand-encoding each dataflow's key order.

Run locally: python extract_oecd.py
Requires: pip install requests pandas
Output: ./data/oecd_raw.csv, ./data/oecd_meta.csv
"""

import requests
import pandas as pd
import time
from pathlib import Path
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://sdmx.oecd.org/public/rest/data"
OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

SESSION = requests.Session()
_retry = Retry(total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504])
SESSION.mount("https://", HTTPAdapter(max_retries=_retry))
HEADERS = {"Accept": "application/vnd.sdmx.data+json"}
REQUEST_TIMEOUT = 60

# Each entry pins one clean annual slice of an OECD dataflow. `filter` selects a
# single combination per country (total sex, all-items, annual, …) so we get one
# series per REF_AREA; if any (country, year) still has duplicates we keep the
# first whose unit is in `prefer`.
OECD_INDICATORS = [
    {
        "indicator_code": "OECD_UNE_RATE",
        "indicator_name": "Harmonised unemployment rate (% of labour force)",
        "dataflow": "OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,1.0",
        "start": 2000,
        "filter": {"FREQ": "A", "SEX": "_T", "AGE": "Y_GE15", "ADJUSTMENT": "Y"},
        "prefer": {},
    },
    {
        "indicator_code": "OECD_CPI_INFL",
        "indicator_name": "Inflation, CPI all-items (annual %)",
        "dataflow": "OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0",
        "start": 2000,
        "filter": {"FREQ": "A", "METHODOLOGY": "N", "MEASURE": "CPI",
                   "EXPENDITURE": "_T", "ADJUSTMENT": "N", "TRANSFORMATION": "GY"},
        "prefer": {"UNIT_MEASURE": ["PA", "PC"]},
    },
]


def attribution_for(indicator_name: str) -> str:
    """OECD's requested citation format (see seed CSV)."""
    return (f"OECD ({pd.Timestamp.now():%Y}), {indicator_name}, "
            f"https://data-explorer.oecd.org (CC BY 4.0).")


def fetch_indicator(cfg: dict) -> pd.DataFrame:
    """Fetch one OECD dataflow and reduce it to a tidy (country, year, value)
    frame for the single slice described by cfg['filter']."""
    url = f"{BASE_URL}/{cfg['dataflow']}/all"
    params = {"startPeriod": cfg["start"], "dimensionAtObservation": "AllDimensions"}
    resp = SESSION.get(url, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()

    structure = payload["data"]["structures"][0]
    dims = structure["dimensions"]["observation"]
    # Per dimension position: ordered list of (id, name) so we can decode keys.
    dim_values = [[(v["id"], v.get("name", v["id"])) for v in d["values"]] for d in dims]
    dim_ids = [d["id"] for d in dims]
    pos = {dim_id: i for i, dim_id in enumerate(dim_ids)}

    observations = payload["data"]["dataSets"][0]["observations"]
    flt = cfg["filter"]
    prefer = cfg.get("prefer", {})

    # (country_code, year) -> dict with value/name/rank. A more-preferred unit
    # (lower rank) wins if cfg['filter'] didn't fully collapse to one series.
    best: dict[tuple[str, int], dict] = {}

    for key, obs in observations.items():
        idx = [int(i) for i in key.split(":")]
        coord = {dim_ids[i]: dim_values[i][idx[i]] for i in range(len(idx))}

        if any(coord[dim][0] != want for dim, want in flt.items() if dim in coord):
            continue

        ref_id, ref_name = coord["REF_AREA"]
        period_id, _ = coord["TIME_PERIOD"]
        try:
            year = int(period_id[:4])
        except (ValueError, TypeError):
            continue
        value = obs[0]
        if value is None:
            continue

        rank = 0
        for dim, order in prefer.items():
            uid = coord.get(dim, ("", ""))[0]
            rank = order.index(uid) if uid in order else len(order)

        cur = best.get((ref_id, year))
        if cur is None or rank < cur["rank"]:
            best[(ref_id, year)] = {"value": float(value), "name": ref_name, "rank": rank}

    rows = [
        {
            "indicator_code": cfg["indicator_code"],
            "country_code": ref_id,
            "country_name": rec["name"],
            "year": year,
            "value": rec["value"],
            "indicator_name": cfg["indicator_name"],
        }
        for (ref_id, year), rec in best.items()
    ]
    return pd.DataFrame(rows)


def main():
    print(f"Fetching {len(OECD_INDICATORS)} OECD indicators...")
    all_data, meta_rows = [], []
    for cfg in OECD_INDICATORS:
        print(f"  -> {cfg['indicator_code']} ({cfg['indicator_name']})")
        df = fetch_indicator(cfg)
        if df.empty:
            print("     [WARN] no data after filtering — check dataflow/filter")
            continue
        print(f"     {len(df):,} rows, {df['country_code'].nunique()} countries, "
              f"{df['year'].min()}-{df['year'].max()}")
        all_data.append(df)
        meta_rows.append({
            "indicator_code": cfg["indicator_code"],
            "source": "OECD",
            "license": "CC BY 4.0",
            "license_risk": False,
            "attribution_string": attribution_for(cfg["indicator_name"]),
            "chart_url": "https://data-explorer.oecd.org",
        })
        time.sleep(0.3)

    if not all_data:
        print("No OECD data fetched.")
        return

    combined = pd.concat(all_data, ignore_index=True)
    combined.to_csv(OUTPUT_DIR / "oecd_raw.csv", index=False)
    pd.DataFrame(meta_rows).to_csv(OUTPUT_DIR / "oecd_meta.csv", index=False)
    print(f"\nSaved {len(combined):,} rows to data/oecd_raw.csv "
          f"and {len(meta_rows)} indicators to data/oecd_meta.csv")


if __name__ == "__main__":
    main()
