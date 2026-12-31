# StockPulse

Paper-first trading workstation for US equities and single-leg options. Forecasts, charts, news, SEC ownership intelligence, government contract analysis, portfolio, and manual order tickets in one dashboard — wired to Alpaca and powered by Kronos path forecasts plus a hybrid directional prediction engine.

**Not investment advice.** Path forecasts, hybrid signals, chart overlays, strategy markers, accumulation scores, and government scores are research overlays only. Manual orders require review-before-send. The optional trading agent places paper/live orders only after you deliberately Start it and pass risk gates.

## Features

- **Market workspace** — symbol search, session clock, quote, fundamentals, OHLC chart
- **Path forecasts** — Kronos (single model) or ensemble overlay; short / long horizons; path turns and decision context
- **Chart research overlays** — toggle SMA / EMA / Bollinger / RSI / MACD / engulfing markers; strategy engines Chopper, MA Cross, BB Revert (research markers only) — [docs/chart-research.md](./docs/chart-research.md)
- **Hybrid prediction** — calibrated model stance (BUY/HOLD/SELL) from the `ml/` stack with pattern features (`feature_version` 1.2.0); see [docs/mvp-roadmap.md](./docs/mvp-roadmap.md) (plain language) and [docs/stock-prediction-architecture.md](./docs/stock-prediction-architecture.md)
- **Universe ranking** — HMM next-state, company-graph GNN marks, and XGBoost ranking on Market; hybrid stance stays separate — [docs/ranking.md](./docs/ranking.md)
- **How forecasts work (non-tech)** — chart path vs model stance vs overlays: [docs/how-forecast-works.md](./docs/how-forecast-works.md)
- **MVP roadmap (non-tech)** — what MVP-1…7 and agent alignment mean in everyday terms: [docs/mvp-roadmap.md](./docs/mvp-roadmap.md)
- **Sentiment & news** — public news sentiment plus investor/regime cues; merged news feed
- **SEC & ownership** — EDGAR 13F / 13D / 13G / Form 4 XML ingestion, explainable **Accumulation Score (0–100)**, background market scan (blue-chip + movers), **Sectors**, **Top Accumulation**, **SEC Records** (6-month filing search with parsed entity/action columns, expandable XML details, and AI analysis), and **AI Research** queries ranked by model stance / chart path (SEC as secondary context)
- **Government contracts** — SAM.gov + USAspending ingestion, deterministic **government_score** / early-signal score, Market **GovernmentPanel** (alerts as UI banners only), and `FeatureSnapshot.government` for hybrid prediction when enabled; see [docs/government.md](./docs/government.md)
- **Favorites** — per-user starred tickers with a Favorites tab; star toggle on the Market quote header
- **Movers scan** — background scan of blue-chip names for predicted gainers and losers (display-only)
- **Portfolio** — open positions, open/realized P/L, hold ideas from the movers scan
- **Manual trading** — equity and single-leg options tickets with risk preview and review-before-send
- **Trading agent** — optional autonomous paper/live cycles; type any ticker to run once, or save a risk portfolio (max 50) for auto-cycles; hybrid owns BUY/SELL, path owns sizing — [docs/trading-agent.md](./docs/trading-agent.md)
- **Paper / live** — paper by default; live requires separate keys, server flag, and typing `LIVE`

## Stack

| Layer | Tech |
|-------|------|
| Frontend | React, TypeScript, Vite (`frontend/`) |
| Backend | FastAPI, uvicorn (`backend/`) |
| Broker / data | Alpaca (bars + trading), Finnhub (fundamentals, news, public sentiment), SEC EDGAR (filings, accumulation), SAM.gov / USAspending (government contracts) |
| Forecasts | Kronos (`NeoQuasar/Kronos-small`) and optional ensemble under `forecasting/` |
| Hybrid prediction | `ml/` ensemble + features + signal risk; API under `/stocks/{ticker}/prediction` |

## Quick start

### Prerequisites

- Python **3.10–3.12**
- Node **22+**
- Alpaca paper API keys (live keys only if you intentionally enable live trading)
- Optional: Finnhub API key for fundamentals / public sentiment
- SEC EDGAR: set `SEC_USER_AGENT` to `AppName contact@example.com` (required by SEC fair-access policy); no API key
- Optional: `SAM_GOV_API_KEY` when government contract analysis is enabled

### Configure

```powershell
copy backend\.env.example backend\.env
copy frontend\.env.example frontend\.env.local
```

Edit `backend/.env` with at least:

```dotenv
ALPACA_PAPER_KEY=...
ALPACA_PAPER_SECRET=...
ALPACA_DATA_FEED=iex
ALLOW_LIVE_TRADING=false
FINNHUB_API_KEY=...
SEC_USER_AGENT=StockPulse contact@example.com
SEC_ENABLED=true
SEC_SCAN_UNIVERSE_CAP=100
GOVERNMENT_ENABLED=true
SAM_GOV_API_KEY=
CORS_ORIGIN=http://localhost:5173
```

