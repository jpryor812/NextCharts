# NextCharts — Chart Selection & Interestingness Rules

The decision rules for deciding whether a chart deserves a card, and how to write
its hook. The statistical ranking (`rank_interestingness.py`) is a *pre-filter*
that surfaces candidates; these rules are the real bar. Core product emotion we're
optimizing for: **"huh, I didn't know that."**

---

## The 8 criteria

### 1. Does it contradict a common assumption? (highest-signal)
A chart is interesting if a reasonably informed person would guess the **wrong
direction, wrong magnitude, or wrong country** before seeing the data.
- ❌ "Global life expectancy has been rising" — everyone assumes this.
- ✅ "US life expectancy has been falling while rising everywhere else in the rich
  world" — contradicts "America = wealthy = healthy."

The AI must explicitly ask: *what would most people assume about this topic, and
does this chart contradict that assumption? If yes, how specifically?*

### 2. Is the human story obvious from the data? (protagonist)
A good card needs a **protagonist** — a country, a year, a turning point, a
specific number that anchors the surprise.
- ❌ "Global emissions per capita are flat."
- ✅ "India's emissions per capita are still one-eighth of America's, despite being
  the world's third-largest emitter." — protagonist (India), specific number
  (one-eighth), implicit tension.

Instruction: identify the single most surprising **specific** fact — one country,
one number, one time point — not a general trend.

### 3. Recentness — calibrated, not absolute
Most-recent ≠ most-interesting. Tiered rule:
- **Fast-moving topics** (energy, tech adoption, economic growth): prefer series
  with data from **2020 or later**; stale data undermines trust.
- **Structural/demographic topics** (population, literacy, life expectancy): the
  **long arc** (1800–present) is the story, not the last point.
- Flag any series whose most recent point is **pre-2015** as lower priority
  *unless* the historical arc itself is the hook.

### 4. Category balance — HARD constraint
Statistical ranking over-represents economics and climate (densest, most
volatile) and under-represents conflict, education, food, space.
**Rule: no more than 15% of cards from any single category per batch**, regardless
of interestingness score. This is a rule, not a guideline.

### 5. Country diversity — HARD constraint
Unconstrained selection gravitates to US/China/large economies (most data, most
dramatic absolute numbers).
**Rule: no more than 10% of cards from any single country per batch.**
Actively prioritize protagonists most users **wouldn't think to ask about** —
"Vietnam's manufacturing growth," "Rwanda's child mortality decline," "Portugal's
renewable transition." Highest "I didn't know that about that place" payoff.

### 6. The dinner-party test (final gate, sits above the others)
*"Would a curious, non-specialist person plausibly bring this up unprompted at a
dinner conversation after seeing it?"* If "probably not — too niche, too technical,
or too expected," **reject regardless of interestingness score.**

### 7. Avoid "depressing without redemption" (negative criterion)
A feed that's 20% "here's how bad things are" is emotionally exhausting and drives
churn. If a hook is purely negative with no surprising context or silver lining,
**flag for human review before publishing.** Prefer the redemptive framing of a
dark topic ("child mortality has plummeted 80% since 1990"). A rising-deaths chart
is only greenlit with a genuinely surprising angle — not just "this is bad."

### 8. Uniqueness within the feed — deduplicate NARRATIVELY
Two charts with different indicator codes can tell the same story ("CO₂ per capita"
and "CO₂ per unit of GDP" both = "is emissions decoupling from growth?"). For each
candidate, check whether the same **narrative** (not just metric) already exists in
the approved set. If a user would feel "I've basically seen this already," reject
it even if the underlying data differs.

---

## Recommended AI evaluation prompt (structured gates)

Rather than one open-ended prompt, use yes/no gates + forced output format:

```
You are evaluating a candidate chart card for a data discovery app.
Decide whether this chart is genuinely interesting to a curious
non-specialist, and if so, write a hook sentence.

CHART DATA:
- Indicator: {indicator_name}
- Country/region: {country_name}
- Key stat: {value_start} in {year_start} → {value_end} in {year_end}
  ({total_pct_change}% change)
- Steepest single-year jump: {steepest_yoy_pct}% in {steepest_year}
- Source: {source_name} ({license})

EVALUATION CRITERIA — answer each YES/NO and one sentence of reasoning:
1. ASSUMPTION TEST: Would most people guess the wrong direction,
   magnitude, or protagonist for this data?
2. PROTAGONIST TEST: Is there one specific country/year/number that
   anchors the surprise?
3. DINNER PARTY TEST: Would a curious non-specialist plausibly mention
   this unprompted after seeing it?
4. REDEMPTION TEST: If the chart shows something negative, does it have
   a surprising context or silver lining?

GATE: If any of criteria 1, 2, or 3 are NO, output REJECT and stop.

If all gates pass, output:
APPROVE
HOOK: [one sentence, specific number included, no jargon,
       present tense where possible]
HOOK_NUMBER: [the specific numeric value the hook references, pulled
              directly from the data — do not invent]
CATEGORY: [climate/health/economics/tech/demographics/conflict/
           education/environment/space/food]
SURPRISING_COUNTRY: [YES/NO — is the protagonist a country most users
                     wouldn't expect?]
```

`HOOK_NUMBER` is the anti-hallucination guard: the model outputs the number
separately so we can programmatically verify it exists in the actual data before
publishing.

---

## Mapping to the current pipeline (status)

| Rule | Status today | Gap to close |
|------|--------------|--------------|
| Statistical pre-filter | ✅ `rank_interestingness.py` (%-change, hockey-stick, volatility, inflection, cross-country z) | — |
| Anti-hallucination number | ✅ Python computes number, verifies verbatim in hook | Add explicit `HOOK_NUMBER` field |
| 1. Assumption test | ❌ not gated | Add LLM gate that can REJECT |
| 2. Protagonist test | ⚠️ partial (single-series framing) | Add gate |
| 3. Dinner-party gate | ❌ | Add gate |
| 4. Redemption test | ⚠️ soft (no clickbait, honest framing) | Add flag-for-review |
| 5 was 4. Category ≤15% | ❌ no category field yet | Tag each indicator with a category, enforce quota in selection |
| 5. Country ≤10% | ❌ only per-indicator + per-source caps | Add per-country cap in `select_diverse` |
| Surprising-country boost | ❌ | Prioritize non-obvious protagonists |
| 3. Recentness tiers | ❌ | Tag indicators fast-moving vs structural; down-rank pre-2015 |
| 8. Narrative dedup | ⚠️ only per-indicator-code cap | Group indicators into narrative clusters |
| `steepest_year` | ❌ magnitude computed, year not | `rank_interestingness.py` should emit the year of the steepest YoY jump |

Implementation order that gives the most lift for least work:
1. Add a **category** tag per indicator + enforce **≤15% category** and **≤10%
   country** quotas in `select_diverse` (pure selection, no extra API cost).
2. Emit `steepest_year` from the ranker.
3. Add the LLM **APPROVE/REJECT gate** (assumption + protagonist + dinner-party)
   to `generate_cards.py` — this over-generates candidates and keeps only those
   that pass, so budget for ~1.5–2× candidates per target card.
4. Redemption flag + narrative dedup.
