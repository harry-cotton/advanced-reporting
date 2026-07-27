> **Status: RESOLVED 2026-07-24.** Finding 1 (the config footgun) was fixed the same day.
> Finding 2 (only two pluggable metrics) is now resolved by the `codex/objective-aware-reporting`
> branch, merged into `main` at `be8b3a3`: `metrics.py`'s `KPI_METRICS` expanded from 2 to 8
> candidates (adds clicks/impressions/video_views/page_views/sessions/engaged_sessions), each
> still gated by "has a positive value in the loaded data"; the claims-vs-measured honesty
> visual is correctly scoped to only render `if col == "key_events"` (direction 1 below) rather
> than forcing a fabricated comparison for other metrics; and `reporting/objectives.py` goes
> further, giving each campaign an inferred/confirmed objective (awareness/engagement/
> conversion) with its own sensible metric priority list, so mixed-objective accounts get
> honest per-objective sections instead of one forced account-wide KPI. Kept below for the
> original trace/reasoning.

# Notes: Overview didn't follow the Setup-confirmed metric, and only two metrics are pluggable

## Finding 1 — fixed: an explicit config value silently locked the label

**Symptom:** confirming `conversions` as the primary outcome on the Setup page did not
change the label shown on the Overview/exec-summary page.

**Root cause:** `config/config.yaml` had `reporting.kpi_label: key events` — set during an
earlier session's FBI-leftover cleanup, intended as a harmless neutral placeholder. It
wasn't harmless: `"key events"` is literally the resolver's hardcoded default sentinel
(`DEFAULT_KPI_LABEL` in `reporting/framing.py`). The cascade
(`framing.py::resolve`, the `kpi_label` block) checks the config layer first and has a
special case — *if the config-layer label equals that exact default string, lock it in
immediately and stop*, without ever consulting `config/engagement.yaml` (the Setup-confirmed
answer). So the Setup confirmation was written correctly; the resolver simply never reached
it, because an unrelated earlier config edit was short-circuiting the whole
config > engagement > spec cascade before engagement.yaml was ever read.

**Fix applied:** `reporting.kpi_label` set back to `null` in `config/config.yaml`, with a
comment explaining the footgun so it isn't reintroduced. This is config-only — no code
change. **Not yet re-verified against a live Setup confirmation**, because the
`config/engagement.yaml` from testing was archived by `scripts/reset_test_data.py` before
this was traced. Confirm on the next fresh test: pick a primary metric on Setup, check the
Overview label updates.

**The generalizable lesson:** any config value that happens to collide with a resolver's
internal default/sentinel string can silently defeat a cascade that's otherwise designed so
"more specific wins." Worth a defensive follow-up (not scoped here): should the resolver
warn, rather than silently short-circuit, when a config-layer value exactly matches its own
default sentinel? That would have surfaced this the moment it was introduced instead of
several sessions later.

## Finding 2 — open: only two metrics can ever be the primary outcome

**Ask:** clicks or page views are sometimes the right primary metric for a client (e.g. an
awareness/traffic goal with no conversion tracking) — the Setup form should offer them, not
just `key_events`/`conversions`.

**Why this isn't a quick dropdown fix.** Traced the actual plumbing:

- `reporting/framing.py` hardcodes `PLUMBED_KPI_METRICS = ("key_events", "conversions")` —
  documented in-code as a deliberate v1 scope limit ("only these two metric identities are
  plumbed end-to-end").
- `agent/intake.py`'s `outcome_coverage()` / `propose_framing()` / `COST_PER_KEY` only ever
  consider this same pair as *primary-outcome* candidates (clicks and page_views already
  exist in `FUNNEL_CANDIDATES` — they're offerable as **funnel steps** today, just not as
  the primary metric).
- `dashboard/insights.py` doesn't take a `kpi_metric` parameter at all. It hard-branches
  `col = "key_events" if measured else "conversions"` at **10+ call sites** across the
  Overview's rendering functions.
- Most importantly: the dashboard's **signature honesty visual** ("platforms claim 3× the
  conversions analytics can measure") is built around *that specific pair* —
  platform-claimed `conversions` vs. analytics-measured `key_events`. It isn't a hardcoded
  column name so much as a hardcoded **concept**.

**The open product question this raises, not an engineering one:** what is the
claimed-vs-measured counterpart when the primary outcome is clicks or page views?

- Clicks are platform-self-reported only — there's no independent GA4 audit of "true
  clicks" the way `key_events` audits `conversions`. What would the honesty visual even
  compare against?
- Page views are GA4-measured only — there's no platform-claimed counterpart to page views
  in the current schema. Same problem in the other direction.

Three directions worth putting in front of Cowork, not deciding here:
1. **Scope the honesty visual to only the metrics that have a real claimed/measured pair**
   (conversions/key_events), and simply hide/disable that one visual when the client's
   primary metric is something else — the rest of the Overview (pacing, efficiency,
   channel tables) is metric-agnostic already and could work for any primary outcome.
2. **Define new claimed/measured pairs** per candidate metric where one plausibly exists
   (e.g. platform-claimed `impressions` vs. GA4 `sessions` as a reach-level honesty check) —
   more work, but keeps the honesty framing everywhere.
3. **Only ever offer the honesty visual for count-style outcomes with a genuine dual-sourced
   pair**, and for other metrics show a plainer, single-sourced framing labeled accordingly
   (no "claimed vs measured" framing at all when there's nothing to compare against).

## Suggested next step

Same handoff pattern as `docs/notes-intake-agent.md`: shape the product question in Cowork
(which of the three directions, or another) — this is a judgment call about what the
Overview should say when there's no dual-sourced pair, not something to infer from the code.
Then bring the shaped decision back here to plan the actual `insights.py`/`framing.py`/
`intake.py` threading of a real `kpi_metric` parameter.

## Not covered here

- Whether `PLUMBED_KPI_METRICS` should become fully open (any registry metric) or a curated,
  explicitly-extended list — a related but separable decision from the honesty-visual question.
- The defensive "warn on sentinel collision" idea from Finding 1 — noted, not designed.
