# Changelog

Notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases use
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Universe ranking (HMM + GNN + XGBoost)** — Market ranking panel: Gaussian HMM next-state, company graph from sector / shared 13F holders / return correlation, GCN node marks, and an XGBoost ranker. Hybrid BUY/HOLD/SELL stance is unchanged. API: `GET/POST /ranking`.
- **Chart research overlays** — Market chart toggles for SMA 20/50, EMA 12/26, Bollinger, RSI 14, MACD (pane + histogram), and engulfing pattern arrows (`frontend/src/indicators.ts`, `MarketChart.tsx`). Docs: [docs/chart-research.md](./docs/chart-research.md).
- **Strategy engines beyond Chopper** — **MA Cross** (EMA 12/26) and **BB Revert** (Bollinger mean-revert) alongside Chopper; shared `frontend/src/strategies.ts`, strategy summary panel, research markers only.
- **Stance pattern features (`feature_version` 1.2.0)** — SMA cross / trend align, SMA20 slope, higher-high/higher-low, close location, body ratio, engulfing flags, gap return in `ml/features/technical/price_structure.py`; ablation group `patterns`; registry keys bump so models retrain on the new matrix. Docs: [docs/feature-engine.md](./docs/feature-engine.md).
- **Government contract analysis** — SAM.gov + USAspending ingest, scoring, Market `GovernmentPanel`, prediction feature bucket (`feature_version` 1.1.0), and docs ([docs/government.md](./docs/government.md)).
- **Trading agent day-trades session list** — day-trades report includes `available_dates`, keeps empty selected days, and shows buys later closed as `exited` / “Closed later”.
- **Trading agent ad-hoc cycles** — type any ticker(s) and run a forecast cycle without adding them to the saved risk portfolio (max 50). `POST /trading-agent/cycle` validates optional `symbols` via `normalize_universe` (empty/invalid → 422). Docs: [docs/trading-agent.md](./docs/trading-agent.md).
- **SEC Records AI analysis** — `GET /stocks/{symbol}/filings/analysis` returns a headline, gist bullets, good/bad/mixed/neutral sentiment, and highlight chips from structured filing data (OpenAI when `RESEARCH_LLM_ENABLED=true`, rule-based fallback otherwise). The SEC Records tab shows an analysis card above the filings table.
- **SEC filing entity and action columns** — each filing row includes `filer_name`, `action` (e.g. Bought, Sold, New investment), and `action_tone` for color-coded display; insider and beneficial-ownership tables use the same action labels.
- **SEC filing XML parsing and expandable details** — EDGAR XML is parsed into structured `details[]` per filing (insider trades, institutional changes, ownership events, holdings). The SEC Records UI expands each row with a **+** control to show the full parsed breakdown (shares, price, ownership %, purpose, etc.).

### Changed

- **Canonical LAN URL** — LAN publish always targets and documents **http://192.168.86.197:5173/** (`scripts/publish-kronos-lan.ps1`, Cursor publish rule, and operator docs). Publish must run on the Windows host that owns that IP.
- **SEC Records tab** — polished layout with stat chips, AI analysis card, filing-entity/action columns, expandable parsed-detail rows, and improved insider/ownership mini-tables (replaces plain description text and bullet lists).
- **SEC market tabs** — background accumulation scan (blue-chip + movers universe) populates Sectors, Top Accumulation, and AI Research; sector names normalized from Finnhub profiles.
- Chart interval control (1m / 5m / 15m / 1h / 1D) for historical candles and
  forecasts; Short/Long horizons restored to original 12 and 20 bars (bar-count
  chips removed).
- Kronos forecasts average multiple lower-temperature samples by default
  (`KRONOS_SAMPLE_COUNT=5`, `KRONOS_TEMPERATURE=0.6`, `KRONOS_TOP_P=0.9`) for
  smoother chart paths in both Kronos and Forecast (ensemble) modes.

- **SEC EDGAR + Accumulation Score** — server-side SEC client (`backend/app/sec/`), 13F/13D/13G/Form 4 parsers, explainable Accumulation Score (0–100) with configurable weights (`backend/configs/sec_accumulation.yaml`), REST endpoints (per-ticker SEC, `/accumulation/top`, `/sectors`, `/accumulation/scan`, `/stocks/{symbol}/filings`, `/stocks/{symbol}/filings/analysis`, `/research/query`), optional OpenAI-compatible research narration, SQLite persistence, look-ahead-safe accumulation backtest foundation, and dashboard tabs (SEC Intelligence, Sectors, Top Accumulation, SEC Records, AI Research). See [docs/SEC_ACCUMULATION.md](./docs/SEC_ACCUMULATION.md).
- Guide PDF `docs/StockPulse-Finance-Glossary.pdf` expanded with StockPulse cost,
  edge, portfolio-weight, and order-risk formulas plus default risk limits.
