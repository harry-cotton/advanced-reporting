"""Objective-aware descriptive campaign reporting (never MMM)."""
from __future__ import annotations

import pandas as pd

from advanced_reporting.reporting import objectives as O


def _history() -> pd.DataFrame:
    rows = []
    for date in pd.to_datetime(["2026-01-05", "2026-01-12"]):
        rows.extend([
            {"date": date, "channel": "meta",
             "campaign": "Brand_Awareness_Video", "spend": 100.0,
             "impressions": 10000.0, "clicks": 50.0,
             "video_views": 2000.0, "page_views": 0.0,
             "conversions": 0.0, "key_events": 0.0},
            {"date": date, "channel": "meta",
             "campaign": "Traffic_Engagement", "spend": 80.0,
             "impressions": 5000.0, "clicks": 200.0,
             "video_views": 0.0, "page_views": 150.0,
             "conversions": 2.0, "key_events": 0.0},
            {"date": date, "channel": "google_search",
             "campaign": "Performance_Conversion", "spend": 120.0,
             "impressions": 2000.0, "clicks": 100.0,
             "video_views": 0.0, "page_views": 90.0,
             "conversions": 20.0, "key_events": 18.0},
        ])
    return pd.DataFrame(rows)


def test_campaign_objectives_infer_and_allow_confirmed_override():
    data = O.campaign_weekly(_history())
    table = O.campaign_objective_table(data)
    got = table.set_index("campaign")["objective"]
    assert got["Brand_Awareness_Video"] == "awareness"
    assert got["Traffic_Engagement"] == "engagement"
    assert got["Performance_Conversion"] == "conversion"

    key = O.campaign_key("meta", "Traffic_Engagement")
    changed = O.campaign_objective_table(data, overrides={key: "awareness"})
    rec = changed.set_index("campaign").loc["Traffic_Engagement"]
    assert rec["objective"] == "awareness"
    assert rec["source"] == "confirmed"


def test_objective_metrics_are_positive_and_objective_appropriate():
    data = O.campaign_weekly(_history())
    assignments = O.campaign_objective_table(data)
    metrics = O.resolve_objective_metrics(data, assignments)
    assert metrics == {
        "awareness": "impressions",
        "engagement": "page_views",
        "conversion": "key_events",
    }


def test_portfolio_keeps_unlike_results_in_separate_sections():
    data = O.campaign_weekly(_history())
    assignments = O.campaign_objective_table(data)
    metrics = O.resolve_objective_metrics(data, assignments)
    sections = O.portfolio_summary(data, assignments, metrics)
    by_objective = {s["objective"]: s for s in sections}
    assert set(by_objective) == {"awareness", "engagement", "conversion"}
    assert by_objective["awareness"]["value"] == 20000.0
    assert by_objective["engagement"]["value"] == 300.0
    assert by_objective["conversion"]["value"] == 36.0
    assert all(s["campaign_count"] == 1 for s in sections)
