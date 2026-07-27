"""Explore — the interactive drill-down dashboard (KPI pyramid, funnel, lens, table).

This is the pre-redesign dashboard, kept as a sub-page: the landing page (app.py) is
the editorial narrative Overview; dense interactive exploration lives below the fold
here. R3 splits this further into Channels / Audiences / Data quality pages.
"""
from __future__ import annotations
import sys
from pathlib import Path
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))
from advanced_reporting.agent import load_active_spec  # noqa: E402
from advanced_reporting.dashboard import filters, insights, theme  # noqa: E402
from advanced_reporting.reporting import metrics as M  # noqa: E402
from advanced_reporting.reporting import lens as L  # noqa: E402
from advanced_reporting.reporting.framing import resolve_framing  # noqa: E402
from advanced_reporting.utils import load_config  # noqa: E402

st.set_page_config(page_title="Advanced Reporting — Explore", layout="wide")
theme.inject_css()
theme.nav_bar()
st.title("Explore")
st.caption("KPI pyramid, funnel and free-text lens over the weekly metrics — "
           "filter in the sidebar, or describe the campaign below.")

# The free-text lens is a marquee feature — give it a prominent on-page box (not a small
# sidebar input). It feeds the same deterministic parser; "Smart parsing" is the LLM path.
with st.container(border=True):
    st.markdown("**Report lens** — describe the campaign in your words and the page retunes.")
    _lc1, _lc2 = st.columns([4, 1])
    with _lc1:
        lens_text = st.text_input(
            "Report lens", label_visibility="collapsed",
            placeholder="e.g. an awareness push on Meta and Display — focus on cost "
                        "per application")
    with _lc2:
        use_llm = st.toggle(
            "Smart parsing", value=False,
            help="Off = deterministic keyword parser (no network). On = one Claude call "
                 "per unique lens text; needs ANTHROPIC_API_KEY.")

metrics_f = ROOT / "data" / "processed" / "channel_weekly_metrics.csv"
summary_f = ROOT / "outputs" / "channel_summary.csv"

if not metrics_f.exists():
    st.warning("No processed data yet. Run `python scripts/run_pipeline.py` first.")
    st.stop()


@st.cache_data
def _load_metrics(path: str, mtime: float) -> pd.DataFrame:
    return pd.read_csv(path, parse_dates=["date"])


@st.cache_data
def _parse_lens_cached(text: str, use_llm: bool):
    # cached per (text, toggle): Streamlit reruns this script on EVERY widget
    # interaction, and an uncached parse re-fired a live LLM call each time —
    # latency on every click, plus the parse could change between reruns
    return L.parse_lens(text, use_llm=use_llm)


m = _load_metrics(str(metrics_f), metrics_f.stat().st_mtime)
has_engagement = "sessions" in m.columns
_rep = (load_config().get("reporting", {}) or {})
_spec, _ = load_active_spec(ROOT)
# framing resolver: stale-engagement labels/targets are dropped, never rendered as
# true. This page shows CLIENT targets only (config or engagement-confirmed bands —
# pre-existing "no spec benchmarks here" semantics via client_target_keys).
_res = resolve_framing(m, ROOT, spec=_spec)
kpi_label = _res.kpi_label
kpi_metric = _res.kpi_metric
_targets = {k: v for k, v in _res.targets.items()
            if k in _res.client_target_keys}
theme.intake_banner(_res)

# --- sidebar: global filters + goal lens ---
dr, chsel = filters.sidebar_filters(
    m["channel"].unique(), m["date"].min().date(), m["date"].max().date())

goals_cfg = M.load_campaign_goals()
goal_tiers = goals_cfg.get("goal_primary_tier") or {
    "awareness": "reach", "consideration": "intent", "conversion": "outcome"}
goal_list = list(goal_tiers.keys())
default_goal = goals_cfg.get("default_goal", goal_list[-1] if goal_list else "conversion")
goal = st.sidebar.pills(
    "Campaign goal (report lens)", goal_list, selection_mode="single",
    default=default_goal, key="_explore_goal") or default_goal
primary = M.primary_tier(goal, goals_cfg)

lens_spec = None
if lens_text.strip():
    lens_spec = _parse_lens_cached(lens_text.strip(), use_llm)
    goal, primary = lens_spec.goal, lens_spec.primary_tier
    st.sidebar.caption(f"Lens overrides the goal selector → **{goal}**"
                       + (f", channels: {', '.join(lens_spec.channels)}"
                          if lens_spec.channels else ""))

f = filters.apply(m, dr, chsel)
if lens_spec is not None and lens_spec.channels:
    f = f[f["channel"].isin(lens_spec.channels)]
if f.empty:
    st.info("No rows for the current filters.")
    st.stop()

