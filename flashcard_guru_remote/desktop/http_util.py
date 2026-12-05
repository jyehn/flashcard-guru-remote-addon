"""Minimal JSON/binary HTTP helpers built on ``urllib.request``."""
from __future__ import annotations

import json
import math
import urllib.error
import urllib.request
from typing import Any, Mapping

from .errors import DesktopApiError

DEFAULT_TIMEOUT_S = 60.0
USER_AGENT = "FlashcardGuruRemote/0.2.0"


def _headers(
    *,
    token: str | None = None,
    content_type: str | None = None,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if content_type:
        hdrs["Content-Type"] = content_type
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if extra:
        hdrs.update(extra)
    return hdrs


def _read_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read()
    except Exception:
        return ""
    if not raw:
        return ""
    try:
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _message_from_body(status: int, body: str) -> str:
    if not body:
        return _default_status_message(status)
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        text = body.strip()
        return text or _default_status_message(status)
    if isinstance(data, dict):
        for key in ("message", "error", "detail", "reason"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return body.strip() or _default_status_message(status)


def _default_status_message(status: int) -> str:
    if status == 401:
        return "Session expired. Please pair again."
    if status == 413:
        return "Package too large."
    if status == 503:
        return "GuruOwl is temporarily unavailable. Try again later."
    if status == 410:
        return "This pairing code has expired."
    return f"Request failed ({status})."


def _parse_retry_after(headers: Any) -> float | None:
    if headers is None:
        return None
    raw = headers.get("Retry-After")
    if not isinstance(raw, str):
        return None
    try:
        seconds = float(raw.strip())
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return min(seconds, 60.0)


def request_json(
    method: str,
    url: str,
    *,
    body: Mapping[str, Any] | None = None,
    token: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
) -> Any:
    data = None
    content_type = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        content_type = "application/json"

    req = urllib.request.Request(
        url,
        data=data,
        headers=_headers(token=token, content_type=content_type),
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return None
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = _read_error_body(exc)
        raise DesktopApiError(
            int(exc.code),
            _message_from_body(int(exc.code), err_body),
            body=err_body or None,
            retry_after=_parse_retry_after(getattr(exc, "headers", None)),
        ) from exc
    except urllib.error.URLError as exc:
        raise DesktopApiError(0, f"Network error: {exc.reason}") from exc


def put_bytes(
    url: str,
    payload: bytes,
    *,
    token: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    content_type: str = "application/octet-stream",
) -> None:
    req = urllib.request.Request(
        url,
        data=payload,
        headers=_headers(token=token, content_type=content_type),
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        err_body = _read_error_body(exc)
        raise DesktopApiError(
            int(exc.code),
            _message_from_body(int(exc.code), err_body),
            body=err_body or None,
            retry_after=_parse_retry_after(getattr(exc, "headers", None)),
        ) from exc
    except urllib.error.URLError as exc:
        raise DesktopApiError(0, f"Network error: {exc.reason}") from exc
