# QuantAstral Dashboard API

Django REST backend for the QuantAstral Dashboard — account & logic-wise trade reports (Closed Trades / Avg Holding Period / Period PnL) across Zerodha and Dhan brokers, served from an AWS S3 data lake.

This is the **API only**. The frontend (`frontend`) is a separate repo, deployed independently on its own server/domain, and talks to this API cross-origin over HTTPS + JWT.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Project Structure](#project-structure)
3. [How It Works — End to End](#how-it-works--end-to-end)
4. [Configuration](#configuration)
5. [Starting the Backend](#starting-the-backend)
6. [First-Time Setup](#first-time-setup)
7. [Adding a New Feature / Data View](#adding-a-new-feature--data-view)
8. [Security](#security)
10. [API Reference](#api-reference)

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────┐
│         Frontend (separate repo: frontend)             │
│         calls this API cross-origin, HTTPS + Bearer JWT       │
└───────────────────┬──────────────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────────────┐
│              Django REST Framework Backend (this repo)        │
│                                                              │
│  config/settings.py     ← reads from .env                    │
│  accounts/               ← User, TradingAccount, permissions │
│  data/views.py           ← feature + account-wise PnL views  │
│  data/admin_api/         ← Account Holders / Logics CRUD     │
│  data/trade_reports/     ← Closed Trades / Holding Period /  │
│                             Period PnL                        │
│  features/registry.py    ← feature definitions                │
│  services/s3_service.py  ← all S3 I/O                         │
└───────────────────┬──────────────────────────────────────────┘
                    │ boto3 / IAM role
                    ▼
┌──────────────────────────────────────────────────────────────┐
│                      AWS S3 Data Lake                        │
│           Reports CSVs        │        Raw data CSVs         │
└──────────────────────────────────────────────────────────────┘
```

**No Redis. No Docker required for local development.** Just a Django dev server. **MongoDB is the only database** (users, passwords, permissions, sessions, admin, account holders, logics) via the official `django-mongodb-backend`; S3 holds the trade data. Set `MONGO_URI` in `.env`.

---

## Project Structure

```
api/
│
├── .env                    ← backend secrets (gitignored — you create this)
├── .env.example            ← template — copy to .env and fill in values
├── requirements.txt        ← Python dependencies
├── manage.py
│
├── config/
│   ├── settings.py         ← Django settings (reads from .env via decouple)
│   └── urls.py             ← root URL router
│
├── accounts/               ← Django app: users, accounts, permissions
│   ├── models.py           ← TradingAccount, UserAccountAccess, FeaturePermission
│   ├── views.py            ← /api/auth/me/, /api/auth/change-password/
│   ├── permissions.py      ← HasFeatureAccess, HasAccountPnlAccess
│   └── admin.py            ← Django admin customisations
│
├── data/                   ← Django app: all data API endpoints
│   ├── views.py            ← generic feature + account-wise PnL views
│   ├── urls.py              ← URL patterns for /api/data/...
│   ├── admin_api/           ← admin-only views (Account Holders / Logics CRUD)
│   │   ├── views.py
│   │   └── urls.py         ← /api/data/admin/...
│   └── trade_reports/       ← Closed Trades / Avg Holding Period / Period PnL
│       ├── closed_trades.py
│       ├── holding_period.py
│       ├── period_pnl.py
│       ├── options.py       ← shared account/logic dropdown options
│       └── urls.py         ← /api/data/trade-reports/...
│
├── features/
│   ├── registry.py         ← FEATURE_REGISTRY: add new features here
│   └── processors.py       ← data transform functions
│
├── services/
│   └── s3_service.py       ← all AWS S3 I/O (fetch, list)
│
├── nginx.conf              ← API-only reverse proxy (no frontend static block)
```

---

## How It Works — End to End

### 1. Login

1. Frontend submits username + password → `POST /api/auth/login/` (SimpleJWT).
2. Backend returns an `access` token (1 hour) and `refresh` token (7 days).

### 2. Session Bootstrap

`GET /api/auth/me/` → returns user info, **permitted accounts**, and **enabled feature keys**, which the frontend uses to build its sidebar and account selector. No account or feature outside the user's permission set is ever returned.

### 3. Data Fetch Flow

```
Frontend request (Bearer token)
  → Django view checks IsAuthenticated + HasFeatureAccess
    → HasFeatureAccess checks:
        - feature exists in FEATURE_REGISTRY
        - user has FeaturePermission for this feature
        - user has UserAccountAccess for every requested account
      → s3_service.py builds the S3 key from feature config + broker + account + date
        → boto3 fetches the CSV from S3
          → DataFrame is processed, JSON-serialised, returned
```

### 4. Broker Auto-Detection

The broker is inferred from the account ID prefix automatically:

| Prefix | Broker   |
|--------|----------|
| `11…`  | Dhan     |
| Other  | Zerodha  |

This controls which S3 file pattern is used (e.g., `dhan_11000001_dailyreport_sw_20260130.csv`).

### 5. Feature Registry

All data views are driven by `features/registry.py`. Each entry defines:

| Key                    | Purpose                                          |
|------------------------|--------------------------------------------------|
| `label`                | Name shown in the sidebar                        |
| `s3_source`            | `"reports"` or `"raw"` — selects the S3 prefix  |
| `file_pattern`         | Python format string `{broker}_{account}_{date}` |
| `processor`            | Transform to apply after fetching (`"passthrough"` = no transform) |
| `supports_aggregation` | Whether data can be summed across accounts       |
| `aggregation_columns`  | Which columns to aggregate                       |

To add a new data view, **only edit this file**. No URL changes required.

---

## Configuration

Copy `.env.example` to `.env` and fill in your values. This is the **single file to change** when deploying.

```ini
# Django
DJANGO_SECRET_KEY=your-secret-key-here
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=*

# CORS — the frontend is a separate app/domain now, so this matters even
# in a single-server setup. Dev: allow-all is fine. Prod: allowlist only.
CORS_ALLOW_ALL=True
CORS_ALLOWED_ORIGINS=https://your-frontend-domain

# S3
S3_BUCKET=
S3_REGION=ap-south-1
S3_REPORTS_PREFIX=
S3_RAW_PREFIX=
```

`settings.py` uses **python-decouple** to read these — if a key is missing it falls back to the hardcoded default in `settings.py`.

---

## Starting the Backend

### Prerequisites

- Python 3.11+
- AWS credentials available (instance role in production, `~/.aws/credentials` locally)
- `.env` file created from `.env.example`

### Steps

```bash
# 1. Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run database migrations (creates the collections in MongoDB — needs MONGO_URI)
python manage.py migrate

# 4. Create a superuser (first time only)
python manage.py createsuperuser

# 5. Start the dev server
python manage.py runserver
```

API will be available at `http://localhost:8000`. Django admin panel: `http://localhost:8000/admin/`.

Point the frontend (`frontend` repo)'s `API_BASE_URL` at `http://localhost:8000/api` for local end-to-end testing.

> **AWS Access** — locally, boto3 will use credentials from `~/.aws/credentials` or environment variables `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`. On EC2, attach an IAM role — no credentials needed in the code.

---

## First-Time Setup

After `python manage.py createsuperuser` and starting the server:

### 1. Log in to Django Admin

Go to `http://localhost:8000/admin/` and sign in with your superuser.

### 2. Add Trading Accounts

Under **Accounts → Trading accounts**, add accounts:
- `account_id`: e.g. `LI7971` (Zerodha) or `1100012345` (Dhan)
- `label`: human-readable name (optional)
- `is_active`: checked

Broker is auto-detected from the ID prefix.

### 3. Grant Users Account Access

Under **Accounts → User ↔ Account Access**, link each user to the accounts they should see.

### 4. Grant Users Feature Permissions

Under **Accounts → Feature Permissions**, add entries for each user:
- `feature_key`: must match a key in `features/registry.py` — use `pnl_account_wise` to grant the Trade Reports section (Closed Trades / Avg Holding Period / Period PnL)
- `is_enabled`: checked

**Superusers bypass all permission checks automatically.**

### 5. (Optional) Create Permission Policies

Permission Policies let you define a named set of features + accounts and apply them to users in bulk, instead of configuring each user manually (similar to AWS IAM policies).

---

## Adding a New Feature / Data View

1. **Add an entry to `features/registry.py`**:

```python
"my_new_report": {
    "label": "My New Report",
    "s3_source": "reports",   # or "raw"
    "file_pattern": "{broker}_{account}_my_report_{date}.csv",
    "processor": "passthrough",
    "supports_aggregation": False,
    "aggregation_columns": [],
    "description": "What this report contains",
},
```

2. **Grant the permission** via Django admin → Feature Permissions → add `my_new_report` for the relevant user.

3. Done. No URL changes. No view changes. The generic `FeatureDataView` handles it automatically.

If you need custom data transformation, add a function to `features/processors.py` and reference its name in the `"processor"` key.

---

## Security

### Authentication

- **JWT tokens** (via `djangorestframework-simplejwt`).
- Access token lifetime: **1 hour**.
- Refresh token lifetime: **7 days**.
- All API endpoints require `Authorization: Bearer <token>` except `/api/auth/login/`.

### Authorisation (Two-Layer Model)

Every data request goes through **two permission checks**:

| Check | Class | What it verifies |
|---|---|---|
| Feature access | `HasFeatureAccess` | User has `FeaturePermission` for this feature key |
| Account access | `HasFeatureAccess` | User has `UserAccountAccess` for **every** requested account |

Trade Reports (`data/trade_reports/`) and the single-day PnL view use `HasAccountPnlAccess` (feature check only, no account param). Account Holders / Logics CRUD (`data/admin_api/`) use `IsAdminUser`.

**Superusers bypass all permission checks.**

### What Users Can Never Do

- Access a feature not listed in their `FeaturePermission` rows.
- Query data for accounts they don't have `UserAccountAccess` for.
- See another user's permissions or tokens.
- Reach `data/admin_api/` endpoints without `IsAdminUser`.

### Password Policy

- Minimum 8 characters (enforced on both frontend and backend).
- Password change via Settings modal requires the current password to be correct.
- Password change immediately invalidates the old JWT (user is logged out).

### CORS

Frontend and API are separate apps on separate domains/servers now — cross-origin requests are the normal case, not an edge case. Controlled by `.env`:

```ini
# Development (allow everything — fine for internal/localhost)
CORS_ALLOW_ALL=True

# Production (restrict to the frontend's exact origin, no wildcards)
CORS_ALLOW_ALL=False
CORS_ALLOWED_ORIGINS=https://app.example.com
```

The frontend sends its JWT as an `Authorization: Bearer` header (not cookies), so `CORS_ALLOW_CREDENTIALS` isn't needed.

### Secret Key

- `DJANGO_SECRET_KEY` must be a long, random string in production.
- Generate one: `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`
- **Never commit the `.env` file** — it is in `.gitignore`.

### AWS / S3 Access

- In production (EC2), attach an **IAM role** to the instance — no credentials in code or `.env`.
- The role needs only `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucket` on the specific bucket.
- Locally, use `~/.aws/credentials` with a least-privilege IAM user.
- S3 bucket should be **private** (no public access).

### Production Hardening Checklist

- [ ] `DJANGO_DEBUG=False`
- [ ] `DJANGO_SECRET_KEY` is a strong random value
- [ ] `DJANGO_ALLOWED_HOSTS` lists only your actual domain(s)
- [ ] `CORS_ALLOW_ALL=False` with explicit `CORS_ALLOWED_ORIGINS` naming the frontend's real domain
- [ ] Served via gunicorn behind nginx (not `runserver`), over HTTPS
- [ ] S3 bucket has no public access policy
- [ ] EC2 instance uses an IAM role (no hardcoded AWS keys)
- [ ] Django admin only accessible from a trusted IP range

---

## API Reference

All endpoints require `Authorization: Bearer <access_token>` unless noted.

### Auth

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/auth/login/` | Get JWT tokens. Body: `{username, password}` |
| `POST` | `/api/auth/refresh/` | Refresh access token. Body: `{refresh}` |
| `GET`  | `/api/auth/me/` | Current user profile, accounts, features |
| `POST` | `/api/auth/change-password/` | Change password. Body: `{old_password, new_password, confirm_password}` |

### Data

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/data/features/` | List all features in the registry |
| `GET` | `/api/data/{feature_key}/?accounts=A,B&date=YYYYMMDD` | Fetch data for a feature |
| `GET` | `/api/data/{feature_key}/?...&aggregate=true` | Aggregate data across accounts |
| `GET` | `/api/data/{feature_key}/?...&strategy=logic1` | Filter by strategy column |

### Trade Reports (`data/trade_reports/`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/data/trade-reports/options/` | Account/logic dropdown data for all three reports below |
| `GET` | `/api/data/trade-reports/closed-trades/{account_id}/{logic_id}/{from_date}/{to_date}/` | Closed Trades report |
| `GET` | `/api/data/trade-reports/holding-period/{account_id}/{logic_id}/{from_date}/{to_date}/` | Avg Holding Period report |
| `GET` | `/api/data/trade-reports/period-pnl/{account_id}/{logic_id}/{from_date}/{to_date}/` | Period PnL report |

### Admin (`data/admin_api/` — `IsAdminUser` only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET/POST` | `/api/data/admin/account-holders/` | List/create Account Holders |
| `PUT/DELETE` | `/api/data/admin/account-holders/{holder_id}/` | Update/delete an Account Holder |
| `GET/POST` | `/api/data/admin/logics/` | List/create Logics |
| `PUT/DELETE` | `/api/data/admin/logics/{doc_id}/` | Update/delete a Logic |

---

*Split from the combined `dashboard` repo into `api` (this repo) + `frontend` (a sibling repo).*
