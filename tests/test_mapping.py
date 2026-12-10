import pandas as pd

from churn_analytics.mapping import apply_mapping, validate_column_mapping

BASE_MAPPING = {
    "user_id": "uid",
    "signup_date": "signup",
    "last_activity_date": "last_seen",
    "subscription_status": "status",
    "cancel_date": "cancel_date",
}


def _raw_df():
    return pd.DataFrame(
        {
            "uid": ["u1", "u2", "u3"],
            "signup": ["2026-01-01", "2026-02-01", "2026-03-01"],
            "last_seen": ["2026-06-01", "2026-06-10", "2026-06-15"],
            "status": ["active", "canceled", "active"],
            "cancel_date": ["", "2026-05-01", ""],
        }
    )


def test_mostly_blank_optional_date_column_is_not_flagged_as_unparseable():
    # cancel_date is blank for every active user -- that's expected, not a data error.
    errors = validate_column_mapping(_raw_df(), BASE_MAPPING)
    assert errors == []


def test_genuinely_malformed_required_date_column_is_flagged():
    raw_df = _raw_df()
    raw_df["signup"] = ["not-a-date", "also-bad", "2026-03-01"]
    errors = validate_column_mapping(raw_df, BASE_MAPPING)
    assert any("signup_date" in e for e in errors)


def test_apply_mapping_leaves_blank_cancel_date_as_nat():
    clean = apply_mapping(_raw_df(), BASE_MAPPING, {"active": "active", "canceled": "canceled"})
    assert pd.isna(clean.loc[0, "cancel_date"])
    assert clean.loc[1, "cancel_date"] == pd.Timestamp("2026-05-01")
