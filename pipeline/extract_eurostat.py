"""
NextCharts Pipeline — Stage 1f: Extraction (Eurostat).
Pulls annual time series from the Eurostat REST API (JSON-stat, no API key).

License: Eurostat content is free to reuse (CC BY 4.0-equivalent) WITH a
commercial caveat baked into this extractor: we keep ONLY EU27 + EFTA economies
(and EU/euro-area aggregates) and strip everything else — candidate/neighbour
countries served by the same API are not cleared for commercial reuse here.

JSON-stat: `value` is a sparse {flat_index: number} map; we decode each flat
index back to (geo, time) using the dataset's dimension `id`/`size` order.

Run locally: python extract_eurostat.py
Requires: pip install requests pandas
Output: ./data/eurostat_raw.csv, ./data/eurostat_meta.csv
"""

import time
import requests
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

BASE = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"

# EU27 members + EFTA + EU/euro-area aggregates. Anything else (TR, RS, UK, …)
# is dropped for commercial-licensing safety.
EU27 = {"BE", "BG", "CZ", "DK", "DE", "EE", "IE", "EL", "ES", "FR", "HR", "IT",
        "CY", "LV", "LT", "LU", "HU", "MT", "NL", "AT", "PL", "PT", "RO", "SI",
        "SK", "FI", "SE"}
EFTA = {"IS", "LI", "NO", "CH"}
AGGREGATES = {"EU27_2020", "EU28", "EA", "EA12", "EA19", "EA20", "EA21"}
ALLOWED_GEO = EU27 | EFTA | AGGREGATES

EUROSTAT_INDICATORS = [
    {
        "indicator_code": "EUROSTAT_UNEMP",
        "indicator_name": "Unemployment rate (% of active population)",
        "dataset": "une_rt_a",
        "params": {"sex": "T", "age": "Y15-74", "unit": "PC_ACT"},
    },
    {
        "indicator_code": "EUROSTAT_LIFE_EXP",
        "indicator_name": "Life expectancy at birth (years)",
        "dataset": "demo_mlexpec",
        "params": {"sex": "T", "age": "Y_LT1", "unit": "YR"},
    },
    {
        "indicator_code": "EUROSTAT_HICP",
        "indicator_name": "Inflation, HICP all-items (annual %)",
        "dataset": "prc_hicp_aind",
        "params": {"coicop": "CP00", "unit": "RCH_A_AVG"},
    },
]


def fetch_indicator(cfg: dict) -> pd.DataFrame:
    params = {"format": "JSON", **cfg["params"]}
    resp = requests.get(f"{BASE}/{cfg['dataset']}", params=params, timeout=60)
    resp.raise_for_status()
    js = resp.json()

    dim_ids = js["id"]
    sizes = js["size"]
    # Row-major strides so we can decode each flat index into per-dim indices.
    strides = [1] * len(sizes)
    for i in range(len(sizes) - 2, -1, -1):
        strides[i] = strides[i + 1] * sizes[i + 1]

    geo_pos = dim_ids.index("geo")
    time_pos = dim_ids.index("time")
    # position -> code, and code -> label, for geo and time.
    geo_cat = js["dimension"]["geo"]["category"]
    geo_by_pos = {p: code for code, p in geo_cat["index"].items()}
    geo_labels = geo_cat["label"]
    time_cat = js["dimension"]["time"]["category"]
    time_by_pos = {p: code for code, p in time_cat["index"].items()}

    rows = []
    for flat_str, value in js["value"].items():
        if value is None:
            continue
        flat = int(flat_str)
        geo_idx = (flat // strides[geo_pos]) % sizes[geo_pos]
        time_idx = (flat // strides[time_pos]) % sizes[time_pos]
        geo_code = geo_by_pos[geo_idx]
        if geo_code not in ALLOWED_GEO:
            continue
        try:
            year = int(time_by_pos[time_idx])
        except ValueError:
            continue
        rows.append({
            "indicator_code": cfg["indicator_code"],
            "country_code": geo_code,
            "country_name": geo_labels.get(geo_code, geo_code),
            "year": year,
            "value": float(value),
            "indicator_name": cfg["indicator_name"],
        })
    return pd.DataFrame(rows)


def main():
    print(f"Fetching {len(EUROSTAT_INDICATORS)} Eurostat indicators (EU27+EFTA only)...")
    all_data, meta_rows = [], []
    for cfg in EUROSTAT_INDICATORS:
        print(f"  -> {cfg['indicator_code']} ({cfg['indicator_name']})")
        df = fetch_indicator(cfg)
        if df.empty:
            print("     [WARN] no data after filtering — check dataset/params")
            continue
        print(f"     {len(df):,} rows, {df['country_code'].nunique()} economies, "
              f"{df['year'].min()}-{df['year'].max()}")
        all_data.append(df)
        meta_rows.append({
            "indicator_code": cfg["indicator_code"],
            "source": "Eurostat",
            "license": "CC BY 4.0 (EU27/EFTA only)",
            "license_risk": False,
            "attribution_string": "Source: Eurostat.",
            "chart_url": f"https://ec.europa.eu/eurostat/databrowser/view/{cfg['dataset']}",
        })
        time.sleep(0.3)

    if not all_data:
        print("No Eurostat data fetched.")
        return
    pd.concat(all_data, ignore_index=True).to_csv(OUTPUT_DIR / "eurostat_raw.csv", index=False)
    pd.DataFrame(meta_rows).to_csv(OUTPUT_DIR / "eurostat_meta.csv", index=False)
    total = sum(len(d) for d in all_data)
    print(f"\nSaved {total:,} rows to data/eurostat_raw.csv and "
          f"{len(meta_rows)} indicators to data/eurostat_meta.csv")


if __name__ == "__main__":
    main()
