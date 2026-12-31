"""Cross-sectional ranking from HMM state, company-graph GNN marks, and XGBoost."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from ml.data.loaders import bars_to_ohlcv
from ml.graph.company_graph import build_company_graph, graph_feature_dict
from ml.graph.gnn import gnn_feature_dict, mark_nodes
from ml.models.xgboost_ranker import XGBoostRanker
from ml.regime.hmm import hmm_feature_dict, predict_next_state, predict_state_path

DEFAULT_RANK_UNIVERSE = ("SPY", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA")
_MAX_SYMBOLS = 12
_TRAIN_STEP = 15
_MIN_HISTORY = 50
_MAX_TRAIN_STAMPS = 6


def normalize_rank_symbols(symbols: list[str] | None, *, extra: list[str] | None = None, limit: int = _MAX_SYMBOLS) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in list(symbols or []) + list(extra or []):
        ticker = str(raw or "").strip().upper()
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        cleaned.append(ticker)
        if len(cleaned) >= limit:
            break
    if len(cleaned) < 3:
        for ticker in DEFAULT_RANK_UNIVERSE:
            if ticker not in seen:
                cleaned.append(ticker)
                seen.add(ticker)
            if len(cleaned) >= min(limit, 5):
                break
    return cleaned[:limit]


def _as_of_date(ohlcv: pd.DataFrame) -> date | None:
    if ohlcv.empty:
        return None
    stamp = ohlcv.index.max()
    if isinstance(stamp, pd.Timestamp):
        return stamp.date()
    return None


def _return_at(close: pd.Series, bars: int) -> float:
    if len(close) <= bars:
        return 0.0
    prev = float(close.iloc[-1 - bars])
    last = float(close.iloc[-1])
    if prev == 0:
        return 0.0
    return last / prev - 1.0


def _node_features(ohlcv: pd.DataFrame, hmm: dict[str, Any], accumulation: float | None) -> dict[str, float]:
    close = ohlcv["close"].astype(float)
    ret = close.pct_change().dropna()
    vol = float(ret.tail(20).std()) if len(ret) >= 5 else 0.0
    features = {
        "return_5d": _return_at(close, 5),
        "return_20d": _return_at(close, 20),
        "rolling_volatility": vol if vol == vol else 0.0,
        "accumulation_score": float(accumulation or 0.0) / 100.0,
    }
    features.update(hmm_feature_dict(hmm))
    return features


def _ohlcv_map(bars_by_ticker: dict[str, list[dict[str, Any]] | pd.DataFrame]) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    for ticker, bars in bars_by_ticker.items():
        if isinstance(bars, pd.DataFrame):
            frame = bars.copy()
        else:
            frame = bars_to_ohlcv(list(bars or []))
        if not frame.empty:
            out[ticker.upper()] = frame
    return out


def _slice_as_of(frame: pd.DataFrame, stamp: pd.Timestamp) -> pd.DataFrame:
    cutoff = stamp
    if frame.index.tz is not None and cutoff.tzinfo is None:
        cutoff = cutoff.tz_localize("UTC")
    elif frame.index.tz is None and cutoff.tzinfo is not None:
        cutoff = cutoff.tz_convert("UTC").tz_localize(None)
    return frame.loc[frame.index <= cutoff]


def _hmm_from_path_row(path: pd.DataFrame, stamp: pd.Timestamp | None = None) -> dict[str, Any] | None:
    if path.empty:
        return None
    if stamp is None:
        row = path.iloc[-1]
    else:
        eligible = path.loc[path.index <= stamp]
        if eligible.empty:
            return None
        row = eligible.iloc[-1]
    if isinstance(row, pd.DataFrame):
        row = row.iloc[-1]
    posteriors = {name: float(row.get(f"hmm_p_{name.lower()}", 0.0) or 0.0) for name in ("BEAR", "SIDEWAYS", "BULL", "HIGH_VOL")}
    next_probs = {name: float(row.get(f"hmm_next_p_{name.lower()}", 0.0) or 0.0) for name in ("BEAR", "SIDEWAYS", "BULL", "HIGH_VOL")}
    current_state = max(posteriors, key=posteriors.get)
    next_state = max(next_probs, key=next_probs.get)
    return {
        "available": True,
        "method": "gaussian_hmm",
        "current_state": current_state,
        "next_state": next_state,
        "next_state_probability": float(next_probs[next_state]),
        "posteriors": posteriors,
        "next_state_probs": next_probs,
    }


def _rank_rows(
    tickers: list[str],
    ohlcv_by_ticker: dict[str, pd.DataFrame],
    *,
    mappings: list[dict[str, Any]],
    holdings: list[dict[str, Any]],
    accumulation: dict[str, float],
    as_of: date | None,
    gnn_epochs: int,
    hmm_paths: dict[str, pd.DataFrame] | None = None,
    stamp: pd.Timestamp | None = None,
    include_gnn: bool = True,
) -> tuple[list[dict[str, Any]], Any]:
    node_features: dict[str, dict[str, float]] = {}
    hmm_by_ticker: dict[str, dict[str, Any]] = {}
    usable: list[str] = []
    sliced: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        frame = ohlcv_by_ticker.get(ticker)
        if frame is None or len(frame) < 25:
            continue
        hmm = None
        if hmm_paths and ticker in hmm_paths:
            hmm = _hmm_from_path_row(hmm_paths[ticker], stamp if stamp is not None else frame.index.max())
        if hmm is None:
            hmm = predict_next_state(frame, n_iter=8)
        hmm_by_ticker[ticker] = hmm
        node_features[ticker] = _node_features(frame, hmm, accumulation.get(ticker))
        usable.append(ticker)
        sliced[ticker] = frame
    graph = build_company_graph(
        usable,
        mappings=mappings,
        holdings=holdings,
        bars_by_ticker=sliced,
        as_of=as_of,
        node_features=node_features,
    )
    marks = mark_nodes(graph, epochs=gnn_epochs) if include_gnn else {}
    rows = []
    for ticker in usable:
        features = dict(node_features[ticker])
        features.update(graph_feature_dict(graph, ticker))
        if include_gnn:
            features.update(gnn_feature_dict(marks.get(ticker)))
        rows.append(
            {
                "ticker": ticker,
                "features": features,
                "hmm": hmm_by_ticker[ticker],
                "gnn": marks.get(ticker) or {},
                "neighbors": graph.neighbors(ticker),
            }
        )
    return rows, graph


def _training_frame(
    tickers: list[str],
    ohlcv_by_ticker: dict[str, pd.DataFrame],
    *,
    mappings: list[dict[str, Any]],
    holdings: list[dict[str, Any]],
    accumulation: dict[str, float],
    horizon_bars: int,
    gnn_epochs: int,
) -> pd.DataFrame:
    calendars = [ohlcv_by_ticker[ticker].index for ticker in tickers if ticker in ohlcv_by_ticker]
    if not calendars:
        return pd.DataFrame()
    common = calendars[0]
    for index in calendars[1:]:
        common = common.intersection(index)
    if len(common) < _MIN_HISTORY + horizon_bars:
        return pd.DataFrame()
    stamps = list(common[_MIN_HISTORY : -horizon_bars : _TRAIN_STEP])[-_MAX_TRAIN_STAMPS:]
    hmm_paths = {ticker: predict_state_path(ohlcv_by_ticker[ticker], n_iter=10) for ticker in tickers if ticker in ohlcv_by_ticker}
    records: list[dict[str, Any]] = []
    for query_id, stamp in enumerate(stamps):
        sliced = {ticker: _slice_as_of(ohlcv_by_ticker[ticker], stamp) for ticker in tickers if ticker in ohlcv_by_ticker}
        as_of = stamp.date() if hasattr(stamp, "date") else None
        rows, _graph = _rank_rows(
            tickers,
            sliced,
            mappings=mappings,
            holdings=holdings,
            accumulation=accumulation,
            as_of=as_of,
            gnn_epochs=1,
            hmm_paths=hmm_paths,
            stamp=stamp,
            include_gnn=False,
        )
        forwards: dict[str, float] = {}
        for ticker in tickers:
            frame = ohlcv_by_ticker.get(ticker)
            if frame is None or stamp not in frame.index:
                continue
            loc = frame.index.get_loc(stamp)
            if isinstance(loc, slice) or not np.isscalar(loc):
                continue
            future_idx = int(loc) + horizon_bars
            if future_idx >= len(frame):
                continue
            start = float(frame["close"].iloc[int(loc)])
            end = float(frame["close"].iloc[future_idx])
            if start:
                forwards[ticker] = end / start - 1.0
        ranked = [row for row in rows if row["ticker"] in forwards]
        if len(ranked) < 2:
            continue
        order = sorted(ranked, key=lambda row: forwards[row["ticker"]])
        relevance = {row["ticker"]: float(rank) for rank, row in enumerate(order)}
        for row in ranked:
            record = {"query_id": query_id, "ticker": row["ticker"], "relevance": relevance[row["ticker"]], "forward_return": forwards[row["ticker"]]}
            record.update(row["features"])
            records.append(record)
    return pd.DataFrame(records)


def _fallback_scores(rows: list[dict[str, Any]]) -> dict[str, float]:
    scores = {}
    for row in rows:
        features = row["features"]
        scores[row["ticker"]] = (
            0.45 * float(features.get("gnn_score") or 0.0)
            + 0.30 * float(features.get("hmm_next_p_bull") or 0.0)
            + 0.25 * float(features.get("return_20d") or 0.0)
        )
    return scores


class RankingEngine:
    """Rank a ticker universe with HMM next-state, GNN node marks, and XGBoost."""

    def rank(
        self,
        tickers: list[str],
        bars_by_ticker: dict[str, list[dict[str, Any]] | pd.DataFrame],
        *,
        mappings: list[dict[str, Any]] | None = None,
        holdings: list[dict[str, Any]] | None = None,
        accumulation: dict[str, float] | None = None,
        horizon: str = "5d",
        gnn_epochs: int = 36,
    ) -> dict[str, Any]:
        symbols = [str(ticker).upper() for ticker in tickers]
        ohlcv_by_ticker = _ohlcv_map(bars_by_ticker)
        horizon_bars = {"1d": 1, "5d": 5, "20d": 20}.get(str(horizon).lower(), 5)
        acc = {str(key).upper(): float(value) for key, value in (accumulation or {}).items()}
        latest_dates = [_as_of_date(frame) for frame in ohlcv_by_ticker.values()]
        as_of = max((item for item in latest_dates if item is not None), default=None)
        live_rows, graph = _rank_rows(
            symbols,
            ohlcv_by_ticker,
            mappings=list(mappings or []),
            holdings=list(holdings or []),
            accumulation=acc,
            as_of=as_of,
            gnn_epochs=min(gnn_epochs, 16),
            include_gnn=True,
        )
        if not live_rows:
            raise ValueError("no tickers with enough bars to rank")

        method = "xgboost_ranker"
        scores: dict[str, float]
        try:
            train = _training_frame(
                [row["ticker"] for row in live_rows],
                ohlcv_by_ticker,
                mappings=list(mappings or []),
                holdings=list(holdings or []),
                accumulation=acc,
                horizon_bars=horizon_bars,
                gnn_epochs=gnn_epochs,
            )
            ranker = XGBoostRanker()
            ranker.train(train)
            live_features = pd.DataFrame([row["features"] for row in live_rows], index=[row["ticker"] for row in live_rows])
            raw = ranker.score(live_features)
            scores = {ticker: float(value) for ticker, value in zip(live_features.index, raw)}
        except Exception:
            method = "fallback_blend"
            scores = _fallback_scores(live_rows)

        ordered = sorted(live_rows, key=lambda row: scores.get(row["ticker"], 0.0), reverse=True)
        ranked = []
        for index, row in enumerate(ordered, start=1):
            hmm = row["hmm"]
            gnn = row["gnn"]
            ranked.append(
                {
                    "rank": index,
                    "ticker": row["ticker"],
                    "score": round(float(scores.get(row["ticker"], 0.0)), 6),
                    "hmm_current_state": hmm.get("current_state"),
                    "hmm_next_state": hmm.get("next_state"),
                    "hmm_next_state_probability": hmm.get("next_state_probability"),
                    "gnn_score": None if not gnn else round(float(gnn.get("gnn_score") or 0.0), 6),
                    "neighbors": row["neighbors"],
                    "return_5d": row["features"].get("return_5d"),
                    "return_20d": row["features"].get("return_20d"),
                }
            )
        generated = datetime.now(timezone.utc).isoformat()
        return {
            "horizon": horizon,
            "method": method,
            "as_of": as_of.isoformat() if as_of else None,
            "generated_at": generated,
            "universe": [row["ticker"] for row in live_rows],
            "ranked": ranked,
            "graph": {
                "nodes": graph.tickers,
                "edge_count": len(graph.edges),
                "edges": [
                    {"source": edge.source, "target": edge.target, "weight": round(edge.weight, 4), "kind": edge.kind}
                    for edge in graph.edges[:80]
                ],
            },
            "note": "Research ranking only. Hybrid BUY/HOLD/SELL stance is unchanged.",
        }
