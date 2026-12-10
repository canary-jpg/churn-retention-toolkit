import pandas as pd

from churn_analytics.risk_scoring import compute_risk_score

AS_OF = pd.Timestamp("2026-12-01")


def _subscribers(rows):
    df = pd.DataFrame(rows)
    df["signup_date"] = pd.to_datetime(df["signup_date"])
    df["last_activity_date"] = pd.to_datetime(df["last_activity_date"])
    return df


def test_long_inactive_user_scores_high():
    df = _subscribers(
        [
            {"user_id": "inactive_60d", "signup_date": "2026-06-01",
             "last_activity_date": "2026-10-01", "subscription_status": "active"},
        ]
    )
    result = compute_risk_score(df, events_df=None, as_of=AS_OF)
    row = result.iloc[0]
    assert row["risk_tier"] == "High"
    assert row["days_since_last_activity"] == 61


def test_steady_active_user_scores_low():
    df = _subscribers(
        [
            {"user_id": "steady", "signup_date": "2026-01-01",
             "last_activity_date": "2026-11-30", "subscription_status": "active"},
        ]
    )
    # Equal event counts in the recent-30d and prior-30d windows -> flat usage trend.
    recent_events = pd.date_range(end=AS_OF - pd.Timedelta(days=1), periods=15, freq="2D")
    prior_events = pd.date_range(end=AS_OF - pd.Timedelta(days=31), periods=15, freq="2D")
    events = pd.DataFrame(
        {
            "user_id": ["steady"] * 30,
            "event_date": list(recent_events) + list(prior_events),
        }
    )
    result = compute_risk_score(df, events_df=events, as_of=AS_OF)
    row = result.iloc[0]
    assert row["risk_tier"] == "Low"


def test_brand_new_user_with_no_followup_activity_reaches_medium():
    # Signed up recently and never engaged again -- tenure bump + recency signal combine.
    df = _subscribers(
        [
            {"user_id": "brand_new", "signup_date": "2026-11-20",
             "last_activity_date": "2026-11-20", "subscription_status": "active"},
        ]
    )
    result = compute_risk_score(df, events_df=None, as_of=AS_OF)
    row = result.iloc[0]
    assert row["tenure_signal"] > 0
    assert row["risk_tier"] == "Medium"


def test_canceled_users_excluded():
    df = _subscribers(
        [
            {"user_id": "gone", "signup_date": "2026-01-01",
             "last_activity_date": "2026-02-01", "subscription_status": "canceled"},
        ]
    )
    result = compute_risk_score(df, events_df=None, as_of=AS_OF)
    assert result.empty
