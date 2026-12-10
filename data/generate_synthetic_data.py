"""Generates a believable demo dataset for a DTC health & wellness subscription app.

Run manually to (re)produce demo_subscribers.csv and demo_events.csv:
    python data/generate_synthetic_data.py

Each synthetic user is assigned a latent engagement tier that drives both their
event frequency and their monthly churn hazard, so the resulting data shows the
realistic structure the tool is meant to surface: engagement decline ahead of
cancellation, and some still-active users already trending toward risk.
"""

import os
from datetime import timedelta

import numpy as np
import pandas as pd

N_USERS = 1200
HISTORY_MONTHS = 15
SEED = 42

TIER_PROBS = {"high": 0.25, "medium": 0.45, "low": 0.30}
TIER_WEEKLY_LAMBDA = {"high": 5.0, "medium": 2.0, "low": 0.4}
TIER_MONTHLY_CHURN_HAZARD = {"high": 0.01, "medium": 0.04, "low": 0.12}

PLAN_TYPES = ["monthly", "annual"]
PLAN_WEIGHTS = [0.7, 0.3]
CHANNELS = ["paid_social", "organic", "referral", "influencer"]
CHANNEL_WEIGHTS = [0.4, 0.3, 0.2, 0.1]
EVENT_TYPES = ["workout_logged", "check_in", "message_sent", "content_viewed"]

OBSERVATION_END = pd.Timestamp("2026-12-01")
OBSERVATION_START = OBSERVATION_END - pd.DateOffset(months=HISTORY_MONTHS)


def _signup_dates(rng, n):
    # Growth-weighted: more recent months get proportionally more signups.
    month_offsets = np.arange(HISTORY_MONTHS)
    weights = (month_offsets + 1) ** 1.5
    weights = weights / weights.sum()
    chosen_months = rng.choice(month_offsets, size=n, p=weights)
    days_into_month = rng.integers(0, 28, size=n)
    return [
        OBSERVATION_START + pd.DateOffset(months=int(m)) + timedelta(days=int(d))
        for m, d in zip(chosen_months, days_into_month)
    ]


def generate():
    rng = np.random.default_rng(SEED)

    user_ids = [f"U{str(i).zfill(5)}" for i in range(1, N_USERS + 1)]
    tiers = rng.choice(list(TIER_PROBS.keys()), size=N_USERS, p=list(TIER_PROBS.values()))
    signup_dates = _signup_dates(rng, N_USERS)
    plan_types = rng.choice(PLAN_TYPES, size=N_USERS, p=PLAN_WEIGHTS)
    channels = rng.choice(CHANNELS, size=N_USERS, p=CHANNEL_WEIGHTS)

    subscriber_rows = []
    event_rows = []

    for i in range(N_USERS):
        uid = user_ids[i]
        tier = tiers[i]
        signup = pd.Timestamp(signup_dates[i])
        tenure_days = (OBSERVATION_END - signup).days
        tenure_months = max(tenure_days // 30, 0)

        # Decide month of cancellation (if any) by rolling the tier's monthly hazard.
        cancel_month = None
        hazard = TIER_MONTHLY_CHURN_HAZARD[tier]
        for m in range(1, tenure_months + 1):
            if rng.random() < hazard:
                cancel_month = m
                break

        if cancel_month is not None:
            status = "canceled"
            cancel_date = signup + pd.DateOffset(months=cancel_month) + timedelta(days=int(rng.integers(0, 28)))
            if cancel_date > OBSERVATION_END:
                cancel_date = OBSERVATION_END
            active_through = cancel_date
        else:
            status = "active"
            cancel_date = pd.NaT
            active_through = OBSERVATION_END

        # Simulate weekly event counts from signup through active_through,
        # with a decay in the final weeks before cancellation for canceled users.
        lam = TIER_WEEKLY_LAMBDA[tier]
        weeks_active = max((active_through - signup).days // 7, 0)
        last_activity = signup

        for w in range(weeks_active + 1):
            week_start = signup + timedelta(weeks=w)
            if week_start > active_through:
                break
            decay = 1.0
            if cancel_month is not None and weeks_active - w <= 3:
                # Engagement tapers off in the final ~3 weeks before cancellation.
                decay = max(0.15, (weeks_active - w) / 4)
            n_events = rng.poisson(lam * decay)
            for _ in range(n_events):
                day_offset = int(rng.integers(0, 7))
                event_date = week_start + timedelta(days=day_offset)
                if event_date > OBSERVATION_END:
                    continue
                event_type = rng.choice(EVENT_TYPES)
                event_rows.append((uid, event_date.date().isoformat(), event_type))
                if event_date > last_activity:
                    last_activity = event_date

        # A handful of still-active users haven't engaged in a while (the
        # "at risk but not yet canceled" case the tool should catch) --
        # this falls out naturally from low-tier weekly lambdas already being low.

        subscriber_rows.append(
            {
                "user_id": uid,
                "signup_date": signup.date().isoformat(),
                "plan_type": plan_types[i],
                "acquisition_channel": channels[i],
                "subscription_status": status,
                "cancel_date": cancel_date.date().isoformat() if pd.notna(cancel_date) else "",
                "last_activity_date": last_activity.date().isoformat(),
            }
        )

    subscribers_df = pd.DataFrame(subscriber_rows)
    events_df = pd.DataFrame(event_rows, columns=["user_id", "event_date", "event_type"])
    return subscribers_df, events_df


if __name__ == "__main__":
    subscribers_df, events_df = generate()
    out_dir = os.path.dirname(os.path.abspath(__file__))
    subscribers_path = os.path.join(out_dir, "demo_subscribers.csv")
    events_path = os.path.join(out_dir, "demo_events.csv")
    subscribers_df.to_csv(subscribers_path, index=False)
    events_df.to_csv(events_path, index=False)
    print(f"Wrote {len(subscribers_df)} subscribers to {subscribers_path}")
    print(f"Wrote {len(events_df)} events to {events_path}")
    print(subscribers_df["subscription_status"].value_counts())
