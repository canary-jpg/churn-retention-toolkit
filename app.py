"""Churn & Retention Analyzer -- Streamlit entrypoint.

Linear flow: Upload -> Column Mapping -> Dashboard.
"""

import os
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError
from supabase import create_client

from billing.db import get_or_create_user, update_subscription_status
from billing.stripe_billing import (
    BillingError,
    create_billing_portal_session,
    create_checkout_session,
    get_checkout_session_customer_id,
    sync_subscription_status,
)
from churn_analytics.at_risk import flag_at_risk_users
from churn_analytics.cohorts import blended_retention_curve, compute_cohort_retention, pivot_retention_heatmap
from churn_analytics.mapping import apply_mapping, guess_column_mapping, validate_column_mapping
from churn_analytics.risk_scoring import compute_risk_score
from churn_analytics.schema import OPTIONAL_FIELDS, REQUIRED_FIELDS, CANONICAL_STATUSES
from integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
    compute_identity_overlap,
    fetch_subscribers_from_events,
)
from integrations.amplitude_source import fetch_events as fetch_amplitude_events
from integrations.mixpanel_source import fetch_events as fetch_mixpanel_events
from integrations.stripe_source import fetch_subscribers as fetch_stripe_subscribers

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

try:
    APP_BASE_URL = st.secrets["app"]["base_url"]
except (KeyError, StreamlitSecretNotFoundError):
    APP_BASE_URL = "http://localhost:8501"

st.set_page_config(page_title="Churn & Retention Analyzer", layout="wide", page_icon="📉")

try:
    _user_is_logged_in = st.user.is_logged_in
except AttributeError:
    st.error(
        "Authentication isn't configured yet. Add an `[auth]` section (with a provider such as "
        "`[auth.google]`) to this app's secrets -- see the README -- before continuing."
    )
    st.stop()

if not _user_is_logged_in:
    st.header("📉 Churn & Retention Analyzer")
    st.write("Sign in to continue -- your subscriber data stays in your session and is never stored.")
    st.login("google")
    st.stop()


@st.cache_resource
def _get_supabase_client():
    try:
        return create_client(st.secrets["supabase"]["url"], st.secrets["supabase"]["key"])
    except (KeyError, StreamlitSecretNotFoundError):
        st.error(
            "Supabase isn't configured yet. Add a `[supabase]` section with `url` and `key` to "
            "this app's secrets -- see the README -- before continuing."
        )
        st.stop()


if "account" not in st.session_state:
    st.session_state["account"] = get_or_create_user(_get_supabase_client(), sub=st.user.sub, email=st.user.email)


def _get_stripe_billing_secrets():
    """Returns (secret_key, price_id) from secrets, or (None, None) if not
    configured yet. Stripe billing secrets are deliberately not guarded at
    startup (unlike auth/Supabase) since they're only needed lazily -- a
    deployment missing them should still work for Free-tier use.
    """
    try:
        return st.secrets["stripe_billing"]["secret_key"], st.secrets["stripe_billing"]["pro_price_id"]
    except (KeyError, StreamlitSecretNotFoundError):
        return None, None


def _sync_billing_status():
    account = st.session_state["account"]
    client = _get_supabase_client()

    checkout_session_id = st.query_params.get("session_id")
    if st.query_params.get("checkout") == "success" and checkout_session_id:
        secret_key, _ = _get_stripe_billing_secrets()
        if secret_key is None:
            st.error("Stripe billing isn't configured yet -- see the README's 'Accounts & billing' section.")
            st.query_params.clear()
            return
        try:
            customer_id = get_checkout_session_customer_id(secret_key, checkout_session_id)
            result = sync_subscription_status(secret_key, customer_id)
        except BillingError as e:
            st.error(f"Couldn't confirm your subscription with Stripe: {e}")
            st.query_params.clear()
            return
        st.session_state["account"] = update_subscription_status(
            client,
            sub=st.user.sub,
            stripe_customer_id=customer_id,
            last_synced_at=pd.Timestamp.now("UTC").isoformat(),
            **result,
        )
        st.query_params.clear()
        st.success("You're on Pro! 🎉")
        return

    customer_id = account.get("stripe_customer_id")
    if not customer_id:
        return

    last_synced = account.get("last_synced_at")
    is_stale = last_synced is None or (pd.Timestamp.now("UTC") - pd.Timestamp(last_synced) > pd.Timedelta(minutes=15))
    if is_stale:
        secret_key, _ = _get_stripe_billing_secrets()
        if secret_key is None:
            return
        try:
            result = sync_subscription_status(secret_key, customer_id)
        except BillingError:
            return
        st.session_state["account"] = update_subscription_status(
            client, sub=st.user.sub, last_synced_at=pd.Timestamp.now("UTC").isoformat(), **result
        )


