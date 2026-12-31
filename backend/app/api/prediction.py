"""Hybrid prediction API routes."""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth import (
    BrokerCredentials,
    get_current_user,
    resolve_market_broker_credentials,
    use_trading_credentials,
)
from app.db import get_session
from app.dependencies import Services, enforce_rate_limit, get_services
from app.models import User
from app.services.providers import ProviderUnavailable


router = APIRouter(tags=["prediction"])
ServiceDep = Annotated[Services, Depends(get_services)]
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[User, Depends(get_current_user)]
_TICKER = re.compile(r"^[A-Za-z][A-Za-z.\-]{0,15}$")


class RankingRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list)
    horizon: str = "5d"
    symbol: str | None = None


def _ticker(symbol: str) -> str:
    value = symbol.strip().upper()
    if not _TICKER.fullmatch(value):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid ticker")
    return value


def _prediction_service(services: Services):
    service = getattr(services, "prediction", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Prediction service unavailable",
        )
    return service


def _safe_exception_detail(exc: BaseException) -> str:
    """Return a short, non-sensitive detail for API clients."""
    message = str(exc).strip()
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        missing = getattr(exc, "name", None) or message or type(exc).__name__
        return (
            f"Prediction dependency missing ({missing}). "
            "Install backend/requirements.txt (includes xgboost) and restart the API."
        )
    if message and len(message) <= 240:
        return f"Prediction failed: {type(exc).__name__}: {message}"
    return f"Prediction failed: {type(exc).__name__}"


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ProviderUnavailable as exc:
        message = str(exc) or "Provider unavailable"
        # Surface missing Settings keys clearly (same wording users already see).
        if "credentials are not configured" in message.casefold():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Configure Alpaca paper credentials in Settings before loading hybrid prediction",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"provider": exc.provider, "message": message},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except (ImportError, ModuleNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_safe_exception_detail(exc),
        ) from exc
    except Exception as exc:  # pragma: no cover - defensive
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_safe_exception_detail(exc),
        ) from exc


