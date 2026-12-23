# Trade Option — Admin (Angular frontend)

Angular 22 frontend for the NIFTY options paper-trading dashboard: a New Order ticket
(CALL/PUT, strike, lots, target/stop-loss) and a Current Trade panel with live LTP/P&L,
fed by the companion `trade-option-api` backend (separate repo, run alongside this one).

## Prerequisites

- Node.js 22 (`nvm use` — see `.nvmrc`).
- The backend running on `http://localhost:4000` — this app proxies `/api` and `/ws` to
  it in dev mode (see `proxy.conf.json`).

## Setup

```bash
nvm use
npm install
npm start   # ng serve, opens http://localhost:4200
```

Log in with the admin username/password configured on the backend.

## Structure

- `src/app/core/` — auth (JWT), `TradeService` (REST), `PriceSocketService` (live ticks
  over WebSocket).
- `src/app/features/login`, `src/app/features/dashboard` (`new-order`, `current-trade`).
- `src/app/shared/components/stepper-input` — reusable +/- numeric input.

## Build

```bash
npm run build
```
