# 📉 Churn & Retention Analyzer

A lightweight, explainable churn-risk and retention tool built for **DTC health & wellness subscription businesses** (telehealth, fitness/wellness apps, and similar). Upload a CSV export of your subscribers, and in minutes get:

- **Cohort retention curves** — a heatmap and blended curve showing what % of each signup cohort is still active, month by month.
- **A churn-risk score per subscriber** — built from recency of activity, usage trend, and subscriber tenure.
- **A ranked at-risk list with suggested reactivation actions** — exportable as CSV, ready to hand to a growth/CS team.

No data pipeline, no API integration, and no data science team required to get value from it.

## Try it

Click **"Use demo dataset"** on first load to see it working instantly against a synthetic DTC wellness-app dataset (1,200 subscribers, 15 months of history) — no upload needed.

🔗 **Live demo:** _(add your Streamlit Community Cloud URL here after deploying)_

## Running locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## How it works

### 1. Upload & map your columns
Every business's export names things differently, so after uploading you map your own columns (and status values, e.g. `cancelled` vs `churned` vs `is_active=0`) to the tool's canonical fields: `user_id`, `signup_date`, `last_activity_date`, `subscription_status`, plus optional `cancel_date`, `plan_type`, `acquisition_channel`.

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
At this stage, **explainability matters more than marginal accuracy**: a growth or CS team needs to trust and act on a flag, and "this user hasn't logged in for 52 days" is immediately actionable in a way a black-box probability isn't. Every flagged subscriber shows which signal triggered the flag, and the suggested action is tied directly to that signal. A learned model (and live API integrations beyond CSV upload) is the natural next step once there's real customer usage data to validate against.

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
├── data/
│   ├── generate_synthetic_data.py  # regenerate the demo dataset
│   ├── demo_subscribers.csv
│   └── demo_events.csv
└── tests/                      # pytest unit tests for the analytics engine
```

Run the test suite with:

```bash
pytest tests/
```

## Deploying

1. Push this repo to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io), connect the repo, and point it at `app.py`.
3. The demo CSVs in `data/` are committed to the repo (not gitignored) so the "Use demo dataset" button works for any visitor — Streamlit Community Cloud has no persistent storage between sessions.
