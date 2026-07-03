"""
NextCharts Pipeline — Stage 1: Extraction
Pulls indicator catalog + country-level time series data from the World Bank API.

World Bank API docs: https://datahelp.worldbank.org/knowledgebase/articles/889392
License: CC BY 4.0 (verify per-indicator — some, e.g. SDG7 energy series sourced
from IEA/IRENA, carry CC BY-NC 3.0 IGO instead. This script checks the 'source'
field per indicator and flags anything not clearly CC-BY for manual review.)

Run locally: python extract_worldbank.py
Requires: pip install requests pandas
"""

import requests
import pandas as pd
import time
import json
import re
from pathlib import Path
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://api.worldbank.org/v2"
OUTPUT_DIR = Path("./data")
OUTPUT_DIR.mkdir(exist_ok=True)

# World Bank's API occasionally times out or 5xx's on individual requests
# (observed in practice, not just theoretical) — retry with backoff rather
# than letting one flaky call kill the whole run.
SESSION = requests.Session()
_retry = Retry(total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504])
SESSION.mount("https://", HTTPAdapter(max_retries=_retry))
REQUEST_TIMEOUT = 60

# Sources we already know carry restrictive licenses when served via World Bank's
# indicator catalog — flag these for manual exclusion or review rather than
# silently including them. Add to this list as you discover more.
# Each entry is a regex matched against the structured provider fields only
# (source + sourceOrganization), NOT the free-text sourceNote. Matching the
# prose caused false positives — the English word "who" ("individuals who have
# used the internet") tripped the WHO rule and wrongly flagged ITU/UNESCO data.
# We match either the short acronym as a whole token (\b...\b) or the full org
# name, so "World Health Organization (WHO)" flags but "women who die" does not.
KNOWN_RESTRICTED_SOURCE_PATTERNS = [
    r"\bIEA\b|International Energy Agency",          # often CC BY-NC 3.0 IGO via World Bank
    r"\bIRENA\b|International Renewable Energy Agency",  # same issue
    r"\bWHO\b|World Health Organization",            # many WHO series are CC BY-NC
]

# A curated set of indicator codes worth pulling first — these are the kind of
# "broad, comparable, likely-interesting" series that work well as chart cards.
# This list is a starting point, not exhaustive — see fetch_full_catalog() below
# to pull World Bank's entire indicator list (1,400+) instead.
SEED_INDICATORS = {
    "SP.DYN.LE00.IN": "Life expectancy at birth, total (years)",
    "SH.DYN.MORT": "Mortality rate, under-5 (per 1,000 live births)",
    "SI.POV.DDAY": "Poverty headcount ratio at $2.15/day (% of population)",
    "NY.GDP.PCAP.CD": "GDP per capita (current US$)",
    "SP.POP.TOTL": "Population, total",
    "SP.DYN.TFRT.IN": "Fertility rate, total (births per woman)",
    "SP.URB.TOTL.IN.ZS": "Urban population (% of total population)",
    "IT.NET.USER.ZS": "Individuals using the Internet (% of population)",
    "IT.CEL.SETS.P2": "Mobile cellular subscriptions (per 100 people)",
    "NE.TRD.GNFS.ZS": "Trade (% of GDP)",
    "AG.LND.FRST.K2": "Forest area (sq. km)",
    "ER.LND.PTLD.ZS": "Terrestrial protected areas (% of total land area)",
    # EN.ATM.CO2E.PC was archived/deleted by World Bank (moved to "WDI Database
    # Archives", no longer queryable) — replaced with the current AR5-based series.
    "EN.GHG.CO2.PC.CE.AR5": "CO2 emissions excluding LULUCF per capita (t CO2e/capita)",
    "SE.ADT.LITR.ZS": "Literacy rate, adult total (% of people ages 15+)",
    "SH.XPD.CHEX.GD.ZS": "Current health expenditure (% of GDP)",
    "SL.UEM.TOTL.ZS": "Unemployment, total (% of total labor force)",
    "FP.CPI.TOTL.ZG": "Inflation, consumer prices (annual %)",
    "EG.ELC.ACCS.ZS": "Access to electricity (% of population)",
    "SH.STA.MMRT": "Maternal mortality ratio (per 100,000 live births)",
    "VC.IHR.PSRC.P5": "Intentional homicides (per 100,000 people)",
}

