import os

import pandas as pd
import pytest
import responses

from integrations.amplitude_source import fetch_events
from integrations.base import IntegrationAuthError, IntegrationRateLimitError

FIXTURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
EXPORT_URL = "https://amplitude.com/api/2/export"


def _load_fixture_bytes(name):
    with open(os.path.join(FIXTURES_DIR, name), "rb") as f:
        return f.read()


@responses.activate
def test_happy_path_maps_canonical_columns():
    responses.add(
        responses.GET, EXPORT_URL,
        body=_load_fixture_bytes("amplitude_export.zip"), status=200,
        content_type="application/zip",
    )

    df = fetch_events(
        api_key="key", secret_key="secret",
        start_date="20260101T00", end_date="20260104T00",
    )

    assert list(df.columns) == ["user_id", "event_date", "event_type"]
    assert pd.api.types.is_datetime64_any_dtype(df["event_date"])


@responses.activate
def test_skips_malformed_and_fully_anonymous_lines():
    responses.add(
        responses.GET, EXPORT_URL,
        body=_load_fixture_bytes("amplitude_export.zip"), status=200,
    )

    df = fetch_events(
        api_key="key", secret_key="secret",
        start_date="20260101T00", end_date="20260104T00",
    )

    # 7 valid-shaped lines across both gz members: 1 malformed JSON + 1 with
    # neither user_id nor device_id are dropped = 5 valid rows.
    assert len(df) == 5
    assert set(df["user_id"]) == {"user_1", "user_2", "device_abc"}


@responses.activate
def test_falls_back_to_device_id_when_user_id_missing():
    responses.add(
        responses.GET, EXPORT_URL,
        body=_load_fixture_bytes("amplitude_export.zip"), status=200,
    )

    df = fetch_events(
        api_key="key", secret_key="secret",
        start_date="20260101T00", end_date="20260104T00",
    )

    device_rows = df[df["user_id"] == "device_abc"]
    assert len(device_rows) == 1
    assert device_rows.iloc[0]["event_type"] == "content_viewed"


@responses.activate
def test_groups_multiple_events_per_user_across_gz_members():
    responses.add(
        responses.GET, EXPORT_URL,
        body=_load_fixture_bytes("amplitude_export.zip"), status=200,
    )

    df = fetch_events(
        api_key="key", secret_key="secret",
        start_date="20260101T00", end_date="20260104T00",
    )

    user_2_rows = df[df["user_id"] == "user_2"]
    assert len(user_2_rows) == 2
    assert set(user_2_rows["event_type"]) == {"login", "subscription_canceled"}


@responses.activate
def test_invalid_credentials_raise_integration_auth_error():
    responses.add(responses.GET, EXPORT_URL, status=401, body="Unauthorized")

    with pytest.raises(IntegrationAuthError):
        fetch_events(api_key="bad", secret_key="bad", start_date="20260101T00", end_date="20260104T00")


@responses.activate
def test_rate_limit_raises_integration_rate_limit_error():
    responses.add(responses.GET, EXPORT_URL, status=429, body="Too Many Requests")

    with pytest.raises(IntegrationRateLimitError):
        fetch_events(api_key="key", secret_key="secret", start_date="20260101T00", end_date="20260104T00")


@responses.activate
def test_no_data_for_range_returns_empty_canonical_dataframe():
    responses.add(responses.GET, EXPORT_URL, status=404, body="Not Found")

    df = fetch_events(api_key="key", secret_key="secret", start_date="20260101T00", end_date="20260104T00")

    assert list(df.columns) == ["user_id", "event_date", "event_type"]
    assert len(df) == 0
