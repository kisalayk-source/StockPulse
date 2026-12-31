"""XGBoost learning-to-rank adapter for cross-sectional ticker ranking."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


class XGBoostRanker:
    name = "xgboost_ranker"
    version = "1.0"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = {
            "n_estimators": 40,
            "max_depth": 3,
            "learning_rate": 0.08,
            "subsample": 0.9,
            "colsample_bytree": 0.9,
            "reg_lambda": 1.0,
            "min_child_weight": 1,
            "objective": "rank:pairwise",
            "n_jobs": 1,
            "random_state": 42,
        }
        if params:
            self.params.update(params)
        self._model: Any | None = None
        self.feature_names: list[str] = []

    def train(self, dataset: pd.DataFrame, *, group_col: str = "query_id", target_col: str = "relevance") -> None:
        if target_col not in dataset.columns or group_col not in dataset.columns:
            raise ValueError("ranker dataset must include query_id and relevance")
        feature_frame = dataset.drop(columns=[target_col, group_col, "ticker", "forward_return"], errors="ignore")
        feature_frame = feature_frame.select_dtypes(include=[np.number]).replace([np.inf, -np.inf], np.nan).fillna(0.0)
        if feature_frame.empty or dataset[group_col].nunique() < 2:
            raise ValueError("insufficient ranking groups")
        try:
            from xgboost import XGBRanker
        except ImportError as exc:  # pragma: no cover
            missing = getattr(exc, "name", None) or "xgboost"
            raise RuntimeError(f"xgboost is not installed ({missing})") from exc

        ordered = dataset.sort_values(group_col)
        features = feature_frame.loc[ordered.index]
        labels = ordered[target_col].astype(float)
        groups = ordered.groupby(group_col, sort=False).size().tolist()
        self.feature_names = list(features.columns)
        model = XGBRanker(**self.params)
        model.fit(features[self.feature_names], labels, group=groups)
        self._model = model

    def score(self, features: pd.DataFrame | dict[str, float]) -> np.ndarray:
        if self._model is None:
            raise RuntimeError("ranker is not trained")
        frame = pd.DataFrame([features]) if isinstance(features, dict) else features.copy()
        aligned = pd.DataFrame(index=frame.index)
        for name in self.feature_names:
            aligned[name] = pd.to_numeric(frame[name], errors="coerce") if name in frame.columns else 0.0
        aligned = aligned.replace([np.inf, -np.inf], np.nan).fillna(0.0)
        return np.asarray(self._model.predict(aligned[self.feature_names]), dtype=float)
