"""
NextCharts Pipeline — Stage 1b: OWID Extraction
Pulls chart data + metadata from Our World in Data's per-chart CSV/JSON export
pattern (https://ourworldindata.org/grapher/{slug}.csv and .metadata.json).

License: OWID's own processing/presentation is CC BY, but many charts are
"based on" a third-party source (IEA, WHO, IRENA, Statista-adjacent panels,
etc.) that may carry its own, more restrictive license. This script reads the
metadata's citation fields (which OWID provides specifically for attribution)
and flags any chart whose source mentions a known-restrictive org for manual
review before use — same keyword policy as extract_worldbank.py.

Run locally: python extract_owid.py
Requires: pip install requests pandas
Outputs:
  ./data/owid_raw.csv   — long-format time series, same schema as worldbank_raw.csv
  ./data/owid_meta.csv  — per-slug citation/license/attribution info
"""

import io
import time
import requests
import pandas as pd
from pathlib import Path
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE = "https://ourworldindata.org/grapher"
OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

SESSION = requests.Session()
_retry = Retry(total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504])
SESSION.mount("https://", HTTPAdapter(max_retries=_retry))
REQUEST_TIMEOUT = 60

# Same restrictive-source keywords as the World Bank extractor — these are
# the orgs known to license their underlying data more restrictively than
# OWID's own CC BY terms, even when served through an OWID chart page.
KNOWN_RESTRICTED_SOURCE_KEYWORDS = ["IEA", "IRENA", "WHO"]

# Curated, hand-verified slugs (HTTP-checked against the live site — OWID
# doesn't expose a public bulk chart catalog endpoint, so unlike World Bank's
# fetch_full_catalog(), this list has to be maintained by hand or grown via
# OWID's sitemap/search over time). A few slugs from earlier checks 404'd
# (stale/renamed) and are deliberately excluded here.
SEED_SLUGS = [
    "gdp-per-capita-worldbank",
    "population",
    "co2-emissions-per-capita",
    "share-electricity-low-carbon",
    "electric-car-sales-share",
    "solar-pv-cumulative-capacity",
    "levelized-cost-of-energy",
    "share-of-adults-who-smoke",
    "political-regime",
    "cross-country-literacy-rates",
    "mean-years-of-schooling-long-run",
    "yearly-number-of-objects-launched-into-outer-space",
    "daily-per-capita-caloric-supply",
    "deaths-in-state-based-conflicts-by-region",
    "population-by-age-group",
    "technology-adoption-by-households-in-the-united-states",
    "mobile-cellular-subscriptions-per-100-people",
    "life-expectancy",
    "child-mortality",
    "maternal-mortality",
    "nuclear-energy-generation",
    "forest-area-as-share-of-land-area",
    "plastic-waste-per-capita",
    "suicide-rate-who-mdb",
    "research-spending-gdp",
    "number-of-internet-users",
    "electricity-generation",
    "share-of-women-in-parliament",
    # Social / everyday-life charts. NB: the obvious ones (alcohol, smoking,
    # obesity, drug use) are WHO-sourced = CC BY-NC, so they get license-flagged
    # and excluded. Divorce (OECD/Census sourced) is commercial-safe and fits the
    # year-based pipeline. (The ATUS "time spent socializing by age" data is also
    # safe but is an age-profile, not a time series — needs a curated-embed card
    # type, tracked separately.)
    "divorces-per-1000-people",
    # Newly unlocked for the FREE app: WHO-sourced (CC BY-NC) behaviour/health
    # charts — top dinner-party material. They flag commercial_ok=False.
    "total-alcohol-consumption-per-capita-litres-of-pure-alcohol",
    "share-of-adults-defined-as-obese",
]


def fetch_chart(slug: str):
    """Fetch a single OWID chart's CSV data + metadata JSON. Returns
    (DataFrame, metadata dict) or (None, None) if the slug no longer resolves
    (OWID renames/retires slugs over time — this happened to several entries
    in our first hand-picked list, e.g. 'literacy-rate-long-run' -> 404)."""
    csv_url = f"{BASE}/{slug}.csv"
    meta_url = f"{BASE}/{slug}.metadata.json"
    params = {"v": "1", "csvType": "full"}

    csv_resp = SESSION.get(csv_url, params=params, timeout=REQUEST_TIMEOUT)
    if csv_resp.status_code == 404:
        return None, None
    csv_resp.raise_for_status()

    meta_resp = SESSION.get(meta_url, params=params, timeout=REQUEST_TIMEOUT)
    meta_resp.raise_for_status()
    metadata = meta_resp.json()

    df = pd.read_csv(io.StringIO(csv_resp.text))
    return df, metadata


