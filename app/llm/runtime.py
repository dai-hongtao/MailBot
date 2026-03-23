from __future__ import annotations

import json
import subprocess
import threading
import time

import requests

from app.llm.http_client import request_with_local_bypass
from app.logging_utils import get_logger
from app.types import AppSettings


logger = get_logger("mailbot.lm_runtime")
_ENSURED_MODELS: dict[tuple[str, int], float] = {}
_ENSURE_LOCK = threading.Lock()


def load_model(settings: AppSettings, model: str | None = None) -> dict:
    target_model = (model or settings.lm_studio_model).strip()
    if not target_model:
        raise RuntimeError("未配置 LM Studio 模型")

    base_url = settings.lm_studio_base_url.rstrip("/")
    if base_url.endswith("/v1"):
        runtime_url = f"{base_url[:-3]}/api/v1/models/load"
    else:
        runtime_url = f"{base_url}/api/v1/models/load"

    payload = {
        "model": target_model,
        "context_length": settings.lm_studio_load_context_length,
    }
    logger.info(
        "LM runtime load start model=%s context_length=%s",
        target_model,
        settings.lm_studio_load_context_length,
    )
    response = request_with_local_bypass(
        "POST",
        runtime_url,
        headers={"Content-Type": "application/json"},
        json=payload,
        timeout=60,
    )
    response.raise_for_status()
    body = response.json()
    logger.info("LM runtime load done model=%s", target_model)
    return body


def ensure_model_loaded(settings: AppSettings, model: str | None = None) -> None:
    target_model = (model or settings.lm_studio_model).strip()
    if not target_model:
        return

    cache_key = (target_model, settings.lm_studio_load_context_length)
    with _ENSURE_LOCK:
        if cache_key in _ENSURED_MODELS:
            return

        if _loaded_model_matches_via_lms(settings, model=target_model):
            logger.info(
                "LM runtime load skipped model=%s reason=lms_ps_match context_length=%s",
                target_model,
                settings.lm_studio_load_context_length,
            )
            _ENSURED_MODELS[cache_key] = time.monotonic()
            return

        try:
            load_model(settings, model=target_model)
            _ENSURED_MODELS[cache_key] = time.monotonic()
        except requests.RequestException as exc:
            logger.warning("LM runtime auto-load skipped model=%s error=%s", target_model, exc)


def invalidate_loaded_model(settings: AppSettings, model: str | None = None) -> None:
    target_model = (model or settings.lm_studio_model).strip()
    if not target_model:
        return
    cache_key = (target_model, settings.lm_studio_load_context_length)
    with _ENSURE_LOCK:
        _ENSURED_MODELS.pop(cache_key, None)
    logger.info("LM runtime invalidated model=%s context_length=%s", target_model, settings.lm_studio_load_context_length)


def _loaded_model_matches_via_lms(settings: AppSettings, *, model: str) -> bool:
    payload = _load_lms_ps_json()
    if payload:
        return _match_loaded_model(payload, model=model, context_length=settings.lm_studio_load_context_length)
    return _match_loaded_model_from_table(settings, model=model)


def _load_lms_ps_json() -> list[dict]:
    try:
        result = subprocess.run(
            ["lms", "ps", "--json"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (subprocess.SubprocessError, FileNotFoundError):
        return []

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []

    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _match_loaded_model(payload: list[dict], *, model: str, context_length: int) -> bool:
    for item in payload:
        identifier = str(item.get("identifier", "")).strip()
        model_name = str(item.get("model", "")).strip()
        if model not in {identifier, model_name}:
            continue

        context = item.get("contextLength")
        if context is None:
            context = item.get("context")
        try:
            context_value = int(context)
        except (TypeError, ValueError):
            continue
        if context_value == context_length:
            return True
    return False


def _match_loaded_model_from_table(settings: AppSettings, *, model: str) -> bool:
    try:
        result = subprocess.run(
            ["lms", "ps"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (subprocess.SubprocessError, FileNotFoundError):
        return False

    lines = [line.rstrip() for line in result.stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        return False

    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        identifier = parts[0].strip()
        model_name = parts[1].strip()
        context = parts[-2].strip()
        if model not in {identifier, model_name}:
            continue
        try:
            context_value = int(context)
        except ValueError:
            continue
        if context_value == settings.lm_studio_load_context_length:
            return True
    return False
