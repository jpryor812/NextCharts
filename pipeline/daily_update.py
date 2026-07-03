"""
NextCharts Pipeline — Daily "what's new" detector (feeds the Today page).

Rebuilt to be efficient AND intelligent about what counts as "new":

  1. CHEAP SIGNAL FIRST. Ask each source, in ONE call, "did your database change
     at all since I last looked?" (World Bank exposes a database-level `lastupdated`
     on /sources). On most days nothing changed and we stop here — no per-indicator
     polling, no re-fetch.

  2. RELEASE CALENDAR for scheduled government sources (BLS/BEA/EIA/Census). We know
     the jobs report is the first Friday, CPI mid-month, GDP ~4 weeks after quarter
     end — so we act on the known date instead of polling blindly.

  3. DELTA GATE. Only when a source actually changed do we re-fetch, and then we
     surface a series ONLY if its NEW latest point is genuinely newsworthy — a big
     move, a reversal (delta.py) — not merely because the file was revised.

  4. RE-HOOK. Notable new points get a fresh hook written from the new data, so the
     Today card reflects the new number (not a stale one).

State: data/_seen_state.json. Output: data/today.json.

Run: python daily_update.py            (daily run)
     python daily_update.py --seed      (baseline: record state, emit nothing)
     python daily_update.py --force-wb  (ignore the DB signal; re-scan World Bank now)
"""

import os
import json
import argparse
from pathlib import Path
from datetime import date, datetime, timezone
from calendar import monthrange

import pandas as pd
import requests

from source_config import lifecycle_for
import delta

DATA_DIR = Path("./data")
STATE_PATH = DATA_DIR / "_seen_state.json"
TODAY_PATH = DATA_DIR / "today.json"
CARDS_PATH = DATA_DIR / "cards.json"
WB_RAW = DATA_DIR / "worldbank_raw.csv"
WB_SOURCES_URL = "https://api.worldbank.org/v2/sources"


# ---------------------------------------------------------------------------
# 1. Cheap database-level change signal (World Bank)
# ---------------------------------------------------------------------------
def worldbank_db_marker() -> str | None:
    """ONE call: the WDI database's `lastupdated` date. Changes only when the World
    Bank actually republishes — most days this is identical and we do nothing."""
    try:
        r = requests.get(WB_SOURCES_URL, params={"format": "json", "per_page": 100}, timeout=30)
        r.raise_for_status()
        wdi = next((s for s in r.json()[1] if s.get("id") == "2"), None)
        return wdi.get("lastupdated") if wdi else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 2. Release calendar (deterministic dates, no polling)
# ---------------------------------------------------------------------------
def first_friday(y: int, m: int) -> date:
    first_weekday = monthrange(y, m)[0]           # 0=Mon … 6=Sun
    offset = (4 - first_weekday) % 7               # 4 = Friday
    return date(y, m, 1 + offset)


RELEASES = {
    "BLS_JOBS": {"source": "BLS", "desc": "Employment Situation (jobs report)",
                 "due": lambda d: d == first_friday(d.year, d.month)},
    "BLS_CPI": {"source": "BLS", "desc": "Consumer Price Index",
                "due": lambda d: 10 <= d.day <= 14},          # CPI ~2nd week
    "BEA_GDP": {"source": "BEA", "desc": "GDP (advance estimate)",
                "due": lambda d: d.month in (1, 4, 7, 10) and 26 <= d.day <= 30},
}


def releases_due(today: date) -> list[str]:
    return [name for name, cfg in RELEASES.items() if cfg["due"](today)]


# ---------------------------------------------------------------------------
# 3+4. Re-fetch changed source, delta-gate each series, re-hook the notable ones
# ---------------------------------------------------------------------------
def load_prev_worldbank() -> dict[tuple[str, str], tuple[list[int], list[float]]]:
    if not WB_RAW.exists():
        return {}
    df = pd.read_csv(WB_RAW)
    out = {}
    for (code, cc), g in df.groupby(["indicator_code", "country_code"]):
        g = g.sort_values("year")
        out[(code, str(cc))] = (list(g["year"].astype(int)), list(g["value"].astype(float)))
    return out


