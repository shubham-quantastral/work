# QuantAstral Dashboard — Angular Frontend

Angular 18 rewrite of the dashboard that used to live in `../frontend`
(plain HTML/CSS/vanilla JS). That original app is untouched — this is a
new, separate app in its own folder, talking to the same Django/DRF
backend (`../api`) over the same REST endpoints.

## Requirements

- Node **v18.19.1** (also runs on `^20.11.1` / `^22.0.0` — see `engines`
  in `package.json`). If you use `nvm`:

  ```bash
  nvm install 18.19.1
  nvm use 18.19.1
  ```
- npm 10+

## Getting started

```bash
npm install
npm start          # ng serve — http://localhost:4200
```

By default the app talks to `http://localhost:8000/api` (a local Django
dev server). To point it elsewhere without rebuilding, edit
`public/app-config.json`:

```json
{
  "apiBaseUrl": "http://localhost:8000/api"
}
```

This file is fetched once at startup (see `core/config/`) — it's the
Angular equivalent of the old `frontend/js/config.js`, and in the Docker
image it's regenerated at container start from `FRONTEND_API_BASE_URL`
(see `nginx-entrypoint.sh`), same idea as before.

## Project structure

Everything is split by feature/module, each with its own folder and (for
routed pages) its own route — nothing routes through a single monolithic
controller the way the old `js/app.js` did.

```
src/app/
  core/                     # cross-cutting, no UI
    config/                 # runtime app-config.json loader
    models/                 # shared TS interfaces (API shapes)
    services/               # ApiService, AuthService, ToastService
    interceptors/           # JWT header + 401 handling
    guards/                 # authGuard, adminGuard

  shared/                   # reusable UI with no feature ownership
    components/
      toast-container/
      settings-modal/       # change-password modal
      data-grid/            # dynamic table: filters, group-by, sort,
                             # column visibility, CSV export, ApexCharts
                             # plot modal + full-screen chart overlay
    pipes/humanize.pipe.ts

  layout/
    dashboard-layout/        # sidebar + <router-outlet> shell

  features/
    auth/login/               # /login
    account-holders/          # /account-holders   (admin only)
    logics/                   # /logics            (admin only)
    trade-reports/
      trade-report-controls/  # shared account/logic/date-range toolbar
      trade-report-page/      # shared page shell (controls + grid + banner slot)
      closed-trades/          # /trade-reports/closed-trades
      holding-period/         # /trade-reports/holding-period
      period-pnl/             # /trade-reports/period-pnl
      allocation-by-logic/    # /trade-reports/allocation-by-logic
      allocation-by-account/  # /trade-reports/allocation-by-account
```

## Routes

| Route | Notes |
|---|---|
| `/login` | public |
| `/trade-reports/closed-trades` | account + logic + date range |
| `/trade-reports/holding-period` | + avg holding period stats banner |
| `/trade-reports/period-pnl` | + realized/unrealized/total PnL banner |
| `/trade-reports/allocation-by-logic` | logic picker only, current allocation |
| `/trade-reports/allocation-by-account` | account picker only, current allocation |
| `/account-holders` | admin only |
| `/logics` | admin only |

All authenticated routes render inside `DashboardLayoutComponent`
(sidebar + user menu); `authGuard` protects the whole subtree and
`adminGuard` additionally protects the two admin pages.

## Build

```bash
npm run build                       # production build -> dist/frontend-angular/browser
```

## Docker

| File | Build | Angular config |
|---|---|---|
| `Dockerfile.prod` | optimized, minified | `production` (`environment.production.ts`) |
| `Dockerfile.dev` | unminified | `development` (`environment.ts`) |

```bash
docker build -f Dockerfile.prod -t dashboard-frontend .
docker run --rm -p 8080:80 \
  -e FRONTEND_API_BASE_URL=https://api.example.com/api \
  dashboard-frontend
```

## Deployment (Jenkins → Docker Swarm)

| Pipeline | Branch | Dockerfile | Runs on | Stack | Image tags |
|---|---|---|---|---|---|
| `Jenkinsfile.prod` | `production` | `Dockerfile.prod` | controller (`built-in`) | `dashboard-frontend` | `<sha>`, `latest` |
| `Jenkinsfile.dev` | `master` | `Dockerfile.dev` | agent labelled `dev` | `dashboard-frontend-dev` | `dev-<sha>`, `dev-latest` |

Each is a Multibranch Pipeline job filtered to its branch, with Script
Path set to its Jenkinsfile. Both deploy `docker-stack.yml`, reading
`FRONTEND_API_BASE_URL` from `/opt/dashboard-frontend/frontend.env` on
the host they run on.
