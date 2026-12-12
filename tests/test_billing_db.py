import pytest
from postgrest.exceptions import APIError

from billing.db import get_or_create_user, update_subscription_status


class _Result:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    """Minimal stand-in for a Supabase PostgrestFilterBuilder: just enough of
    the .select/.insert/.update/.eq/.execute chain that billing/db.py uses.
    """

    def __init__(self, table, mode, payload=None):
        self._table = table
        self._mode = mode
        self._payload = payload
        self._eq_field = None
        self._eq_value = None

    def eq(self, field, value):
        self._eq_field = field
        self._eq_value = value
        return self

    def execute(self):
        if self._mode == "select":
            rows = [r for r in self._table.rows if r.get(self._eq_field) == self._eq_value]
            return _Result(rows)

        if self._mode == "insert":
            if any(r.get("sub") == self._payload.get("sub") for r in self._table.rows):
                raise APIError({"message": "duplicate key value violates unique constraint"})
            row = {"id": len(self._table.rows) + 1, "plan": "free", "subscription_status": "none", **self._payload}
            self._table.rows.append(row)
            return _Result([row])

        if self._mode == "update":
            matched = [r for r in self._table.rows if r.get(self._eq_field) == self._eq_value]
            for row in matched:
                row.update(self._payload)
            return _Result(matched)

        raise AssertionError(f"unexpected mode {self._mode}")


class _FakeTable:
    def __init__(self):
        self.rows = []

    def select(self, _columns):
        return _FakeQuery(self, "select")

    def insert(self, payload):
        return _FakeQuery(self, "insert", payload)

    def update(self, payload):
        return _FakeQuery(self, "update", payload)


class FakeSupabaseClient:
    def __init__(self):
        self._tables = {}

    def table(self, name):
        return self._tables.setdefault(name, _FakeTable())


def test_creates_a_new_user_on_first_login():
    client = FakeSupabaseClient()

    row = get_or_create_user(client, sub="abc123", email="hazel@example.com")

    assert row["sub"] == "abc123"
    assert row["email"] == "hazel@example.com"
    assert row["plan"] == "free"
    assert row["subscription_status"] == "none"


def test_returns_existing_user_without_creating_a_duplicate():
    client = FakeSupabaseClient()
    get_or_create_user(client, sub="abc123", email="hazel@example.com")

    row = get_or_create_user(client, sub="abc123", email="hazel@example.com")

    assert row["sub"] == "abc123"
    assert len(client.table("users").rows) == 1


def test_handles_insert_race_by_reselecting_existing_row():
    client = FakeSupabaseClient()
    # Simulate another request having already created the row an instant earlier.
    client.table("users").rows.append(
        {"id": 1, "sub": "raced", "email": "someone@example.com", "plan": "free", "subscription_status": "none"}
    )

    row = get_or_create_user(client, sub="raced", email="someone@example.com")

    assert row["sub"] == "raced"
    assert len(client.table("users").rows) == 1


def test_update_subscription_status_sets_fields():
    client = FakeSupabaseClient()
    get_or_create_user(client, sub="abc123", email="hazel@example.com")

    row = update_subscription_status(
        client, sub="abc123", plan="pro", subscription_status="active", stripe_customer_id="cus_123"
    )

    assert row["plan"] == "pro"
    assert row["subscription_status"] == "active"
    assert row["stripe_customer_id"] == "cus_123"
