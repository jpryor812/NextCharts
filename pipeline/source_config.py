"""
Per-indicator lifecycle configuration + routing.

The advice we're implementing: whether a new release SUPERSEDES the previous one
(jobs report Q1 -> Q2) vs. EXTENDS a continuous series in place (CO2 per capita
gains a new year) is a deterministic fact about the data series, not an AI
judgment. So we encode it here and let code route it. AI is reserved for the
bounded judgment of rewriting a hook when the story actually changed.

release_type / supersede_behavior:
  - "continuous"  + "extend_in_place"  : new data extends the series; refresh the
    same card (re-rank, re-hook only if the story changed). retain_as_historical=False.
  - "superseding" + "retire_previous"  : each release replaces the prior one
    (monthly/quarterly economic releases); the old card moves to the historical
    archive and a new card is created. retain_as_historical=True.
  - "one_off"     + "flag_stale"       : never updates again; flag as historical
    once its latest point is old.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Lifecycle:
    release_type: str          # continuous | superseding | one_off
    supersede_behavior: str    # extend_in_place | retire_previous | flag_stale
    retain_as_historical: bool
    release_schedule: str = "annual"


CONTINUOUS = Lifecycle("continuous", "extend_in_place", retain_as_historical=False)
SUPERSEDING_MONTHLY = Lifecycle("superseding", "retire_previous", True, "monthly")
SUPERSEDING_QUARTERLY = Lifecycle("superseding", "retire_previous", True, "quarterly")

# Per-indicator overrides. Everything we currently ingest is ANNUAL time series
# that extends in place, so `default_for_source` returns CONTINUOUS unless an
# indicator is explicitly a superseding monthly/quarterly release. When we add
# the monthly jobs report / CPI / GDP-advance-estimate feeds, tag them here and
# the retirement logic runs automatically — no AI, no per-run guessing.
INDICATOR_LIFECYCLE: dict[str, Lifecycle] = {
    # Example forward-looking config for monthly/quarterly release feeds (not yet
    # ingested; shown so the routing is ready the day we add them):
    # "BLS.PAYEMS": SUPERSEDING_MONTHLY,      # nonfarm payrolls, first Friday
    # "BEA.GDP.ADVANCE": SUPERSEDING_QUARTERLY,
}

# Which sources publish on a fixed, pre-announced calendar — the highest-value
# "breaking data" streams for the Today page.
CALENDAR_SOURCES = {"BLS", "BEA", "EIA", "US Census"}


def lifecycle_for(indicator_code: str) -> Lifecycle:
    return INDICATOR_LIFECYCLE.get(indicator_code, CONTINUOUS)
