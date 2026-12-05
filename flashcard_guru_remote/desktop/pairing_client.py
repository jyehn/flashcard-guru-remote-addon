"""GuruOwl device-link pairing client (RFC-024 §4.2).

Pure Python + urllib — no aqt dependency.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from .errors import DesktopApiError
from .http_util import request_json


@dataclass(frozen=True)
class LinkStart:
    link_code: str
    poll_token: str
    expires_at: str
    link_url: str

    @property
    def display_code(self) -> str:
        """Format ``K7Q4M2XD`` as ``K7Q4-M2XD`` for the dialog."""
        code = self.link_code.replace("-", "").upper()
        if len(code) == 8:
            return f"{code[:4]}-{code[4:]}"
        return self.link_code


@dataclass(frozen=True)
class PollResult:
    status: str  # pending | approved
    desktop_token: str | None = None
    account_label: str | None = None

    @property
    def approved(self) -> bool:
        return self.status == "approved"


@dataclass(frozen=True)
class MeInfo:
    account_label: str
    device_name: str


class DesktopPairingClient:
    """Talks to ``/api/desktop/link/*`` and ``/api/desktop/me``."""

    def __init__(self, base_url: str, *, request_fn=request_json) -> None:
        self._base = base_url.rstrip("/")
        self._request = request_fn

    def start(
        self,
        *,
        device_name: str,
        platform: str,
        addon_version: str,
        anki_version: str,
    ) -> LinkStart:
        data = self._request(
            "POST",
            f"{self._base}/api/desktop/link/start",
            body={
                "deviceName": device_name,
                "platform": platform,
                "addonVersion": addon_version,
                "ankiVersion": anki_version,
            },
        )
        if not isinstance(data, dict):
            raise DesktopApiError(0, "Invalid start response")
        try:
            return LinkStart(
                link_code=str(data["linkCode"]),
                poll_token=str(data["pollToken"]),
                expires_at=str(data["expiresAt"]),
                link_url=str(data["linkUrl"]),
            )
        except KeyError as exc:
            raise DesktopApiError(0, f"Invalid start response: missing {exc}") from exc

    def poll(self, poll_token: str) -> PollResult:
        data = self._request(
            "POST",
            f"{self._base}/api/desktop/link/poll",
            body={"pollToken": poll_token},
        )
        if not isinstance(data, dict):
            raise DesktopApiError(0, "Invalid poll response")
        status = str(data.get("status", ""))
        if status == "pending":
            return PollResult(status="pending")
        if status == "approved":
            token = data.get("desktopToken")
            if not token:
                raise DesktopApiError(0, "Approved poll missing desktopToken")
            return PollResult(
                status="approved",
                desktop_token=str(token),
                account_label=str(data.get("accountLabel") or ""),
            )
        raise DesktopApiError(0, f"Unexpected poll status: {status!r}")

    def me(self, desktop_token: str) -> MeInfo:
        data = self._request(
            "GET",
            f"{self._base}/api/desktop/me",
            token=desktop_token,
        )
        if not isinstance(data, dict):
            raise DesktopApiError(0, "Invalid /me response")
        return MeInfo(
            account_label=str(data.get("accountLabel") or ""),
            device_name=str(data.get("deviceName") or ""),
        )

    def unlink(self, desktop_token: str) -> None:
        """Revoke the calling desktop token on the server."""
        self._request(
            "POST",
            f"{self._base}/api/desktop/unlink",
            body={},
            token=desktop_token,
        )

    def poll_until_approved(
        self,
        poll_token: str,
        *,
        interval_s: float = 2.0,
        timeout_s: float = 600.0,
        should_cancel: Callable[[], bool] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> PollResult:
        """Poll every ``interval_s`` until approved, cancelled, or timed out.

        Raises ``DesktopApiError`` with status 410 on expiry / timeout.
        """
        deadline = monotonic_fn() + timeout_s
        while True:
            if should_cancel is not None and should_cancel():
                raise DesktopApiError(0, "Pairing cancelled")
            result = self.poll(poll_token)
            if result.approved:
                return result
            if monotonic_fn() >= deadline:
                raise DesktopApiError(410, "Pairing timed out. Start again.")
            sleep_fn(interval_s)
