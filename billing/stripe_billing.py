"""Billing for this tool's own Pro tier, via our own platform Stripe account.

This is deliberately a separate module from integrations/stripe_source.py,
which uses a *visitor-supplied* API key to pull *their* subscriber data for
analysis. Nothing here should ever share a key, client, or variable with
that module -- this one charges the visitor; that one reads their data.
"""

import stripe

# Stripe subscription statuses that should unlock the Pro tier.
_ACTIVE_STATUSES = {"active", "trialing"}


class BillingError(Exception):
    """Raised when a call to our own platform Stripe account fails (bad
    secret key, bad price id, Stripe outage, etc.), so app.py can show the
    visitor a plain-English message instead of a raw traceback.
    """


def create_checkout_session(
    secret_key: str, price_id: str, customer_email: str, client_reference_id: str, success_url: str, cancel_url: str
) -> str:
    """Creates a hosted Stripe Checkout session for the Pro monthly
    subscription and returns its URL. We never handle card details directly.
    """
    try:
        session = stripe.checkout.Session.create(
            api_key=secret_key,
            mode="subscription",
            line_items=[{"price": price_id, "quantity": 1}],
            customer_email=customer_email,
            client_reference_id=client_reference_id,
            success_url=success_url,
            cancel_url=cancel_url,
        )
    except stripe.error.StripeError as e:
        raise BillingError(str(e)) from e
    return session.url


def get_checkout_session_customer_id(secret_key: str, session_id: str) -> str:
    """Retrieves the Stripe Customer ID created or reused by a completed
    Checkout Session. Needed right after a *first* checkout, before we have
    a customer id saved for this account yet.
    """
    try:
        session = stripe.checkout.Session.retrieve(session_id, api_key=secret_key)
    except stripe.error.StripeError as e:
        raise BillingError(str(e)) from e
    return session.customer


def create_billing_portal_session(secret_key: str, stripe_customer_id: str, return_url: str) -> str:
    """Creates a hosted Stripe Billing Portal session so an existing Pro
    subscriber can update payment details or cancel on their own, without us
    building any of that UI.
    """
    try:
        session = stripe.billing_portal.Session.create(
            api_key=secret_key, customer=stripe_customer_id, return_url=return_url
        )
    except stripe.error.StripeError as e:
        raise BillingError(str(e)) from e
    return session.url


def sync_subscription_status(secret_key: str, stripe_customer_id: str) -> dict:
    """Fetches this customer's current subscription from Stripe and maps it
    to our plan/subscription_status fields. Returns {"plan": ..., "subscription_status": ...}.
    """
    try:
        subscriptions = stripe.Subscription.list(
            api_key=secret_key, customer=stripe_customer_id, status="all", limit=1
        )
    except stripe.error.StripeError as e:
        raise BillingError(str(e)) from e

    if not subscriptions.data:
        return {"plan": "free", "subscription_status": "none"}

    status = subscriptions.data[0].status
    plan = "pro" if status in _ACTIVE_STATUSES else "free"
    return {"plan": plan, "subscription_status": status}
