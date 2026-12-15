# 📉 Churn & Retention Analyzer

A lightweight, explainable churn-risk and retention tool built for **DTC health & wellness subscription businesses** (telehealth, fitness/wellness apps, and similar). Sign in, upload a CSV export, or connect Stripe/Mixpanel/Amplitude directly, and in minutes get:

- **Cohort retention curves** — a heatmap and blended curve showing what % of each signup cohort is still active, month by month.
- **A churn-risk score per subscriber** — built from recency of activity, usage trend, and subscriber tenure.
- **A ranked at-risk list with suggested reactivation actions** — exportable as CSV, ready to hand to a growth/CS team.

No data pipeline, no data science team, and — if you connect a live source — no manual CSV export required to get value from it. The tool is multi-tenant: every visitor signs in to their own account, free to use for the demo dataset and CSV upload, with live-source connections as a paid Pro upgrade. See [Accounts & billing](#accounts--billing) below.

## Try it

Click **"Load demo dataset"** on first load to see it working instantly against a synthetic DTC wellness-app dataset (1,200 subscribers, 15 months of history) — no upload needed.

🔗 **Live demo:** [churn-retention-toolkit.streamlit.app](https://churn-retention-toolkit.streamlit.app)

## Running locally

```bash
pip install -r requirements.txt
```

Sign-in is required to use the app at all (see [Accounts & billing](#accounts--billing)), so running it locally first needs secrets configured:

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
# fill in real values -- see Accounts & billing below for where each comes from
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

## Accounts & billing

The app is multi-tenant: visitors sign in with their own account (Google, via Streamlit's native OIDC auth), and the tool has two tiers:

| Tier | Includes |
|---|---|
| **Free** | Demo dataset + CSV upload, full analytics (cohort retention, churn-risk scoring, at-risk export). No credit card. |
| **Pro** | Everything in Free, plus **connecting live sources** (Stripe/Mixpanel/Amplitude) instead of a manual CSV export. Monthly subscription via Stripe Checkout. |

A signed-in Free user sees "Connect a live source" as locked on the first screen, with an "Upgrade to Pro" button in the sidebar that opens a hosted Stripe Checkout page. After checkout, an existing Pro subscriber can open "Manage billing" (also in the sidebar) to update payment details or cancel, on Stripe's own hosted Billing Portal — this tool never touches card details directly.

**This introduces a second, separate use of Stripe.** The Stripe *connector* under "Connect a live source" uses a key a *visitor* types in, to read *their own* subscriber data. Billing (`billing/stripe_billing.py`) uses *our own* platform Stripe account to charge the *visitor* for Pro. These are unrelated and never share a key or module.

**No webhook receiver.** Streamlit Community Cloud can't host a second, stable HTTP route for Stripe to call, so subscription status is instead synced by polling Stripe's API: right after a successful Checkout, and opportunistically if the last sync is more than ~15 minutes stale. Status can lag by a few minutes rather than updating instantly.

### Setup (one-time, by whoever runs this app)
Three external services need accounts/config of their own — see `.streamlit/secrets.toml.example` for the exact shape:

1. **Google OAuth client** (for sign-in): [Google Cloud Console](https://console.cloud.google.com/) → create an OAuth 2.0 Client ID → authorized redirect URI is your app's URL + `/oauth2callback` (e.g. `https://churn-retention-toolkit.streamlit.app/oauth2callback`, or `http://localhost:8501/oauth2callback` for local dev).
2. **Supabase project** (stores accounts + subscription status — Streamlit Community Cloud's filesystem is wiped on every redeploy, so this can't be a local file): create a project, then run in its SQL editor:
   ```sql
   create table users (
     id uuid primary key default gen_random_uuid(),
     sub text unique not null,
     email text,
     stripe_customer_id text,
     plan text not null default 'free',
     subscription_status text not null default 'none',
     last_synced_at timestamptz,
     created_at timestamptz not null default now()
   );

   -- The app connects with the anon/publishable key, so it needs explicit
   -- grants, and this table's data is only ever touched by our own
   -- server-side app code (the key never reaches a browser), so it's safe
   -- to turn off row-level security rather than write policies for it:
   grant select, insert, update on public.users to anon;
   alter table public.users disable row level security;
   ```
3. **Your own Stripe "Pro" product**: in your Stripe dashboard (test mode first), create a Product with a recurring monthly Price; note its Price ID (starts with `price_`, not the Product ID which starts with `prod_`) and your platform secret key.

Add all of the above to `.streamlit/secrets.toml` locally, or the Streamlit Community Cloud app's **Secrets** settings in production. In production, `redirect_uri` and `base_url` must point at the deployed URL (not `localhost`), and that same URL + `/oauth2callback` must also be added as an authorized redirect URI on the Google OAuth client.

4. **Terms of Service and Privacy Policy**: [TERMS.md](TERMS.md) and [PRIVACY.md](PRIVACY.md) are drafted and linked from the app's sidebar, but have `[bracketed]` placeholders (business name, contact email, governing law/jurisdiction) to fill in before accepting real payments — Stripe requires live-mode merchants to link both.

**Known dependency pin:** `Authlib` must stay at `1.3.2` (pinned in `requirements.txt`) — newer Authlib versions break Streamlit's native-auth login redirect with an opaque `'NoneType' object does not support item assignment` error, confirmed locally.

## Connecting live data sources

A **Pro-tier feature** (see above). Instead of a CSV export, you can connect a **subscriber-roster source**, a **usage-events source**, or both, from the "Connect a live source" option on the first screen:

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
├── billing/                   # our own platform billing (also no UI dependencies)
│   ├── db.py                    # Supabase-backed account + subscription record
│   └── stripe_billing.py        # our own Stripe account: checkout, billing portal, status sync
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
4. Complete the [Accounts & billing setup](#accounts--billing) above (Google OAuth client, Supabase project + table, Stripe product), then paste the filled-in secrets into the app's **Secrets** settings in the Streamlit Community Cloud dashboard. The app won't start without these — it shows a clear setup message instead of a crash if any are missing.
5. Update `redirect_uri` (under `[auth]`) and `base_url` (under `[app]`) in those secrets to the app's real deployed URL once you know it.
