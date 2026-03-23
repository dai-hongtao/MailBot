from __future__ import annotations

import time

import requests

from app.llm.http_client import request_with_local_bypass
from app.types import AppSettings


_AVAILABLE_MODELS: set[str] | None = None
_AVAILABLE_MODELS_EXPIRES_AT = 0.0
_FAILED_MODELS_UNTIL: dict[str, float] = {}
_CACHE_TTL_SECONDS = 60.0
_FAIL_COOLDOWN_SECONDS = 180.0


def resolve_candidate_models(settings: AppSettings, preferred: list[str]) -> list[str]:
    deduped_preferred = list(dict.fromkeys([candidate for candidate in preferred if candidate]))
    available = _load_available_models(settings)
    now = time.monotonic()
    healthy = [
        candidate
        for candidate in deduped_preferred
        if _FAILED_MODELS_UNTIL.get(candidate, 0.0) <= now
    ]
    if available is None:
        return healthy or deduped_preferred

    filtered = [candidate for candidate in healthy if candidate in available]
    return filtered or healthy or deduped_preferred


def mark_model_failed(model: str, *, cooldown_seconds: float = _FAIL_COOLDOWN_SECONDS) -> None:
    if not model:
        return
    _FAILED_MODELS_UNTIL[model] = time.monotonic() + cooldown_seconds


def mark_model_healthy(model: str) -> None:
    if not model:
        return
    _FAILED_MODELS_UNTIL.pop(model, None)


def is_model_available(settings: AppSettings, model: str) -> bool:
    if not model:
        return False
    available = _load_available_models(settings)
    if available is None:
        return False
    return model in available


def _load_available_models(settings: AppSettings) -> set[str] | None:
    global _AVAILABLE_MODELS
    global _AVAILABLE_MODELS_EXPIRES_AT

    now = time.monotonic()
    if _AVAILABLE_MODELS is not None and now < _AVAILABLE_MODELS_EXPIRES_AT:
        return _AVAILABLE_MODELS

    url = f"{settings.lm_studio_base_url.rstrip('/')}/models"
    try:
        response = request_with_local_bypass(
            "GET",
            url,
            headers={"Authorization": f"Bearer {settings.lm_studio_api_key}"},
            timeout=5,
        )
        response.raise_for_status()
        payload = response.json()
        _AVAILABLE_MODELS = {item.get("id") for item in payload.get("data", []) if item.get("id")}
        _AVAILABLE_MODELS_EXPIRES_AT = now + _CACHE_TTL_SECONDS
        return _AVAILABLE_MODELS
    except requests.RequestException:
        return _AVAILABLE_MODELS
