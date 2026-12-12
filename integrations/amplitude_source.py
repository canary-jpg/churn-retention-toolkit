"""Amplitude integration -- a source of usage events for the churn-risk
usage-trend signal, and (when no roster source is connected) a fallback
subscriber roster derived from event history via
integrations.base.fetch_subscribers_from_events.

Uses Amplitude's Export API, authenticated via API key + secret key (HTTP
Basic Auth). Unlike Mixpanel's raw JSONL response, Amplitude's export
returns a zip archive containing one gzip-compressed, newline-delimited
JSON file per processed hour in the requested range. Each member is
unzipped and decompressed in memory and parsed line-by-line, since an
export can span many files.

Note: verify the current recommended base URL (US vs. EU residency) and
exact zip member naming against Amplitude's current docs before relying on
this in production -- these details can drift over time.
"""

import datetime
import gzip
import io
import json
import zipfile

import pandas as pd
import requests

from integrations.base import IntegrationAuthError, IntegrationError, IntegrationRateLimitError

EXPORT_URL = "https://amplitude.com/api/2/export"

CANONICAL_COLUMNS = ["user_id", "event_date", "event_type"]

_EVENT_TIME_FORMAT = "%Y-%m-%d %H:%M:%S.%f"


def _as_export_timestamp(value) -> str:
    """Amplitude's export endpoint wants start/end as YYYYMMDDTHH (hour granularity)."""
    if isinstance(value, str):
        return value
    if isinstance(value, datetime.datetime):
        return value.strftime("%Y%m%dT%H")
    if isinstance(value, datetime.date):
        return datetime.datetime.combine(value, datetime.time.min).strftime("%Y%m%dT%H")
    raise ValueError(f"Unsupported timestamp value: {value!r}")


def fetch_events(api_key: str, secret_key: str, start_date, end_date) -> pd.DataFrame:
    """Fetches raw events for the given date range and maps them to the
    canonical events schema: user_id, event_date, event_type.

    Falls back to device_id when an event has no user_id (e.g. a
    not-yet-identified visitor). start_date/end_date may be date/datetime
    objects or "YYYYMMDDTHH" strings. Raises IntegrationAuthError,
    IntegrationRateLimitError, or IntegrationError on failure.
    """
    params = {
        "start": _as_export_timestamp(start_date),
        "end": _as_export_timestamp(end_date),
    }

    try:
        response = requests.get(EXPORT_URL, params=params, auth=(api_key, secret_key), timeout=120)
    except requests.exceptions.RequestException as e:
        raise IntegrationError(f"Network error reaching Amplitude: {e}") from e

    if response.status_code in (401, 403):
        raise IntegrationAuthError(f"Amplitude authentication failed (HTTP {response.status_code}).")
    if response.status_code == 429:
        raise IntegrationRateLimitError("Amplitude rate limit exceeded.")
    if response.status_code == 404:
        # Amplitude returns 404 when there is no data for the requested range.
        return pd.DataFrame(columns=CANONICAL_COLUMNS)
    if response.status_code >= 400:
        raise IntegrationError(
            f"Amplitude export failed with status {response.status_code}: {response.text[:200]}"
        )

    rows = []
    try:
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            for name in archive.namelist():
                if not name.endswith(".gz"):
                    continue
                with archive.open(name) as gz_member, gzip.GzipFile(fileobj=gz_member) as decompressed:
                    for line in decompressed:
                        if not line.strip():
                            continue
                        try:
                            record = json.loads(line)
                        except json.JSONDecodeError:
                            continue  # skip a malformed line rather than failing the whole export

                        user_id = record.get("user_id") or record.get("device_id")
                        event_time = record.get("event_time")
                        event_type = record.get("event_type")
                        if user_id is None or event_time is None:
                            continue

                        rows.append({"user_id": user_id, "event_date": event_time, "event_type": event_type})
    except zipfile.BadZipFile as e:
        raise IntegrationError(f"Amplitude export response was not a valid zip file: {e}") from e

    if not rows:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)

    df = pd.DataFrame(rows)
    df["event_date"] = pd.to_datetime(df["event_date"], format=_EVENT_TIME_FORMAT, errors="coerce")
    df = df[df["event_date"].notna()]
    return df[CANONICAL_COLUMNS]
