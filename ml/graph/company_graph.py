"""Company graph from sector, shared holders, and return co-movement."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd


def _as_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


@dataclass
class GraphEdge:
    source: str
    target: str
    weight: float
    kind: str


@dataclass
class CompanyGraph:
    tickers: list[str]
    edges: list[GraphEdge] = field(default_factory=list)
    node_features: dict[str, dict[str, float]] = field(default_factory=dict)

    def adjacency(self) -> np.ndarray:
        index = {ticker: i for i, ticker in enumerate(self.tickers)}
        n = len(self.tickers)
        matrix = np.zeros((n, n), dtype=float)
        for edge in self.edges:
            i = index.get(edge.source)
            j = index.get(edge.target)
            if i is None or j is None or i == j:
                continue
            matrix[i, j] += float(edge.weight)
            matrix[j, i] += float(edge.weight)
        return matrix

    def neighbors(self, ticker: str, *, limit: int = 6) -> list[dict[str, Any]]:
        symbol = ticker.upper()
        scored: dict[str, dict[str, Any]] = {}
        for edge in self.edges:
            other = None
            if edge.source == symbol:
                other = edge.target
            elif edge.target == symbol:
                other = edge.source
            if other is None:
                continue
            row = scored.setdefault(other, {"ticker": other, "weight": 0.0, "kinds": []})
            row["weight"] += float(edge.weight)
            if edge.kind not in row["kinds"]:
                row["kinds"].append(edge.kind)
        ranked = sorted(scored.values(), key=lambda item: item["weight"], reverse=True)
        for row in ranked:
            row["weight"] = round(float(row["weight"]), 4)
        return ranked[:limit]


def _add_edge(bucket: dict[tuple[str, str, str], float], a: str, b: str, kind: str, weight: float) -> None:
    if a == b or weight <= 0:
        return
    left, right = (a, b) if a < b else (b, a)
    key = (left, right, kind)
    bucket[key] = bucket.get(key, 0.0) + float(weight)


def build_company_graph(
    tickers: list[str],
    *,
    mappings: list[dict[str, Any]] | None = None,
    holdings: list[dict[str, Any]] | None = None,
    bars_by_ticker: dict[str, pd.DataFrame] | None = None,
    as_of: date | datetime | str | None = None,
    node_features: dict[str, dict[str, float]] | None = None,
    corr_threshold: float = 0.45,
) -> CompanyGraph:
    """Build an undirected company graph using only information available at ``as_of``."""
    symbols = []
    seen: set[str] = set()
    for raw in tickers:
        ticker = str(raw or "").strip().upper()
        if ticker and ticker not in seen:
            seen.add(ticker)
            symbols.append(ticker)
    cutoff = _as_date(as_of)
    mapping_by_ticker = {
        str(row.get("ticker") or "").upper(): row
        for row in (mappings or [])
        if str(row.get("ticker") or "").strip()
    }
    weights: dict[tuple[str, str, str], float] = {}

    for i, left in enumerate(symbols):
        left_map = mapping_by_ticker.get(left) or {}
        left_industry = str(left_map.get("industry") or "").strip().lower()
        left_sector = str(left_map.get("sector") or "").strip().lower()
        for right in symbols[i + 1 :]:
            right_map = mapping_by_ticker.get(right) or {}
            right_industry = str(right_map.get("industry") or "").strip().lower()
            right_sector = str(right_map.get("sector") or "").strip().lower()
            if left_industry and left_industry == right_industry:
                _add_edge(weights, left, right, "industry", 1.0)
            elif left_sector and left_sector == right_sector:
                _add_edge(weights, left, right, "sector", 0.55)

    holders: dict[str, set[str]] = {ticker: set() for ticker in symbols}
    for row in holdings or []:
        ticker = str(row.get("issuer_ticker") or row.get("ticker") or "").upper()
        if ticker not in holders:
            continue
        filed = _as_date(row.get("filing_date"))
        if cutoff is not None and filed is not None and filed > cutoff:
            continue
        manager = str(row.get("manager_cik") or row.get("manager_name") or "").strip()
        if manager:
            holders[ticker].add(manager)
    for i, left in enumerate(symbols):
        left_holders = holders[left]
        if not left_holders:
            continue
        for right in symbols[i + 1 :]:
            right_holders = holders[right]
            if not right_holders:
                continue
            union = left_holders | right_holders
            if not union:
                continue
            overlap = len(left_holders & right_holders) / len(union)
            if overlap > 0:
                _add_edge(weights, left, right, "holder_overlap", overlap)

    if bars_by_ticker:
        returns: dict[str, pd.Series] = {}
        for ticker in symbols:
            frame = bars_by_ticker.get(ticker)
            if frame is None or frame.empty or "close" not in frame.columns:
                continue
            series = frame["close"].astype(float).pct_change().dropna()
            if cutoff is not None:
                stamp = pd.Timestamp(cutoff)
                if series.index.tz is not None and stamp.tzinfo is None:
                    stamp = stamp.tz_localize("UTC")
                series = series.loc[series.index <= stamp]
            if len(series) >= 20:
                returns[ticker] = series.tail(60)
        names = [ticker for ticker in symbols if ticker in returns]
        for i, left in enumerate(names):
            for right in names[i + 1 :]:
                joined = pd.concat([returns[left], returns[right]], axis=1, join="inner").dropna()
                if len(joined) < 20:
                    continue
                corr = float(joined.iloc[:, 0].corr(joined.iloc[:, 1]))
                if corr == corr and abs(corr) >= corr_threshold:
                    _add_edge(weights, left, right, "correlation", abs(corr))

    edges = [
        GraphEdge(source=left, target=right, weight=weight, kind=kind)
        for (left, right, kind), weight in sorted(weights.items())
    ]
    return CompanyGraph(tickers=symbols, edges=edges, node_features=dict(node_features or {}))


def graph_feature_dict(graph: CompanyGraph, ticker: str) -> dict[str, float]:
    symbol = ticker.upper()
    neighbors = graph.neighbors(symbol, limit=50)
    degree = float(len(neighbors))
    weight_sum = float(sum(item["weight"] for item in neighbors))
    peer_return = 0.0
    peer_count = 0
    for item in neighbors:
        features = graph.node_features.get(item["ticker"]) or {}
        value = features.get("return_5d")
        if value is None:
            continue
        peer_return += float(value)
        peer_count += 1
    return {
        "graph_degree": degree,
        "graph_weight": weight_sum,
        "graph_peer_return_5d": (peer_return / peer_count) if peer_count else 0.0,
        "graph_holder_overlap": float(
            sum(edge.weight for edge in graph.edges if edge.kind == "holder_overlap" and symbol in {edge.source, edge.target})
        ),
    }
