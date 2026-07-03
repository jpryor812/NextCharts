"""
Curated (non-time-series) chart cards.

Not every interesting chart is a country x year trend. Charts split by AGE,
GENDER, INCOME level, or shown as a SCATTER are often more surprising ("time
with friends peaks at 18 then declines for life"). These don't fit the tabular
interestingness ranker, so instead of scoring them we hand-pick genuinely
interesting OWID charts and render them as live OWID grapher embeds (the grapher
handles any shape natively, and the app already embeds OWID charts).

Anti-hallucination still holds: we pull the chart's actual data, ask the model
for a takeaway plus a HOOK_NUMBER, and verify that number appears in the data.

License: same rule as extract_owid — anything WHO/IEA/IRENA-sourced is skipped.
"""

import io
import re
import requests
import pandas as pd

BASE = "https://ourworldindata.org/grapher"
RESTRICTED = ("WHO", "WORLD HEALTH ORGANIZATION", "IEA", "INTERNATIONAL ENERGY AGENCY",
              "IRENA")

# Hand-picked charts whose interest comes from a non-time dimension.
CURATED = [
    {"slug": "time-spent-with-relationships-by-age-us", "category": "society",
     "dimension": "age", "note": "who Americans spend their time with, across the lifespan"},
    {"slug": "life-expectancy-vs-gdp-per-capita", "category": "health",
     "dimension": "scatter", "note": "how life expectancy rises with income across countries"},
    {"slug": "economic-inequality-gini-index", "category": "economics",
     "dimension": "income", "note": "how unequal incomes are within each country"},
    {"slug": "female-labor-force-participation-rates", "category": "society",
     "dimension": "gender", "note": "how much women participate in the labor force"},
]


def _fetch(slug: str):
    csv = requests.get(f"{BASE}/{slug}.csv", timeout=30)
    meta = requests.get(f"{BASE}/{slug}.metadata.json", timeout=30)
    if csv.status_code != 200 or meta.status_code != 200:
        return None, None
    df = pd.read_csv(io.StringIO(csv.text))
    return df, meta.json()


def _is_restricted(metadata: dict) -> bool:
    cols = list(metadata.get("columns", {}).values())
    cite = " ".join((c.get("citationLong") or c.get("citationShort") or "") for c in cols)
    return any(k in cite.upper() for k in RESTRICTED)


def _numeric_value_set(df: pd.DataFrame) -> set[str]:
    """Every numeric value in the chart, as normalized strings, so we can verify
    a hook's number actually came from the data (rounded forms included)."""
    vals = set()
    for col in df.select_dtypes("number").columns:
        for v in df[col].dropna():
            for form in (f"{v:.0f}", f"{v:.1f}", f"{v:.2f}"):
                vals.add(form.rstrip("0").rstrip(".").replace("-", ""))
    return vals


def _digest(df: pd.DataFrame, cfg: dict) -> str:
    """A compact, factual summary the model can anchor a takeaway on."""
    num_cols = [c for c in df.select_dtypes("number").columns if c.lower() != "year"]
    x_col = "Year" if "Year" in df.columns else (df.columns[1] if len(df.columns) > 1 else None)
    lines = []
    if "Entity" in df.columns:
        ents = df["Entity"].unique()
        lines.append(f"Entities: {', '.join(map(str, ents[:8]))}"
                     + (" …" if len(ents) > 8 else ""))
    if x_col:
        lines.append(f"X axis ({cfg['dimension']}): {df[x_col].min()} to {df[x_col].max()}")
    for c in num_cols[:6]:
        s = df[c].dropna()
        if s.empty:
            continue
        lines.append(f"'{c}': min {s.min():.1f}, max {s.max():.1f}")
    return "\n".join(lines)


