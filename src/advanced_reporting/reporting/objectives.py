"""Objective-aware descriptive campaign reporting.

This module deliberately sits above the durable history store and outside MMM.
It classifies campaigns, chooses a data-backed primary metric per objective, and
builds portfolio summaries without combining unlike campaign outcomes.
"""
from __future__ import annotations

import math

import pandas as pd

from . import metrics as M

OBJECTIVES = ("awareness", "engagement", "conversion")
OBJECTIVE_LABELS = {
    "awareness": "Awareness",
    "engagement": "Engagement",
    "conversion": "Conversion",
}
OBJECTIVE_TIERS = {
    "awareness": "reach",
    "engagement": "intent",
    "conversion": "outcome",
}
OBJECTIVE_METRIC_PRIORITY = {
    "awareness": ("impressions", "video_views", "clicks"),
    "engagement": ("page_views", "clicks", "sessions",
                   "engaged_sessions", "video_views"),
    "conversion": ("key_events", "conversions", "page_views", "clicks"),
}

_GOAL_ALIASES = {
    "awareness": "awareness",
    "consideration": "engagement",
    "engagement": "engagement",
    "conversion": "conversion",
}


def normalize_objective(value: str | None) -> str:
    return _GOAL_ALIASES.get(str(value or "").strip().lower(), "conversion")


def campaign_key(channel: str, campaign: str) -> str:
    """Stable-enough engagement key when platform IDs are not consistently present."""
    return f"{str(channel).strip()}::{str(campaign).strip()}"


def infer_objective(campaign: str, goals: dict | None = None) -> str:
    return normalize_objective(M.resolve_goal(campaign, goals))


def metric_usable(df: pd.DataFrame, metric: str) -> bool:
    if metric not in df.columns:
        return False
    values = pd.to_numeric(df[metric], errors="coerce")
    return values.notna().any() and float(values.fillna(0).sum()) > 0


def metric_label(metric: str) -> str:
    registry = {m["key"]: m for m in M.load_metric_registry()}
    return str((registry.get(metric) or {}).get(
        "label", metric.replace("_", " ")))


def campaign_weekly(hist: pd.DataFrame) -> pd.DataFrame:
    """Aggregate canonical daily history to campaign-weekly descriptive rows."""
    required = {"date", "channel", "campaign"}
    if hist is None or hist.empty or not required.issubset(hist.columns):
        return pd.DataFrame(columns=["date", "channel", "campaign", "campaign_key"])
    d = hist.copy()
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d["campaign"] = d["campaign"].fillna("").astype(str).str.strip()
    d = d[(d["campaign"] != "") & (d["campaign"].str.lower() != "(not set)")]
    if d.empty:
        return pd.DataFrame(columns=["date", "channel", "campaign", "campaign_key"])
    d["date"] = d["date"].dt.to_period("W-SUN").dt.start_time
    values = [c for c in M.BASE_INPUTS if c in d.columns]
    out = (d.groupby(["date", "channel", "campaign"], as_index=False)[values]
             .sum(min_count=1))
    out["campaign_key"] = [
        campaign_key(ch, ca) for ch, ca in zip(out["channel"], out["campaign"])]
    return out


def campaign_objective_table(
        campaign_data: pd.DataFrame,
        overrides: dict | None = None,
        goals: dict | None = None) -> pd.DataFrame:
    """One row per campaign with inferred or user-confirmed objective."""
    cols = ["campaign_key", "channel", "campaign", "objective", "source", "spend"]
    if campaign_data is None or campaign_data.empty:
        return pd.DataFrame(columns=cols)
    overrides = overrides or {}
    rows = []
    for (key, channel, campaign), group in campaign_data.groupby(
            ["campaign_key", "channel", "campaign"], sort=False):
        configured = overrides.get(str(key))
        objective = (normalize_objective(configured) if configured
                     else infer_objective(str(campaign), goals))
        rows.append({
            "campaign_key": str(key),
            "channel": str(channel),
            "campaign": str(campaign),
            "objective": objective,
            "source": "confirmed" if configured else "inferred",
            "spend": float(pd.to_numeric(
                group.get("spend"), errors="coerce").fillna(0).sum()),
        })
    return pd.DataFrame(rows, columns=cols).sort_values(
        ["objective", "spend"], ascending=[True, False]).reset_index(drop=True)


def attach_objectives(campaign_data: pd.DataFrame,
                      assignments: pd.DataFrame) -> pd.DataFrame:
    if campaign_data is None or campaign_data.empty:
        return campaign_data.copy()
    lookup = assignments.set_index("campaign_key")["objective"]
    out = campaign_data.copy()
    out["objective"] = out["campaign_key"].map(lookup).fillna("conversion")
    return out


def eligible_metrics(df: pd.DataFrame, objective: str) -> list[str]:
    objective = normalize_objective(objective)
    return [m for m in OBJECTIVE_METRIC_PRIORITY[objective]
            if metric_usable(df, m)]


def resolve_objective_metrics(
        campaign_data: pd.DataFrame,
        assignments: pd.DataFrame,
        configured: dict | None = None) -> dict[str, str]:
    """Resolve one positive primary metric for each objective represented."""
    configured = configured or {}
    tagged = attach_objectives(campaign_data, assignments)
    resolved: dict[str, str] = {}
    for objective in OBJECTIVES:
        subset = tagged[tagged["objective"] == objective]
        if subset.empty:
            continue
        preferred = str(configured.get(objective) or "").strip()
        allowed = eligible_metrics(subset, objective)
        if preferred in allowed:
            resolved[objective] = preferred
        elif allowed:
            resolved[objective] = allowed[0]
    return resolved


def portfolio_summary(campaign_data: pd.DataFrame,
                      assignments: pd.DataFrame,
                      objective_metrics: dict[str, str]) -> list[dict]:
    """Objective sections with totals, trend, and campaign comparison payloads."""
    tagged = attach_objectives(campaign_data, assignments)
    sections: list[dict] = []
    for objective in OBJECTIVES:
        metric = objective_metrics.get(objective)
        subset = tagged[tagged["objective"] == objective]
        if subset.empty or not metric or not metric_usable(subset, metric):
            continue
        paid = subset[subset["spend"].fillna(0) > 0]
        scope = paid if not paid.empty else subset
        total_spend = float(scope["spend"].fillna(0).sum())
        total_metric = float(scope[metric].fillna(0).sum())
        cost = total_spend / total_metric if total_metric > 0 else math.nan
        trend = (scope.groupby("date", as_index=False)
                      .agg(spend=("spend", "sum"), value=(metric, "sum"))
                      .sort_values("date"))
        per_campaign = (scope.groupby(
            ["campaign_key", "channel", "campaign"], as_index=False)
            .agg(spend=("spend", "sum"), value=(metric, "sum")))
        per_campaign["cost_per"] = (
            per_campaign["spend"] / per_campaign["value"].replace(0, pd.NA))
        per_campaign = per_campaign.sort_values("value", ascending=False)
        sections.append({
            "objective": objective,
            "label": OBJECTIVE_LABELS[objective],
            "metric": metric,
            "metric_label": metric_label(metric),
            "campaign_count": int(scope["campaign_key"].nunique()),
            "spend": total_spend,
            "value": total_metric,
            "cost_per": cost,
            "trend": trend,
            "per_campaign": per_campaign,
        })
    return sections
