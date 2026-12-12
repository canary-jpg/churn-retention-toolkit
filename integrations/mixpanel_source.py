"""Mixpanel integration -- a source of usage events for the churn-risk
usage-trend signal, and (when no Stripe roster is connected) a fallback
subscriber roster derived from event history via
integrations.base.fetch_subscribers_from_events.

Uses Mixpanel's Raw Data Export API, authenticated via a service account
(username + secret, HTTP Basic Auth). The response is newline-delimited JSON
(JSONL) -- parsed line-by-line rather than loading the whole body into memory
at once, since exports can be large.

Note: verify the current recommended auth mechanism (project-scoped service
account vs. legacy API secret) and the correct base URL for EU-residency
projects against Mixpanel's current docs before relying on this in
production -- these details can drift over time.
"""

import datetime
import json

import pandas as pd
import requests

from integrations.base import IntegrationAuthError, IntegrationError, IntegrationRateLimitError

EXPORT_URL = "https://data.mixpanel.com/api/2.0/export"

CANONICAL_COLUMNS = ["user_id", "event_date", "event_type"]


def _as_date_str(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, datetime.date):
        return value.strftime("%Y-%m-%d")
    raise ValueError(f"Unsupported date value: {value!r}")


def fetch_events(username: str, secret: str, project_id: str, start_date, end_date) -> pd.DataFrame:
    """Fetches raw events for the given date range and maps them to the
    canonical events schema: user_id, event_date, event_type.

    start_date/end_date may be date objects or "YYYY-MM-DD" strings.
    Raises IntegrationAuthError, IntegrationRateLimitError, or
    IntegrationError on failure.
    """
    params = {
        "from_date": _as_date_str(start_date),
        "to_date": _as_date_str(end_date),
        "project_id": project_id,
    }

    try:
        response = requests.get(
            EXPORT_URL, params=params, auth=(username, secret), timeout=60, stream=True
        )
    except requests.exceptions.RequestException as e:
        raise IntegrationError(f"Network error reaching Mixpanel: {e}") from e

    if response.status_code in (401, 403):
        raise IntegrationAuthError(f"Mixpanel authentication failed (HTTP {response.status_code}).")
    if response.status_code == 429:
        raise IntegrationRateLimitError("Mixpanel rate limit exceeded.")
    if response.status_code >= 400:
        raise IntegrationError(
            f"Mixpanel export failed with status {response.status_code}: {response.text[:200]}"
        )

    rows = []
    for line in response.iter_lines():
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # skip a malformed line rather than failing the whole export

        properties = record.get("properties") or {}
        distinct_id = properties.get("distinct_id")
        event_time = properties.get("time")
        event_type = record.get("event")
        if distinct_id is None or event_time is None:
            continue

        rows.append({"user_id": distinct_id, "event_date": event_time, "event_type": event_type})

    if not rows:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)

    df = pd.DataFrame(rows)
    df["event_date"] = pd.to_datetime(df["event_date"], unit="s")
    return df[CANONICAL_COLUMNS]
