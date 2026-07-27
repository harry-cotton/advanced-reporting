"""Channels — the drill-down explorer (redesign R3).

Per-channel trends, the efficiency view, campaign tables and the nested
channel → campaign → audience → creative breakdown with CSV download.
GA4 key events exist at campaign grain only; below that, conversions are
platform-claimed and labeled so.
"""
from __future__ import annotations
import sys
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))
from advanced_reporting.agent import load_active_spec  # noqa: E402
from advanced_reporting.dashboard import drilldown, filters, insights, theme  # noqa: E402
from advanced_reporting.reporting.framing import guard_stages, resolve_framing  # noqa: E402
from advanced_reporting.reporting import objectives as O  # noqa: E402
from advanced_reporting.utils import load_config  # noqa: E402

st.set_page_config(page_title="Advanced Reporting — Channels", layout="wide")
theme.inject_css()
theme.nav_bar()

_cfg = load_config()
_rep = (_cfg.get("reporting") or {})
_spec, _ = load_active_spec(ROOT)

st.title("Channels")

metrics_f = ROOT / "data" / "processed" / "channel_weekly_metrics.csv"
history_f = ROOT / "data" / "processed" / "history.parquet"
if not metrics_f.exists() or not history_f.exists():
    st.warning("No processed data yet. Run `python scripts/ingest.py --inbox` (or "
               "`--source synthetic`) and `python scripts/run_pipeline.py` first.")
    st.stop()


@st.cache_data
def _load(path: str, mtime: float) -> pd.DataFrame:
    if path.endswith(".parquet"):
        return pd.read_parquet(path)
    return pd.read_csv(path, parse_dates=["date"])


weekly = _load(str(metrics_f), metrics_f.stat().st_mtime)
hist = _load(str(history_f), history_f.stat().st_mtime)

# KPI label resolved AFTER the data loads so the framing guard can check it against
# what's actually measured (stale-engagement config never frames this page).
_res = resolve_framing(weekly, ROOT, cfg=_cfg, spec=_spec)
KPI = _res.kpi_label
KPI_METRIC = _res.kpi_metric
_KPIS = KPI[:-1] if KPI.endswith("s") else KPI          # singular ("application start")
theme.intake_banner(_res)
st.caption(f"Trends, efficiency and the campaign → audience → creative breakdown. "
           "Campaign objectives and their confirmed primary metrics are applied "
           "to the portfolio and campaign summaries below.")

_dr, _chsel = filters.sidebar_filters(
    weekly["channel"].unique(),
    weekly["date"].min().date(), weekly["date"].max().date())
weekly = filters.apply(weekly, _dr, _chsel)
hist = filters.apply(hist, _dr, _chsel)
filters.focus_chip()
if weekly.empty:
    st.info("No rows for the current filter — widen the date range or channel selection.")
    st.stop()

_campaign_data = O.campaign_weekly(hist)
_campaign_assignments = O.campaign_objective_table(
    _campaign_data, overrides=_res.campaign_objectives)
_objective_metrics = O.resolve_objective_metrics(
    _campaign_data, _campaign_assignments, configured=_res.objective_metrics)
_portfolio = O.portfolio_summary(
    _campaign_data, _campaign_assignments, _objective_metrics)
if len(_portfolio) == 1:
    KPI_METRIC = _portfolio[0]["metric"]
    KPI = _portfolio[0]["metric_label"].lower()
    _KPIS = KPI[:-1] if KPI.endswith("s") else KPI

# --- metric tile row ----------------------------------------------------------------
_measured = KPI_METRIC == "key_events"
_out_col = KPI_METRIC
_out_label = KPI.capitalize()
# non-paid rows contribute outcomes here (unlike the Exec hero, which is paid-only) —
# say so, or the two pages read as contradicting totals (74k paid vs 162k all-traffic)
_nonpaid_out = weekly[~weekly["channel"].isin(insights._paid_channels(weekly))]
if (_measured and "key_events" in _nonpaid_out.columns
        and float(_nonpaid_out["key_events"].fillna(0).sum()) > 0):
    _out_label += " (all traffic)"


def _compact(n: float) -> str:
    """House compact form for big counts (4,378,790 → 4.4M) — matches the $35.2k style."""
    n = float(n)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(n) >= div:
            return f"{n / div:.1f}{suf}"
    return f"{n:,.0f}"


