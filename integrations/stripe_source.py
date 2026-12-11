"""Stripe integration -- the subscriber-roster source of truth.

Maps Stripe Subscriptions directly to churn_analytics' canonical subscriber
schema (see churn_analytics/schema.py). There is nothing to "guess" here
(unlike CSV upload's column-mapping step) since Stripe's field names are
fixed and known in advance.

Requires a *restricted, read-only* Stripe API key (Stripe Dashboard ->
Developers -> API keys -> Create restricted key, scoped to read-only access
on Subscriptions and Customers) -- never ask for or accept a full secret key.

Stripe alone has no concept of product-usage recency, so last_activity_date
is approximated: canceled subscriptions use their cancellation date; active/
paused subscriptions use "now" (the best available proxy until an events
source is also connected, which supplies real activity recency).
"""

import pandas as pd
import stripe

from integrations.base import IntegrationAuthError, IntegrationError, IntegrationRateLimitError

CANONICAL_COLUMNS = [
    "user_id",
    "signup_date",
    "last_activity_date",
    "subscription_status",
    "cancel_date",
    "plan_type",
    "acquisition_channel",
]

_CANCELED_LIKE_STATUSES = {"canceled", "incomplete_expired"}


def _map_status(stripe_status, pause_collection):
    if stripe_status in _CANCELED_LIKE_STATUSES:
        return "canceled"
    if pause_collection:
        return "paused"
    return "active"


def _map_subscription(sub):
    sub = sub.to_dict()
    status = _map_status(sub.get("status"), sub.get("pause_collection"))
    canceled_at = sub.get("canceled_at")
    signup_ts = sub.get("start_date") or sub.get("created")

    items = (sub.get("items") or {}).get("data") or []
    plan_type = None
    if items:
        price = items[0].get("price") or {}
        plan_type = price.get("nickname") or price.get("lookup_key")

    return {
        "user_id": sub.get("customer"),
        "signup_date": signup_ts,
        "last_activity_date": canceled_at,  # filled in with "now" for non-canceled rows below
        "subscription_status": status,
        "cancel_date": canceled_at,
        "plan_type": plan_type,
        "acquisition_channel": None,
    }


def fetch_subscribers(api_key: str, max_pages: int = 50) -> pd.DataFrame:
    """Fetches all subscriptions (any status) and maps them to the canonical schema.

    Returns a DataFrame with CANONICAL_COLUMNS. Raises IntegrationAuthError,
    IntegrationRateLimitError, or IntegrationError on failure.
    """
    rows = []
    starting_after = None
    pages_fetched = 0
    hit_page_cap = False

    try:
        while True:
            params = {"status": "all", "limit": 100}
            if starting_after:
                params["starting_after"] = starting_after
            page = stripe.Subscription.list(api_key=api_key, **params)

            for sub in page["data"]:
                rows.append(_map_subscription(sub))

            pages_fetched += 1
            if not page["has_more"]:
                break
            if pages_fetched >= max_pages:
                hit_page_cap = True
                break
            starting_after = page["data"][-1]["id"]

    except stripe.error.AuthenticationError as e:
        raise IntegrationAuthError(f"Stripe authentication failed: {e}") from e
    except stripe.error.RateLimitError as e:
        raise IntegrationRateLimitError(f"Stripe rate limit exceeded: {e}") from e
    except stripe.error.StripeError as e:
        raise IntegrationError(f"Stripe API error: {e}") from e

    if not rows:
        df = pd.DataFrame(columns=CANONICAL_COLUMNS)
    else:
        df = pd.DataFrame(rows)
        df["signup_date"] = pd.to_datetime(df["signup_date"], unit="s")
        df["cancel_date"] = pd.to_datetime(df["cancel_date"], unit="s")
        now = pd.Timestamp.now("UTC").tz_localize(None)
        is_canceled = df["subscription_status"] == "canceled"
        df["last_activity_date"] = df["cancel_date"].where(is_canceled, now)
        df = df[CANONICAL_COLUMNS]

    df.attrs["hit_page_cap"] = hit_page_cap
    return df