# --- headline tiles: the same KPI-driven, honest tiles as the Overview (spend, outcome,
# cost/outcome, claim ratio) — never the goal-blind "$0 revenue / 0.00x ROAS" row, which
# reads as "the campaign returned nothing" on an engagement with no revenue tracking.
_tiles = insights.headline_tiles(f, kpi_label, kpi_metric=kpi_metric)
_tcols = st.columns(len(_tiles))
for _col, _t in zip(_tcols, _tiles):
    with _col:
        theme.metric_card(_t["label"], _t["value"], delta=_t.get("delta"),
                          delta_color=_t["delta_color"], help=_t.get("help"))
_rev_total = float(f["platform_revenue"].fillna(0).sum())
if _rev_total > 0:
    st.caption(f"Attributed revenue {insights._money(_rev_total)} · blended ROAS "
               f"{_rev_total / float(f['spend'].sum()):.2f}x (platform-attributed).")
st.divider()

if not has_engagement:
    st.caption("Intent (engagement) tier isn't in the data yet — re-run "
               "`python scripts/run_pipeline.py` after the Phase-2 engagement update to "
               "populate sessions/engagement. Reach + outcome tiers show below.")

# --- KPI pyramid (apex -> base) as goal gauges, primary tier flagged by the lens ---
st.subheader("KPI pyramid")
st.caption(f"Goal lens: **{goal}** → primary tier: **{primary}**. Efficiency and quality "
           "metrics are graded (green/amber/red) against your channel spread — or "
           "`reporting.targets` when set; volumes show as totals.")
TIER_TITLE = {"outcome": "Outcome / action", "intent": "Intent / engagement",
              "reach": "Reach / awareness"}
_any_relative = False
for tier in ["outcome", "intent", "reach"]:
    sc = insights.tier_scorecard(f, tier, targets=_targets, kpi_label=kpi_label,
                                 config_target_keys=set(_targets),
                                 kpi_metric=kpi_metric)
    star = " ⭐ primary" if tier == primary else ""
    theme.action_title(f"{TIER_TITLE.get(tier, tier)}{star}")
    if not sc["pace"] and not sc["rag"] and len(sc["grid"]) <= 1:
        st.caption("Not measured in the current data yet.")
        st.divider()
        continue
    _l, _r = st.columns([3, 2])
    with _l:
        theme.render_bullets(sc["pace"], sc["rag"])
        if not sc["pace"] and not sc["rag"]:
            st.caption("No graded metrics for this tier — see totals.")
    with _r:
        if sc["grid"]:
            theme.metric_grid(f"{TIER_TITLE.get(tier, tier)} totals", sc["grid"], cols=2)
    _any_relative = _any_relative or sc["relative_bands"]
    st.divider()
if _any_relative:
    st.caption("Gauge bands = your channel spread (green third = best-performing "
               "channels), not an absolute target — set `reporting.targets` in config "
               "for client goals.")

if lens_spec is not None:
    st.subheader("Lens report")
    st.markdown(L.render_narrative(lens_spec, f))

# --- funnel pass-through / drop-off ---
st.subheader("Funnel & drop-off")
# Skip untracked stages (an all-zero sessions/engaged stage is "not measured", not a real
# pinch to zero) so the funnel doesn't collapse to 0 and then rebound to a claimed count.
recs = [r for r in M.funnel(f, steps=_res.funnel_steps).to_dict("records")
        if float(r["value"] or 0) > 0]
if recs:
    # provenance suffix follows the LAST stage's identity, not a hardcoded
    # assumption — a confirmed funnel may end on measured key_events
    _suffix = {"conversions": " (platform-claimed)", "key_events": " (measured)"}
    recs[-1] = {**recs[-1],
                "label": recs[-1]["label"] + _suffix.get(recs[-1]["stage"], "")}
    fcols = st.columns(len(recs))
    for col, r in zip(fcols, recs):
        sr = r["step_rate"]
        delta = None if pd.isna(sr) else f"{sr*100:.1f}% pass-through"
        with col:
            theme.metric_card(r["label"], M.format_value(r["value"], "count"),
                               delta=delta, delta_color="off")
    _measured_out = insights._has_measured(f)
    st.caption("Volume at each tracked stage, with pass-through from the prior stage. "
               "The final conversions figure is **platform-claimed**"
               + (f"; {float(f['key_events'].fillna(0).sum()):,.0f} {kpi_label} are "
                  "analytics-measured." if _measured_out else "."))
else:
    st.caption("No funnel volumes for the current filter.")

# --- standard channel performance table ---
st.subheader("Channel performance")
base = ["spend", "impressions", "clicks", "conversions", "platform_revenue"]
eng = [c for c in ["sessions", "engaged_sessions", "video_views"] if c in f.columns]
agg = f.groupby("channel")[base + eng].sum().reset_index()
agg["channel"] = agg["channel"].map(theme.channel_label)
agg["ctr"] = agg["clicks"] / agg["impressions"].replace(0, float("nan"))
if "sessions" in agg.columns and "engaged_sessions" in agg.columns:
    agg["eng_rate"] = agg["engaged_sessions"] / agg["sessions"].replace(0, float("nan"))
agg["cpa"] = agg["spend"] / agg["conversions"].replace(0, float("nan"))
if float(agg["platform_revenue"].fillna(0).sum()) > 0:
    agg["roas"] = agg["platform_revenue"] / agg["spend"].replace(0, float("nan"))