_sync_billing_status()

for key, default in [
    ("raw_df", None),
    ("events_df", None),
    ("clean_df", None),
    ("column_mapping", {}),
    ("status_mapping", {}),
    ("mapping_confirmed", False),
    ("data_source", None),
    ("connect_roster_df", None),
    ("connect_roster_source", None),
    ("connect_events_df", None),
    ("connect_events_source", None),
    ("cancel_event_name", None),
    ("identity_overlap", None),
]:
    if key not in st.session_state:
        st.session_state[key] = default


@st.cache_data
def _cached_cohort_retention(df):
    return compute_cohort_retention(df, period="M")


@st.cache_data
def _cached_risk_scores(df, events_df):
    return compute_risk_score(df, events_df)


def render_sidebar():
    account = st.session_state["account"]
    is_pro = account.get("plan") == "pro"

    st.sidebar.title("📉 Churn & Retention Analyzer")
    st.sidebar.caption(
        "Built for DTC health & wellness subscription businesses -- "
        "upload a CSV or connect Stripe, and get cohort retention and a ranked "
        "at-risk list in minutes."
    )

    st.sidebar.markdown(f"Signed in as **{st.user.email}** &nbsp; {'🟢 Pro' if is_pro else '⚪ Free'}")

    if is_pro:
        if st.sidebar.button("💳 Manage billing"):
            secret_key, _ = _get_stripe_billing_secrets()
            if secret_key is None:
                st.sidebar.error("Stripe billing isn't configured yet -- see the README.")
            else:
                try:
                    st.session_state["billing_portal_url"] = create_billing_portal_session(
                        secret_key, account["stripe_customer_id"], return_url=APP_BASE_URL
                    )
                    st.rerun()
                except BillingError as e:
                    st.sidebar.error(f"Couldn't open the billing portal: {e}")
        if st.session_state.get("billing_portal_url"):
            st.sidebar.link_button("Open billing portal →", st.session_state["billing_portal_url"])
    else:
        if st.sidebar.button("⭐ Upgrade to Pro"):
            secret_key, price_id = _get_stripe_billing_secrets()
            if secret_key is None:
                st.sidebar.error("Stripe billing isn't configured yet -- see the README.")
            else:
                try:
                    st.session_state["checkout_url"] = create_checkout_session(
                        secret_key=secret_key,
                        price_id=price_id,
                        customer_email=st.user.email,
                        client_reference_id=st.user.sub,
                        success_url=f"{APP_BASE_URL}/?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
                        cancel_url=f"{APP_BASE_URL}/?checkout=cancel",
                    )
                    st.rerun()
                except BillingError as e:
                    st.sidebar.error(f"Couldn't start checkout: {e}")
        if st.session_state.get("checkout_url"):
            st.sidebar.link_button("Continue to Stripe Checkout →", st.session_state["checkout_url"])

    if st.sidebar.button("🚪 Log out"):
        st.logout()

    with st.sidebar.expander("How is churn risk calculated?"):
        st.markdown(
            """
Each active subscriber gets a **risk score (0-100)** from three explainable signals:

- **Recency** — days since last activity (capped at 30 days)
- **Usage trend** — recent 30-day activity vs. the prior 30 days
- **New-subscriber tenure** — a small bump for subscribers under 30 days old

No black-box model: every flagged user shows *which* signal triggered the flag,
so the suggested action is grounded in something a non-technical teammate can
verify and act on.
            """
        )
    if st.sidebar.button("🔄 Reset / start over"):
        st.session_state["raw_df"] = None
        st.session_state["events_df"] = None
        st.session_state["clean_df"] = None
        st.session_state["column_mapping"] = {}
        st.session_state["status_mapping"] = {}
        st.session_state["mapping_confirmed"] = False
        st.session_state["data_source"] = None
        st.session_state["connect_roster_df"] = None
        st.session_state["connect_roster_source"] = None
        st.session_state["connect_events_df"] = None
        st.session_state["connect_events_source"] = None
        st.session_state["cancel_event_name"] = None
        st.session_state["identity_overlap"] = None
        st.session_state.pop("checkout_url", None)
        st.session_state.pop("billing_portal_url", None)
        for widget_key in (
            "stripe_api_key_input",
            "mixpanel_username_input",
            "mixpanel_secret_input",
            "mixpanel_project_id_input",
            "mixpanel_date_range_input",
            "amplitude_api_key_input",
            "amplitude_secret_key_input",
            "amplitude_date_range_input",
            "events_provider_choice",
            "cancel_event_choice",
        ):
            st.session_state.pop(widget_key, None)
        st.rerun()

    st.sidebar.caption(
        "[Terms](https://github.com/canary-jpg/churn-retention-toolkit/blob/main/TERMS.md) · "
        "[Privacy](https://github.com/canary-jpg/churn-retention-toolkit/blob/main/PRIVACY.md)"
    )