def _prediction_with_credentials(
    credentials: BrokerCredentials | None,
    function: Any,
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Run prediction under saved Alpaca keys resolved on the request thread."""
    with use_trading_credentials(credentials):
        return _call(function, *args, **kwargs)


async def _run_prediction(
    user: User,
    session: Session,
    services: Services,
    function: Any,
    *args: Any,
    **kwargs: Any,
) -> Any:
    # Resolve credentials before threadpool so DB access stays on the request thread
    # (same keys overview/chart already use via market_provider_call).
    credentials = resolve_market_broker_credentials(session, services.settings, user)
    service = _prediction_service(services)
    enriched = await _enrich_feature_inputs(session, service, *args, **kwargs)
    result = await run_in_threadpool(
        _prediction_with_credentials,
        credentials,
        function,
        *args,
        **enriched,
    )
    return await _maybe_enrich_explanation(user, services, service, result)


async def _maybe_enrich_explanation(
    user: User,
    services: Services,
    service: Any,
    result: Any,
) -> Any:
    """Optionally narrate explanation with grounded OpenAI (MVP-7)."""
    if not isinstance(result, dict) or "explanation" not in result:
        return result
    from app.services.prediction_explanation import enrich_prediction_explanation

    llm_enabled = False
    engine = getattr(service, "engine", None)
    if engine is not None:
        llm_enabled = bool((engine.config.get("llm") or {}).get("enabled"))
    return await enrich_prediction_explanation(
        services.settings,
        user,
        result,
        llm_config_enabled=llm_enabled,
    )


async def _enrich_feature_inputs(
    session: Session,
    service: Any,
    *args: Any,
    **kwargs: Any,
) -> dict[str, Any]:
    """Prefetch SEC events + Finnhub metrics on the request thread when flags are on."""
    flags = service._feature_flags() if hasattr(service, "_feature_flags") else {}
    ticker = args[0] if args else kwargs.get("ticker")
    if not ticker:
        return kwargs

    out = dict(kwargs)
    if flags.get("sec") and "sec_events" not in out:
        out["sec_events"] = service.load_sec_event_dicts(session, str(ticker))
    if flags.get("fundamentals") and "fundamentals_metrics" not in out:
        out["fundamentals_metrics"] = await service.load_fundamentals_metrics(str(ticker))
    if flags.get("government") and "government_events" not in out:
        out["government_events"] = service.load_government_event_dicts(session, str(ticker))
    return out


@router.get("/stocks/{ticker}/prediction")
async def get_prediction(
    ticker: str,
    services: ServiceDep,
    request: Request,
    user: UserDep,
    session: SessionDep,
    horizon: str = Query(default="5d", pattern=r"^(1d|5d|20d)$"),
    retrain: bool = Query(default=False),
) -> dict[str, Any]:
    enforce_rate_limit(
        request,
        "prediction",
        getattr(services.settings, "prediction_rate_limit_per_minute", 30),
    )
    service = _prediction_service(services)
    symbol = _ticker(ticker)
    return await _run_prediction(
        user,
        session,
        services,
        service.predict,
        symbol,
        horizon=horizon,
        retrain=retrain,
    )


@router.get("/stocks/{ticker}/features")
async def get_features(
    ticker: str,
    services: ServiceDep,
    request: Request,
    user: UserDep,
    session: SessionDep,
) -> dict[str, Any]:
    enforce_rate_limit(
        request,
        "prediction_features",
        getattr(services.settings, "prediction_rate_limit_per_minute", 30),
    )
    service = _prediction_service(services)
    symbol = _ticker(ticker)
    return await _run_prediction(user, session, services, service.features, symbol)


@router.get("/stocks/{ticker}/signals")
async def get_signals(
    ticker: str,
    services: ServiceDep,
    request: Request,
    user: UserDep,
    session: SessionDep,
    horizon: str = Query(default="5d", pattern=r"^(1d|5d|20d)$"),
) -> dict[str, Any]:
    enforce_rate_limit(
        request,
        "prediction_signals",
        getattr(services.settings, "prediction_rate_limit_per_minute", 30),
    )
    service = _prediction_service(services)
    symbol = _ticker(ticker)
    return await _run_prediction(
        user,
        session,
        services,
        service.signals,
        symbol,
        horizon=horizon,
    )


@router.get("/stocks/{ticker}/risk")
async def get_risk(
    ticker: str,
    services: ServiceDep,
    request: Request,
    user: UserDep,
    session: SessionDep,
    horizon: str = Query(default="5d", pattern=r"^(1d|5d|20d)$"),
) -> dict[str, Any]:
    enforce_rate_limit(
        request,
        "prediction_risk",
        getattr(services.settings, "prediction_rate_limit_per_minute", 30),
    )
    service = _prediction_service(services)
    symbol = _ticker(ticker)
    return await _run_prediction(
        user,
        session,
        services,
        service.risk,
        symbol,
        horizon=horizon,
    )


@router.get("/stocks/{ticker}/explanation")
async def get_explanation(
    ticker: str,
    services: ServiceDep,
    request: Request,
    user: UserDep,
    session: SessionDep,
    horizon: str = Query(default="5d", pattern=r"^(1d|5d|20d)$"),
) -> dict[str, Any]:
    enforce_rate_limit(
        request,
        "prediction_explanation",
        getattr(services.settings, "prediction_rate_limit_per_minute", 30),
    )
    service = _prediction_service(services)
    symbol = _ticker(ticker)
    return await _run_prediction(
        user,
        session,
        services,
        service.explanation,
        symbol,
        horizon=horizon,
    )


def _ranking_symbols(payload_symbols: list[str], current: str | None, session: Session, user: User) -> list[str]:
    from app.models import UserFavorite
    from app.services.prediction import _ensure_repo_root_on_path

    _ensure_repo_root_on_path()
    from ml.ranking import normalize_rank_symbols

    requested = [_ticker(item) for item in payload_symbols if str(item or "").strip()]
    extra: list[str] = []
    if current:
        extra.append(_ticker(current))
    if not requested:
        favorites = (
            session.query(UserFavorite)
            .filter(UserFavorite.user_id == user.id)
            .order_by(UserFavorite.created_at.asc())
            .all()
        )
        extra.extend(row.ticker for row in favorites)
    return normalize_rank_symbols(requested, extra=extra)


async def _run_ranking(
    user: User,
    session: Session,
    services: Services,
    request: Request,
    *,
    symbols: list[str],
    horizon: str,
    symbol: str | None,
) -> dict[str, Any]:
    enforce_rate_limit(
        request,
        "ranking",
        getattr(services.settings, "prediction_rate_limit_per_minute", 30),
    )
    if horizon not in {"1d", "5d", "20d"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid horizon")
    service = _prediction_service(services)
    tickers = _ranking_symbols(symbols, symbol, session, user)
    context = service.load_ranking_context(session, tickers) if hasattr(service, "load_ranking_context") else {}
    credentials = resolve_market_broker_credentials(session, services.settings, user)
    return await run_in_threadpool(
        _prediction_with_credentials,
        credentials,
        service.rank,
        tickers,
        horizon=horizon,
        mappings=context.get("mappings"),
        holdings=context.get("holdings"),
        accumulation=context.get("accumulation"),
    )


@router.get("/ranking")
async def get_ranking(
    services: ServiceDep,
    request: Request,
    user: UserDep,
    session: SessionDep,
    horizon: str = Query(default="5d", pattern=r"^(1d|5d|20d)$"),
    symbol: str | None = Query(default=None),
    symbols: str | None = Query(default=None),
) -> dict[str, Any]:
    parsed = [item.strip() for item in (symbols or "").split(",") if item.strip()]
    return await _run_ranking(
        user,
        session,
        services,
        request,
        symbols=parsed,
        horizon=horizon,
        symbol=symbol,
    )


@router.post("/ranking")
async def post_ranking(
    payload: RankingRequest,
    services: ServiceDep,
    request: Request,
    user: UserDep,
    session: SessionDep,
) -> dict[str, Any]:
    return await _run_ranking(
        user,
        session,
        services,
        request,
        symbols=list(payload.symbols or []),
        horizon=payload.horizon or "5d",
        symbol=payload.symbol,
    )