Keep `ALLOW_LIVE_TRADING=false` until paper mode is validated. Use `sip` only with an Alpaca SIP subscription.

### Run (development)

Backend (repo root):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements-dev.txt
cd backend
uvicorn app.main:app --reload
```

Frontend (second terminal):

```powershell
cd frontend
npm ci
npm run dev
```

- App (dev): [http://localhost:5173](http://localhost:5173)
- App (LAN publish): [http://192.168.86.197:5173/](http://192.168.86.197:5173/)
- API docs: [http://localhost:8000/docs](http://localhost:8000/docs)

### Publish on your LAN

Builds the frontend and starts API + UI (backend stays on loopback; LAN clients use the UI proxy). The publish script waits for the API on port 8000 before starting the frontend to avoid transient **502** proxy errors.

Canonical LAN URL (always): [http://192.168.86.197:5173/](http://192.168.86.197:5173/)

```powershell
powershell -ExecutionPolicy Bypass -File scripts/publish-kronos-lan.ps1
```

Run that script on the Windows host that owns `192.168.86.197`. After login, Sectors and Top Accumulation populate from a background **accumulation scan** (may take several minutes on first load). See [docs/SEC_ACCUMULATION.md](./docs/SEC_ACCUMULATION.md).

### Docker

```bash
docker compose up --build
```

Same ports: UI `5173`, API `8000`.

## Safety

- Forecasts, hybrid signals, chart overlays, and strategy markers never submit orders; the ticket is the only path to the broker
- Every order goes through a review dialog
- Live mode needs live Alpaca credentials, `ALLOW_LIVE_TRADING=true`, and typing **`LIVE`** when switching modes and confirming orders
- Short selling and uncovered option writes stay off unless enabled server-side
- Automated tests use provider fakes and never hit a live brokerage account

## Repository layout

```text
backend/           FastAPI service (Alpaca, Finnhub, SEC, government, Kronos, risk, prediction API)
frontend/          React dashboard
ml/                Hybrid directional prediction (features, models, decision, registry)
backend/app/sec/   SEC EDGAR client, parsers, accumulation scoring
backend/app/government/  SAM.gov + USAspending clients, mapping, scoring
backend/configs/   sec_accumulation.yaml, government.yaml (score weights)
forecasting/       Optional multi-model path-forecast adapters
scripts/           Start / LAN publish helpers
docs/              Product & development guides (mvp-roadmap, how-forecast-works, chart-research, architecture)
model/             Kronos model / tokenizer implementation
kronos_backtest/   Historical backtester (not used by the live dashboard)
```

## Docs

| Doc | Contents |
|-----|----------|
| [TRADING_APP.md](./TRADING_APP.md) | StockPulse setup & safety notes |
| [backend/README.md](./backend/README.md) | API, config, smoke checklist |
| [frontend/README.md](./frontend/README.md) | Dashboard commands & API client |
| [docs/DEVELOPMENT.md](./docs/DEVELOPMENT.md) | Environments, checks, Docker |
| [docs/mvp-roadmap.md](./docs/mvp-roadmap.md) | Plain-language MVP-1…7 + agent alignment |
| [docs/trading-agent.md](./docs/trading-agent.md) | Autonomous agent: ad-hoc cycles vs saved risk portfolio |
| [docs/explanation.md](./docs/explanation.md) | Grounded template / optional LLM explanations (MVP-7) |
| [docs/how-forecast-works.md](./docs/how-forecast-works.md) | Chart path vs model stance vs overlays (non-tech) |
| [docs/chart-research.md](./docs/chart-research.md) | Chart overlays (SMA/EMA/BB/RSI/MACD/engulfing) and strategy engines |
| [docs/feature-engine.md](./docs/feature-engine.md) | Stance features including patterns (`feature_version` 1.2.0) |
| [docs/stock-prediction-architecture.md](./docs/stock-prediction-architecture.md) | Hybrid stack architecture & leakage rules |
| [docs/logging.md](./docs/logging.md) | JSON logs + Elasticsearch/Kibana |
| [docs/SEC_ACCUMULATION.md](./docs/SEC_ACCUMULATION.md) | SEC EDGAR ingestion, Accumulation Score, API, backtest |
| [docs/government.md](./docs/government.md) | Government contract analysis (SAM.gov / USAspending) |
| [docs/StockPulse.html](./docs/StockPulse.html) | Product & operations guide |
| [CHANGELOG.md](./CHANGELOG.md) | Release notes |

## License

MIT — see [LICENSE](./LICENSE). Kronos model weights and research artifacts remain attributed to their upstream authors (see Hugging Face model cards).