def render_upload():
    st.header("1. Connect your data")
    st.write(
        "Bring in your subscriber data to get started: use the demo dataset, upload a CSV "
        "export, or connect a live data source directly."
    )

    is_pro = st.session_state["account"].get("plan") == "pro"
    options = ["✨ Demo dataset", "📄 Upload CSV"]
    if is_pro:
        options.append("🔌 Connect a live source")

    source = st.radio("Data source", options, horizontal=True, label_visibility="collapsed")

    if not is_pro:
        st.caption(
            "🔒 **Connect a live source** (Stripe, Mixpanel, Amplitude) is a Pro feature -- "
            "upgrade from the sidebar to unlock it."
        )

    if source == "✨ Demo dataset":
        if st.button("Load demo dataset (DTC wellness app)", type="primary"):
            st.session_state["raw_df"] = pd.read_csv(os.path.join(DATA_DIR, "demo_subscribers.csv"))
            st.session_state["events_df"] = pd.read_csv(os.path.join(DATA_DIR, "demo_events.csv"))
            st.session_state["column_mapping"] = guess_column_mapping(list(st.session_state["raw_df"].columns))
            st.session_state["data_source"] = "demo"
            st.rerun()

    elif source == "📄 Upload CSV":
        st.write(
            "Upload a CSV of your subscribers (one row per user, with signup date, "
            "last-activity date, and subscription status). Optionally upload a usage-events "
            "CSV too -- it sharpens the churn-risk score by detecting usage trends, not just "
            "inactivity."
        )
        uploaded = st.file_uploader("Subscriber CSV", type=["csv"])
        if uploaded is not None:
            st.session_state["raw_df"] = pd.read_csv(uploaded)
            st.session_state["column_mapping"] = guess_column_mapping(list(st.session_state["raw_df"].columns))
            st.session_state["data_source"] = "csv"
            st.rerun()

        events_uploaded = st.file_uploader("Usage events CSV (optional)", type=["csv"], key="events_uploader")
        if events_uploaded is not None:
            st.session_state["events_df"] = pd.read_csv(events_uploaded)

        if st.session_state["raw_df"] is not None:
            st.subheader("Preview")
            st.dataframe(st.session_state["raw_df"].head(10), use_container_width=True)
            st.caption(f"{len(st.session_state['raw_df'])} rows, {len(st.session_state['raw_df'].columns)} columns")

    else:
        render_connect()


def render_connect():
    st.subheader("🔌 Connect a live data source")
    st.caption(
        "Connect a subscriber-roster source, a usage-events source, or both. If you only "
        "connect an events source, we'll derive a best-effort subscriber roster from the "
        "event history."
    )

    roster_tab, events_tab = st.tabs(["Subscriber roster", "Usage events"])
    with roster_tab:
        _render_stripe_form()
    with events_tab:
        provider = st.radio(
            "Events provider", ["Mixpanel", "Amplitude"], horizontal=True, key="events_provider_choice"
        )
        if provider == "Mixpanel":
            _render_mixpanel_form()
        else:
            _render_amplitude_form()

    st.divider()
    _render_connect_status_and_continue()