def build_curated_cards(client, model: str, number_in_data, start_id: int = 100000,
                        commercial_only: bool = False) -> list[dict]:
    """Returns a list of card dicts (embed-rendered) for the curated charts."""
    cards = []
    for i, cfg in enumerate(CURATED):
        df, metadata = _fetch(cfg["slug"])
        if df is None:
            print(f"     [curated] {cfg['slug']} not found — skipping")
            continue
        # Non-commercial (WHO/IEA/IRENA) charts are no longer skipped — they're
        # included and tagged commercial_ok=False for the free app.
        commercial_ok = not _is_restricted(metadata)
        if commercial_only and not commercial_ok:
            print(f"     [curated] {cfg['slug']} non-commercial — skipped (commercial-only mode)")
            continue

        title = metadata.get("chart", {}).get("title", cfg["slug"])
        subtitle = metadata.get("chart", {}).get("subtitle", "")
        value_set = _numeric_value_set(df)

        user_msg = (
            f"CHART TITLE: {title}\n"
            f"WHAT IT SHOWS: {subtitle}\n"
            f"This chart is split by {cfg['dimension'].upper()} (not time): {cfg['note']}.\n"
            f"DATA DIGEST:\n{_digest(df, cfg)}\n\n"
            "Write the one-line takeaway a curious person would tell a friend after "
            "seeing this. Then on a second line output 'HOOK_NUMBER: <the exact "
            "number from the data your sentence uses>'."
        )
        system = (
            "You write plain, specific, non-clickbait takeaways for data charts. "
            "1-2 sentences, no jargon. Use exactly one real number from the data and "
            "never invent a number. Do NOT use hype words (dramatically, enormously, "
            "surges, staggering, wild) — just state the fact plainly. "
            "Output the takeaway, then a line 'HOOK_NUMBER: N'."
        )
        hook, token = "", ""
        for _ in range(3):
            try:
                resp = client.messages.create(model=model, max_tokens=140, system=system,
                                              messages=[{"role": "user", "content": user_msg}])
                text = resp.content[0].text.strip()
            except Exception as e:
                print(f"     [curated] {cfg['slug']} API error: {e}")
                break
            m = re.search(r"HOOK_NUMBER:\s*([-\d.,%x]+)", text)
            cand = re.split(r"HOOK_NUMBER:", text)[0].strip().strip('"')
            tok = (m.group(1).strip() if m else "")
            if _is_clean(cand) and tok and number_in_data(tok, value_set) and len(cand.split()) <= 40:
                hook, token = cand, tok
                break
        if not hook:
            print(f"     [curated] {cfg['slug']} no clean verified hook — skipping")
            continue

        cards.append({
            "id": start_id + i,
            "hook": hook,
            "hook_method": "curated",
            "headline_number": token,
            "source": "Our World in Data",
            "indicator_or_slug": cfg["slug"],
            "chart_url": f"{BASE}/{cfg['slug']}",
            "embed_url": f"{BASE}/{cfg['slug']}",
            "country_code": "WORLD",
            "country_name": "Global",
            "indicator_name": title,
            "category": cfg["category"],
            "dimension": cfg["dimension"],
            "year_start": 0, "year_end": 0, "value_start": 0.0, "value_end": 0.0,
            "interestingness_score": 1.0,
            "license": "CC BY" if commercial_ok else "CC BY-NC (non-commercial)",
            "commercial_ok": commercial_ok,
            "attribution_string": (f"Data: Our World in Data (CC BY). Retrieved from "
                                   f"{BASE}/{cfg['slug']}"),
            "series": [],
        })
        print(f"     [curated] {cfg['slug']} ✓  {hook[:60]}")
    return cards


# Reject model meta-commentary and hype that occasionally leaks into the text.
_BAD_MARKERS = ("let me", "rephrase", "here's", "here is", "i'll", "i will",
                "actually,", "wait", "dramatically", "enormously", "surges",
                "staggering", "the chart", "wild")


def _is_clean(hook: str) -> bool:
    low = hook.lower()
    return bool(hook) and not any(m in low for m in _BAD_MARKERS)


def number_in_data(token: str, value_set: set[str]) -> bool:
    core = token.replace(",", "").replace("%", "").replace("x", "").replace("-", "").strip().lower()
    if not core:
        return False
    core = core.rstrip("0").rstrip(".") if "." in core else core
    return core in value_set
