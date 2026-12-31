"""Tiny GCN that marks company nodes from graph structure and features."""

from __future__ import annotations

from typing import Any

import numpy as np

from ml.graph.company_graph import CompanyGraph

FEATURE_KEYS = (
    "return_5d",
    "return_20d",
    "rolling_volatility",
    "hmm_p_bull",
    "hmm_p_bear",
    "hmm_p_high_vol",
    "hmm_next_p_bull",
    "accumulation_score",
)


def _matrix(graph: CompanyGraph) -> tuple[np.ndarray, np.ndarray]:
    rows = []
    for ticker in graph.tickers:
        features = graph.node_features.get(ticker) or {}
        rows.append([float(features.get(key, 0.0) or 0.0) for key in FEATURE_KEYS])
    x = np.asarray(rows, dtype=float) if rows else np.zeros((0, len(FEATURE_KEYS)), dtype=float)
    if x.size:
        mean = x.mean(axis=0)
        std = x.std(axis=0)
        std = np.where(std < 1e-6, 1.0, std)
        x = (x - mean) / std
    adj = graph.adjacency()
    if adj.size:
        adj = adj + np.eye(adj.shape[0], dtype=float)
        degree = adj.sum(axis=1)
        inv_sqrt = np.zeros_like(degree)
        np.divide(1.0, np.sqrt(np.maximum(degree, 1e-6)), out=inv_sqrt)
        adj = inv_sqrt[:, None] * adj * inv_sqrt[None, :]
    return x, adj


def _minmax(values: np.ndarray) -> np.ndarray:
    if values.size == 0:
        return values
    lo = float(np.min(values))
    hi = float(np.max(values))
    if hi - lo < 1e-9:
        return np.full_like(values, 0.5)
    return (values - lo) / (hi - lo)


def _fallback_marks(graph: CompanyGraph, x: np.ndarray, adj: np.ndarray) -> dict[str, dict[str, Any]]:
    if len(graph.tickers) == 0:
        return {}
    smoothed = adj @ x if adj.size else x
    raw = smoothed[:, 0] + smoothed[:, 3] + smoothed[:, 6] - smoothed[:, 2]
    scores = _minmax(raw)
    marks: dict[str, dict[str, Any]] = {}
    for i, ticker in enumerate(graph.tickers):
        embedding = [round(float(v), 6) for v in smoothed[i, :4]]
        marks[ticker] = {
            "gnn_score": float(scores[i]),
            "embedding": embedding,
            "method": "neighbor_mean",
        }
    return marks


def mark_nodes(graph: CompanyGraph, *, hidden_dim: int = 8, epochs: int = 40, seed: int = 42) -> dict[str, dict[str, Any]]:
    """Return per-ticker GNN marks: score in [0, 1] plus a short embedding."""
    x, adj = _matrix(graph)
    if len(graph.tickers) == 0:
        return {}
    if len(graph.tickers) == 1:
        ticker = graph.tickers[0]
        return {ticker: {"gnn_score": 0.5, "embedding": [0.0] * min(4, hidden_dim), "method": "single_node"}}
    try:
        import torch
        from torch import nn
    except ImportError:
        return _fallback_marks(graph, x, adj)

    torch.manual_seed(seed)
    device = torch.device("cpu")
    xt = torch.tensor(x, dtype=torch.float32, device=device)
    at = torch.tensor(adj, dtype=torch.float32, device=device)
    target = torch.tensor(
        x[:, 0] + x[:, 3] + x[:, 6] - x[:, 2],
        dtype=torch.float32,
        device=device,
    )

    class TinyGCN(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.w1 = nn.Linear(x.shape[1], hidden_dim)
            self.w2 = nn.Linear(hidden_dim, hidden_dim)
            self.score = nn.Linear(hidden_dim, 1)
            self.decode = nn.Linear(hidden_dim, x.shape[1])

        def encode(self, features: torch.Tensor) -> torch.Tensor:
            hidden = torch.relu(at @ self.w1(features))
            return at @ self.w2(hidden)

        def forward(self, features: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
            embedding = self.encode(features)
            return embedding, self.score(embedding).squeeze(-1), self.decode(embedding)

    model = TinyGCN().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=0.05)
    model.train()
    for _ in range(max(1, int(epochs))):
        opt.zero_grad()
        embedding, score, recon = model(xt)
        loss = nn.functional.mse_loss(recon, xt) + 0.35 * nn.functional.mse_loss(score, target)
        loss.backward()
        opt.step()

    model.eval()
    with torch.no_grad():
        embedding, score, _recon = model(xt)
        raw = score.cpu().numpy()
        emb = embedding.cpu().numpy()
    scores = _minmax(raw)
    marks: dict[str, dict[str, Any]] = {}
    for i, ticker in enumerate(graph.tickers):
        marks[ticker] = {
            "gnn_score": float(scores[i]),
            "embedding": [round(float(v), 6) for v in emb[i, :4]],
            "method": "gcn",
        }
    return marks


def gnn_feature_dict(mark: dict[str, Any] | None) -> dict[str, float]:
    payload = mark or {}
    embedding = list(payload.get("embedding") or [])
    features = {"gnn_score": float(payload.get("gnn_score") or 0.0)}
    for i in range(4):
        features[f"gnn_emb_{i}"] = float(embedding[i]) if i < len(embedding) else 0.0
    return features
