"""
NextCharts Pipeline — Stage 3: Hook writing + final card assembly.

Takes the top-N ranked series and writes a punchy <20-word hook per chart
using Claude (claude-sonnet-4-6). CRITICAL anti-hallucination rule: the model
NEVER invents a number. Python computes the real headline number from the data
and passes it as a fixed token the model must reproduce verbatim; after
generation we verify the number actually appears in the hook and regenerate /
fall back if it doesn't.

Outputs ./data/cards.json — one object per card with hook, source, slug/code,
country, indicator, license, and a source-correct attribution string.

Run locally:
  export ANTHROPIC_API_KEY=...   (or put it in ./.env)
  python generate_cards.py --limit 1000
"""

import os
import re
import json
import math
import time
import argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import anthropic

from combine_and_rank import SOURCES, load_source

DATA_DIR = Path("./data")
RANKED_PATH = DATA_DIR / "ranked_series.csv"
CARDS_PATH = DATA_DIR / "cards.json"

MODEL = "claude-sonnet-4-6"


def load_series_lookup() -> dict:
    """(source, country_code, indicator_code) -> [{year, value}, …] sorted by
    year, taken from the same raw extracts the ranking used. Lets each card carry
    its actual data points so the app can draw a native chart (not just OWID's
    web embed)."""
    frames = []
    for raw_name, _meta_name, label in SOURCES:
        raw, _ = load_source(raw_name, _meta_name, label)
        if not raw.empty:
            frames.append(raw)
    if not frames:
        return {}
    allraw = pd.concat(frames, ignore_index=True)
    # country_code is str for some sources (ISO codes) and int for others (FIPS),
    # and the ranked CSV reads the mixed column back as str — coerce both sides to
    # str so the (source, country_code, indicator) lookup keys actually match.
    allraw["country_code"] = allraw["country_code"].astype(str)
    lookup = {}
    for (src, cc, ind), g in allraw.groupby(["source", "country_code", "indicator_code"]):
        g = g.sort_values("year")
        lookup[(src, cc, ind)] = [
            {"year": int(y), "value": float(v)} for y, v in zip(g["year"], g["value"])
        ]
    return lookup


# ---------------------------------------------------------------------------
# Number formatting — done in Python, from the data. The model never sees a
# raw value it's allowed to restate; it only sees the ONE pre-formatted
# headline number it must include verbatim.
# ---------------------------------------------------------------------------

def human_number(value: float) -> str:
    """Format a value the way a human would say it in a one-liner."""
    a = abs(value)
    if a >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f} billion".replace(".0 ", " ")
    if a >= 1_000_000:
        return f"{value / 1_000_000:.1f} million".replace(".0 ", " ")
    if a >= 1_000:
        return f"{value:,.0f}"
    if a >= 100:
        return f"{value:.0f}"
    if a >= 1:
        return f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{value:.2f}".rstrip("0").rstrip(".")


# Indicators that are themselves a RATE (annual % inflation, unemployment rate):
# the value already fluctuates up and down, so multiplier ("inflation exploded
# 7.6x") or total-%-change framing misreads as cumulative growth and is
# misleading. For these we always use the honest absolute end value ("inflation
# reached 15%"). Multiplier/percent framing is reserved for accumulating levels.
RATE_INDICATOR_CODES = {
    "FP.CPI.TOTL.ZG",   # World Bank — inflation, consumer prices (annual %)
    "SL.UEM.TOTL.ZS",   # World Bank — unemployment (% of labour force)
    "OECD_CPI_INFL",    # OECD — inflation, CPI all-items (annual %)
    "OECD_UNE_RATE",    # OECD — harmonised unemployment rate
    "BLS_UNEMP_RATE",   # BLS — unemployment rate
    "BLS_LFPR",         # BLS — labor force participation rate
    "BLS_EMP_POP",      # BLS — employment-population ratio
    "EUROSTAT_UNEMP",   # Eurostat — unemployment rate
    "EUROSTAT_HICP",    # Eurostat — HICP inflation (annual %)
    "NASA_GISTEMP",     # NASA — temperature anomaly (crosses zero; use absolute)
}