def scan_worldbank_deltas() -> list[dict]:
    """Re-fetch World Bank data and return the series whose NEW latest point is
    newsworthy per the delta gate. Only called when the DB signal changed."""
    from extract_worldbank import fetch_indicator_data, SEED_INDICATORS
    prev = load_prev_worldbank()
    events = []
    for code, name in SEED_INDICATORS.items():
        fresh = fetch_indicator_data(code)
        if fresh.empty:
            continue
        for cc, g in fresh.groupby("country_code"):
            g = g.sort_values("year")
            ny, nv = list(g["year"].astype(int)), list(g["value"].astype(float))
            po, pv = prev.get((code, str(cc)), ([], []))
            verdict = delta.evaluate(po, pv, ny, nv)
            if verdict and verdict.notable:
                events.append({
                    "source": "World Bank", "indicator_code": code, "indicator_name": name,
                    "country_code": str(cc), "country_name": g["country_name"].iloc[0],
                    "years": ny, "values": nv, "reasons": list(verdict.reasons),
                    "latest_year": verdict.latest_year, "latest_value": verdict.latest_value,
                })
    return events


def rehook_event(client, ev: dict) -> dict | None:
    """Write a fresh hook for a notable new data point and shape it as a card."""
    from generate_cards import headline_fact, generate_hook
    from categories import category_for
    series = [{"year": y, "value": v} for y, v in zip(ev["years"], ev["values"])]
    row = pd.Series({
        "value_start": ev["values"][0], "value_end": ev["values"][-1],
        "year_start": ev["years"][0], "year_end": ev["years"][-1],
        "total_pct_change": (ev["values"][-1] - ev["values"][0]) / (abs(ev["values"][0]) or 1),
        "indicator_code": ev["indicator_code"], "country_name": ev["country_name"],
        "indicator_name": ev["indicator_name"],
    })
    fact = headline_fact(row)
    hook, method = generate_hook(client, row, fact)
    if hook is None:
        return None
    return {
        "hook": hook, "hook_method": method, "headline_number": fact["token"],
        "source": ev["source"], "indicator_or_slug": ev["indicator_code"],
        "country_code": ev["country_code"], "country_name": ev["country_name"],
        "indicator_name": ev["indicator_name"], "category": category_for(ev["indicator_code"]),
        "year_start": ev["years"][0], "year_end": ev["years"][-1],
        "value_start": ev["values"][0], "value_end": ev["values"][-1],
        "series": series, "why_now": ", ".join(ev["reasons"]),
        "surfaced_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "update_kind": lifecycle_for(ev["indicator_code"]).supersede_behavior,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--force-wb", action="store_true", help="re-scan WB ignoring DB signal")
    args = parser.parse_args()

    state = json.loads(STATE_PATH.read_text()) if STATE_PATH.exists() else {}
    today = date.today()

    due = releases_due(today)
    if due:
        print(f"Release calendar: due today → {[RELEASES[d]['desc'] for d in due]} "
              "(fetch-on-release path; wire to extractors).")

    wb_marker = worldbank_db_marker()
    wb_changed = args.force_wb or (wb_marker is not None and state.get("World Bank|_db") != wb_marker)
    print(f"World Bank DB marker: {wb_marker} "
          f"({'CHANGED — scanning' if wb_changed else 'unchanged — skipping (1 call, done)'}).")

    if args.seed:
        state["World Bank|_db"] = wb_marker
        STATE_PATH.write_text(json.dumps(state, indent=2))
        print("Seeded baseline; emitted nothing.")
        return

    if not wb_changed:
        state["World Bank|_db"] = wb_marker
        STATE_PATH.write_text(json.dumps(state, indent=2))
        print("Nothing new today. (Most days, most sources have nothing new — expected.)")
        return

    events = scan_worldbank_deltas()
    print(f"Delta gate: {len(events)} series have a newsworthy new data point.")

    today_cards = []
    if events and os.environ.get("ANTHROPIC_API_KEY"):
        import anthropic
        client = anthropic.Anthropic()
        for ev in events:
            card = rehook_event(client, ev)
            if card:
                today_cards.append(card)
    elif events:
        print("  (ANTHROPIC_API_KEY not set — skipping re-hook; run with a key to write hooks.)")

    for i, c in enumerate(today_cards, 1):
        c["id"] = i
    TODAY_PATH.write_text(json.dumps(today_cards, indent=2, ensure_ascii=False))
    state["World Bank|_db"] = wb_marker
    STATE_PATH.write_text(json.dumps(state, indent=2))
    print(f"Today feed: {len(today_cards)} re-hooked data-news cards → data/today.json")


if __name__ == "__main__":
    main()
