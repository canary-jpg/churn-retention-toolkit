import json
import os

import pandas as pd
import pytest
import responses

from integrations.base import IntegrationAuthError, IntegrationRateLimitError
from integrations.stripe_source import fetch_subscribers

FIXTURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
SUBSCRIPTIONS_URL = "https://api.stripe.com/v1/subscriptions"


def _load_fixture(name):
    with open(os.path.join(FIXTURES_DIR, name)) as f:
        return json.load(f)


@responses.activate
def test_happy_path_maps_canonical_columns_and_statuses():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page1.json"), status=200,
    )
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page2.json"), status=200,
    )

    df = fetch_subscribers(api_key="sk_test_fake")

    assert list(df.columns) == [
        "user_id", "signup_date", "last_activity_date", "subscription_status",
        "cancel_date", "plan_type", "acquisition_channel",
    ]
    assert len(df) == 3
    assert set(df["user_id"]) == {"cus_active001", "cus_paused001", "cus_canceled001"}
    assert pd.api.types.is_datetime64_any_dtype(df["signup_date"])


@responses.activate
def test_pagination_continuation_fetches_all_pages():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page1.json"), status=200,
    )
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page2.json"), status=200,
    )

    df = fetch_subscribers(api_key="sk_test_fake")

    assert len(responses.calls) == 2
    assert len(df) == 3


@responses.activate
def test_canceled_subscription_maps_status_and_cancel_date():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page1.json"), status=200,
    )
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page2.json"), status=200,
    )

    df = fetch_subscribers(api_key="sk_test_fake")
    canceled_row = df[df["user_id"] == "cus_canceled001"].iloc[0]

    assert canceled_row["subscription_status"] == "canceled"
    assert canceled_row["cancel_date"] == pd.Timestamp(1702000000, unit="s")
    assert canceled_row["last_activity_date"] == canceled_row["cancel_date"]


@responses.activate
def test_paused_subscription_detected_via_pause_collection():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page1.json"), status=200,
    )
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page2.json"), status=200,
    )

    df = fetch_subscribers(api_key="sk_test_fake")
    paused_row = df[df["user_id"] == "cus_paused001"].iloc[0]

    assert paused_row["subscription_status"] == "paused"


@responses.activate
def test_invalid_api_key_raises_integration_auth_error():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_401.json"), status=401,
    )

    with pytest.raises(IntegrationAuthError):
        fetch_subscribers(api_key="sk_test_invalid")


@responses.activate
def test_rate_limit_raises_integration_rate_limit_error():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_429.json"), status=429,
    )

    with pytest.raises(IntegrationRateLimitError):
        fetch_subscribers(api_key="sk_test_fake")


@responses.activate
def test_page_cap_sets_hit_page_cap_attr():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json=_load_fixture("stripe_subscriptions_page1.json"), status=200,
    )

    df = fetch_subscribers(api_key="sk_test_fake", max_pages=1)

    assert df.attrs["hit_page_cap"] is True
    assert len(df) == 2