_tcols = st.columns(4)
with _tcols[0]:
    theme.metric_card("Spend", insights._money(float(weekly["spend"].sum())))
with _tcols[1]:
    theme.metric_card("Impressions", _compact(weekly["impressions"].sum()))
with _tcols[2]:
    theme.metric_card("Clicks", _compact(weekly["clicks"].sum()))
with _tcols[3]:
    if len(_portfolio) > 1:
        theme.metric_card("Campaign objectives", f"{len(_portfolio)}")
    else:
        theme.metric_card(_out_label, f"{float(weekly[_out_col].sum()):,.0f}")
st.divider()

if len(_portfolio) > 1:
    theme.action_title(
        "Campaign performance is grouped by objective",
        "Each row uses the primary metric confirmed for that campaign’s objective; "
        "unlike outcomes are never combined.")
    _portfolio_rows = []
    for _section in _portfolio:
        _per = _section["per_campaign"]
        for _, _row in _per.iterrows():
            _portfolio_rows.append({
                "channel": _row["channel"],
                "campaign": _row["campaign"],
                "objective": _section["label"],
                "primary_metric": _section["metric_label"],
                "spend": _row["spend"],
                "primary_value": _row["value"],
                "cost_per": _row["cost_per"],
            })
    st.dataframe(
        pd.DataFrame(_portfolio_rows),
        hide_index=True, use_container_width=True,
        column_config={
            "channel": "Channel",
            "campaign": "Campaign",
            "objective": "Objective",
            "primary_metric": "Primary metric",
            "spend": st.column_config.NumberColumn("Spend", format="$%,.0f"),
            "primary_value": st.column_config.NumberColumn(
                "Primary metric value", format="%,.0f"),
            "cost_per": st.column_config.NumberColumn(
                "Cost / primary metric", format="$%,.2f"),
        })
    st.divider()

# --- efficiency at a glance (reach-tier gauges for the current selection) ------------
_sc = insights.tier_scorecard(weekly, "reach", targets=_rep.get("targets") or {},
                              config_target_keys=set(_rep.get("targets") or {}))
if _sc["rag"]:
    theme.action_title(
        "Efficiency at a glance",
        "CPM / CPC / CTR for the selected channels, graded against the channel spread "
        "(green third = your best channels), not an absolute target — set "
        "reporting.targets in config for client goals.")
    for _col, _r in zip(st.columns(len(_sc["rag"])), _sc["rag"]):
        with _col:
            theme.render_bullets(rag=[_r])
    st.divider()

# --- spend & CPM by channel (readable bar+line combo) + mix -------------------------
per_spend = weekly.groupby("channel")["spend"].sum().sort_values(ascending=False)
ch_agg = (weekly.groupby("channel")
          .agg(spend=("spend", "sum"), impressions=("impressions", "sum"))
          .reset_index())
ch_agg = ch_agg[ch_agg["spend"] > 0].sort_values("spend", ascending=False)
ch_agg["cpm"] = ch_agg["spend"] / ch_agg["impressions"].replace(0, float("nan")) * 1000
top_ch = ch_agg.iloc[0]["channel"]
top_share = ch_agg.iloc[0]["spend"] / ch_agg["spend"].sum()
theme.action_title(
    f"{theme.channel_label(top_ch)} takes {top_share * 100:.0f}% of paid spend",
    "Bars = spend by channel, line = CPM (cost per 1,000 impressions). "
    "Click a bar or slice to focus every chart on that channel.")
_left, _right = st.columns([2, 1])
with _left:
    # mono combo: graphite spend bars + near-ink CPM line (theme defaults) — no amber,
    # which now strictly means "platform-claimed"
    _ev = theme.combo([theme.channel_label(c) for c in ch_agg["channel"]],
                      ch_agg["spend"], ch_agg["cpm"], bar_name="Spend", line_name="CPM",
                      bar_fmt="currency", line_fmt="currency", y2_title="CPM",
                      height=360,
                      customdata=list(ch_agg["channel"]), select_key="sel_spend_cpm")
    filters.handle_channel_click(_ev)
