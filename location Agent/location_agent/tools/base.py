"""
HTTP 工具基础设施：统一请求、重试、错误映射。
"""

import logging
import os
import time
from functools import wraps
from typing import Any, Callable, Optional, TypeVar

import httpx

from .schemas import ToolError

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


class ToolCallError(Exception):
    def __init__(self, error: ToolError):
        super().__init__(error.message)
        self.error = error
        self.retryable = error.retryable


def with_retry(max_attempts: int = 3, retryable_codes: tuple[int, ...] = (429, 502, 503, 504)):
    def decorator(fn: F) -> F:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            last_exc: Optional[Exception] = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except ToolCallError as e:
                    if not e.retryable or attempt == max_attempts:
                        raise
                    last_exc = e
                    wait = 2 ** (attempt - 1)
                    logger.warning("retry tool=%s attempt=%d/%d in %ds", fn.__name__, attempt, max_attempts, wait)
                    time.sleep(wait)
            raise last_exc  # type: ignore[misc]
        return wrapper  # type: ignore[return-value]
    return decorator


def call_api(
    method: str,
    url: str,
    *,
    params: Optional[dict] = None,
    json_body: Optional[dict] = None,
    headers: Optional[dict] = None,
    timeout: float = 10.0,
) -> dict:
    start = time.monotonic()
    try:
        response = httpx.request(
            method,
            url,
            params=params,
            json=json_body,
            headers=headers or {},
            timeout=timeout,
            follow_redirects=True,
        )
    except httpx.TimeoutException:
        logger.error("timeout url=%s", url)
        raise ToolCallError(ToolError(code="TIMEOUT", message="请求超时，请稍后重试", retryable=True))
    except httpx.RequestError as exc:
        logger.error("network_error url=%s error=%s", url, exc)
        raise ToolCallError(ToolError(code="NETWORK_ERROR", message="网络异常，请稍后重试", retryable=True))
    finally:
        logger.info("http %s %s elapsed_ms=%d", method, url, int((time.monotonic() - start) * 1000))

    if response.status_code == 200:
        return response.json()

    retryable = response.status_code in (429, 502, 503, 504)
    code_map = {400: "INVALID_PARAMS", 401: "UNAUTHORIZED", 403: "FORBIDDEN",
                404: "NOT_FOUND", 429: "RATE_LIMITED"}
    code = code_map.get(response.status_code, "SERVICE_ERROR")
    try:
        detail = response.json().get("message", response.text)
    except Exception:
        detail = response.text
    raise ToolCallError(ToolError(code=code, message=detail, retryable=retryable))
