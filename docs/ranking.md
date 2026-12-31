# Universe ranking

Research ranking for a small ticker universe. This does **not** replace hybrid
BUY / HOLD / SELL stance or the chart path forecast.

## Pipeline

1. **HMM next state** — a Gaussian hidden Markov model on daily return and
   volatility labels each name `BEAR` / `SIDEWAYS` / `BULL` / `HIGH_VOL` and
   estimates the next-state distribution.
2. **Company graph + GNN** — tickers are nodes. Edges come from shared industry
   or sector, overlapping 13F managers (filing date on or before as-of), and
   return correlation. A tiny GCN marks each node with a score and embedding.
3. **XGBoost ranker** — `rank:pairwise` orders the universe from technical,
   HMM, graph, and GNN features. If the ranker cannot train, a blend of GNN
   score, HMM bull probability, and 20-day return is used.

## API

| Method | Path | Description |
|---|---|---|
| GET | `/ranking?horizon=5d&symbol=AAPL&symbols=MSFT,NVDA` | Rank favorites / default names, always including `symbol` when given |
| POST | `/ranking` | `{ "symbols": ["AAPL","MSFT"], "horizon": "5d", "symbol": "AAPL" }` |

Horizons: `1d`, `5d`, `20d`. Universe is capped at 12 names.

## UI

Market **Universe ranking** lists rank, HMM current/next state, GNN mark, and
connected tickers. Click a symbol to open it on the chart.

Hybrid prediction still owns model stance. Ranking is a separate cross-sectional
view.
