"""Explainable v1 churn-risk heuristic -- deliberately not a black-box ML model.

Three signals, each normalized to [0, 1]:
  - Recency (R): days since last activity, capped at RECENCY_CAP_DAYS.
  - Frequency-trend (T): recent-30d event count vs prior-30d event count.
  - Tenure bump (B): small flat risk for brand-new subscribers (<30 days),
    reflecting structurally higher early-tenure churn independent of behavior.

risk_score = 100 * (weighted blend of available signals), weights renormalized
if a signal (T) is unavailable because no events data was supplied.

Already-canceled subscribers are excluded -- scoring is for retention action
on current subscribers, not users already lost.
"""

import pandas as pd

RECENCY_CAP_DAYS = 30
NEW_USER_TENURE_DAYS = 30
NEW_USER_RISK_BUMP = 0.3

WEIGHTS_WITH_TREND = {"recency": 0.5, "trend": 0.4, "tenure": 0.1}
WEIGHTS_WITHOUT_TREND = {"recency": 0.7, "trend": 0.0, "tenure": 0.3}

TIER_THRESHOLDS = {"High": 66, "Medium": 33}


def _tier(score):
    if score >= TIER_THRESHOLDS["High"]:
        return "High"
    if score >= TIER_THRESHOLDS["Medium"]:
        return "Medium"
    return "Low"


def _recency_signal(days_since_last_activity):
    return min(days_since_last_activity / RECENCY_CAP_DAYS, 1.0)


def _trend_signal(recent_count, prior_count):
    prior = max(prior_count, 1)
    ratio = recent_count / prior
    if ratio <= 0.5:
        return 1.0
    if ratio >= 1.0:
        return 0.0
    return (1.0 - ratio) / 0.5


def _tenure_signal(tenure_days):
    return NEW_USER_RISK_BUMP if tenure_days < NEW_USER_TENURE_DAYS else 0.0


def compute_risk_score(df: pd.DataFrame, events_df: pd.DataFrame = None, as_of: pd.Timestamp = None) -> pd.DataFrame:
    """
    df columns: user_id, signup_date, last_activity_date, subscription_status
    events_df (optional) columns: user_id, event_date
    Returns: user_id, risk_score, risk_tier, days_since_last_activity, usage_trend_pct,
             recency_signal, trend_signal, tenure_signal
    """
    df = df.copy()
    if as_of is None:
        as_of = df["last_activity_date"].max()

    active_df = df[df["subscription_status"] != "canceled"].copy()
    has_trend = events_df is not None and len(events_df) > 0
    weights = WEIGHTS_WITH_TREND if has_trend else WEIGHTS_WITHOUT_TREND

    recent_start = as_of - pd.Timedelta(days=30)
    prior_start = as_of - pd.Timedelta(days=60)

    recent_counts = {}
    prior_counts = {}
    if has_trend:
        events_df = events_df.copy()
        events_df["event_date"] = pd.to_datetime(events_df["event_date"], errors="coerce")
        recent_mask = (events_df["event_date"] > recent_start) & (events_df["event_date"] <= as_of)
        prior_mask = (events_df["event_date"] > prior_start) & (events_df["event_date"] <= recent_start)
        recent_counts = events_df[recent_mask].groupby("user_id").size().to_dict()
        prior_counts = events_df[prior_mask].groupby("user_id").size().to_dict()

    rows = []
    for _, row in active_df.iterrows():
        uid = row["user_id"]
        days_since_last = (as_of - row["last_activity_date"]).days
        tenure_days = (as_of - row["signup_date"]).days

        r = _recency_signal(days_since_last)
        b = _tenure_signal(tenure_days)

        if has_trend:
            recent_c = recent_counts.get(uid, 0)
            prior_c = prior_counts.get(uid, 0)
            t = _trend_signal(recent_c, prior_c)
            usage_trend_pct = ((recent_c - prior_c) / max(prior_c, 1)) * 100
        else:
            t = 0.0
            usage_trend_pct = None

        score = 100 * (weights["recency"] * r + weights["trend"] * t + weights["tenure"] * b)
        rows.append(
            {
                "user_id": uid,
                "risk_score": round(score, 1),
                "risk_tier": _tier(score),
                "days_since_last_activity": days_since_last,
                "usage_trend_pct": round(usage_trend_pct, 1) if usage_trend_pct is not None else None,
                "recency_signal": round(r, 2),
                "trend_signal": round(t, 2),
                "tenure_signal": round(b, 2),
            }
        )

    return pd.DataFrame(rows)
