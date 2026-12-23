# Trade Option — API (NestJS backend)

Backend for the NIFTY options paper-trading dashboard: integrates with the user's real
Angel One (SmartAPI) account for live market data (LTP + streaming ticks), simulates order
fills locally ("paper trading" — no real broker orders), and logs every trade to SQLite and
to a CSV file for review. Serves the companion `trade-option-admin` Angular frontend
(separate repo, run alongside this one) over REST + a WebSocket.

## Prerequisites

- Node.js 22 (`nvm use` — see `.nvmrc`).
- An Angel One (SmartAPI) trading account with API key, client code, login password/PIN,
  and TOTP secret (from the SmartAPI developer portal).

## Setup

```bash
nvm use
npm install
cp .env.example .env
```

Fill in `.env`:
- `JWT_SECRET` — any random string.
- `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH` — generate the hash with:
  ```bash
  node -e "console.log(require('bcrypt').hashSync('yourpassword', 10))"
  ```
- `ANGELONE_API_KEY`, `ANGELONE_CLIENT_CODE`, `ANGELONE_PASSWORD`, `ANGELONE_TOTP_SECRET`
  — from your Angel One SmartAPI account.

## Run

```bash
npm run start:dev   # nest start --watch
```

On boot it logs in to Angel One, syncs the NIFTY options scrip master into SQLite, and
starts the live WebSocket feed. If login fails (bad TOTP/password), it logs the Angel One
error and exits immediately — this is intentional so the app never silently serves stale
or fake prices.

## Structure (NestJS modules)

- `src/database/` — `better-sqlite3` connection provider, schema, DAOs (`trades`,
  `instrument_cache`, `instrument_config`, `broker_sessions`).
- `src/auth/` — single-admin JWT login (`POST /auth/login`), `JwtAuthGuard` applied
  globally except `@Public()` routes.
- `src/angelone/` — Angel One REST client, TOTP-based session login/refresh, scrip master
  sync (`@Cron`), and the live tick WebSocket client (binary protocol parsing).
- `src/instruments/` — resolves NIFTY strike/expiry/CE-PE to an Angel One `symboltoken`.
- `src/trades/` — place/exit paper trades, target/stop-loss auto-close
  (`TradeMonitorService`), CSV audit log, `OrderExecutor` interface (`PaperOrderExecutorService`
  now; a future `LiveOrderExecutor` would bind to the same `ORDER_EXECUTOR` token).
- `src/ws/` — `TradesGateway`, a `ws`-based WebSocket gateway (not socket.io, to match the
  Angular frontend's native `WebSocket` client) broadcasting live tick/close events.

## REST API

| Method | Path | Auth |
|---|---|---|
| POST | `/auth/login` | public |
| GET | `/instruments/default` | JWT |
| GET | `/trades/current` | JWT |
| GET | `/trades/history?limit=&offset=` | JWT |
| POST | `/trades` | JWT |
| POST | `/trades/:id/exit` | JWT |

WebSocket: `/ws?token=<jwt>` — pushes `{type:'TICK',...}` / `{type:'TRADE_CLOSED', trade}`.

## Data files (gitignored)

- `data/trades.sqlite` — source of truth for trades and the instrument cache.
- `data/trades_log.csv` — flat audit trail, one row per open/close event.

## Build

```bash
npm run build   # nest build
npm run start:prod
```
