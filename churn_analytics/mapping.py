"""Transforms an arbitrary uploaded CSV into the canonical schema.

Every business's export will name and spell things differently, so the app
collects two mappings from the user:
  - column_mapping: canonical_field -> raw column name in their file
  - status_mapping: raw status value -> one of CANONICAL_STATUSES

apply_mapping() is pure (no Streamlit/UI dependency) so it's independently
testable and is the integration surface for any real customer's data.
"""

import difflib

import pandas as pd

from churn_analytics.schema import ALL_FIELDS, DATE_FIELDS, REQUIRED_FIELDS


def guess_column_mapping(raw_columns):
    """Best-effort pre-fill: substring/fuzzy-match raw columns to canonical fields."""
    guesses = {}
    lower_cols = {c.lower(): c for c in raw_columns}
    hints = {
        "user_id": ["user_id", "userid", "customer_id", "subscriber_id", "id"],
        "signup_date": ["signup", "created", "start_date", "joined"],
        "last_activity_date": ["last_activity", "last_active", "last_seen", "last_login"],
        "subscription_status": ["status", "subscription_status", "is_active", "state"],
        "cancel_date": ["cancel", "churn_date", "end_date"],
        "plan_type": ["plan", "plan_type", "tier"],
        "acquisition_channel": ["channel", "acquisition", "source"],
    }
    for field, keywords in hints.items():
        match = None
        for kw in keywords:
            for lower_name, orig_name in lower_cols.items():
                if kw in lower_name:
                    match = orig_name
                    break
            if match:
                break
        if not match:
            close = difflib.get_close_matches(field, raw_columns, n=1, cutoff=0.6)
            match = close[0] if close else None
        guesses[field] = match
    return guesses


def validate_column_mapping(raw_df: pd.DataFrame, column_mapping: dict) -> list:
    """Returns a list of human-readable error strings; empty list means OK to proceed."""
    errors = []
    for field in REQUIRED_FIELDS:
        col = column_mapping.get(field)
        if not col or col == "-- none --":
            errors.append(f"'{ALL_FIELDS[field]}' is required but no column was mapped to it.")
        elif col not in raw_df.columns:
            errors.append(f"Mapped column '{col}' for '{field}' was not found in the uploaded file.")

    for field in DATE_FIELDS:
        col = column_mapping.get(field)
        if col and col != "-- none --" and col in raw_df.columns:
            raw_series = raw_df[col]
            non_blank = raw_series[~raw_series.isna()]
            non_blank = non_blank[non_blank.astype(str).str.strip() != ""]
            if len(non_blank) == 0:
                continue
            parsed = pd.to_datetime(non_blank, errors="coerce")
            bad_pct = parsed.isna().mean() * 100
            if bad_pct > 5:
                errors.append(
                    f"Column '{col}' mapped to '{field}' has {bad_pct:.1f}% unparseable dates "
                    "among non-blank values (threshold is 5%). Check the date format."
                )
    return errors


def apply_mapping(raw_df: pd.DataFrame, column_mapping: dict, status_mapping: dict) -> pd.DataFrame:
    """Builds a normalized DataFrame with canonical column names and values."""
    clean = pd.DataFrame()
    clean["user_id"] = raw_df[column_mapping["user_id"]].astype(str)
    clean["signup_date"] = pd.to_datetime(raw_df[column_mapping["signup_date"]], errors="coerce")
    clean["last_activity_date"] = pd.to_datetime(
        raw_df[column_mapping["last_activity_date"]], errors="coerce"
    )

    raw_status = raw_df[column_mapping["subscription_status"]].astype(str)
    clean["subscription_status"] = raw_status.map(status_mapping).fillna("active")

    cancel_col = column_mapping.get("cancel_date")
    if cancel_col and cancel_col != "-- none --" and cancel_col in raw_df.columns:
        clean["cancel_date"] = pd.to_datetime(raw_df[cancel_col], errors="coerce")
    else:
        clean["cancel_date"] = pd.NaT

    for optional_field in ("plan_type", "acquisition_channel"):
        col = column_mapping.get(optional_field)
        if col and col != "-- none --" and col in raw_df.columns:
            clean[optional_field] = raw_df[col]
        else:
            clean[optional_field] = None

    return clean
