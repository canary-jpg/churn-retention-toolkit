import pytest
import responses

from billing.stripe_billing import (
    BillingError,
    create_billing_portal_session,
    create_checkout_session,
    get_checkout_session_customer_id,
    sync_subscription_status,
)

CHECKOUT_URL = "https://api.stripe.com/v1/checkout/sessions"
PORTAL_URL = "https://api.stripe.com/v1/billing_portal/sessions"
SUBSCRIPTIONS_URL = "https://api.stripe.com/v1/subscriptions"


@responses.activate
def test_create_checkout_session_returns_hosted_url():
    responses.add(
        responses.POST, CHECKOUT_URL,
        json={"id": "cs_test_123", "url": "https://checkout.stripe.com/c/pay/cs_test_123"}, status=200,
    )

    url = create_checkout_session(
        secret_key="sk_test_fake",
        price_id="price_123",
        customer_email="hazel@example.com",
        client_reference_id="user-abc",
        success_url="https://example.com/?checkout=success",
        cancel_url="https://example.com/?checkout=cancel",
    )

    assert url == "https://checkout.stripe.com/c/pay/cs_test_123"

    request_body = responses.calls[0].request.body
    assert "price_123" in request_body
    assert "hazel%40example.com" in request_body or "hazel@example.com" in request_body
    assert "user-abc" in request_body


@responses.activate
def test_get_checkout_session_customer_id_returns_customer():
    responses.add(
        responses.GET, f"{CHECKOUT_URL}/cs_test_123",
        json={"id": "cs_test_123", "customer": "cus_456"}, status=200,
    )

    customer_id = get_checkout_session_customer_id(secret_key="sk_test_fake", session_id="cs_test_123")

    assert customer_id == "cus_456"


@responses.activate
def test_create_billing_portal_session_returns_hosted_url():
    responses.add(
        responses.POST, PORTAL_URL,
        json={"id": "bps_test_123", "url": "https://billing.stripe.com/p/session/bps_test_123"}, status=200,
    )

    url = create_billing_portal_session(
        secret_key="sk_test_fake", stripe_customer_id="cus_123", return_url="https://example.com/"
    )

    assert url == "https://billing.stripe.com/p/session/bps_test_123"


@responses.activate
def test_sync_subscription_status_active_maps_to_pro():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json={"object": "list", "data": [{"id": "sub_1", "status": "active"}], "has_more": False}, status=200,
    )

    result = sync_subscription_status(secret_key="sk_test_fake", stripe_customer_id="cus_123")

    assert result == {"plan": "pro", "subscription_status": "active"}


@responses.activate
def test_sync_subscription_status_trialing_maps_to_pro():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json={"object": "list", "data": [{"id": "sub_1", "status": "trialing"}], "has_more": False}, status=200,
    )

    result = sync_subscription_status(secret_key="sk_test_fake", stripe_customer_id="cus_123")

    assert result == {"plan": "pro", "subscription_status": "trialing"}


@responses.activate
def test_sync_subscription_status_canceled_maps_to_free():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json={"object": "list", "data": [{"id": "sub_1", "status": "canceled"}], "has_more": False}, status=200,
    )

    result = sync_subscription_status(secret_key="sk_test_fake", stripe_customer_id="cus_123")

    assert result == {"plan": "free", "subscription_status": "canceled"}


@responses.activate
def test_sync_subscription_status_past_due_maps_to_free():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json={"object": "list", "data": [{"id": "sub_1", "status": "past_due"}], "has_more": False}, status=200,
    )

    result = sync_subscription_status(secret_key="sk_test_fake", stripe_customer_id="cus_123")

    assert result == {"plan": "free", "subscription_status": "past_due"}


@responses.activate
def test_sync_subscription_status_no_subscription_maps_to_free_none():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json={"object": "list", "data": [], "has_more": False}, status=200,
    )

    result = sync_subscription_status(secret_key="sk_test_fake", stripe_customer_id="cus_123")

    assert result == {"plan": "free", "subscription_status": "none"}


@responses.activate
def test_create_checkout_session_wraps_stripe_error():
    responses.add(
        responses.POST, CHECKOUT_URL,
        json={"error": {"type": "invalid_request_error", "message": "No such price: 'bad_price'"}}, status=400,
    )

    with pytest.raises(BillingError):
        create_checkout_session(
            secret_key="sk_test_fake",
            price_id="bad_price",
            customer_email="hazel@example.com",
            client_reference_id="user-abc",
            success_url="https://example.com/?checkout=success",
            cancel_url="https://example.com/?checkout=cancel",
        )


@responses.activate
def test_sync_subscription_status_wraps_stripe_error():
    responses.add(
        responses.GET, SUBSCRIPTIONS_URL,
        json={"error": {"type": "authentication_error", "message": "Invalid API Key provided"}}, status=401,
    )

    with pytest.raises(BillingError):
        sync_subscription_status(secret_key="sk_test_bad", stripe_customer_id="cus_123")
