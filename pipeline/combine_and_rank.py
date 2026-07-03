"""
NextCharts Pipeline — Stage 2 (combined): rank World Bank + OWID together.
Concatenates both raw extracts into one long-format table, scores every
(source, country_code, indicator_code) series with the same interestingness
math as rank_interestingness.py, then attaches license/attribution metadata
from each source's *_meta.csv so Stage 3 has everything it needs per card.

Run locally: python combine_and_rank.py
Input:  ./data/worldbank_raw.csv, ./data/worldbank_meta.csv,
        ./data/owid_raw.csv, ./data/owid_meta.csv
Output: ./data/ranked_series.csv
"""

import pandas as pd
from pathlib import Path
from rank_interestingness import rank_dataframe
from categories import category_for, is_us_row

DATA_DIR = Path("./data")
OUTPUT_PATH = DATA_DIR / "ranked_series.csv"


def load_source(raw_name: str, meta_name: str, source_label: str):
    raw_path = DATA_DIR / raw_name
    meta_path = DATA_DIR / meta_name
    if not raw_path.exists():
        return pd.DataFrame(), pd.DataFrame()
    raw = pd.read_csv(raw_path)
    raw["source"] = source_label
    meta = pd.read_csv(meta_path) if meta_path.exists() else pd.DataFrame()
    return raw, meta


# One row per source. The `label` MUST match the "source" value written into
# that source's *_meta.csv by its extractor, or the metadata merge silently
# produces all-NaN license/attribution columns. Add a new source here in one
# line once its extractor writes <name>_raw.csv + <name>_meta.csv.
SOURCES = [
    ("worldbank_raw.csv", "worldbank_meta.csv", "World Bank"),
    ("owid_raw.csv", "owid_meta.csv", "Our World in Data"),
    ("oecd_raw.csv", "oecd_meta.csv", "OECD"),
    ("eia_raw.csv", "eia_meta.csv", "EIA"),
    ("bls_raw.csv", "bls_meta.csv", "BLS"),
    ("eurostat_raw.csv", "eurostat_meta.csv", "Eurostat"),
    ("cdc_raw.csv", "cdc_meta.csv", "CDC (NCHS)"),
    ("census_raw.csv", "census_meta.csv", "US Census"),
    ("bea_raw.csv", "bea_meta.csv", "BEA"),
    ("nasa_raw.csv", "nasa_meta.csv", "NASA GISS"),
    ("faostat_raw.csv", "faostat_meta.csv", "FAOSTAT"),
    ("gss_raw.csv", "gss_meta.csv", "GSS"),
]


def main():
    loaded = [(load_source(raw, meta, label)) for raw, meta, label in SOURCES]
    raw_frames = [r for r, _ in loaded if not r.empty]
    meta_frames = [m for _, m in loaded if not m.empty]
    if not raw_frames:
        print("No raw data found. Run the extract_*.py scripts first.")
        return

    raw = pd.concat(raw_frames, ignore_index=True)
    print(f"Loaded {len(raw):,} raw rows across {raw['source'].nunique()} sources, "
          f"{raw['indicator_code'].nunique()} indicators, "
          f"{raw['country_code'].nunique()} countries.")

    # Rank each source separately then concat — indicator_code values aren't
    # guaranteed unique *across* sources (unlikely collision, but cheap to
    # avoid), and cross-country outlier z-scores should only compare within
    # the same source's indicator anyway.
    ranked_frames = []
    for source_label, group in raw.groupby("source"):
        ranked = rank_dataframe(group)
        ranked["source"] = source_label
        ranked_frames.append(ranked)
    ranked = pd.concat(ranked_frames, ignore_index=True)

    meta = pd.concat(meta_frames, ignore_index=True) if meta_frames else pd.DataFrame()
    if not meta.empty:
        ranked = ranked.merge(
            meta[["indicator_code", "source", "license", "license_risk", "attribution_string", "chart_url"]],
            on=["indicator_code", "source"],
            how="left",
        )

    # Tag category + US-content flag so Stage 3 can enforce the diversity quotas
    # from docs/chart-selection-rules.md.
    ranked["category"] = ranked["indicator_code"].map(category_for)
    ranked["is_us"] = [
        is_us_row(s, cc, cn)
        for s, cc, cn in zip(ranked["source"], ranked["country_code"], ranked["country_name"])
    ]

    # commercial_ok: True = freely/permissively licensed (CC BY, public domain) so
    # it's safe to sell; False = non-commercial-only (WHO/IEA/IRENA-sourced, i.e.
    # the license_risk flag) — usable in a FREE app but not a paid one. This is the
    # single column to filter on if the app ever monetizes.
    ranked["commercial_ok"] = ~ranked["license_risk"].fillna(False).astype(bool)

    ranked = ranked.sort_values("interestingness_score", ascending=False)
    ranked.to_csv(OUTPUT_PATH, index=False)
    print(f"\nSaved {len(ranked):,} scored series to {OUTPUT_PATH}")
    print(f"\nTop 15 most 'interesting' series:")
    for _, row in ranked.head(15).iterrows():
        print(f"  [{row['interestingness_score']:.3f}] ({row['source']}) {row['country_name']} — "
              f"{row['indicator_name']}: {row['total_pct_change']*100:.0f}% change "
              f"({row['year_start']}-{row['year_end']})")


if __name__ == "__main__":
    main()
