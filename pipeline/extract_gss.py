"""
NextCharts Pipeline — Stage 1m: Extraction (General Social Survey / GSS).
The GSS (NORC at the University of Chicago, NSF-funded) is the source behind the
classic social-trend charts — religious attendance, happiness, sexlessness,
trust, socializing. This is exactly the "Derek Thompson" material.

License: GSS data is freely available to the public. Credit NORC/GSS.
commercial_ok = True.

We download the cumulative Stata file (1972-2024), read only the columns we need,
and compute the survey-weighted (WTSSPS) share meeting each condition, per year —
both nationally and by age group, so the generational divergence shows up as a
time series.

Run locally: python extract_gss.py
Requires: pip install requests pandas
Output: ./data/gss_raw.csv, ./data/gss_meta.csv
"""

import io
import zipfile
import requests
import numpy as np
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

ZIP_URL = "https://gss.norc.org/content/dam/gss/get-the-data/documents/stata/GSS_stata.zip"
CACHE_ZIP = OUTPUT_DIR / "_gss_stata.zip"
DTA_NAME = "gss7224_r3.dta"
WEIGHT = "wtssps"          # GSS-recommended post-stratification weight, all years
MIN_CELL_N = 50           # skip a (year, group) cell with too few respondents

# Each metric: the variable, the "interesting" condition, valid code range, and a
# readable indicator name. Shares are computed as weighted % meeting the condition.
METRICS = [
    {"code": "GSS_NEVER_ATTEND", "var": "attend", "cond": lambda s: s == 0, "valid": (0, 8),
     "name": "Never attend religious services (% of adults)"},
    {"code": "GSS_VERY_HAPPY", "var": "happy", "cond": lambda s: s == 1, "valid": (1, 3),
     "name": "Say they are very happy (% of adults)"},
    {"code": "GSS_NO_SEX_PARTNER", "var": "partners", "cond": lambda s: s == 0, "valid": (0, 8),
     "name": "No sexual partners in the past year (% of adults)"},
    {"code": "GSS_TRUST", "var": "trust", "cond": lambda s: s == 1, "valid": (1, 3),
     "name": "Say most people can be trusted (% of adults)"},
    {"code": "GSS_SEE_FRIENDS", "var": "socfrend", "cond": lambda s: s <= 2, "valid": (1, 7),
     "name": "Socialize with friends weekly or more (% of adults)"},
]

# entity_code, entity_name, age filter (None = all ages)
GROUPS = [
    ("US", "United States", None),
    ("US-18-29", "United States (ages 18-29)", (18, 29)),
    ("US-30-49", "United States (ages 30-49)", (30, 49)),
    ("US-50-64", "United States (ages 50-64)", (50, 64)),
    ("US-65UP", "United States (ages 65+)", (65, 200)),
]


def load_columns() -> pd.DataFrame:
    if not CACHE_ZIP.exists() or CACHE_ZIP.stat().st_size < 1_000_000:
        print("  downloading GSS cumulative Stata file (~45 MB)...")
        r = requests.get(ZIP_URL, timeout=300)
        r.raise_for_status()
        CACHE_ZIP.write_bytes(r.content)
    z = zipfile.ZipFile(CACHE_ZIP)
    tmp = Path("/tmp") / DTA_NAME
    if not tmp.exists():
        z.extract(DTA_NAME, "/tmp")
    cols = ["year", "age", WEIGHT] + [m["var"] for m in METRICS]
    print("  reading columns from the 570 MB Stata file...")
    return pd.read_stata(tmp, columns=cols, convert_categoricals=False)


def weighted_share(df: pd.DataFrame, var: str, cond, valid, w: str) -> pd.DataFrame:
    lo, hi = valid
    d = df[df[var].between(lo, hi)].copy()          # valid responses only
    d["_w"] = d[w].fillna(0)
    d["_hit"] = cond(d[var]).astype(float) * d["_w"]
    g = d.groupby("year").agg(num=("_hit", "sum"), den=("_w", "sum"), n=(var, "size"))
    g = g[g["n"] >= MIN_CELL_N]
    g["value"] = 100 * g["num"] / g["den"]
    return g[["value"]].reset_index()


def main():
    df = load_columns()
    print(f"  {len(df):,} respondents, {int(df.year.min())}-{int(df.year.max())}")
    rows = []
    for m in METRICS:
        for code, name, age_filter in GROUPS:
            sub = df
            if age_filter:
                sub = df[df["age"].between(age_filter[0], age_filter[1])]
            g = weighted_share(sub, m["var"], m["cond"], m["valid"], WEIGHT)
            for _, r in g.iterrows():
                rows.append({
                    "indicator_code": m["code"], "country_code": code, "country_name": name,
                    "year": int(r["year"]), "value": round(float(r["value"]), 2),
                    "indicator_name": m["name"],
                })

    out = pd.DataFrame(rows)
    out.to_csv(OUTPUT_DIR / "gss_raw.csv", index=False)
    meta = [{
        "indicator_code": m["code"], "source": "GSS", "license": "GSS/NORC (freely available)",
        "license_risk": False,
        "attribution_string": "Source: General Social Survey, NORC at the University of Chicago.",
        "chart_url": "https://gss.norc.org/",
    } for m in METRICS]
    pd.DataFrame(meta).to_csv(OUTPUT_DIR / "gss_meta.csv", index=False)
    print(f"Saved {len(out):,} rows ({out['indicator_code'].nunique()} metrics x "
          f"{out['country_code'].nunique()} groups) to data/gss_raw.csv")


if __name__ == "__main__":
    main()
