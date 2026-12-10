import pandas as pd

from churn_analytics.at_risk import flag_at_risk_users


def _scored(rows):
    return pd.DataFrame(rows)


def test_filters_to_min_tier():
    scored = _scored(
        [
            {"user_id": "low", "risk_score": 10, "risk_tier": "Low", "days_since_last_activity": 2,
             "usage_trend_pct": 0, "recency_signal": 0.1, "trend_signal": 0.0, "tenure_signal": 0.0},
            {"user_id": "med", "risk_score": 50, "risk_tier": "Medium", "days_since_last_activity": 20,
             "usage_trend_pct": -30, "recency_signal": 0.5, "trend_signal": 0.3, "tenure_signal": 0.0},
            {"user_id": "high", "risk_score": 80, "risk_tier": "High", "days_since_last_activity": 45,
             "usage_trend_pct": -70, "recency_signal": 1.0, "trend_signal": 1.0, "tenure_signal": 0.0},
        ]
    )
    result = flag_at_risk_users(scored, min_tier="Medium")
    assert set(result["user_id"]) == {"med", "high"}
    assert list(result["user_id"]) == ["high", "med"]  # sorted by risk_score desc


def test_suggested_action_reflects_dominant_signal():
    scored = _scored(
        [
            {"user_id": "recency_driven", "risk_score": 55, "risk_tier": "Medium",
             "days_since_last_activity": 40, "usage_trend_pct": 0.0,
             "recency_signal": 1.0, "trend_signal": 0.0, "tenure_signal": 0.0},
        ]
    )
    result = flag_at_risk_users(scored, min_tier="Medium")
    assert "40 days" in result.iloc[0]["suggested_action"]
