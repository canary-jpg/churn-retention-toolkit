"""Flags at-risk users and attaches a plain-language suggested reactivation action."""

import pandas as pd

NEW_USER_TENURE_DAYS = 30


def _suggest_action(row):
    recency, trend, tenure = row["recency_signal"], row["trend_signal"], row["tenure_signal"]
    signals_high = sum(s >= 0.6 for s in (recency, trend))

    if signals_high >= 2:
        return "Multiple risk signals present — consider a high-touch outreach (personal check-in call) before next billing cycle."

    if tenure > 0 and recency >= 0.3:
        return "New subscriber showing low early engagement — enroll in an onboarding email sequence or offer a welcome call."

    if recency >= trend and recency > 0:
        days = row["days_since_last_activity"]
        return f"No activity in {days} days — send a re-engagement push/email with a direct CTA back into the app."

    if trend > 0:
        pct = row["usage_trend_pct"]
        pct_str = f"{abs(pct):.0f}%" if pct is not None else "significantly"
        return f"Usage dropped {pct_str} vs. last month — trigger a check-in message or offer a habit-building nudge."

    return "Monitor — mild risk signal, no urgent action needed yet."


def flag_at_risk_users(scored_df: pd.DataFrame, min_tier: str = "Medium") -> pd.DataFrame:
    """
    scored_df: output of risk_scoring.compute_risk_score
    min_tier: "Medium" (default, includes Medium+High) or "High" (High only)
    """
    tier_order = {"Low": 0, "Medium": 1, "High": 2}
    threshold = tier_order[min_tier]
    at_risk = scored_df[scored_df["risk_tier"].map(tier_order) >= threshold].copy()
    at_risk = at_risk.sort_values("risk_score", ascending=False)
    at_risk["suggested_action"] = at_risk.apply(_suggest_action, axis=1)
    return at_risk[
        [
            "user_id",
            "risk_score",
            "risk_tier",
            "days_since_last_activity",
            "usage_trend_pct",
            "suggested_action",
        ]
    ]
