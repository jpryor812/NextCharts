"""
NextCharts Pipeline — Stage 1k: Extraction (FAO / FAOSTAT).
Pulls per-capita daily food supply (kcal/capita/day) by country from FAO's Food
Balance Sheets.

License: CC BY 4.0 (FAOSTAT). Credit FAO.

FAOSTAT's JSON API (fenixservices) is frequently down (HTTP 521), so this reads
the official bulk distribution instead: a normalized CSV inside a zip. The zip
is ~55 MB; we cache it under data/ so re-runs don't re-download.

Run locally: python extract_faostat.py
Requires: pip install requests pandas
Output: ./data/faostat_raw.csv, ./data/faostat_meta.csv
"""

import zipfile
import requests
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

BULK_URL = ("https://bulks-faostat.fao.org/production/"
            "FoodBalanceSheets_E_All_Data_(Normalized).zip")
CACHE_ZIP = OUTPUT_DIR / "_faostat_fbs.zip"
CSV_NAME = "FoodBalanceSheets_E_All_Data_(Normalized).csv"

ELEMENT_CODE = 664    # Food supply (kcal/capita/day)
ITEM_CODE = 2901      # Grand Total
# FAOSTAT area codes >= 5000 are regional/economic aggregates (World, Africa,
# income groups); keep only individual countries below that.
MAX_COUNTRY_AREA_CODE = 5000

INDICATOR_CODE = "FAO_FOOD_SUPPLY"
INDICATOR_NAME = "Food supply (kcal/capita/day)"


def ensure_zip() -> Path:
    if CACHE_ZIP.exists() and CACHE_ZIP.stat().st_size > 1_000_000:
        return CACHE_ZIP
    print("  downloading FAOSTAT Food Balance Sheets bulk (~55 MB)...")
    with requests.get(BULK_URL, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(CACHE_ZIP, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
    return CACHE_ZIP


def main():
    print("Fetching FAOSTAT food supply per capita...")
    zip_path = ensure_zip()
    z = zipfile.ZipFile(zip_path)

    keep = []
    cols = ["Area Code", "Area", "Item Code", "Element Code", "Year", "Value"]
    for chunk in pd.read_csv(z.open(CSV_NAME), encoding="latin-1",
                             usecols=cols, chunksize=200_000):
        sub = chunk[(chunk["Element Code"] == ELEMENT_CODE)
                    & (chunk["Item Code"] == ITEM_CODE)
                    & (chunk["Area Code"] < MAX_COUNTRY_AREA_CODE)]
        if not sub.empty:
            keep.append(sub)

    if not keep:
        print("No FAOSTAT rows matched — check element/item codes.")
        return

    d = pd.concat(keep, ignore_index=True).dropna(subset=["Value"])
    out = pd.DataFrame({
        "indicator_code": INDICATOR_CODE,
        "country_code": d["Area Code"].astype(str),
        "country_name": d["Area"],
        "year": d["Year"].astype(int),
        "value": d["Value"].astype(float),
        "indicator_name": INDICATOR_NAME,
    })
    out.to_csv(OUTPUT_DIR / "faostat_raw.csv", index=False)
    pd.DataFrame([{
        "indicator_code": INDICATOR_CODE,
        "source": "FAOSTAT",
        "license": "CC BY 4.0",
        "license_risk": False,
        "attribution_string": "Source: FAO, FAOSTAT Food Balance Sheets (CC BY 4.0).",
        "chart_url": "https://www.fao.org/faostat/en/#data/FBS",
    }]).to_csv(OUTPUT_DIR / "faostat_meta.csv", index=False)
    print(f"Saved {len(out):,} rows ({out['country_code'].nunique()} countries, "
          f"{out['year'].min()}-{out['year'].max()}) to data/faostat_raw.csv")


if __name__ == "__main__":
    main()
