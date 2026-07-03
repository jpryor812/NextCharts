"""
Delta-interestingness gate: given a freshly-fetched series and the version we had
before, decide whether the NEW latest data point is actually newsworthy — the
signal that separates "the dataset was revised" (boring) from "here's a new data
point worth a card" (news).

This is deliberately different from the whole-series interestingness ranker. Here
we only judge the newest point against the series' own history:
  - a big move   — the latest year-over-year change is a statistical outlier vs the
                   series' typical year-to-year moves (z-score),
  - a reversal   — the latest move flips a sustained prior trend,
  - a record     — latest value is an all-time high/low (used only as supporting
                   context; a gently-rising series hits a "record" every year and
                   that isn't news on its own).

A point is surfaced only if it shows a big move OR a reversal. Records add colour.
"""

import statistics
from dataclasses import dataclass

Z_THRESHOLD = 2.5          # how many std devs the latest move must exceed to be "big"
MIN_POINTS = 6            # need enough history to judge "typical"


@dataclass(frozen=True)
class DeltaVerdict:
    notable: bool
    reasons: tuple[str, ...]
    latest_year: int
    latest_value: float


def _reasons(years: list[int], values: list[float]) -> list[str]:
    reasons: list[str] = []
    yoy = [values[i] - values[i - 1] for i in range(1, len(values))]
    hist_yoy = yoy[:-1]          # historical year-over-year moves (exclude the latest)
    latest_move = yoy[-1]

    # Big move: latest year-over-year change is an outlier vs the series' own moves.
    if len(hist_yoy) >= 4:
        mu = statistics.mean(hist_yoy)
        sd = statistics.pstdev(hist_yoy)
        if sd > 0 and abs((latest_move - mu) / sd) >= Z_THRESHOLD:
            reasons.append("biggest move in years")

    # Reversal: the prior multi-year trend and the latest move point opposite ways,
    # and the latest move isn't trivially small.
    prior_trend = values[-2] - values[-4] if len(values) >= 4 else 0.0
    typical = statistics.pstdev(hist_yoy) if len(hist_yoy) >= 2 else 0.0
    if prior_trend != 0 and (prior_trend > 0) != (latest_move > 0) and abs(latest_move) >= typical:
        reasons.append("reversed a multi-year trend")

    # Record (supporting colour only).
    if values[-1] >= max(values):
        reasons.append("all-time high")
    elif values[-1] <= min(values):
        reasons.append("all-time low")
    return reasons


def evaluate(prev_years: list[int], prev_values: list[float],
             new_years: list[int], new_values: list[float]) -> DeltaVerdict | None:
    """Returns a verdict if the new series contains a genuinely new latest point,
    else None (nothing new to consider). `notable` is True only when the new point
    shows a big move or a reversal."""
    if len(new_values) < MIN_POINTS:
        return None
    # Is there actually a new point (a later year, or the latest value materially
    # changed from what we had)?
    prev_latest_year = prev_years[-1] if prev_years else None
    genuinely_new = (prev_latest_year is None) or (new_years[-1] > prev_latest_year)
    if not genuinely_new:
        if prev_values and abs(new_values[-1] - prev_values[-1]) < 1e-9:
            return None  # identical latest value → just a back-revision, ignore

    reasons = _reasons(new_years, new_values)
    strong = any(r in ("biggest move in years", "reversed a multi-year trend") for r in reasons)
    return DeltaVerdict(notable=strong, reasons=tuple(reasons),
                        latest_year=new_years[-1], latest_value=new_values[-1])