with _right:
    mix = insights.spend_mix(weekly)
    fig = go.Figure(go.Pie(
        labels=[theme.channel_label(c) for c in mix["channel"]],
        values=mix["spend"], hole=0.62, sort=False,
        customdata=list(mix["channel"]),
        marker=dict(colors=[theme.channel_color(c, i)
                            for i, c in enumerate(mix["channel"])]),
        textinfo="percent", textfont=dict(size=12)))
    fig.update_layout(annotations=[dict(text="Spend<br>mix", showarrow=False,
                      font=dict(family=theme.SANS, size=14, color=theme.INK_SOFT))])
    filters.handle_channel_click(
        theme.plotly_chart(fig, height=360, legend=True, select_key="sel_mix"))

# --- spend & CPC by month (combo trend, readable in place of the old area) ----------
_mo = weekly.copy()
_mo["month"] = _mo["date"].dt.to_period("M").dt.to_timestamp()
mo = (_mo.groupby("month").agg(spend=("spend", "sum"), clicks=("clicks", "sum"))
         .reset_index().sort_values("month"))
mo["cpc"] = mo["spend"] / mo["clicks"].replace(0, float("nan"))
theme.action_title("Spend and CPC by month",
                   "Monthly spend (bars) with cost-per-click overlaid (line).")
# CPC is sub-dollar (~$0.50), so the line axis needs 2 decimals — "$,.0f" rendered it as
# a flat "$0 $0 $1". Mono combo (graphite bar + ink line) via the theme defaults.
theme.combo(mo["month"], mo["spend"], mo["cpc"], bar_name="Spend", line_name="CPC",
            bar_fmt="currency", line_fmt="$,.2f", y2_title="CPC", height=320)

# --- efficiency view (paired bars: rank on the left, spend context on the right) ------
eff = insights.cost_per_outcome_insight(
    weekly, KPI, kpi_metric=KPI_METRIC)
if eff:
    theme.action_title(eff["title"])
    per = eff["per_channel"].sort_values("cost_per")     # cheapest first, both panels
    fig = theme.paired_bars_fig(
        [theme.channel_label(c) for c in per["channel"]],
        per["cost_per"], per["spend"],
        name1=f"Cost / {eff['outcome_label']}", name2="Spend",
        fmt1="currency", fmt2="currency",
        colors1=[theme.channel_color(c, i) for i, c in enumerate(per["channel"])],
        customdata=list(per["channel"]))
    filters.handle_channel_click(
        theme.plotly_chart(fig, height=120 + 52 * len(per), legend=False,
                           select_key="sel_efficiency"))
    st.caption("Cheapest first; the right panel shows how much budget sits at each "
               "price. "
               + ("Outcomes are analytics-measured." if eff["measured"]
                  else "Outcomes are platform-claimed — no analytics series yet."))

# --- campaign table ------------------------------------------------------------------
theme.action_title("Campaigns, ranked by spend",
                   f"{KPI.capitalize()} + cost/{_KPIS} are analytics-measured at this "
                   "grain; conversions are platform-claimed.")
camp_full = drilldown.campaign_table(hist)
camp = camp_full.copy()
camp["channel"] = camp["channel"].map(theme.channel_label)
# surface the DECISION columns (outcome + its cost) right after spend, not off-screen right
_order = ["channel", "campaign", "spend", "key_events", "cost_per_key_event",
          "conversions", "cost_per_claimed", "impressions", "clicks"]
camp = camp[[c for c in _order if c in camp.columns]]
_TOPN = 20
_shown = camp.sort_values("spend", ascending=False).head(_TOPN)
st.dataframe(
    _shown, use_container_width=True, hide_index=True,
    column_config={
        "channel": st.column_config.TextColumn("Channel"),
        "campaign": st.column_config.TextColumn("Campaign", width="medium"),
        "spend": st.column_config.NumberColumn("Spend", format="$%,.0f"),
        "key_events": st.column_config.NumberColumn(KPI.capitalize(), format="%,.0f"),
        "cost_per_key_event": st.column_config.NumberColumn(f"Cost/{_KPIS}",
                                                            format="$%,.2f"),
        "conversions": st.column_config.NumberColumn("Claimed conv.", format="%,.0f"),
        "cost_per_claimed": st.column_config.NumberColumn("Cost/claimed",
                                                          format="$%,.2f"),
        "impressions": st.column_config.NumberColumn("Impr.", format="%,.0f"),
        "clicks": st.column_config.NumberColumn("Clicks", format="%,.0f"),
    })
