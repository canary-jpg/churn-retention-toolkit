"""Persists per-user account + subscription state in Supabase (hosted
Postgres), since Streamlit Community Cloud's filesystem is wiped on every
redeploy and can't hold a local database.

This is unrelated to integrations/ -- it stores *our own* platform
customer records for billing this tool's Pro tier, not any visitor-supplied
data source.

Every function takes the Supabase client as its first argument (dependency
injection) rather than constructing one internally, so tests can pass a
lightweight fake client instead of talking to a real database. The real
client is built once in app.py via st.cache_resource.
"""

from postgrest.exceptions import APIError

TABLE = "users"


def get_or_create_user(client, sub: str, email: str | None) -> dict:
    """Returns the account row for this OIDC subject, creating one on first
    login. Tolerates a race between two near-simultaneous first logins for
    the same user by falling back to a re-select on a unique-constraint
    conflict, rather than erroring out.
    """
    existing = client.table(TABLE).select("*").eq("sub", sub).execute()
    if existing.data:
        return existing.data[0]

    try:
        created = client.table(TABLE).insert({"sub": sub, "email": email}).execute()
        return created.data[0]
    except APIError:
        existing = client.table(TABLE).select("*").eq("sub", sub).execute()
        if existing.data:
            return existing.data[0]
        raise


def update_subscription_status(client, sub: str, **fields) -> dict:
    """Targeted update of billing-related fields (plan, subscription_status,
    stripe_customer_id, last_synced_at, ...) for a given user.
    """
    updated = client.table(TABLE).update(fields).eq("sub", sub).execute()
    return updated.data[0]
