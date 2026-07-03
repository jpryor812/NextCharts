"""
NextCharts Pipeline — Stage 4: cached "Learn More" explainers.

Design (per product decision): a chart's Learn-More text is generated ONCE, cached
keyed by the chart's identity, and served to every user who taps Learn More —
marginal cost per click approaches zero. It's refreshed only when it's genuinely
stale: older than the refresh window, the prompt version changed, or the chart's
underlying data was updated that week (flagged by the daily pipeline).

Content is the 4-section structure:
  1. What the data shows   (numbers straight from the verified data)
  2. Why it happened       (causal synthesis)
  3. What it means now      (current relevance; where a news refresh lands)
  4. What to look at next   (2-3 related charts from our own catalog, with reasons)

Cache: data/learn_more_cache.json. Each card gets `learn_more` plus provenance
(`learn_more_updated`, `learn_more_trigger`) so the app can show "Updated 3 days
ago when …".

Run after generate_cards.py:  python generate_learn_more.py
"""

import os
import json
import argparse
from pathlib import Path
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import anthropic

CARDS_PATH = Path("./data/cards.json")
CACHE_PATH = Path("./data/learn_more_cache.json")
MODEL = "claude-sonnet-4-6"
GENERATION_VERSION = 2          # bump to force a full regenerate after a prompt change
REFRESH_AFTER_DAYS = 7          # weekly refresh window

SYSTEM_PROMPT = (
    "You write the cached 'Learn More' explainer for a data-chart card, read by "
    "curious non-specialists (write for a sharp 25-year-old, not an economist). "
    "Output EXACTLY four sections, each 2-3 sentences, with these bold headers:\n"
    "**What the data shows** — reference the exact numbers given; invent nothing.\n"
    "**Why it happened** — the causal story (synthesis from general knowledge is "
    "fine here; do not fabricate specific statistics).\n"
    "**What it means now** — the 'so what' today; incorporate RECENT CONTEXT if given.\n"
    "**What to look at next** — name the related charts provided and say specifically "
    "why each deepens this story.\n"
    "Rules: never invent a statistic not in CHART DATA; no jargon without a plain "
    "gloss; 200-300 words total; don't start a section with 'In conclusion'."
)


def chart_key(card: dict) -> str:
    return f"{card.get('source')}|{card.get('indicator_or_slug')}|{card.get('country_code')}"


def related_cards(card: dict, all_cards: list[dict], k: int = 3) -> list[dict]:
    ids = card.get("related_ids") or []
    by_id = {c["id"]: c for c in all_cards}
    picks = [by_id[i] for i in ids if i in by_id][:k]
    if len(picks) < k:  # fall back to same-category neighbours
        for c in all_cards:
            if (c["id"] != card["id"] and c.get("category") == card.get("category")
                    and c["indicator_name"] != card["indicator_name"] and c not in picks):
                picks.append(c)
            if len(picks) >= k:
                break
    return picks


def make_prompt(card: dict, related: list[dict], recent_context: str) -> str:
    rel = "\n".join(f"- {c['country_name']} · {c['indicator_name']}: \"{c['hook']}\""
                    for c in related) or "(none)"
    return (
        "CHART DATA (verified — do not alter numbers):\n"
        f"- Indicator: {card['indicator_name']}\n"
        f"- Country/region: {card['country_name']}\n"
        f"- Value: {card.get('value_start')} ({card.get('year_start')}) -> "
        f"{card.get('value_end')} ({card.get('year_end')})\n"
        f"- Source: {card['source']} ({card.get('license')})\n"
        f"- Hook shown to user: \"{card['hook']}\"\n\n"
        f"RECENT CONTEXT: {recent_context or 'None new this week.'}\n\n"
        f"RELATED CHARTS IN OUR CATALOG (for section 4):\n{rel}\n\n"
        "Write the four-section Learn More explainer."
    )


def is_stale(entry: dict, data_updated: bool) -> bool:
    if entry.get("generation_version") != GENERATION_VERSION or data_updated:
        return True
    try:
        gen = datetime.fromisoformat(entry["generated_at"])
    except (KeyError, ValueError):
        return True
    return datetime.now(timezone.utc) - gen > timedelta(days=REFRESH_AFTER_DAYS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--force", action="store_true", help="ignore cache, regenerate all")
    parser.add_argument("--updated-keys", default="",
                        help="comma-separated chart keys whose data changed this week")
    args = parser.parse_args()

    if not CARDS_PATH.exists() or not os.environ.get("ANTHROPIC_API_KEY"):
        print("Need data/cards.json and ANTHROPIC_API_KEY.")
        return
    cards = json.loads(CARDS_PATH.read_text())
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    updated_keys = set(filter(None, args.updated_keys.split(",")))
    client = anthropic.Anthropic()

    # Decide which cards actually need generation (cache miss / stale / data changed).
    todo = []
    for card in cards:
        key = chart_key(card)
        entry = cache.get(key)
        data_updated = key in updated_keys
        if args.force or entry is None or is_stale(entry, data_updated):
            todo.append((card, "data update" if data_updated else
                         ("new" if entry is None else "weekly refresh")))
    print(f"{len(cards)} cards; {len(todo)} need (re)generation, "
          f"{len(cards) - len(todo)} served from cache.")

    def enrich(card: dict, trigger: str):
        related = related_cards(card, cards)
        recent = "" if trigger != "data update" else \
            f"This chart's underlying {card['source']} data was updated this week."
        try:
            resp = client.messages.create(
                model=MODEL, max_tokens=650, system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": make_prompt(card, related, recent)}])
            text = resp.content[0].text.strip()
        except Exception as e:
            print(f"  [WARN] {card['id']}: {e}")
            return None
        return {
            "content": text,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "generation_version": GENERATION_VERSION,
            "trigger": trigger,
            "related_ids": [c["id"] for c in related],
        }

    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(enrich, card, trig): card for card, trig in todo}
        for fut in as_completed(futs):
            card = futs[fut]
            entry = fut.result()
            if entry:
                cache[chart_key(card)] = entry
            done += 1
            if done % 25 == 0:
                print(f"  {done}/{len(todo)} generated")

    CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False))

    # Attach cached content + provenance to every card, then write cards.json.
    for card in cards:
        entry = cache.get(chart_key(card))
        if entry:
            card["learn_more"] = entry["content"]
            card["learn_more_updated"] = entry["generated_at"][:10]
            card["learn_more_trigger"] = entry["trigger"]
            card["related_ids"] = entry.get("related_ids", card.get("related_ids"))
    CARDS_PATH.write_text(json.dumps(cards, indent=2, ensure_ascii=False))
    print(f"Cache now holds {len(cache)} explainers; cards.json updated.")


if __name__ == "__main__":
    main()