# Pull EVERY economy the World Bank tracks (~217 countries + regional/income
# aggregates) rather than a hand-picked 25. This is the cheapest lever for feed
# diversity: it takes World Bank from a few hundred rankable series to a few
# thousand, so the source-blind ranker stops being dominated by OWID. The
# per-indicator cap in card selection keeps any one indicator from flooding.
COUNTRIES = "all"


def fetch_indicator_metadata(indicator_code: str) -> dict:
    """Fetch metadata for a single indicator, including its source —
    this is what lets us check the license-risk keywords before using it."""
    url = f"{BASE_URL}/indicator/{indicator_code}"
    resp = SESSION.get(url, params={"format": "json"}, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    if len(data) < 2 or not data[1]:
        return {}
    meta = data[1][0]
    return {
        "id": meta.get("id"),
        "name": meta.get("name"),
        "source": meta.get("source", {}).get("value", ""),
        "sourceNote": meta.get("sourceNote", ""),
        "sourceOrganization": meta.get("sourceOrganization", ""),
    }


def flag_license_risk(metadata: dict) -> bool:
    """Returns True if this indicator's data PROVIDER (source +
    sourceOrganization — the authoritative license-determining fields) matches a
    known restricted source. Deliberately excludes the descriptive sourceNote
    prose, which produced false positives on the word 'who'."""
    haystack = " ".join([
        metadata.get("source", ""),
        metadata.get("sourceOrganization", ""),
    ])
    return any(re.search(pat, haystack, re.IGNORECASE)
               for pat in KNOWN_RESTRICTED_SOURCE_PATTERNS)


def _get_with_400_retry(url: str, params: dict) -> requests.Response:
    """GET that also retries bare 400s. The World Bank API intermittently
    returns a 400 on otherwise-valid requests (observed in practice — the
    identical URL succeeds seconds later). HTTPAdapter's Retry doesn't cover
    400, so retry it manually here."""
    last_exc = None
    for attempt in range(4):
        resp = SESSION.get(url, params=params, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 400:
            last_exc = requests.exceptions.HTTPError(
                f"400 Client Error (attempt {attempt + 1}/4): {resp.text[:200]}"
            )
            time.sleep(1.5 * (attempt + 1))
            continue
        resp.raise_for_status()
        return resp
    raise last_exc


def fetch_indicator_data(indicator_code: str, countries: str = COUNTRIES) -> pd.DataFrame:
    """Fetch the full time series for an indicator across the given countries.
    Pulling `countries="all"` (~300 economies x 36 years) can exceed a single
    page, so we follow the API's pagination (the `pages` field) to completion."""
    url = f"{BASE_URL}/country/{countries}/indicator/{indicator_code}"
    rows = []
    page = 1
    while True:
        params = {"format": "json", "per_page": 20000, "date": "1990:2025", "page": page}
        payload = _get_with_400_retry(url, params).json()
        if len(payload) < 2 or not payload[1]:
            break
        for row in payload[1]:
            if row.get("value") is None:
                continue
            iso3 = row.get("countryiso3code") or ""
            if not iso3:  # a few aggregates come back with no ISO3 code — skip them
                continue
            rows.append({
                "indicator_code": indicator_code,
                "country_code": iso3,
                "country_name": row["country"]["value"],
                "year": int(row["date"]),
                "value": float(row["value"]),
            })
        total_pages = payload[0].get("pages", 1)
        if page >= total_pages:
            break
        page += 1
        time.sleep(0.2)
    return pd.DataFrame(rows)


def fetch_full_catalog(per_page: int = 1000) -> pd.DataFrame:
    """Pulls the ENTIRE World Bank indicator catalog (1,400+ indicators).
    Use this instead of SEED_INDICATORS once you want to scale past a
    hand-picked starting list. Returns id/name/source/sourceNote per indicator
    so you can run flag_license_risk() across the whole catalog before
    deciding what to pull data for."""
    all_indicators = []
    page = 1
    while True:
        url = f"{BASE_URL}/indicator"
        params = {"format": "json", "per_page": per_page, "page": page}
        resp = SESSION.get(url, params=params, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        if len(payload) < 2 or not payload[1]:
            break
        for meta in payload[1]:
            all_indicators.append({
                "id": meta.get("id"),
                "name": meta.get("name"),
                "source": meta.get("source", {}).get("value", ""),
                "sourceOrganization": meta.get("sourceOrganization", ""),
                "sourceNote": (meta.get("sourceNote") or "")[:300],
            })
        total_pages = payload[0].get("pages", 1)
        if page >= total_pages:
            break
        page += 1
        time.sleep(0.2)  # be polite to the API
    df = pd.DataFrame(all_indicators)
    df["license_risk"] = df.apply(lambda r: flag_license_risk(r.to_dict()), axis=1)
    return df


def short_org_name(source_organization: str) -> str:
    """World Bank's sourceOrganization field is often a long, semicolon-joined
    list with URLs and publisher notes — take just the first org's name for
    a readable attribution string."""
    first = (source_organization or "").split(";")[0]
    return first.split(",")[0].split("(")[0].strip()


def main():
    print(f"Fetching data for {len(SEED_INDICATORS)} seed indicators...")
    all_data = []
    meta_rows = []
    risky_indicators = []

    for code, name in SEED_INDICATORS.items():
        print(f"  -> {code} ({name})")
        meta = fetch_indicator_metadata(code)
        risky = flag_license_risk(meta)
        org = short_org_name(meta.get("sourceOrganization", ""))
        meta_rows.append({
            "indicator_code": code,
            "indicator_name": name,
            "source": "World Bank",
            "source_organization": org,
            "license": "CC BY 4.0",
            "license_risk": risky,
            "attribution_string": f"The World Bank: {name}: {org} (CC BY 4.0).",
            "chart_url": f"https://data.worldbank.org/indicator/{code}",
        })
        if risky:
            # Non-commercial sub-source (IEA/IRENA/WHO). We still FETCH it — it's
            # tagged license_risk=True → commercial_ok=False downstream, so it can
            # appear in the free app and be filtered out for a paid one.
            print(f"     [NON-COMMERCIAL] source='{meta.get('source')}' — tagged commercial_ok=False")
            risky_indicators.append(code)

        df = fetch_indicator_data(code)
        if df.empty:
            print(f"     [WARN] no data returned")
            continue
        df["indicator_name"] = name
        all_data.append(df)
        time.sleep(0.3)  # be polite to the API

    if meta_rows:
        pd.DataFrame(meta_rows).to_csv(OUTPUT_DIR / "worldbank_meta.csv", index=False)

    if not all_data:
        print("No data fetched. Check network access and indicator codes.")
        return

    combined = pd.concat(all_data, ignore_index=True)
    out_path = OUTPUT_DIR / "worldbank_raw.csv"
    combined.to_csv(out_path, index=False)
    print(f"\nSaved {len(combined):,} rows to {out_path}")

    if risky_indicators:
        print(f"\n[ACTION NEEDED] {len(risky_indicators)} indicators flagged for license review: {risky_indicators}")

    # Optionally pull the full catalog too (commented out by default — this
    # is a much bigger call, ~1,400 indicators, useful once you're ready to
    # scale past the seed list).
    # print("\nFetching full indicator catalog...")
    # catalog = fetch_full_catalog()
    # catalog.to_csv(OUTPUT_DIR / "worldbank_catalog.csv", index=False)
    # print(f"Saved {len(catalog)} indicators to catalog. "
    #       f"{catalog['license_risk'].sum()} flagged as license risks.")


if __name__ == "__main__":
    main()
