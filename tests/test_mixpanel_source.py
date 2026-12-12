import os

import pandas as pd
import pytest
import responses

from integrations.base import IntegrationAuthError, IntegrationRateLimitError
from integrations.mixpanel_source import fetch_events

FIXTURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
EXPORT_URL = "https://data.mixpanel.com/api/2.0/export"


def _load_fixture_text(name):
    with open(os.path.join(FIXTURES_DIR, name)) as f:
        return f.read()


@responses.activate
def test_happy_path_maps_canonical_columns():
    responses.add(
        responses.GET, EXPORT_URL,
        body=_load_fixture_text("mixpanel_export.jsonl"), status=200,
    )

    df = fetch_events(
        username="svc_account", secret="svc_secret", project_id="12345",
        start_date="2026-01-01", end_date="2026-01-31",
    )

    assert list(df.columns) == ["user_id", "event_date", "event_type"]
    assert pd.api.types.is_datetime64_any_dtype(df["event_date"])


@responses.activate
def test_skips_malformed_and_incomplete_lines():
    responses.add(
        responses.GET, EXPORT_URL,
        body=_load_fixture_text("mixpanel_export.jsonl"), status=200,
    )

    df = fetch_events(
        username="svc_account", secret="svc_secret", project_id="12345",
        start_date="2026-01-01", end_date="2026-01-31",
    )

    # 7 lines in the fixture: 1 malformed JSON + 1 missing distinct_id = 5 valid rows.
    assert len(df) == 5
    assert set(df["user_id"]) == {"user_1", "user_2", "user_3"}


@responses.activate
def test_groups_multiple_events_per_user():
    responses.add(
        responses.GET, EXPORT_URL,
        body=_load_fixture_text("mixpanel_export.jsonl"), status=200,
    )

    df = fetch_events(
        username="svc_account", secret="svc_secret", project_id="12345",
        start_date="2026-01-01", end_date="2026-01-31",
    )

    user_1_rows = df[df["user_id"] == "user_1"]
    assert len(user_1_rows) == 2
    assert set(user_1_rows["event_type"]) == {"login", "workout_logged"}


@responses.activate
def test_invalid_credentials_raise_integration_auth_error():
    responses.add(responses.GET, EXPORT_URL, status=401, body="Unauthorized")

    with pytest.raises(IntegrationAuthError):
        fetch_events(
            username="bad", secret="bad", project_id="12345",
            start_date="2026-01-01", end_date="2026-01-31",
        )


@responses.activate
def test_rate_limit_raises_integration_rate_limit_error():
    responses.add(responses.GET, EXPORT_URL, status=429, body="Too Many Requests")

    with pytest.raises(IntegrationRateLimitError):
        fetch_events(
            username="svc_account", secret="svc_secret", project_id="12345",
            start_date="2026-01-01", end_date="2026-01-31",
        )


@responses.activate
def test_empty_export_returns_empty_canonical_dataframe():
    responses.add(responses.GET, EXPORT_URL, body="", status=200)

    df = fetch_events(
        username="svc_account", secret="svc_secret", project_id="12345",
        start_date="2026-01-01", end_date="2026-01-31",
    )

    assert list(df.columns) == ["user_id", "event_date", "event_type"]
    assert len(df) == 0
