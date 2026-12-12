# 📉 Churn & Retention Analyzer

A lightweight, explainable churn-risk and retention tool built for **DTC health & wellness subscription businesses** (telehealth, fitness/wellness apps, and similar). Upload a CSV export, or connect Stripe/Mixpanel/Amplitude directly, and in minutes get:

- **Cohort retention curves** — a heatmap and blended curve showing what % of each signup cohort is still active, month by month.
- **A churn-risk score per subscriber** — built from recency of activity, usage trend, and subscriber tenure.
- **A ranked at-risk list with suggested reactivation actions** — exportable as CSV, ready to hand to a growth/CS team.

No data pipeline, no data science team, and — if you connect a live source — no manual CSV export required to get value from it.

## Try it

Click **"Load demo dataset"** on first load to see it working instantly against a synthetic DTC wellness-app dataset (1,200 subscribers, 15 months of history) — no upload needed.

🔗 **Live demo:** [churn-retention-toolkit.streamlit.app](https://churn-retention-toolkit.streamlit.app)

## Running locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## How it works

### 1. Connect your data
Three ways in, from the first screen:

- **Demo dataset** — a synthetic dataset, to try the tool with no setup.
- **Upload CSV** — a subscriber CSV (and optionally a usage-events CSV), mapped to the tool's canonical fields.
- **Connect a live source** — pull a subscriber roster and/or usage events directly from an API. See [Connecting live data sources](#connecting-live-data-sources) below.

Every business's CSV export names things differently, so after uploading you map your own columns (and status values, e.g. `cancelled` vs `churned` vs `is_active=0`) to the tool's canonical fields: `user_id`, `signup_date`, `last_activity_date`, `subscription_status`, plus optional `cancel_date`, `plan_type`, `acquisition_channel`. A live-source connection skips this step — each integration maps its provider's fields to the same canonical schema directly.

### 2. Cohort retention
Subscribers are grouped by signup month. For each cohort, we compute what percentage are still active N months later — a user counts as active through the month of their `cancel_date` (if canceled) or through the most recent data in the file (if still active).

### 3. Churn risk score (v1: explainable heuristic, not ML)
Each **active** subscriber gets a 0–100 risk score from three signals:

| Signal | What it measures | Weight (with usage events) |
|---|---|---|
| Recency | Days since last activity, capped at 30 | 50% |
| Usage trend | Recent 30-day activity vs. the prior 30 days | 40% |
| New-subscriber tenure | Small flat bump for subscribers under 30 days old | 10% |

(If no usage-events file is supplied, the usage-trend signal is dropped and weights are renormalized to 70% recency / 30% tenure.)

Scores ≥66 are **High** risk, 33–65 are **Medium**, below 33 are **Low**. Already-canceled subscribers are excluded — the score is for taking action on subscribers you can still retain.

### Why a heuristic instead of a machine-learning model?
At this stage, **explainability matters more than marginal accuracy**: a growth or CS team needs to trust and act on a flag, and "this user hasn't logged in for 52 days" is immediately actionable in a way a black-box probability isn't. Every flagged subscriber shows which signal triggered the flag, and the suggested action is tied directly to that signal. A learned model is the natural next step once there's real customer usage data to validate against.

## Connecting live data sources

Instead of a CSV export, you can connect a **subscriber-roster source**, a **usage-events source**, or both, from the "Connect a live source" option on the first screen:

| Source | Provides | Notes |
|---|---|---|
| **Stripe** | Subscriber roster (status, signup/cancel dates, plan) | Subscriptions API, cursor-paginated. Use a **restricted, read-only** API key, not a full secret key. |
| **Mixpanel** | Usage events | Raw Data Export API, via a service account (username + secret). |
| **Amplitude** | Usage events | Export API — returns a zip of gzip-compressed event files, unpacked automatically. |

Connect a roster source and an events source together, or an events source alone — if you only connect events, a best-effort subscriber roster is derived from each user's first/last event, and you pick which event in your own taxonomy means "canceled" (e.g. `subscription_canceled`), since raw event data has no built-in idea of cancellation.

**Identity resolution across sources is not solved automatically.** If you connect both a roster and an events source, they must already use the same `user_id` for the same person (for example, your Mixpanel/Amplitude identifier set to the Stripe customer ID) — the tool doesn't attempt to reconcile two different identifiers for the same subscriber. A warning appears on the connect screen and the dashboard if most roster user IDs aren't found in the events data, which usually means the two sources aren't using a shared identifier yet.

**Credentials are session-only.** API keys and secrets are held only in that browser session's memory for the duration of the request — never written to disk, logged, or persisted across sessions. Clicking "Reset / start over" clears them immediately. This matters because the live demo is public: one visitor's credentials are never stored anywhere another visitor (or a future session) could read them.

## Project structure

```
churn-retention-toolkit/
├── app.py                    # Streamlit UI
├── churn_analytics/          # pure-Python analytics engine (no UI dependencies)
│   ├── schema.py              # canonical field definitions
│   ├── mapping.py              # column/value mapping + validation
│   ├── cohorts.py               # cohort retention calculation
│   ├── risk_scoring.py          # churn risk heuristic
│   └── at_risk.py                # at-risk flagging + suggested actions
├── integrations/              # live-source connectors (also no UI dependencies)
│   ├── base.py                 # shared errors, retry helper, events-only roster fallback
│   ├── stripe_source.py          # Stripe subscriber roster
│   ├── mixpanel_source.py        # Mixpanel usage events
│   └── amplitude_source.py       # Amplitude usage events
├── data/
│   ├── generate_synthetic_data.py  # regenerate the demo dataset
│   ├── demo_subscribers.csv
│   └── demo_events.csv
└── tests/                      # pytest unit tests (analytics engine + integrations, HTTP mocked)
```

Run the test suite with:

```bash
pytest tests/
```

## Deploying

1. Push this repo to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io), connect the repo, and point it at `app.py`.
3. The demo CSVs in `data/` are committed to the repo (not gitignored) so the "Load demo dataset" button works for any visitor — Streamlit Community Cloud has no persistent storage between sessions.
