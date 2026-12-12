import pandas as pd

from integrations.base import compute_identity_overlap, fetch_subscribers_from_events


def _events(rows):
    df = pd.DataFrame(rows)
    df["event_date"] = pd.to_datetime(df["event_date"])
    return df


def test_cancel_event_present_marks_user_canceled():
    events = _events(
        [
            {"user_id": "u1", "event_date": "2026-01-01", "event_type": "login"},
            {"user_id": "u1", "event_date": "2026-02-01", "event_type": "subscription_canceled"},
        ]
    )
    roster = fetch_subscribers_from_events(events, cancel_event_name="subscription_canceled")
    row = roster.iloc[0]
    assert row["subscription_status"] == "canceled"
    assert row["cancel_date"] == pd.Timestamp("2026-02-01")
    assert row["signup_date"] == pd.Timestamp("2026-01-01")
    assert row["last_activity_date"] == pd.Timestamp("2026-02-01")


def test_cancel_event_absent_treats_user_active():
    events = _events(
        [
            {"user_id": "u1", "event_date": "2026-01-01", "event_type": "login"},
            {"user_id": "u1", "event_date": "2026-03-01", "event_type": "workout_logged"},
        ]
    )
    roster = fetch_subscribers_from_events(events, cancel_event_name="subscription_canceled")
    row = roster.iloc[0]
    assert row["subscription_status"] == "active"
    assert pd.isna(row["cancel_date"])


def test_no_cancel_event_name_treats_everyone_active():
    events = _events(
        [
            {"user_id": "u1", "event_date": "2026-01-01", "event_type": "subscription_canceled"},
        ]
    )
    roster = fetch_subscribers_from_events(events, cancel_event_name=None)
    assert roster.iloc[0]["subscription_status"] == "active"


def test_empty_events_returns_empty_roster():
    roster = fetch_subscribers_from_events(pd.DataFrame(columns=["user_id", "event_date", "event_type"]))
    assert roster.empty
    assert list(roster.columns) == [
        "user_id", "signup_date", "last_activity_date", "subscription_status",
        "cancel_date", "plan_type", "acquisition_channel",
    ]


def test_identity_overlap_full_match():
    roster = pd.DataFrame({"user_id": ["a", "b", "c"]})
    events = pd.DataFrame({"user_id": ["a", "b", "c", "a"]})
    assert compute_identity_overlap(roster, events) == 1.0


def test_identity_overlap_partial_match():
    roster = pd.DataFrame({"user_id": ["a", "b", "c", "d"]})
    events = pd.DataFrame({"user_id": ["a", "b"]})
    assert compute_identity_overlap(roster, events) == 0.5


def test_identity_overlap_no_match():
    roster = pd.DataFrame({"user_id": ["a", "b"]})
    events = pd.DataFrame({"user_id": ["x", "y"]})
    assert compute_identity_overlap(roster, events) == 0.0


def test_identity_overlap_defaults_to_one_when_nothing_to_compare():
    roster = pd.DataFrame({"user_id": ["a"]})
    assert compute_identity_overlap(roster, None) == 1.0
    assert compute_identity_overlap(roster, pd.DataFrame(columns=["user_id"])) == 1.0