- Chart **Kronos / Forecast** toggle: Kronos mode uses the single Kronos model;
  Forecast mode runs the multi-model weighted ensemble through StockPulse
  `POST /api/v1/forecast` (`engine=ensemble`) so LAN publish stays on one stack;
  movers remain Kronos-only.
- Model-agnostic research forecasting package (`forecasting/`) with a shared
  `ForecastModel` contract, config-driven registry (`config/models.yaml`),
  Kronos/Chronos/TimesFM/Lag-Llama adapters, weighted and inverse-error
  ensembles, walk-forward eval harness, and a thin research FastAPI entrypoint
  (`forecasting.api.serve`) that does not replace StockPulse `/forecast`.
- Guide PDFs: `docs/StockPulse-Architecture.pdf` (webapp technical architecture)
  and `docs/StockPulse-Finance-Glossary.pdf` (dashboard finance terms). Rebuild
  with `scripts/build-guide-pdfs.ps1`.
- Selectable forecast bar counts (1 / 10 / 20 / 30 / 60) on Short (5-minute) and
  Long (daily) horizons, with a decision panel under the chart for path turns plus
  bull/bear context from news and regime.
- Open-source community health, CI, dependency update, development, licensing,
  and reproducible container deployment documentation.
- StockPulse risk previews, explicit option position intent, cancel/replace APIs,
  request IDs, structured audit logging, readiness checks, and rate limits.
- Progressive background mover scans with independently ranked top-50 potential
  gainers and losers.
- Full-width open-positions panel under the movers scan.
- Production-grade historical backtester (`kronos_backtest`) with look-ahead
  guards, next-bar execution, costs, walk-forward evaluation, and audit logs.
- Responsive error, loading, partial-data, keyboard, screen-reader, and reduced-motion
  states across the trading dashboard.

### Fixed

- **Trading agent never sold intraday positions** — each cycle now flattens open equity longs on stop-loss, take-profit, max holding time, or near the close; forecast SELLs size to held shares (not capital budget); `trades_today` counts only the current session day so prior fills cannot block day-trade exits; flatten exits skip entry-only risk gates (`max_trades_per_day`, min risk/reward).
- **Hybrid prediction Partial-data banner stayed opaque** — missing `xgboost` (or other ML import failures) and non-credential Alpaca errors now return actionable API `detail` strings; the Market Partial-data banner surfaces those messages instead of a blank “temporarily unavailable.” PredictionService also detects a missing `xgboost` install at startup and the API stays up if the ML stack fails to initialize.
- **Market light Opens/Closes times used browser local timezone** — next open/close tooltip now formats in America/New_York (EDT/EST) so US session hours stay correct on UTC or non-Eastern machines.
- **Hybrid prediction ignored Settings Alpaca keys** — `/stocks/{ticker}/prediction` (and related feature/signal/risk/explanation routes) now resolve and inject saved paper/live credentials on the request thread before fetching bars, so UI-configured keys work without `ALPACA_PAPER_*` env vars. Stock/option data clients are also cached per credential key.
- **SEC Records empty entity/action columns** — filings that were stored without parsed XML children are now backfilled on sync and on each `/filings` request; EDGAR document selection ranks Form 4/13D/13G/13F XML attachments (`ownership.xml`, `infotable.xml`, etc.) and retries parsing until structured data is extracted.
- **SEC Records empty for valid tickers** — `/stocks/{symbol}/filings` syncs EDGAR submissions before querying SQLite; the SEC Records tab auto-loads on open and after search.
- **LAN 502 on first load** — publish script waits for backend health before starting the frontend; accumulation scan no longer blocks API requests while building the mover universe.
- **Sparse Sectors / Top tabs** — market-wide tabs read from the accumulation score cache populated by the background scan, not only the active Market symbol.
- **Raw score enums in tables** — Top Accumulation and AI Research show human-readable classification labels (e.g. `Strong Accumulation`) instead of `STRONG_ACCUMULATION`.
- Ticker forecasts no longer share the movers-scan rate-limit bucket, so switching
  symbols during a scan no longer shows "Partial data. forecast data is temporarily
  unavailable."
- Corrected spread basis-point units, average-volume calculation, stale frontend
  responses, paper-only option-chain requests, and incomplete movers rendering.

### Security

- Added optional API-key authentication, loopback-safe launch defaults, restricted
  CORS, constant-time confirmation checks, generic provider errors, and sell-side
  position controls.

## Versioning policy

- `MAJOR` releases contain incompatible public API, model interface, data
  format, or deployment changes.
- `MINOR` releases add backward-compatible capabilities.
- `PATCH` releases contain backward-compatible fixes and documentation updates.
- Pre-1.0 releases may evolve quickly; breaking changes must still be called
  out in this changelog and pull request.

Model weights and tokenizer artifacts are versioned independently on their
hosting service. Reproducible tests should pin artifact revisions rather than
relying only on repository release tags.

To release, move entries from `Unreleased` into a dated `X.Y.Z` section, create
an annotated `vX.Y.Z` tag from the reviewed default branch, and publish matching
GitHub release notes.
