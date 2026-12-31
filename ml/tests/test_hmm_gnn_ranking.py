"""HMM next-state, company graph / GNN marks, and XGBoost ranking."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.graph.company_graph import build_company_graph, graph_feature_dict
from ml.graph.gnn import mark_nodes
from ml.models.xgboost_ranker import XGBoostRanker
from ml.ranking.engine import RankingEngine
from ml.regime.hmm import STATE_NAMES, predict_next_state


def _ohlcv_from_returns(returns: np.ndarray, *, start: float = 100.0) -> pd.DataFrame:
    close = start * np.cumprod(1.0 + returns)
    idx = pd.date_range("2024-01-02", periods=len(close), freq="B", tz="UTC")
    high = close * 1.01
    low = close * 0.99
    return pd.DataFrame(
        {
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": np.full(len(close), 1_000_000.0),
        },
        index=idx,
    )


def _bars_from_ohlcv(frame: pd.DataFrame) -> list[dict]:
    rows = []
    for ts, row in frame.iterrows():
        rows.append(
            {
                "timestamp": ts.isoformat(),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            }
        )
    return list(reversed(rows))


def test_hmm_next_state_probabilities_sum_to_one() -> None:
    rng = np.random.default_rng(7)
    returns = rng.normal(0.003, 0.01, size=160)
    payload = predict_next_state(_ohlcv_from_returns(returns))
    assert payload["current_state"] in STATE_NAMES
    assert payload["next_state"] in STATE_NAMES
    assert abs(sum(payload["posteriors"].values()) - 1.0) < 1e-6
    assert abs(sum(payload["next_state_probs"].values()) - 1.0) < 1e-6
    assert 0.0 <= payload["next_state_probability"] <= 1.0


def test_hmm_prefers_bull_after_persistent_uptrend() -> None:
    rng = np.random.default_rng(3)
    bull = predict_next_state(_ohlcv_from_returns(rng.normal(0.006, 0.008, size=180)))
    bear = predict_next_state(_ohlcv_from_returns(rng.normal(-0.006, 0.008, size=180)))
    assert bull["mean_posteriors"]["BULL"] > bull["mean_posteriors"]["BEAR"]
    assert bear["mean_posteriors"]["BEAR"] > bear["mean_posteriors"]["BULL"]


def test_company_graph_links_industry_and_shared_holders() -> None:
    graph = build_company_graph(
        ["AAPL", "MSFT", "XOM"],
        mappings=[
            {"ticker": "AAPL", "sector": "Technology", "industry": "Software"},
            {"ticker": "MSFT", "sector": "Technology", "industry": "Software"},
            {"ticker": "XOM", "sector": "Energy", "industry": "Oil"},
        ],
        holdings=[
            {"issuer_ticker": "AAPL", "manager_cik": "111", "filing_date": "2026-01-15"},
            {"issuer_ticker": "MSFT", "manager_cik": "111", "filing_date": "2026-01-15"},
            {"issuer_ticker": "XOM", "manager_cik": "222", "filing_date": "2026-01-15"},
            {"issuer_ticker": "AAPL", "manager_cik": "333", "filing_date": "2026-12-01"},
        ],
        as_of="2026-06-01",
        node_features={
            "AAPL": {"return_5d": 0.02},
            "MSFT": {"return_5d": 0.01},
            "XOM": {"return_5d": -0.01},
        },
    )
    neighbors = {row["ticker"] for row in graph.neighbors("AAPL")}
    assert "MSFT" in neighbors
    assert "XOM" not in neighbors
    kinds = {kind for edge in graph.edges for kind in (edge.kind,)}
    assert "industry" in kinds
    assert "holder_overlap" in kinds
    features = graph_feature_dict(graph, "AAPL")
    assert features["graph_degree"] >= 1
    leaked = [edge for edge in graph.edges if edge.kind == "holder_overlap" and "333" in {edge.source, edge.target}]
    assert leaked == []


def test_gnn_marks_connected_nodes() -> None:
    graph = build_company_graph(
        ["AAA", "BBB", "CCC"],
        mappings=[
            {"ticker": "AAA", "sector": "Technology", "industry": "Software"},
            {"ticker": "BBB", "sector": "Technology", "industry": "Software"},
            {"ticker": "CCC", "sector": "Energy", "industry": "Oil"},
        ],
        node_features={
            "AAA": {"return_5d": 0.05, "return_20d": 0.08, "rolling_volatility": 0.01, "hmm_p_bull": 0.8, "hmm_next_p_bull": 0.7, "accumulation_score": 0.8},
            "BBB": {"return_5d": 0.04, "return_20d": 0.07, "rolling_volatility": 0.012, "hmm_p_bull": 0.7, "hmm_next_p_bull": 0.65, "accumulation_score": 0.7},
            "CCC": {"return_5d": -0.04, "return_20d": -0.06, "rolling_volatility": 0.03, "hmm_p_bull": 0.1, "hmm_p_bear": 0.7, "accumulation_score": 0.2},
        },
    )
    marks = mark_nodes(graph, epochs=20)
    assert set(marks) == {"AAA", "BBB", "CCC"}
    for mark in marks.values():
        assert 0.0 <= mark["gnn_score"] <= 1.0
        assert len(mark["embedding"]) == 4
    assert marks["AAA"]["gnn_score"] >= marks["CCC"]["gnn_score"]


def test_xgboost_ranker_orders_stronger_relevance() -> None:
    pytest.importorskip("xgboost")
    rows = []
    for query in range(6):
        for ticker, feature, relevance in (("AAA", 2.0, 2.0), ("BBB", 1.0, 1.0), ("CCC", 0.0, 0.0)):
            rows.append({"query_id": query, "ticker": ticker, "signal": feature + query * 0.01, "relevance": relevance})
    ranker = XGBoostRanker(params={"n_estimators": 20, "max_depth": 2, "n_jobs": 1, "random_state": 0})
    ranker.train(pd.DataFrame(rows))
    scores = ranker.score(pd.DataFrame([{"signal": 2.0}, {"signal": 0.0}], index=["AAA", "CCC"]))
    assert scores[0] > scores[1]


def test_ranking_engine_returns_ordered_universe() -> None:
    pytest.importorskip("xgboost")
    rng = np.random.default_rng(11)
    bars = {}
    drifts = {"AAA": 0.004, "BBB": 0.001, "CCC": -0.003, "DDD": 0.0005}
    for ticker, drift in drifts.items():
        frame = _ohlcv_from_returns(rng.normal(drift, 0.01, size=180))
        bars[ticker] = _bars_from_ohlcv(frame)
    result = RankingEngine().rank(
        list(drifts),
        bars,
        mappings=[
            {"ticker": "AAA", "sector": "Technology", "industry": "Software"},
            {"ticker": "BBB", "sector": "Technology", "industry": "Software"},
            {"ticker": "CCC", "sector": "Energy", "industry": "Oil"},
            {"ticker": "DDD", "sector": "Energy", "industry": "Oil"},
        ],
        holdings=[
            {"issuer_ticker": "AAA", "manager_cik": "1", "filing_date": "2025-01-10"},
            {"issuer_ticker": "BBB", "manager_cik": "1", "filing_date": "2025-01-10"},
        ],
        horizon="5d",
        gnn_epochs=12,
    )
    ranked = result["ranked"]
    assert len(ranked) == 4
    assert [row["rank"] for row in ranked] == [1, 2, 3, 4]
    assert {row["ticker"] for row in ranked} == set(drifts)
    assert result["graph"]["edge_count"] >= 1
    assert ranked[0]["hmm_next_state"] in STATE_NAMES
    assert ranked[0]["gnn_score"] is not None
