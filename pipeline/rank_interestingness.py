"""
NextCharts Pipeline — Stage 2: Interestingness Ranking
Takes raw time-series data (one row per country/indicator/year) and scores
every (country, indicator) series on several "is this surprising?" signals,
without using any AI — pure statistics. The output is a ranked CSV; only the
top slice should go on to Stage 3 (AI-assisted hook writing).

Run locally: python rank_interestingness.py
Requires: pip install pandas numpy
Input: ./data/worldbank_raw.csv (output of extract_worldbank.py)
Output: ./data/ranked_series.csv
"""

import pandas as pd
import numpy as np
from pathlib import Path

DATA_DIR = Path("./data")
INPUT_PATH = DATA_DIR / "worldbank_raw.csv"
OUTPUT_PATH = DATA_DIR / "ranked_series.csv"

# Minimum number of data points required for a series to be scored at all —
# a 2-point "series" can look like a huge % change just from noise.
MIN_POINTS = 8


def _baseline_floor(series: pd.Series) -> float:
    """1% of the series' peak absolute value — used to floor near-zero
    denominators. Real series (e.g. 'mobile subscriptions per 100 people')
    routinely start at ~0.0001 in 1990, which turns a genuine ~100x increase
    into a meaningless '23,029,948% change' if you divide by the raw first
    value. Flooring the denominator keeps explosive growth ranking high
    without producing numbers no hook could honestly state."""
    scale = series.abs().max()
    return 0.01 * scale if scale > 0 else 0.0


def pct_change_total(series: pd.Series) -> float:
    """Total % change from first to last observed value. Handles zero/negative
    starting values by falling back to absolute change scaled by series range,
    and floors near-zero starting values to avoid division-by-tiny-number blowups."""
    first, last = series.iloc[0], series.iloc[-1]
    floor = _baseline_floor(series)
    baseline = first if abs(first) >= floor else (floor if first >= 0 else -floor)
    if baseline == 0 or np.sign(baseline) != np.sign(last):
        # Can't compute a sane % change across a zero-crossing or zero start —
        # use a normalized absolute change instead so it's still comparable.
        rng = series.max() - series.min()
        return abs(last - first) / rng if rng > 0 else 0.0
    return (last - baseline) / abs(baseline)


def steepest_yoy_jump(series: pd.Series) -> float:
    """Largest single year-over-year % change anywhere in the series —
    catches 'hockey stick' moments that a start-to-end comparison would miss
    (e.g. a sharp COVID dip-and-recovery that nets out to ~0 overall).
    Floors the same way as pct_change_total to avoid near-zero blowups."""
    floor = _baseline_floor(series)
    diffs = series.diff().abs()
    base = series.shift(1).abs().clip(lower=floor).replace(0, np.nan)
    yoy_pct = (diffs / base).dropna()
    return yoy_pct.max() if not yoy_pct.empty else 0.0


def steepest_yoy_year(series: pd.Series) -> int:
    """The year in which the steepest single-year jump occurred — the turning
    point the hook can name (the ranker previously computed only the magnitude)."""
    floor = _baseline_floor(series)
    diffs = series.diff().abs()
    base = series.shift(1).abs().clip(lower=floor).replace(0, np.nan)
    yoy_pct = (diffs / base).dropna()
    return int(yoy_pct.idxmax()) if not yoy_pct.empty else int(series.index[-1])


def volatility(series: pd.Series) -> float:
    """Coefficient of variation — std relative to mean. High = noisy/dramatic,
    low = flat/boring. Useful as a secondary signal, not a standalone ranker
    (high volatility alone can just mean messy data, not a good story)."""
    mean = series.mean()
    return series.std() / abs(mean) if mean != 0 else 0.0


def inflection_count(series: pd.Series) -> int:
    """Counts sign changes in the year-over-year direction — a rough proxy
    for 'this trend reversed direction,' which often makes a good hook
    ('X was rising for decades, then reversed in year Y')."""
    direction = np.sign(series.diff().dropna())
    return int((direction.diff().fillna(0) != 0).sum())


def country_outlier_score(df_indicator: pd.DataFrame, latest_year: int) -> pd.DataFrame:
    """For the most recent common year, z-score each country's value against
    all other countries with data that year. High |z| = 'this country is a
    huge outlier' — a strong hook signal ('Country X has 5x the rate of
    anywhere else')."""
    snapshot = df_indicator[df_indicator["year"] == latest_year].copy()
    if len(snapshot) < 4:
        return pd.DataFrame()
    mean, std = snapshot["value"].mean(), snapshot["value"].std()
    snapshot["outlier_z"] = (snapshot["value"] - mean) / std if std > 0 else 0.0
    return snapshot[["country_code", "country_name", "outlier_z"]]


