"""Typed errors for the GuruOwl desktop bridge HTTP client."""
from __future__ import annotations

import json


class DesktopApiError(Exception):
    """HTTP or protocol failure talking to GuruOwl."""

    def __init__(
        self,
        status: int,
        message: str,
        *,
        body: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        self.status = status
        self.message = message
        self.body = body
        self.retry_after = retry_after
        super().__init__(f"HTTP {status}: {message}")

    @property
    def is_unauthorized(self) -> bool:
        return self.status == 401

    @property
    def is_too_large(self) -> bool:
        return self.status == 413

    @property
    def is_unavailable(self) -> bool:
        return self.status == 503

    @property
    def is_gone(self) -> bool:
        return self.status == 410

    @property
    def error_code(self) -> str | None:
        if not self.body:
            return None
        try:
            data = json.loads(self.body)
        except (ValueError, TypeError):
            return None
        if isinstance(data, dict):
            code = data.get("error_code")
            if isinstance(code, str) and code.strip():
                return code.strip()
        return None

    @property
    def is_reupload_required(self) -> bool:
        return (
            self.status == 409
            and self.error_code == "desktop.reupload_required"
        )

    @property
    def is_complete_retryable(self) -> bool:
        code = self.error_code
        return (
            (self.status == 503 and code == "desktop.complete_retry")
            or (
                self.status == 409
                and code in ("desktop.complete_in_progress", "desktop.parts_in_flight")
            )
        )


class UploadCancelled(Exception):
    """Raised when the caller cancels a multipart upload mid-flight."""