if len(camp) > _TOPN:
    st.caption(f"Showing the top {_TOPN} campaigns by spend of {len(camp):,}; "
               "the full table is in the CSV.")
st.download_button("Download campaign table (CSV)",
                   camp_full.to_csv(index=False).encode("utf-8"),
                   "campaigns.csv", "text/csv")

# --- nested breakdown ----------------------------------------------------------------
theme.action_title("Inside each channel: campaign → audience → creative",
                   "Ad-set/ad-group grain with the decoded naming fields. Conversions "
                   "at this grain are platform-claimed ONLY.")
ag = drilldown.ad_group_table(hist)
if ag.empty:
    st.caption("No ad-level data for the current selection — ad-set/ad-group exports "
               "(dropped in `data/inbox/` and re-ingested) unlock the audience → creative "
               "breakdown and the naming-convention decode.")
else:
    ag_cols = {
        "campaign": st.column_config.TextColumn("Campaign", width="medium"),
        "ad_group": st.column_config.TextColumn("Ad set / ad group", width="large"),
        "audience_type": st.column_config.TextColumn("Audience"),
        "audience_detail": st.column_config.TextColumn("Detail"),
        "creative": st.column_config.TextColumn("Creative"),
        "creative_format": st.column_config.TextColumn("Format"),
        "spend": st.column_config.NumberColumn("Spend", format="$%,.0f"),
        "impressions": st.column_config.NumberColumn("Impr.", format="%,.0f"),
        "clicks": st.column_config.NumberColumn("Clicks", format="%,.0f"),
        "conversions": st.column_config.NumberColumn("Claimed conv.", format="%,.0f"),
        "cost_per_claimed": st.column_config.NumberColumn("Cost/claimed",
                                                          format="$%,.2f"),
    }
    for ch in [c for c in per_spend.index if c in set(ag["channel"])]:
        sub = ag[ag["channel"] == ch].drop(columns=["channel"])
        with st.expander(f"{theme.channel_label(ch)} — {sub['campaign'].nunique()} "
                         f"campaigns, {len(sub)} ad groups"):
            st.dataframe(sub, use_container_width=True, hide_index=True,
                         column_config=ag_cols)
    st.download_button("Download full breakdown (CSV)",
                       ag.to_csv(index=False).encode("utf-8"),
                       "channel_campaign_audience_creative.csv", "text/csv")

# --- applicant quality by last-touch channel (CRM pipeline; descriptive only) --------
from advanced_reporting.utils import load_pipeline_stages  # noqa: E402


@st.cache_data
def _load_stages(mtime: float | None):
    return load_pipeline_stages(_cfg, ROOT)


_st_rel = (_cfg.get("data") or {}).get("pipeline_stages_path")
_st_f = (ROOT / _st_rel) if _st_rel else None
_stages_raw = _load_stages(_st_f.stat().st_mtime
                           if _st_f is not None and _st_f.exists() else None)
# guard: a stages file from another engagement (disjoint date window) must not render
_stages_ok, _st_mm = guard_stages(weekly, _stages_raw)
if _st_mm is not None:
    st.caption(f"⚠ {_st_mm}")
_aq = insights.applicant_quality_insight(_stages_ok)
if _aq:
    st.divider()
    theme.action_title(
        _aq["title"],
        "Share of screened applicants clearing the first gate, by the CRM's "
        "last-touch channel — applicant quality, never causal media credit.")
    _pv = _aq["per_channel"]
    fig = go.Figure(go.Bar(
        y=[theme.channel_label(c) for c in _pv["channel"]][::-1],
        x=_pv["survival"].tolist()[::-1], orientation="h",
        marker_color=[theme.channel_color(c, i)
                      for i, c in enumerate(_pv["channel"])][::-1],
        text=[f"{v * 100:.0f}%  ·  {n:,.0f} screened"
              for v, n in zip(_pv["survival"], _pv["screened"])][::-1],
        textposition="outside"))
    fig.update_xaxes(range=[0, float(_pv["survival"].max()) * 1.35])
    theme.plotly_chart(fig, xfmt="pct", height=80 + 40 * len(_pv), legend=False)
    theme.prose(_aq["narrative"])
