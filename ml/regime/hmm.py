"""Gaussian HMM for latent market-state and next-state prediction."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

STATE_NAMES = ("BEAR", "SIDEWAYS", "BULL", "HIGH_VOL")
_MIN_OBS = 40
_VAR_FLOOR = 1e-6


def _logsumexp(values: np.ndarray, axis: int | None = None) -> np.ndarray:
    peak = np.max(values, axis=axis, keepdims=True)
    peak = np.where(np.isfinite(peak), peak, 0.0)
    summed = np.log(np.sum(np.exp(values - peak), axis=axis, keepdims=True) + 1e-300) + peak
    if axis is None:
        return np.asarray(summed).reshape(())
    return np.squeeze(summed, axis=axis)


def observations_from_ohlcv(ohlcv: pd.DataFrame) -> np.ndarray:
    """Return/volatility observation matrix aligned to completed bars."""
    if ohlcv.empty or "close" not in ohlcv.columns:
        return np.zeros((0, 2), dtype=float)
    close = ohlcv["close"].astype(float)
    ret = close.pct_change()
    vol = ret.rolling(10, min_periods=5).std()
    frame = pd.concat({"ret": ret, "vol": vol}, axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    if frame.empty:
        return np.zeros((0, 2), dtype=float)
    return frame.to_numpy(dtype=float)


def _fallback_from_rules(ohlcv: pd.DataFrame) -> dict[str, Any]:
    from ml.regime import classify_market_regime

    rule = classify_market_regime(ohlcv)
    label = str(rule.get("regime") or "UNKNOWN")
    mapped = {
        "BULL": "BULL",
        "BEAR": "BEAR",
        "SIDEWAYS": "SIDEWAYS",
        "HIGH_VOLATILITY": "HIGH_VOL",
        "LOW_VOLATILITY": "SIDEWAYS",
    }.get(label, "SIDEWAYS")
    posteriors = {name: 0.08 for name in STATE_NAMES}
    posteriors[mapped] = 0.76
    next_probs = dict(posteriors)
    next_state = max(next_probs, key=next_probs.get)
    return {
        "available": False,
        "method": "rule_fallback",
        "current_state": mapped,
        "next_state": next_state,
        "next_state_probability": float(next_probs[next_state]),
        "posteriors": posteriors,
        "next_state_probs": next_probs,
        "rule_regime": label,
        "n_obs": 0,
    }


class GaussianHMM:
    """Diagonal-covariance Gaussian HMM trained with Baum-Welch."""

    def __init__(self, n_states: int = 4, n_iter: int = 18, seed: int = 42) -> None:
        self.n_states = int(n_states)
        self.n_iter = int(n_iter)
        self.seed = int(seed)
        self.startprob_: np.ndarray | None = None
        self.transmat_: np.ndarray | None = None
        self.means_: np.ndarray | None = None
        self.vars_: np.ndarray | None = None

    def fit(self, observations: np.ndarray) -> "GaussianHMM":
        x = np.asarray(observations, dtype=float)
        if x.ndim != 2 or len(x) < self.n_states * 4:
            raise ValueError("insufficient observations for HMM")
        rng = np.random.default_rng(self.seed)
        n_states = self.n_states
        order = np.argsort(x[:, 0])
        chunks = np.array_split(order, n_states)
        means = np.vstack([x[idx].mean(axis=0) if len(idx) else x.mean(axis=0) for idx in chunks])
        variances = np.vstack(
            [np.maximum(x[idx].var(axis=0), _VAR_FLOOR) if len(idx) else np.maximum(x.var(axis=0), _VAR_FLOOR) for idx in chunks]
        )
        start = np.full(n_states, 1.0 / n_states)
        trans = np.full((n_states, n_states), 0.08 / max(n_states - 1, 1))
        np.fill_diagonal(trans, 0.92)
        trans /= trans.sum(axis=1, keepdims=True)

        for _ in range(self.n_iter):
            log_emit = self._log_emission(x, means, variances)
            log_start = np.log(start + 1e-300)
            log_trans = np.log(trans + 1e-300)
            log_alpha = self._forward(log_emit, log_start, log_trans)
            log_beta = self._backward(log_emit, log_trans)
            log_gamma = log_alpha + log_beta
            log_gamma -= _logsumexp(log_gamma, axis=1)[:, None]
            gamma = np.exp(log_gamma)
            xi_sum = np.zeros((n_states, n_states), dtype=float)
            for t in range(len(x) - 1):
                log_xi = (
                    log_alpha[t][:, None]
                    + log_trans
                    + log_emit[t + 1][None, :]
                    + log_beta[t + 1][None, :]
                )
                log_xi -= _logsumexp(log_xi.reshape(-1))
                xi_sum += np.exp(log_xi)
            start = gamma[0] + 1e-3
            start /= start.sum()
            trans = xi_sum + 1e-3
            trans /= trans.sum(axis=1, keepdims=True)
            weights = gamma.sum(axis=0) + 1e-6
            means = (gamma.T @ x) / weights[:, None]
            for state in range(n_states):
                delta = x - means[state]
                variances[state] = np.maximum((gamma[:, state][:, None] * delta * delta).sum(axis=0) / weights[state], _VAR_FLOOR)
            # Keep a tiny jitter so identical regimes do not collapse.
            means += rng.normal(0.0, 1e-9, size=means.shape)

        self.startprob_ = start
        self.transmat_ = trans
        self.means_ = means
        self.vars_ = variances
        return self

    def posteriors(self, observations: np.ndarray, *, filtered: bool = False) -> np.ndarray:
        if self.means_ is None or self.vars_ is None or self.startprob_ is None or self.transmat_ is None:
            raise RuntimeError("HMM is not trained")
        x = np.asarray(observations, dtype=float)
        log_emit = self._log_emission(x, self.means_, self.vars_)
        log_alpha = self._forward(log_emit, np.log(self.startprob_ + 1e-300), np.log(self.transmat_ + 1e-300))
        if filtered:
            log_alpha = log_alpha - _logsumexp(log_alpha, axis=1)[:, None]
            return np.exp(log_alpha)
        log_beta = self._backward(log_emit, np.log(self.transmat_ + 1e-300))
        log_gamma = log_alpha + log_beta
        log_gamma -= _logsumexp(log_gamma, axis=1)[:, None]
        return np.exp(log_gamma)

    @staticmethod
    def _log_emission(x: np.ndarray, means: np.ndarray, variances: np.ndarray) -> np.ndarray:
        # (T, K)
        diff = x[:, None, :] - means[None, :, :]
        log_det = np.sum(np.log(variances), axis=1)
        quad = np.sum((diff * diff) / variances[None, :, :], axis=2)
        dim = x.shape[1]
        return -0.5 * (dim * np.log(2.0 * np.pi) + log_det[None, :] + quad)

    @staticmethod
    def _forward(log_emit: np.ndarray, log_start: np.ndarray, log_trans: np.ndarray) -> np.ndarray:
        n_obs, n_states = log_emit.shape
        log_alpha = np.zeros((n_obs, n_states), dtype=float)
        log_alpha[0] = log_start + log_emit[0]
        for t in range(1, n_obs):
            log_alpha[t] = log_emit[t] + _logsumexp(log_alpha[t - 1][:, None] + log_trans, axis=0)
        return log_alpha

    @staticmethod
    def _backward(log_emit: np.ndarray, log_trans: np.ndarray) -> np.ndarray:
        n_obs, n_states = log_emit.shape
        log_beta = np.zeros((n_obs, n_states), dtype=float)
        for t in range(n_obs - 2, -1, -1):
            log_beta[t] = _logsumexp(log_trans + log_emit[t + 1] + log_beta[t + 1], axis=1)
        return log_beta


def _label_states(means: np.ndarray) -> dict[int, str]:
    """Map anonymous HMM states onto BEAR / SIDEWAYS / BULL / HIGH_VOL."""
    labels: dict[int, str] = {}
    vol_cut = max(0.018, float(np.percentile(means[:, 1], 75)))
    high_vol = int(np.argmax(means[:, 1]))
    for idx, (ret, vol) in enumerate(means):
        if idx == high_vol and float(vol) >= vol_cut:
            labels[idx] = "HIGH_VOL"
        elif float(ret) >= 0.0015:
            labels[idx] = "BULL"
        elif float(ret) <= -0.0015:
            labels[idx] = "BEAR"
        else:
            labels[idx] = "SIDEWAYS"
    return labels


def _named_probs(values: np.ndarray, labels: dict[int, str]) -> dict[str, float]:
    out = {name: 0.0 for name in STATE_NAMES}
    for idx, prob in enumerate(values):
        name = labels.get(idx, "SIDEWAYS")
        out[name] = out.get(name, 0.0) + float(prob)
    total = sum(out.values()) or 1.0
    return {name: out[name] / total for name in STATE_NAMES}


def hmm_feature_dict(payload: dict[str, Any]) -> dict[str, float]:
    """Numeric HMM columns for ranker / GNN node features."""
    posteriors = payload.get("posteriors") or {}
    next_probs = payload.get("next_state_probs") or {}
    features: dict[str, float] = {}
    for name in STATE_NAMES:
        key = name.lower()
        features[f"hmm_p_{key}"] = float(posteriors.get(name, 0.0) or 0.0)
        features[f"hmm_next_p_{key}"] = float(next_probs.get(name, 0.0) or 0.0)
    features["hmm_next_confidence"] = float(payload.get("next_state_probability") or 0.0)
    return features


def _payload_from_probs(
    posteriors: dict[str, float],
    next_probs: dict[str, float],
    *,
    n_obs: int,
    available: bool = True,
    method: str = "gaussian_hmm",
) -> dict[str, Any]:
    current_state = max(posteriors, key=posteriors.get)
    next_state = max(next_probs, key=next_probs.get)
    return {
        "available": available,
        "method": method,
        "current_state": current_state,
        "next_state": next_state,
        "next_state_probability": float(next_probs[next_state]),
        "posteriors": posteriors,
        "next_state_probs": next_probs,
        "n_obs": int(n_obs),
    }


def predict_state_path(ohlcv: pd.DataFrame, *, n_states: int = 4, n_iter: int = 12) -> pd.DataFrame:
    """Filtered/smoothed named-state probabilities aligned to observation dates."""
    close = ohlcv["close"].astype(float) if not ohlcv.empty and "close" in ohlcv.columns else pd.Series(dtype=float)
    ret = close.pct_change()
    vol = ret.rolling(10, min_periods=5).std()
    frame = pd.concat({"ret": ret, "vol": vol}, axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    columns = [f"hmm_p_{name.lower()}" for name in STATE_NAMES] + [f"hmm_next_p_{name.lower()}" for name in STATE_NAMES]
    if len(frame) < _MIN_OBS:
        return pd.DataFrame(columns=columns)
    try:
        model = GaussianHMM(n_states=n_states, n_iter=n_iter).fit(frame.to_numpy(dtype=float))
        gamma = model.posteriors(frame.to_numpy(dtype=float), filtered=True)
        labels = _label_states(model.means_)
        rows = []
        for i in range(len(frame)):
            posteriors = _named_probs(gamma[i], labels)
            next_probs = _named_probs(gamma[i] @ model.transmat_, labels)
            row = {f"hmm_p_{name.lower()}": posteriors[name] for name in STATE_NAMES}
            row.update({f"hmm_next_p_{name.lower()}": next_probs[name] for name in STATE_NAMES})
            row["hmm_next_confidence"] = max(next_probs.values())
            rows.append(row)
        return pd.DataFrame(rows, index=frame.index)
    except Exception:
        return pd.DataFrame(columns=columns)


def predict_next_state(ohlcv: pd.DataFrame, *, n_states: int = 4, n_iter: int = 18) -> dict[str, Any]:
    """Fit an HMM on ``ohlcv`` and return current plus next-state probabilities."""
    observations = observations_from_ohlcv(ohlcv)
    if len(observations) < _MIN_OBS:
        return _fallback_from_rules(ohlcv)
    try:
        model = GaussianHMM(n_states=n_states, n_iter=n_iter).fit(observations)
        gamma = model.posteriors(observations)
        labels = _label_states(model.means_)
        current = gamma[-1]
        next_raw = current @ model.transmat_
        posteriors = _named_probs(current, labels)
        next_probs = _named_probs(next_raw, labels)
        payload = _payload_from_probs(posteriors, next_probs, n_obs=len(observations))
        mean_named = {name: 0.0 for name in STATE_NAMES}
        for row in gamma:
            named = _named_probs(row, labels)
            for name in STATE_NAMES:
                mean_named[name] += named[name]
        payload["mean_posteriors"] = {name: mean_named[name] / len(gamma) for name in STATE_NAMES}
        return payload
    except Exception:
        return _fallback_from_rules(ohlcv)
