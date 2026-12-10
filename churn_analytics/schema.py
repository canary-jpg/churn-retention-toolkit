"""Canonical field definitions the rest of the pipeline is built around."""

REQUIRED_FIELDS = {
    "user_id": "A unique identifier for each subscriber.",
    "signup_date": "The date the subscriber signed up / started their subscription.",
    "last_activity_date": "The most recent date the subscriber was active (checked in, logged an event, etc.).",
    "subscription_status": "The subscriber's current status (active, canceled, paused, etc.).",
}

OPTIONAL_FIELDS = {
    "cancel_date": "The date the subscriber canceled, if applicable. Improves cohort-retention accuracy.",
    "plan_type": "The subscription plan (e.g. monthly, annual).",
    "acquisition_channel": "How the subscriber was acquired (e.g. paid_social, organic, referral).",
}

ALL_FIELDS = {**REQUIRED_FIELDS, **OPTIONAL_FIELDS}

CANONICAL_STATUSES = ["active", "canceled", "paused"]

DATE_FIELDS = ["signup_date", "last_activity_date", "cancel_date"]
