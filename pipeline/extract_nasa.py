"""
NextCharts Pipeline — Stage 1l: Extraction (NASA GISS / GISTEMP).
Pulls the GISTEMP v4 land-ocean temperature anomaly (global + hemispheres),
annual mean.

License: US Government public domain (NASA GISS). Credit NASA GISS.

⚠️ Built but NOT verified in the dev sandbox: data.giss.nasa.gov was unreachable
from that network (connection timeout). The CSV layout below matches GISTEMP v4
(a title row, then a header row, then Year + monthly columns + the annual J-D
column, with missing values written as '***'). Run on a network that can reach
NASA to confirm.

Run locally: python extract_nasa.py
Requires: pip install requests pandas
Output: ./data/nasa_raw.csv, ./data/nasa_meta.csv
"""

import io
import requests
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

BASE = "https://data.giss.nasa.gov/gistemp/tabledata_v4/{file}"
SERIES = [
    ("GLB.Ts+dSST.csv", "GLOBAL", "Global"),
    ("NH.Ts+dSST.csv", "NHEM", "Northern Hemisphere"),
    ("SH.Ts+dSST.csv", "SHEM", "Southern Hemisphere"),
]

INDICATOR_CODE = "NASA_GISTEMP"
INDICATOR_NAME = "Temperature anomaly (°C vs 1951-1980 avg)"


def fetch_series(file: str, code: str, name: str) -> pd.DataFrame:
    resp = requests.get(BASE.format(file=file),
                        headers={"User-Agent": "NextCharts/1.0"}, timeout=60)
    resp.raise_for_status()
    # First line is a title; real header (Year,Jan,...,J-D,...) is the second line.
    df = pd.read_csv(io.StringIO(resp.text), skiprows=1)
    df = df[["Year", "J-D"]].rename(columns={"J-D": "value"})
    df["value"] = pd.to_numeric(df["value"], errors="coerce")  # '***' -> NaN
    df = df.dropna(subset=["value"])
    df["indicator_code"] = INDICATOR_CODE
    df["indicator_name"] = INDICATOR_NAME
    df["country_code"] = code
    df["country_name"] = name
    df = df.rename(columns={"Year": "year"})
    return df[["indicator_code", "country_code", "country_name", "year", "value", "indicator_name"]]


def main():
    print("Fetching NASA GISTEMP temperature anomaly...")
    frames = []
    for file, code, name in SERIES:
        try:
            frames.append(fetch_series(file, code, name))
            print(f"  {name}: ok")
        except Exception as e:
            print(f"  [WARN] {name} failed: {e}")
    if not frames:
        print("No NASA data fetched (host reachable?).")
        return
    combined = pd.concat(frames, ignore_index=True)
    combined.to_csv(OUTPUT_DIR / "nasa_raw.csv", index=False)
    pd.DataFrame([{
        "indicator_code": INDICATOR_CODE,
        "source": "NASA GISS",
        "license": "US public domain",
        "license_risk": False,
        "attribution_string": "Source: NASA Goddard Institute for Space Studies (GISTEMP v4).",
        "chart_url": "https://data.giss.nasa.gov/gistemp/",
    }]).to_csv(OUTPUT_DIR / "nasa_meta.csv", index=False)
    print(f"Saved {len(combined):,} rows ({combined['country_code'].nunique()} series, "
          f"{combined['year'].min()}-{combined['year'].max()}) to data/nasa_raw.csv")


if __name__ == "__main__":
    main()
