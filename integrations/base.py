"""Shared error types and HTTP helpers for live data-source integrations.

Kept free of Streamlit imports (like churn_analytics/) so these modules are
testable without a Streamlit runtime and reusable outside the app. Each
provider module (stripe_source.py, etc.) translates that provider's own
exceptions/status codes into the shared error types below, so app.py can
show one consistent set of friendly messages regardless of which provider
failed.
"""

import time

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
