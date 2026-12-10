"""Cohort retention calculation.

Groups subscribers by signup period (month by default) and computes what
percentage of each cohort is still "active" N periods after signup. A user is
considered active-through the period of their cancel_date (if canceled) or
their last_activity_date / the observation window's end (if still active).
"""

import pandas as pd


def compute_cohort_retention(df: pd.DataFrame, period: str = "M", as_of: pd.Timestamp = None) -> pd.DataFrame:
    """
    df columns: user_id, signup_date, last_activity_date, subscription_status, cancel_date (optional)
    Returns long-form: cohort_period, period_number, cohort_size, n_retained, pct_retained
    """
    df = df.copy()
    if as_of is None:
        as_of = df["last_activity_date"].max()
        if "cancel_date" in df.columns:
            as_of = max(as_of, df["cancel_date"].max(skipna=True)) if df["cancel_date"].notna().any() else as_of

    df["cohort_period"] = df["signup_date"].dt.to_period(period)

    def active_through_period(row):
        if row.get("subscription_status") == "canceled" and pd.notna(row.get("cancel_date")):
            return row["cancel_date"].to_period(period)
        return as_of.to_period(period)

    df["active_through_period"] = df.apply(active_through_period, axis=1)
    observation_period = as_of.to_period(period)

    rows = []
    for cohort_period, group in df.groupby("cohort_period"):
        cohort_size = len(group)
        max_offset = (observation_period - cohort_period).n
        for offset in range(max_offset + 1):
            target_period = cohort_period + offset
            n_retained = (group["active_through_period"] >= target_period).sum()
            rows.append(
                {
                    "cohort_period": str(cohort_period),
                    "period_number": offset,
                    "cohort_size": cohort_size,
                    "n_retained": int(n_retained),
                    "pct_retained": n_retained / cohort_size if cohort_size else 0.0,
                }
            )

    return pd.DataFrame(rows)


def pivot_retention_heatmap(retention_long: pd.DataFrame) -> pd.DataFrame:
    """Pivots long-form retention into cohort_period (rows) x period_number (cols) of pct_retained."""
    return retention_long.pivot(index="cohort_period", columns="period_number", values="pct_retained")


def blended_retention_curve(retention_long: pd.DataFrame) -> pd.DataFrame:
    """Aggregate retention curve across all cohorts, weighted by cohort size, per period_number."""
    weighted = retention_long.copy()
    weighted["retained_weighted"] = weighted["n_retained"]
    agg = weighted.groupby("period_number").agg(
        total_retained=("retained_weighted", "sum"),
        total_cohort_size=("cohort_size", "sum"),
    )
    agg["pct_retained"] = agg["total_retained"] / agg["total_cohort_size"]
    return agg.reset_index()[["period_number", "pct_retained"]]
