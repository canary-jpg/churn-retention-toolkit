import pandas as pd

from churn_analytics.cohorts import compute_cohort_retention


def _df(rows):
    df = pd.DataFrame(rows)
    df["signup_date"] = pd.to_datetime(df["signup_date"])
    df["last_activity_date"] = pd.to_datetime(df["last_activity_date"])
    df["cancel_date"] = pd.to_datetime(df.get("cancel_date"))
    return df


def test_single_cohort_full_retention():
    df = _df(
        [
            {"user_id": "u1", "signup_date": "2026-01-05", "last_activity_date": "2026-03-01",
             "subscription_status": "active", "cancel_date": None},
            {"user_id": "u2", "signup_date": "2026-01-10", "last_activity_date": "2026-03-01",
             "subscription_status": "active", "cancel_date": None},
        ]
    )
    result = compute_cohort_retention(df, period="M", as_of=pd.Timestamp("2026-03-01"))
    jan_m0 = result[(result["cohort_period"] == "2026-01") & (result["period_number"] == 0)]
    assert jan_m0["pct_retained"].iloc[0] == 1.0
    jan_m2 = result[(result["cohort_period"] == "2026-01") & (result["period_number"] == 2)]
    assert jan_m2["pct_retained"].iloc[0] == 1.0


def test_cancellation_reduces_retention():
    df = _df(
        [
            {"user_id": "u1", "signup_date": "2026-01-05", "last_activity_date": "2026-01-20",
             "subscription_status": "canceled", "cancel_date": "2026-01-20"},
            {"user_id": "u2", "signup_date": "2026-01-10", "last_activity_date": "2026-03-01",
             "subscription_status": "active", "cancel_date": None},
        ]
    )
    result = compute_cohort_retention(df, period="M", as_of=pd.Timestamp("2026-03-01"))
    jan_m1 = result[(result["cohort_period"] == "2026-01") & (result["period_number"] == 1)]
    # u1 canceled in month 0 (same month as signup), so by month offset 1 only u2 remains.
    assert jan_m1["pct_retained"].iloc[0] == 0.5
    assert jan_m1["n_retained"].iloc[0] == 1
    assert jan_m1["cohort_size"].iloc[0] == 2
