"""Shared error types and HTTP helpers for live data-source integrations.

Kept free of Streamlit imports (like churn_analytics/) so these modules are
testable without a Streamlit runtime and reusable outside the app. Each
provider module (stripe_source.py, etc.) translates that provider's own
exceptions/status codes into the shared error types below, so app.py can
show one consistent set of friendly messages regardless of which provider
failed.
"""

import time

import pandas as pd
import requests


class IntegrationError(Exception):
    """Base class for all integration failures."""


class IntegrationAuthError(IntegrationError):
    """Invalid or insufficiently-scoped credentials (HTTP 401/403)."""


class IntegrationRateLimitError(IntegrationError):
    """Raised after retries are exhausted following repeated HTTP 429s."""


def request_with_retry(method, url, max_retries=3, backoff_seconds=1.0, **kwargs):
    """A requests.request() wrapper with exponential backoff on HTTP 429.

    Used by the requests-based integrations (Mixpanel, Amplitude). Stripe
    uses the official `stripe` SDK's own retry handling instead, but its
    integration module still raises the shared error types above so callers
    only need to handle one set of exceptions.
    """
    attempt = 0
    while True:
        try:
            response = requests.request(method, url, timeout=30, **kwargs)
        except requests.exceptions.RequestException as e:
            raise IntegrationError(f"Network error reaching {url}: {e}") from e

        if response.status_code in (401, 403):
            raise IntegrationAuthError(f"Authentication failed (HTTP {response.status_code}).")

        if response.status_code == 429:
            attempt += 1
            if attempt > max_retries:
                raise IntegrationRateLimitError("Rate limited; retries exhausted.")
            retry_after = response.headers.get("Retry-After")
            delay = float(retry_after) if retry_after else backoff_seconds * (2 ** (attempt - 1))
            time.sleep(delay)
            continue

        if response.status_code >= 400:
            raise IntegrationError(
                f"Request to {url} failed with status {response.status_code}: {response.text[:200]}"
            )

        return response


ROSTER_COLUMNS = [
    "user_id",
    "signup_date",
    "last_activity_date",
    "subscription_status",
    "cancel_date",
    "plan_type",
    "acquisition_channel",
]


def fetch_subscribers_from_events(events_df: pd.DataFrame, cancel_event_name: str = None) -> pd.DataFrame:
    """Derives a best-effort subscriber roster purely from event history.

    Used when only an events source (Mixpanel/Amplitude) is connected, with
    no Stripe roster. There is no universal "cancellation" concept in raw
    event data, so subscription_status is "canceled" only if the caller
    supplies cancel_event_name and it appears in a user's event history --
    otherwise every user is treated as "active". signup_date/last_activity_date
    come from each user's first/last event.

    Pure function -- no network call.
    """
    if events_df is None or events_df.empty:
        return pd.DataFrame(columns=ROSTER_COLUMNS)

    grouped = events_df.groupby("user_id")["event_date"].agg(["min", "max"])

    cancel_dates = {}
    if cancel_event_name:
        cancel_events = events_df[events_df["event_type"] == cancel_event_name]
        cancel_dates = cancel_events.groupby("user_id")["event_date"].min().to_dict()

    rows = []
    for user_id, (first_seen, last_seen) in grouped.iterrows():
        canceled = user_id in cancel_dates
        rows.append(
            {
                "user_id": user_id,
                "signup_date": first_seen,
                "last_activity_date": last_seen,
                "subscription_status": "canceled" if canceled else "active",
                "cancel_date": cancel_dates.get(user_id, pd.NaT),
                "plan_type": None,
                "acquisition_channel": None,
            }
        )
    return pd.DataFrame(rows)[ROSTER_COLUMNS]


def compute_identity_overlap(roster_df: pd.DataFrame, events_df: pd.DataFrame) -> float:
    """Fraction of roster user_ids that appear at least once in events_df.

    When a roster source (e.g. Stripe) and an events source (e.g. Mixpanel)
    are both connected, their user_id values must already match for the
    usage-trend risk signal to work -- this tool does no fuzzy identity
    resolution. A low fraction here means the two systems are very likely
    using different identifiers for the same people, and should surface a
    visible warning rather than silently showing everyone as zero-activity.
    Returns 1.0 when there's nothing meaningful to compare.
    """
    if roster_df is None or roster_df.empty or events_df is None or events_df.empty:
        return 1.0
    roster_ids = set(roster_df["user_id"].astype(str))
    if not roster_ids:
        return 1.0
    event_ids = set(events_df["user_id"].astype(str))
    return len(roster_ids & event_ids) / len(roster_ids)
