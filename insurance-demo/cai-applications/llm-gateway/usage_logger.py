#!/usr/bin/env python3
"""LiteLLM custom callback — append one JSON line per call to the gateway usage log.

Loaded by config.yaml as ``callbacks: ["usage_logger.gateway_logger_instance"]``.
llm-gateway-ui reads the same file. DB-free: the log IS the data source, the same
pattern agent-monitor-ui uses for the evidence log.

A logging error must never break a model call, so every handler is wrapped in try/except.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from litellm.integrations.custom_logger import CustomLogger
except Exception:  # pragma: no cover — lets the dashboard import limits without litellm
    class CustomLogger:  # type: ignore
        pass

LOG_PATH = Path(
    os.getenv("LLM_GATEWAY_USAGE_LOG", "/home/cdsw/llm-gateway/usage_log.jsonl")
).expanduser()

# Per-model caps, mirrored from config.yaml, so each log line carries the limits the
# dashboard shows. Override with env LLM_GATEWAY_LIMITS (JSON) if you change the config.
DEFAULT_LIMITS: dict[str, dict[str, float]] = {
    "medishield-gateway-1": {"rpm": 8, "tpm": 16000, "max_budget_usd": 20.0},
    "medishield-gateway-2": {"rpm": 12, "tpm": 24000, "max_budget_usd": 20.0},
    "medishield-gateway-3": {"rpm": 12, "tpm": 24000, "max_budget_usd": 20.0},
}


def limits_map() -> dict[str, dict[str, float]]:
    raw = os.getenv("LLM_GATEWAY_LIMITS", "").strip()
    if not raw:
        return DEFAULT_LIMITS
    try:
        return json.loads(raw)
    except Exception:
        return DEFAULT_LIMITS


_LOCK = threading.Lock()


def _write(record: dict[str, Any]) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, default=str)
        with _LOCK:
            with LOG_PATH.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception as exc:  # never break the proxy because logging failed
        print(f"WARN: gateway usage log not written ({LOG_PATH}): {exc}")


def _ms(start: Any, end: Any) -> int | None:
    try:
        return int((end - start).total_seconds() * 1000)
    except Exception:
        return None


def _classify_failure(kwargs: dict[str, Any]) -> tuple[str, int]:
    """Return (status, http_status) for a failed call."""
    exc = kwargs.get("exception")
    code = getattr(exc, "status_code", None)
    text = str(exc or "").lower()
    if code == 429 or "ratelimit" in type(exc).__name__.lower() or "rate limit" in text:
        return "rate_limited", 429
    if "budget" in text or "exceeded" in text:
        return "budget_exceeded", 429
    return "error", int(code or 500)


class GatewayUsageLogger(CustomLogger):
    """Logs success and failure (including 429 rate-limit / budget) events."""

    def _record(
        self, kwargs: dict[str, Any], response_obj: Any, start: Any, end: Any,
        status: str, http_status: int,
    ) -> dict[str, Any]:
        slo = kwargs.get("standard_logging_object") or {}
        model = slo.get("model") or kwargs.get("model") or "unknown"
        meta = kwargs.get("litellm_params", {}).get("metadata", {}) or {}
        agent = (
            slo.get("model_group")
            or meta.get("user_api_key_alias")
            or model
        )

        usage = {}
        try:
            usage = getattr(response_obj, "usage", None).__dict__  # type: ignore[union-attr]
        except Exception:
            usage = response_obj.get("usage", {}) if isinstance(response_obj, dict) else {}
        prompt_tokens = slo.get("prompt_tokens") or usage.get("prompt_tokens")
        completion_tokens = slo.get("completion_tokens") or usage.get("completion_tokens")
        total_tokens = (
            slo.get("total_tokens")
            or usage.get("total_tokens")
            or ((prompt_tokens or 0) + (completion_tokens or 0))
        )
        cost = slo.get("response_cost")
        if cost is None:
            cost = kwargs.get("response_cost")

        caps = limits_map().get(agent, {})
        return {
            "ts": datetime.now(timezone.utc).isoformat(),
            "agent": agent,
            "model": model,
            "status": status,
            "http_status": http_status,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "cost_usd": round(float(cost), 6) if cost is not None else None,
            "latency_ms": _ms(start, end),
            "rpm_limit": caps.get("rpm"),
            "tpm_limit": caps.get("tpm"),
            "max_budget_usd": caps.get("max_budget_usd"),
        }

    # Sync hooks
    def log_success_event(self, kwargs, response_obj, start_time, end_time):
        _write(self._record(kwargs, response_obj, start_time, end_time, "success", 200))

    def log_failure_event(self, kwargs, response_obj, start_time, end_time):
        status, http = _classify_failure(kwargs)
        _write(self._record(kwargs, response_obj, start_time, end_time, status, http))

    # Async hooks (proxy runs async)
    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        _write(self._record(kwargs, response_obj, start_time, end_time, "success", 200))

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        status, http = _classify_failure(kwargs)
        _write(self._record(kwargs, response_obj, start_time, end_time, status, http))


gateway_logger_instance = GatewayUsageLogger()