# drop dead (all-zero / all-NaN) columns so untracked metrics don't show as empty noise
agg = agg.loc[:, [c for c in agg.columns
                  if c == "channel" or float(pd.to_numeric(agg[c], errors="coerce")
                                             .fillna(0).abs().sum()) > 0]]
_cfg = {
    "channel": st.column_config.TextColumn("Channel"),
    "spend": st.column_config.NumberColumn("Spend", format="$%,.0f"),
    "impressions": st.column_config.NumberColumn("Impr.", format="%,.0f"),
    "clicks": st.column_config.NumberColumn("Clicks", format="%,.0f"),
    "conversions": st.column_config.NumberColumn("Claimed conv.", format="%,.0f"),
    "sessions": st.column_config.NumberColumn("Sessions", format="%,.0f"),
    "engaged_sessions": st.column_config.NumberColumn("Engaged", format="%,.0f"),
    "video_views": st.column_config.NumberColumn("Video views", format="%,.0f"),
    "ctr": st.column_config.NumberColumn("CTR", format="percent"),
    "eng_rate": st.column_config.NumberColumn("Eng. rate", format="percent"),
    "cpa": st.column_config.NumberColumn("CPA (claimed)", format="$%,.2f"),
    "roas": st.column_config.NumberColumn("ROAS", format="%.2fx"),
}
st.dataframe(agg, use_container_width=True, hide_index=True,
             column_config={k: v for k, v in _cfg.items() if k in agg.columns})

# --- monthly trends as bar+line combos (volume + efficiency) ---
st.subheader("Trends by month")
_mo = f.copy()
_mo["month"] = _mo["date"].dt.to_period("M").dt.to_timestamp()
mo = (_mo.groupby("month")
         .agg(spend=("spend", "sum"), impressions=("impressions", "sum"),
              clicks=("clicks", "sum"), conversions=("conversions", "sum"))
         .reset_index().sort_values("month"))
mo["cpm"] = mo["spend"] / mo["impressions"].replace(0, float("nan")) * 1000
mo["cpa"] = mo["spend"] / mo["conversions"].replace(0, float("nan"))
_c1, _c2 = st.columns(2)
with _c1:
    theme.action_title("Impressions & CPM by month")
    theme.combo(mo["month"], mo["impressions"], mo["cpm"], bar_name="Impressions",
                line_name="CPM", bar_fmt="count", line_fmt="currency", y2_title="CPM",
                height=320)
with _c2:
    theme.action_title("Spend & CPA by month")
    theme.combo(mo["month"], mo["spend"], mo["cpa"], bar_name="Spend", line_name="CPA",
                bar_fmt="currency", line_fmt="$,.2f", y2_title="CPA", height=320)
st.caption("Mono combos: graphite bars (spend/volume) + ink line (efficiency). "
           "CPA uses platform-claimed conversions.")

# --- MMM summary (if a model run is available) ---
if summary_f.exists():
    from advanced_reporting.dashboard import mmm_view
    _run = mmm_view.load_mmm(ROOT / "outputs")
    if _run and mmm_view.is_count_target(_run["meta"]):
        # count target: cost per incremental outcome is the readable analyst view —
        # raw apps-per-$ ROIs (0.0024) are technically right and humanly useless
        st.subheader("MMM — modeled contribution & cost per incremental outcome "
                     "(90% intervals)")
        _cpo = mmm_view.cost_per_outcome_intervals(_run["summary"], _run["meta"])
        _t = pd.DataFrame({
            "Channel": [theme.channel_label(c) for c in _cpo["channel"]],
            "Spend": _cpo["spend"],
            "Incremental (modeled)": _cpo["contribution"].round(0),
            "Contribution 90% CI": [f"{lo:,.0f} – {hi:,.0f}" for lo, hi in
                                    zip(_cpo["contribution_low"],
                                        _cpo["contribution_high"])],
            "Cost / incremental": _cpo["cost_per"],
            "Cost 90% CI": [(f"${lo:,.0f} – ${hi:,.0f}" if pd.notna(hi) and hi != float("inf")
                             else "can't rule out zero effect")
                            for lo, hi in zip(_cpo["cost_low"], _cpo["cost_high"])],
            "Verdict": _cpo["verdict"].str.replace("_", " "),
        })
        st.dataframe(_t, use_container_width=True, hide_index=True, column_config={
            "Spend": st.column_config.NumberColumn("Spend", format="$%,.0f"),
            "Incremental (modeled)": st.column_config.NumberColumn(
                "Incremental (modeled)", format="%,.0f"),
            "Cost / incremental": st.column_config.NumberColumn(
                "Cost / incremental", format="$%,.0f"),
        })
    else:
        st.subheader("MMM — estimated contribution & ROI (90% intervals)")
        st.dataframe(pd.read_csv(summary_f), use_container_width=True, hide_index=True)
    st.caption("MMM figures are modeled, uncertainty-bound estimates — validate with "
               "experiments before reallocating budget.")