def headline_fact(row: pd.Series) -> dict:
    """Pick the single most defensible headline number for this series and
    return it as both a display token and a short factual description the
    model can build a sentence around. Returns the chosen number as a STRING
    so we can later assert it appears literally in the hook."""
    v_start = float(row["value_start"])
    v_end = float(row["value_end"])
    y_start = int(row["year_start"])
    y_end = int(row["year_end"])
    pct = float(row["total_pct_change"])
    is_rate = row["indicator_code"] in RATE_INDICATOR_CODES

    # A series that starts at (or essentially at) zero makes multiplier and
    # percent-change math dishonest: "rose 9900%" or "grew 690x" are just
    # artifacts of dividing by a tiny floored denominator, not numbers a human
    # would truthfully state. For those, state the honest absolute end value
    # ("reached X, up from near-zero"). Threshold: start must be at least 1%
    # of the series' larger endpoint to earn a ratio-based headline.
    start_is_meaningful = abs(v_start) >= 0.01 * max(abs(v_end), 1e-9)

    if not is_rate and start_is_meaningful and v_start > 0 and v_end > 0 and (v_end / v_start) >= 3:
        factor = v_end / v_start
        token = f"{factor:.0f}x" if factor >= 10 else f"{factor:.1f}x"
        fact = (f"{row['country_name']}'s {row['indicator_name']} grew {token} "
                f"between {y_start} ({human_number(v_start)}) and {y_end} ({human_number(v_end)}).")
        return {"token": token, "fact": fact, "kind": "multiplier"}

    if not is_rate and start_is_meaningful and abs(pct) >= 0.10:
        token = f"{abs(pct) * 100:.0f}%"
        direction = "rose" if v_end > v_start else "fell"
        fact = (f"{row['country_name']}'s {row['indicator_name']} {direction} {token} "
                f"from {human_number(v_start)} in {y_start} to {human_number(v_end)} in {y_end}.")
        return {"token": token, "fact": fact, "kind": "percent"}

    # Rate indicators, or a near-zero/flat start: lead with the honest absolute
    # end value. For rates we name the year of the value rather than implying a
    # cumulative change.
    token = human_number(v_end)
    from_phrase = ("near-zero" if abs(v_start) < 0.01 * max(abs(v_end), 1e-9)
                   else human_number(v_start))
    fact = (f"In {y_end}, {row['country_name']}'s {row['indicator_name']} reached {token}, "
            f"up from {from_phrase} in {y_start}.")
    return {"token": token, "fact": fact, "kind": "absolute"}


# ---------------------------------------------------------------------------
# Hook generation
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You write the one-line takeaway for a data chart in a swipe feed. Imagine a "
    "friend just looked at the chart and turns to tell you, in plain words, the "
    "single thing they learned. Write THAT sentence.\n"
    "Rules, no exceptions:\n"
    "- 1-2 short sentences, 25 words max. Plain, conversational, concrete.\n"
    "- State the actual insight — what the data shows, the direction and scale of "
    "the change or comparison. The reader should understand the point WITHOUT "
    "opening the chart.\n"
    "- You are GIVEN one exact number token. Include it VERBATIM, character for "
    "character. Do not round it, reformat it, or add any other statistic.\n"
    "- Never invent a number, a cause, or a fact you were not given. Describe what "
    "the numbers show, not why it happened.\n"
    "- Do not add vague magnitude words the data didn't give you (no 'millions', "
    "'thousands', 'billions', 'huge', 'tiny') except inside the exact token.\n"
    "- NO teasing or clickbait. Banned: 'the chart shows', 'wild', 'staggering', "
    "'you won't believe', 'will surprise you', 'tells a story', 'brutal', "
    "'dramatic', 'jaw-dropping', or any 'wait till you see' phrasing.\n"
    "- No emoji, no hashtags, no quotation marks.\n"
    "Return ONLY the takeaway sentence."
)


def number_in_hook(hook: str, token: str) -> bool:
    """Verify the exact headline token appears in the hook. We compare on the
    digit/letter core so '12x' matches '12x' and '60%' matches '60%' even if
    surrounding punctuation differs, but a DIFFERENT number fails."""
    core = token.replace(",", "").lower()
    hook_norm = hook.replace(",", "").lower()
    return core in hook_norm


