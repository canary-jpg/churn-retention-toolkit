"""Churn & Retention Analyzer -- Streamlit entrypoint.

Linear flow: Upload -> Column Mapping -> Dashboard.
"""

import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from churn_analytics.at_risk import flag_at_risk_users
from churn_analytics.cohorts import blended_retention_curve, compute_cohort_retention, pivot_retention_heatmap
from churn_analytics.mapping import apply_mapping, guess_column_mapping, validate_column_mapping
from churn_analytics.risk_scoring import compute_risk_score
from churn_analytics.schema import OPTIONAL_FIELDS, REQUIRED_FIELDS, CANONICAL_STATUSES

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

st.set_page_config(page_title="Churn & Retention Analyzer", layout="wide", page_icon="📉")

for key, default in [
    ("raw_df", None),
    ("events_df", None),
    ("clean_df", None),
    ("column_mapping", {}),
    ("status_mapping", {}),
    ("mapping_confirmed", False),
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
    st.sidebar.title("📉 Churn & Retention Analyzer")
    st.sidebar.caption(
        "Built for DTC health & wellness subscription businesses -- "
        "upload a CSV export, get cohort retention and a ranked at-risk list in minutes."
    )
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
        st.rerun()


def render_upload():
    st.header("1. Upload your data")
    st.write(
        "Upload a CSV of your subscribers (one row per user, with signup date, last-activity date, "
        "and subscription status). Optionally upload a usage-events CSV too -- it sharpens the "
        "churn-risk score by detecting usage trends, not just inactivity."
    )

    col1, col2 = st.columns(2)
    with col1:
        if st.button("✨ Use demo dataset (DTC wellness app)", type="primary"):
            st.session_state["raw_df"] = pd.read_csv(os.path.join(DATA_DIR, "demo_subscribers.csv"))
            st.session_state["events_df"] = pd.read_csv(os.path.join(DATA_DIR, "demo_events.csv"))
            st.session_state["column_mapping"] = guess_column_mapping(list(st.session_state["raw_df"].columns))
            st.rerun()

    with col2:
        uploaded = st.file_uploader("Subscriber CSV", type=["csv"])
        if uploaded is not None:
            st.session_state["raw_df"] = pd.read_csv(uploaded)
            st.session_state["column_mapping"] = guess_column_mapping(list(st.session_state["raw_df"].columns))
            st.rerun()

    events_uploaded = st.file_uploader("Usage events CSV (optional)", type=["csv"], key="events_uploader")
    if events_uploaded is not None:
        st.session_state["events_df"] = pd.read_csv(events_uploaded)

    if st.session_state["raw_df"] is not None:
        st.subheader("Preview")
        st.dataframe(st.session_state["raw_df"].head(10), use_container_width=True)
        st.caption(f"{len(st.session_state['raw_df'])} rows, {len(st.session_state['raw_df'].columns)} columns")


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


def render_dashboard():
    st.header("3. Dashboard")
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

if st.session_state["raw_df"] is None:
    render_upload()
elif not st.session_state["mapping_confirmed"]:
    render_mapping()
else:
    render_dashboard()