def score_series(group: pd.DataFrame) -> dict:
    group = group.sort_values("year")
    series = group.set_index("year")["value"]

    if len(series) < MIN_POINTS:
        return None

    total_change = pct_change_total(series)
    yoy_jump = steepest_yoy_jump(series)
    yoy_year = steepest_yoy_year(series)
    vol = volatility(series)
    inflections = inflection_count(series)

    # Composite score: weighted blend, normalized signals so no single metric
    # dominates just because of scale. Weights are a starting point — tune
    # them once you see what kinds of cards actually perform well.
    composite = (
        0.40 * min(abs(total_change), 5.0) / 5.0      # cap extreme % to avoid one freak series dominating
        + 0.30 * min(yoy_jump, 2.0) / 2.0
        + 0.15 * min(vol, 3.0) / 3.0
        + 0.15 * min(inflections, 10) / 10.0
    )

    return {
        "country_code": group["country_code"].iloc[0],
        "country_name": group["country_name"].iloc[0],
        "indicator_code": group["indicator_code"].iloc[0],
        "indicator_name": group["indicator_name"].iloc[0],
        "n_points": len(series),
        "year_start": int(series.index.min()),
        "year_end": int(series.index.max()),
        "value_start": round(series.iloc[0], 3),
        "value_end": round(series.iloc[-1], 3),
        "total_pct_change": round(total_change, 4),
        "steepest_yoy_pct": round(yoy_jump, 4),
        "steepest_yoy_year": yoy_year,
        "volatility": round(vol, 4),
        "inflection_count": inflections,
        "interestingness_score": round(composite, 4),
    }


def is_categorical_indicator(values: pd.Series, max_distinct: int = 6) -> bool:
    """Detects ordinal/categorical indicators (e.g. OWID's 'political-regime',
    coded 0-3 for autocracy/democracy classes) that look numeric but aren't a
    continuous quantity — pct-change math on them produces nonsense like a
    '9900% change' when a country's code ticks from 0 to 2. Heuristic: very
    few distinct values across the *whole* indicator (not just one series),
    and all of them small integers."""
    distinct = values.dropna().unique()
    if len(distinct) > max_distinct:
        return False
    return all(float(v) == round(float(v)) for v in distinct)


def rank_dataframe(raw: pd.DataFrame) -> pd.DataFrame:
    """Scores every (country_code, indicator_code) series in `raw` and
    returns a ranked DataFrame. Shared by rank_interestingness.py (World
    Bank only) and combine_and_rank.py (World Bank + OWID together) so both
    use identical scoring logic."""
    categorical = {
        code for code, vals in raw.groupby("indicator_code")["value"]
        if is_categorical_indicator(vals)
    }
    if categorical:
        print(f"  Skipping categorical/ordinal indicators (not suited to %-change scoring): {sorted(categorical)}")
        raw = raw[~raw["indicator_code"].isin(categorical)]

    results = []
    for (country, indicator), group in raw.groupby(["country_code", "indicator_code"]):
        scored = score_series(group)
        if scored:
            results.append(scored)

    ranked = pd.DataFrame(results)
    ranked = ranked.sort_values("interestingness_score", ascending=False)

    # Also compute cross-country outlier scores per indicator/year and fold
    # the max |z| into a separate column — a series can be "interesting"
    # either because it changed a lot over time, OR because the country is
    # a huge outlier vs. peers right now. Worth surfacing both.
    outlier_rows = []
    for indicator_code, idf in raw.groupby("indicator_code"):
        latest_year = idf["year"].max()
        out = country_outlier_score(idf, latest_year)
        if not out.empty:
            out["indicator_code"] = indicator_code
            outlier_rows.append(out)

    if outlier_rows:
        outliers = pd.concat(outlier_rows, ignore_index=True)
        outliers["abs_z"] = outliers["outlier_z"].abs()
        ranked = ranked.merge(
            outliers[["country_code", "indicator_code", "outlier_z", "abs_z"]],
            on=["country_code", "indicator_code"],
            how="left",
        )
    else:
        ranked["outlier_z"] = np.nan
        ranked["abs_z"] = np.nan

    return ranked


def main():
    if not INPUT_PATH.exists():
        print(f"Input not found: {INPUT_PATH}. Run extract_worldbank.py first.")
        return

    raw = pd.read_csv(INPUT_PATH)
    print(f"Loaded {len(raw):,} raw rows across "
          f"{raw['indicator_code'].nunique()} indicators and "
          f"{raw['country_code'].nunique()} countries.")

    ranked = rank_dataframe(raw)
    ranked.to_csv(OUTPUT_PATH, index=False)
    print(f"\nSaved {len(ranked):,} scored series to {OUTPUT_PATH}")
    print(f"\nTop 10 most 'interesting' series:")
    top10 = ranked.nlargest(10, "interestingness_score")
    for _, row in top10.iterrows():
        print(f"  [{row['interestingness_score']:.3f}] {row['country_name']} — "
              f"{row['indicator_name']}: {row['total_pct_change']*100:.0f}% change "
              f"({row['year_start']}–{row['year_end']})")


if __name__ == "__main__":
    main()