# Clickbait/tease phrases the takeaway must not contain — enforced after
# generation, not just requested in the prompt.
BANNED_PHRASES = [
    "the chart", "this chart", "wild", "staggering", "you won't believe",
    "will surprise you", "tells a story", "tells the whole story", "brutal",
    "dramatic", "jaw-dropping", "wait till", "wait until", "behind that number",
    "behind this number", "surprise you", "out of control",
]


def is_clean_takeaway(hook: str) -> bool:
    low = hook.lower()
    return not any(p in low for p in BANNED_PHRASES)


GATE_SYSTEM_PROMPT = (
    "You are the editor of a data-chart discovery feed whose whole emotion is "
    "'huh, I didn't know that.' Decide whether THIS chart earns a spot, using "
    "three gates:\n"
    "1. ASSUMPTION — would a reasonably informed person guess the wrong "
    "direction, magnitude, or country here? If it merely confirms what everyone "
    "already assumes, it FAILS.\n"
    "2. PROTAGONIST — is there a specific country/number/turning point that "
    "anchors a surprise?\n"
    "3. DINNER-PARTY — would a curious non-specialist plausibly bring this up "
    "unprompted?\n"
    "If it fails ANY gate, output exactly: REJECT\n"
    "Otherwise write the one-line tell-a-friend takeaway. Rules for the takeaway: "
    "1-2 sentences, 25 words max, plain and concrete, no clickbait or hype words "
    "(wild/staggering/dramatically/the chart), include the given number token "
    "VERBATIM, invent no other number. Output only 'REJECT' or the takeaway."
)


def generate_gated_hook(client, row: pd.Series, fact: dict,
                        max_attempts: int = 2) -> tuple[str | None, str]:
    """Approve/reject gate + hook in one call. Returns (hook, 'model') if the
    chart passes the interestingness gates, or (None, 'rejected') if it doesn't."""
    user_msg = (
        f"Number token to include verbatim: {fact['token']}\n"
        f"The fact: {fact['fact']}\n"
        f"Category: {row['indicator_name']} | {row['country_name']}\n"
        f"Decide (REJECT or the takeaway)."
    )
    for attempt in range(max_attempts):
        try:
            resp = client.messages.create(
                model=MODEL, max_tokens=110, system=GATE_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_msg}],
            )
            text = resp.content[0].text.strip()
            if text.upper().startswith("REJECT") or text.upper() == "REJECT":
                return None, "rejected"
            hook = text.strip('"')
            if (number_in_hook(hook, fact["token"]) and len(hook.split()) <= 25
                    and is_clean_takeaway(hook)):
                return hook, "model"
        except Exception as e:
            print(f"     [WARN] API error: {e}")
            time.sleep(2 * (attempt + 1))
    return None, "rejected"


def fallback_hook(row: pd.Series, fact: dict) -> str:
    """Deterministic, number-correct takeaway used if the model is unavailable or
    keeps failing verification. Guarantees we never ship a card without one. The
    `fact` string is already a plain declarative statement of the takeaway."""
    return fact["fact"].rstrip(".") + "."


def generate_hook(client, row: pd.Series, fact: dict, max_attempts: int = 3) -> tuple[str, str]:
    """Returns (hook, method) where method is 'model' or 'fallback'."""
    user_msg = (
        f"Number token to include verbatim: {fact['token']}\n"
        f"The fact (for context — do not add other numbers from it): {fact['fact']}\n"
        f"Category: {row['indicator_name']}\n"
        f"Write the takeaway."
    )
    for attempt in range(max_attempts):
        try:
            resp = client.messages.create(
                model=MODEL,
                max_tokens=100,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_msg}],
            )
            hook = resp.content[0].text.strip().strip('"')
            if (number_in_hook(hook, fact["token"])
                    and len(hook.split()) <= 25
                    and is_clean_takeaway(hook)):
                return hook, "model"
        except Exception as e:
            print(f"     [WARN] API error: {e}")
            time.sleep(2 * (attempt + 1))
    return fallback_hook(row, fact), "fallback"