def flag_license_risk(citation_text: str) -> bool:
    haystack = citation_text.upper()
    return any(kw in haystack for kw in KNOWN_RESTRICTED_SOURCE_KEYWORDS)


def normalize_chart(slug: str, df: pd.DataFrame, metadata: dict):
    """OWID per-chart CSVs always have Entity/Code/Year plus one or more
    value columns named after the indicator. We take the first value column
    as the primary series (multi-variable charts are rare in this seed list)
    and rename to match the worldbank_raw.csv schema so both sources can be
    ranked together downstream."""
    value_cols = [c for c in df.columns if c not in ("Entity", "Code", "Year")]
    if not value_cols or "Code" not in df.columns:
        # Some OWID charts aren't country-indexed at all — "Entity" can be a
        # category (e.g. technology names in the US-households chart) rather
        # than a country, in which case there's no Code/ISO column. Those
        # don't fit our country x indicator schema, so skip rather than crash.
        return pd.DataFrame(), {}

    value_col = value_cols[0]
    columns_meta = metadata.get("columns", {})
    col_meta = columns_meta.get(value_col, {})
    indicator_name = col_meta.get("titleShort") or metadata.get("chart", {}).get("title") or slug

    out = df[["Entity", "Code", "Year", value_col]].dropna(subset=[value_col]).copy()
    out = out.rename(columns={
        "Entity": "country_name",
        "Code": "country_code",
        "Year": "year",
        value_col: "value",
    })
    out["indicator_code"] = slug
    out["indicator_name"] = indicator_name
    out = out[out["country_code"].notna() & (out["country_code"] != "")]

    citation_long = col_meta.get("citationLong") or metadata.get("chart", {}).get("citation", "")
    citation_short = col_meta.get("citationShort") or ""
    risky = flag_license_risk(citation_long or citation_short)

    meta_row = {
        "indicator_code": slug,
        "indicator_name": indicator_name,
        "source": "Our World in Data",
        "citation_short": citation_short,
        "citation_long": citation_long,
        "chart_url": f"https://ourworldindata.org/grapher/{slug}",
        "license": "CC BY",
        "license_risk": risky,
        "attribution_string": (
            f"{citation_long} Retrieved from https://ourworldindata.org/grapher/{slug}"
            if citation_long else
            f"Data: Our World in Data (CC BY). Retrieved from https://ourworldindata.org/grapher/{slug}"
        ),
    }
    return out[["indicator_code", "indicator_name", "country_code", "country_name", "year", "value"]], meta_row


def main():
    print(f"Fetching {len(SEED_SLUGS)} OWID charts...")
    all_data = []
    meta_rows = []
    risky_slugs = []
    missing_slugs = []

    for slug in SEED_SLUGS:
        print(f"  -> {slug}")
        df, metadata = fetch_chart(slug)
        if df is None:
            print(f"     [WARN] slug not found (404) — likely renamed/retired, skipping")
            missing_slugs.append(slug)
            continue

        normalized, meta_row = normalize_chart(slug, df, metadata)
        if normalized.empty:
            print(f"     [WARN] no usable value column, skipping")
            continue

        meta_rows.append(meta_row)
        if meta_row["license_risk"]:
            # Non-commercial sub-source (WHO/IEA/IRENA). Keep the data — it's
            # tagged license_risk=True → commercial_ok=False downstream, so it
            # appears in the free app and is filtered out for a paid one.
            print(f"     [NON-COMMERCIAL] citation mentions a restricted source — tagged commercial_ok=False")
            risky_slugs.append(slug)

        all_data.append(normalized)
        time.sleep(0.2)  # be polite

    if all_data:
        combined = pd.concat(all_data, ignore_index=True)
        combined.to_csv(OUTPUT_DIR / "owid_raw.csv", index=False)
        print(f"\nSaved {len(combined):,} rows to {OUTPUT_DIR / 'owid_raw.csv'}")
    else:
        print("\nNo data fetched.")

    if meta_rows:
        pd.DataFrame(meta_rows).to_csv(OUTPUT_DIR / "owid_meta.csv", index=False)

    if missing_slugs:
        print(f"\n[INFO] {len(missing_slugs)} slugs no longer resolve: {missing_slugs}")
    if risky_slugs:
        print(f"[ACTION NEEDED] {len(risky_slugs)} charts flagged for license review: {risky_slugs}")


if __name__ == "__main__":
    main()