def _render_stripe_form():
    st.markdown("**Stripe** -- subscription status, signup/cancel dates, plan.")
    st.caption(
        "We recommend creating a **restricted, read-only** API key "
        "(Stripe Dashboard → Developers → API keys → Create restricted key, scoped to "
        "read-only access on Subscriptions) rather than a full secret key. "
        "Your key is used only for this request and is never stored, logged, or written to disk."
    )
    api_key = st.text_input("Stripe API key", type="password", key="stripe_api_key_input")

    if st.button("Fetch from Stripe", disabled=not api_key, key="fetch_stripe_btn"):
        with st.spinner("Fetching subscriptions from Stripe..."):
            try:
                df = fetch_stripe_subscribers(api_key)
            except IntegrationAuthError:
                st.error("Authentication failed -- double check your Stripe API key.")
                return
            except IntegrationRateLimitError:
                st.error("Stripe rate-limited this request. Wait a minute and try again.")
                return
            except IntegrationError as e:
                st.error(f"Could not fetch data from Stripe: {e}")
                return

        if df.empty:
            st.warning("No subscriptions were found for this account.")
            return

        if df.attrs.get("hit_page_cap"):
            st.warning(
                f"Fetched the first {len(df)} subscriptions -- there may be more that weren't "
                "retrieved. Results below may be incomplete."
            )

        st.session_state["connect_roster_df"] = df
        st.session_state["connect_roster_source"] = "Stripe"
        st.rerun()

    if st.session_state["connect_roster_df"] is not None:
        st.success(
            f"✅ {len(st.session_state['connect_roster_df'])} subscribers fetched from "
            f"{st.session_state['connect_roster_source']}."
        )

    st.caption(
        "Note: Stripe alone has no concept of product-usage recency, so the usage-trend "
        "signal in the churn-risk score isn't available unless you also connect a usage-events "
        "source (the Usage events tab above)."
    )


def _render_mixpanel_form():
    st.markdown("**Mixpanel** -- usage events (sharpens the churn-risk usage-trend signal).")
    st.caption(
        "Authenticated via a Mixpanel service account (Project Settings → Service Accounts). "
        "Your credentials are used only for this request and are never stored, logged, or "
        "written to disk."
    )
    col1, col2 = st.columns(2)
    with col1:
        username = st.text_input("Service account username", key="mixpanel_username_input")
        project_id = st.text_input("Project ID", key="mixpanel_project_id_input")
    with col2:
        secret = st.text_input("Service account secret", type="password", key="mixpanel_secret_input")

    default_start = date.today() - timedelta(days=90)
    date_range = st.date_input(
        "Date range", value=(default_start, date.today()), key="mixpanel_date_range_input"
    )

    can_fetch = bool(username and secret and project_id and len(date_range) == 2)
    if st.button("Fetch from Mixpanel", disabled=not can_fetch, key="fetch_mixpanel_btn"):
        start_date, end_date = date_range
        with st.spinner("Fetching events from Mixpanel..."):
            try:
                df = fetch_mixpanel_events(username, secret, project_id, start_date, end_date)
            except IntegrationAuthError:
                st.error("Authentication failed -- double check your Mixpanel credentials.")
                return
            except IntegrationRateLimitError:
                st.error("Mixpanel rate-limited this request. Wait a minute and try again.")
                return
            except IntegrationError as e:
                st.error(f"Could not fetch data from Mixpanel: {e}")
                return

        if df.empty:
            st.warning("No events were found for this date range.")
            return

        st.session_state["connect_events_df"] = df
        st.session_state["connect_events_source"] = "Mixpanel"
        st.rerun()

    if st.session_state["connect_events_df"] is not None:
        st.success(
            f"✅ {len(st.session_state['connect_events_df'])} events fetched from "
            f"{st.session_state['connect_events_source']}."
        )