def select_diverse(ranked: pd.DataFrame, n: int, max_per_indicator: int = 100,
                   max_category_frac: float = 0.15, max_country_frac: float = 0.10,
                   us_max_frac: float = 0.30, max_source_frac: float = 0.37) -> pd.DataFrame:
    """Pick the N cards for the feed under the diversity constraints from
    docs/chart-selection-rules.md, greedily by interestingness score:

    - no single indicator over `max_per_indicator` (avoids near-identical rows)
    - no category over `max_category_frac` (default 15%)
    - no source over `max_source_frac` (default 37%, so WB/OWID don't dominate)
    - every non-US country over `max_country_frac` (default 10%)
    - US content prioritised up to `us_max_frac` (default 30%): most users are
      US-based, and US state data scores lower than dramatic foreign series, so we
      consider US rows FIRST (still subject to every other cap) rather than letting
      them get crowded out.

    Feed order then round-robins by category so consecutive cards vary.
    """
    ranked = ranked.sort_values("interestingness_score", ascending=False)
    cat_cap = math.ceil(max_category_frac * n)
    country_cap = math.ceil(max_country_frac * n)
    us_cap = math.ceil(us_max_frac * n)
    source_cap = math.ceil(max_source_frac * n)

    ind_count, cat_count, src_count, country_count = {}, {}, {}, {}
    us_count = 0
    picked, picked_set = [], set()

    def try_add(idx, row) -> bool:
        nonlocal us_count
        ind, cat, src = row["indicator_code"], row.get("category", "other"), row["source"]
        is_us = bool(row.get("is_us"))
        ckey = str(row["country_name"]).lower()
        if (ind_count.get(ind, 0) >= max_per_indicator
                or cat_count.get(cat, 0) >= cat_cap
                or src_count.get(src, 0) >= source_cap
                or (is_us and us_count >= us_cap)
                or (not is_us and country_count.get(ckey, 0) >= country_cap)):
            return False
        picked.append(idx)
        picked_set.add(idx)
        ind_count[ind] = ind_count.get(ind, 0) + 1
        cat_count[cat] = cat_count.get(cat, 0) + 1
        src_count[src] = src_count.get(src, 0) + 1
        if is_us:
            us_count += 1
        else:
            country_count[ckey] = country_count.get(ckey, 0) + 1
        return True

    # Pass 1: US content first (maximise it toward its cap, still under other caps).
    us_ranked = ranked[ranked["is_us"] == True]  # noqa: E712
    for idx, row in us_ranked.iterrows():
        if len(picked) >= n or us_count >= us_cap:
            break
        try_add(idx, row)
    # Pass 2: fill the rest with the best remaining series under all caps.
    for idx, row in ranked.iterrows():
        if len(picked) >= n:
            break
        if idx not in picked_set:
            try_add(idx, row)

    sel = ranked.loc[picked].copy()
    # Feed order: round-robin by category (best of each category, then next, …).
    sel["_cat_rank"] = sel.groupby("category").cumcount()
    sel = sel.sort_values(["_cat_rank", "interestingness_score"], ascending=[True, False])
    return sel.drop(columns=["_cat_rank"]).reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=1000, help="number of top cards to generate")
    parser.add_argument("--smoke", type=int, default=0, help="generate only N cards as a smoke test")
    parser.add_argument("--workers", type=int, default=8, help="concurrent API calls")
    parser.add_argument("--max-per-indicator", type=int, default=100,
                        help="cap on how many cards any single indicator can contribute")
    parser.add_argument("--no-curated", action="store_true",
                        help="skip the curated non-time-series (age/gender/income) charts")
    parser.add_argument("--commercial-only", action="store_true",
                        help="keep only freely/commercially licensed charts (for a paid app)")
    parser.add_argument("--gate", action="store_true",
                        help="apply the LLM approve/reject interestingness gate")
    parser.add_argument("--gate-overselect", type=float, default=3.0,
                        help="candidate multiple to generate when gating (gate rejects ~60-70%)")
    args = parser.parse_args()

    if not RANKED_PATH.exists():
        print(f"Missing {RANKED_PATH}. Run combine_and_rank.py first.")
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY not set (put it in ./.env or export it). Aborting.")
        return

    ranked = pd.read_csv(RANKED_PATH)
    if "commercial_ok" not in ranked.columns:
        ranked["commercial_ok"] = True
    if args.commercial_only:
        # Paid-app mode: keep only freely/commercially licensed charts.
        before = len(ranked)
        ranked = ranked[ranked["commercial_ok"] == True]  # noqa: E712
        print(f"Commercial-only mode: kept {len(ranked)}/{before} freely-licensed series.")
    else:
        n_nc = int((~ranked["commercial_ok"]).sum())
        print(f"Free-app mode: including all {len(ranked)} series "
              f"({n_nc} non-commercial, tagged commercial_ok=False).")

    n = args.smoke if args.smoke else args.limit
    # With the gate on, over-select candidates — some will be REJECTed as not
    # interesting enough, and we keep the first N that pass.
    n_candidates = min(len(ranked), int(n * args.gate_overselect)) if args.gate else n
    top = select_diverse(ranked, n_candidates, args.max_per_indicator)
    mode = f"gate ON, {len(top)} candidates -> keep {n}" if args.gate else f"{len(top)} cards"
    print(f"Generating hooks with {MODEL} ({mode}, max {args.max_per_indicator}/indicator)...")

    print("  loading raw series so each card can draw a native chart...")
    series_lookup = load_series_lookup()

    client = anthropic.Anthropic()

    def build_card(order: int, row: pd.Series) -> dict | None:
        fact = headline_fact(row)
        if args.gate:
            hook, method = generate_gated_hook(client, row, fact)
            if hook is None:
                return None  # failed the interestingness gate
        else:
            hook, method = generate_hook(client, row, fact)
        slug_or_code = row["indicator_code"]
        is_owid = row["source"] == "Our World in Data"
        series = series_lookup.get((row["source"], str(row["country_code"]), row["indicator_code"]), [])
        return {
            "_order": order,
            "id": order + 1,
            "hook": hook,
            "hook_method": method,
            "headline_number": fact["token"],
            "source": row["source"],
            "indicator_or_slug": slug_or_code,
            "chart_url": row.get("chart_url"),
            "embed_url": (f"https://ourworldindata.org/grapher/{slug_or_code}"
                         if is_owid else None),
            "country_code": row["country_code"],
            "country_name": row["country_name"],
            "indicator_name": row["indicator_name"],
            "year_start": int(row["year_start"]),
            "year_end": int(row["year_end"]),
            "value_start": float(row["value_start"]),
            "value_end": float(row["value_end"]),
            "interestingness_score": float(row["interestingness_score"]),
            "license": row.get("license"),
            "commercial_ok": bool(row.get("commercial_ok", True)),
            "attribution_string": row.get("attribution_string"),
            "series": series,
        }

    cards = []
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(build_card, order, row)
                   for order, (_, row) in enumerate(top.iterrows())]
        for fut in as_completed(futures):
            result = fut.result()
            if result is not None:
                cards.append(result)
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(top)} processed, {len(cards)} kept")

    # Keep the first N that passed the gate, in candidate (interestingness) order.
    cards.sort(key=lambda c: c["_order"])
    if args.gate:
        n_rejected = len(top) - len(cards)
        print(f"  gate: {n_rejected} rejected, {len(cards)} passed; keeping top {n}.")
        cards = cards[:n]
    for new_id, c in enumerate(cards, start=1):
        c["id"] = new_id
        c.pop("_order", None)

    # Curated non-time-series charts (age / gender / income / scatter), rendered
    # as live OWID embeds. These bypass the tabular ranker.
    if not args.no_curated:
        from curated_charts import build_curated_cards, number_in_data
        print("  building curated (age/gender/income/scatter) charts...")
        curated = build_curated_cards(client, MODEL, number_in_data, start_id=len(cards) + 1,
                                      commercial_only=args.commercial_only)
        cards.extend(curated)

    n_fallback = sum(1 for c in cards if c["hook_method"] == "fallback")

    CARDS_PATH.write_text(json.dumps(cards, indent=2, ensure_ascii=False))
    print(f"\nSaved {len(cards)} cards to {CARDS_PATH}")
    print(f"  {len(cards) - n_fallback} model-written, {n_fallback} deterministic fallbacks.")
    print(f"\nSample cards:")
    for c in cards[:5]:
        print(f"  [{c['source']}] {c['hook']}")
        print(f"      -> {c['attribution_string']}")


if __name__ == "__main__":
    main()