def _render_amplitude_form():
    st.markdown("**Amplitude** -- usage events (sharpens the churn-risk usage-trend signal).")
    st.caption(
        "Authenticated via an Amplitude API key + secret key (Project Settings → General). "
        "Your credentials are used only for this request and are never stored, logged, or "
        "written to disk. Large date ranges can take a while to export."
    )
    col1, col2 = st.columns(2)
    with col1:
        api_key = st.text_input("API key", key="amplitude_api_key_input")
    with col2:
        secret_key = st.text_input("Secret key", type="password", key="amplitude_secret_key_input")

    default_start = date.today() - timedelta(days=90)
    date_range = st.date_input(
        "Date range", value=(default_start, date.today()), key="amplitude_date_range_input"
    )

    can_fetch = bool(api_key and secret_key and len(date_range) == 2)
    if st.button("Fetch from Amplitude", disabled=not can_fetch, key="fetch_amplitude_btn"):
        start_date, end_date_inclusive = date_range
        end_date = end_date_inclusive + timedelta(days=1)  # Amplitude's range end is exclusive.
        with st.spinner("Fetching events from Amplitude..."):
            try:
                df = fetch_amplitude_events(api_key, secret_key, start_date, end_date)
            except IntegrationAuthError:
                st.error("Authentication failed -- double check your Amplitude API key and secret key.")
                return
            except IntegrationRateLimitError:
                st.error("Amplitude rate-limited this request. Wait a minute and try again.")
                return
            except IntegrationError as e:
                st.error(f"Could not fetch data from Amplitude: {e}")
                return

        if df.empty:
            st.warning("No events were found for this date range.")
            return

        st.session_state["connect_events_df"] = df
        st.session_state["connect_events_source"] = "Amplitude"
        st.rerun()

    if st.session_state["connect_events_df"] is not None:
        st.success(
            f"✅ {len(st.session_state['connect_events_df'])} events fetched from "
            f"{st.session_state['connect_events_source']}."
        )


def _render_connect_status_and_continue():
    roster_df = st.session_state["connect_roster_df"]
    events_df = st.session_state["connect_events_df"]

    if roster_df is None and events_df is None:
        st.info("Connect at least one data source above to continue.")
        return

    if roster_df is None and events_df is not None:
        st.subheader("Which event means a subscriber canceled?")
        st.caption(
            "Raw event data has no built-in idea of cancellation, so pick the event in your "
            "own taxonomy that represents it (optional -- leave unset to treat everyone as active)."
        )
        no_cancel_option = "-- none / treat everyone as active --"
        distinct_events = [no_cancel_option] + sorted(events_df["event_type"].dropna().unique().tolist())
        choice = st.selectbox("Cancellation event", distinct_events, key="cancel_event_choice")
        st.session_state["cancel_event_name"] = None if choice == no_cancel_option else choice

    if roster_df is not None and events_df is not None:
        overlap = compute_identity_overlap(roster_df, events_df)
        st.session_state["identity_overlap"] = overlap
        if overlap < 0.05:
            st.warning(
                f"Only {overlap:.0%} of your roster's user IDs were found in the events data. "
                "Your roster and events sources likely use different identifiers for the same "
                "people (e.g. a Stripe customer ID vs. a Mixpanel distinct_id) -- usage-trend "
                "signals won't be meaningful until these line up."
            )

    if st.button("Continue to dashboard →", type="primary"):
        roster_source = st.session_state["connect_roster_source"]
        events_source = st.session_state["connect_events_source"]

        if roster_df is not None:
            final_roster = roster_df
        else:
            final_roster = fetch_subscribers_from_events(
                events_df, cancel_event_name=st.session_state.get("cancel_event_name")
            )

        source_label = "_".join(s for s in (roster_source, events_source) if s).lower()

        st.session_state["clean_df"] = final_roster
        st.session_state["events_df"] = events_df
        st.session_state["mapping_confirmed"] = True
        st.session_state["data_source"] = source_label
        st.rerun()


def render_mapping():
    st.header("2. Map your columns")
    raw_df = st.session_state["raw_df"]
    raw_columns = list(raw_df.columns)
    options = ["-- none --"] + raw_columns

    st.write("Tell us which of your columns correspond to each required field.")

    col_mapping = dict(st.session_state["column_mapping"])
    cols = st.columns(2)
    all_fields = list(REQUIRED_FIELDS.items()) + list(OPTIONAL_FIELDS.items())
    for i, (field, description) in enumerate(all_fields):
        label = f"{field}{'' if field in OPTIONAL_FIELDS else ' *'}"
        with cols[i % 2]:
            current = col_mapping.get(field)
            default_index = options.index(current) if current in options else 0
            selected = st.selectbox(label, options, index=default_index, help=description, key=f"map_{field}")
            col_mapping[field] = selected
    st.session_state["column_mapping"] = col_mapping

    status_col = col_mapping.get("subscription_status")
    status_mapping = dict(st.session_state["status_mapping"])
    if status_col and status_col != "-- none --":
        st.subheader("Map your status values")
        st.caption("Tell us what each of your status values means.")
        distinct_values = raw_df[status_col].astype(str).unique().tolist()
        for val in distinct_values:
            lower_val = val.lower()
            if "active" in lower_val:
                guess = "active"
            elif "cancel" in lower_val or "churn" in lower_val:
                guess = "canceled"
            elif "pause" in lower_val:
                guess = "paused"
            else:
                guess = "active"
            default = status_mapping.get(val, guess)
            default_idx = CANONICAL_STATUSES.index(default) if default in CANONICAL_STATUSES else 0
            status_mapping[val] = st.selectbox(
                f"'{val}' means:", CANONICAL_STATUSES, index=default_idx, key=f"status_{val}"
            )
    st.session_state["status_mapping"] = status_mapping

    errors = validate_column_mapping(raw_df, col_mapping)
    if errors:
        for e in errors:
            st.error(e)

    if st.button("Continue to dashboard →", disabled=bool(errors), type="primary"):
        st.session_state["clean_df"] = apply_mapping(raw_df, col_mapping, status_mapping)
        st.session_state["mapping_confirmed"] = True
        st.rerun()


_SOURCE_LABELS = {
    "demo": "demo dataset",
    "csv": "uploaded CSV",
    "stripe": "Stripe",
    "mixpanel": "Mixpanel (roster derived from events)",
    "amplitude": "Amplitude (roster derived from events)",
    "stripe_mixpanel": "Stripe + Mixpanel",
    "stripe_amplitude": "Stripe + Amplitude",
}


def render_dashboard():
    st.header("3. Dashboard")
    source_label = _SOURCE_LABELS.get(st.session_state["data_source"])
    if source_label:
        st.caption(f"Data source: {source_label}")

    overlap = st.session_state.get("identity_overlap")
    if overlap is not None and overlap < 0.05:
        st.warning(
            f"Only {overlap:.0%} of your roster's user IDs matched your events data -- "
            "usage-trend risk signals may not be meaningful. Check that both sources use the "
            "same subscriber identifier."
        )

    clean_df = st.session_state["clean_df"]
    events_df = st.session_state["events_df"]

    retention_long = _cached_cohort_retention(clean_df)
    scored = _cached_risk_scores(clean_df, events_df)

    tier_counts = scored["risk_tier"].value_counts()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total subscribers", len(clean_df))
    m2.metric("🟢 Low risk", int(tier_counts.get("Low", 0)))
    m3.metric("🟡 Medium risk", int(tier_counts.get("Medium", 0)))
    m4.metric("🔴 High risk", int(tier_counts.get("High", 0)))

    st.subheader("Retention")
    tab1, tab2 = st.tabs(["Cohort heatmap", "Blended retention curve"])
    with tab1:
        heatmap_df = pivot_retention_heatmap(retention_long)
        fig = px.imshow(
            heatmap_df,
            labels=dict(x="Months since signup", y="Signup cohort", color="% retained"),
            color_continuous_scale="Greens",
            aspect="auto",
            text_auto=".0%",
        )
        st.plotly_chart(fig, use_container_width=True)
    with tab2:
        curve = blended_retention_curve(retention_long)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=curve["period_number"], y=curve["pct_retained"], mode="lines+markers"))
        fig.update_layout(
            xaxis_title="Months since signup",
            yaxis_title="% retained",
            yaxis_tickformat=".0%",
        )
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Churn risk distribution")
    fig = px.histogram(
        scored, x="risk_score", nbins=20, color="risk_tier",
        color_discrete_map={"Low": "#2E8B74", "Medium": "#E8A33D", "High": "#C94C4C"},
    )
    st.plotly_chart(fig, use_container_width=True)

    st.subheader("At-risk subscribers")
    min_tier = st.radio("Show:", ["Medium & High", "High only"], horizontal=True)
    at_risk = flag_at_risk_users(scored, min_tier="Medium" if min_tier == "Medium & High" else "High")
    st.dataframe(at_risk, use_container_width=True, hide_index=True)
    st.download_button(
        "⬇️ Download at-risk list as CSV",
        at_risk.to_csv(index=False),
        file_name="at_risk_subscribers.csv",
        mime="text/csv",
    )


render_sidebar()

if st.session_state["mapping_confirmed"]:
    render_dashboard()
elif st.session_state["raw_df"] is not None:
    render_mapping()
else:
    render_upload()
