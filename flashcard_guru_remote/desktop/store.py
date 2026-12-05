"""Local persistence for desktopToken and per-profile collectionKey."""
from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass
from typing import Any, Callable, MutableMapping

from .errors import DesktopApiError


TOKEN_FILENAME = "guruowl_desktop_token.json"
COLLECTION_KEY_PROFILE_FIELD = "guruowlCollectionKey"


class AccountNotConfirmed(Exception):
    """Raised when a desktop token exists but the user has not confirmed the account."""


@dataclass
class DesktopCredentials:
    desktop_token: str
    account_label: str = ""
    device_name: str = ""
    # Set True only after the user confirms the linked account label post-pair.
    # Survives add-on upgrades via user_files/.
    account_confirmed: bool = False

    @property
    def can_upload(self) -> bool:
        return bool(self.desktop_token) and bool(self.account_confirmed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "desktopToken": self.desktop_token,
            "accountLabel": self.account_label,
            "deviceName": self.device_name,
            "accountConfirmed": bool(self.account_confirmed),
        }

    @classmethod
    def from_dict(cls, data: MappingLike) -> "DesktopCredentials":
        token = str(data.get("desktopToken") or data.get("desktop_token") or "")
        if not token:
            raise ValueError("missing desktopToken")
        confirmed_raw = data.get("accountConfirmed", data.get("account_confirmed", False))
        return cls(
            desktop_token=token,
            account_label=str(
                data.get("accountLabel") or data.get("account_label") or ""
            ),
            device_name=str(
                data.get("deviceName") or data.get("device_name") or ""
            ),
            account_confirmed=bool(confirmed_raw),
        )


# Typing alias without importing Mapping (keep runtime light).
MappingLike = Any

# Serialize store reads/writes/compare-and-delete within the same Anki process.
_STORE_LOCK = threading.Lock()


class TokenStore:
    """Read/write the desktop token under the add-on's ``user_files/``.

    ``user_files/`` survives add-on upgrades on AnkiWeb.
    """

    def __init__(self, user_files_dir: str) -> None:
        self._dir = user_files_dir
        self._path = os.path.join(user_files_dir, TOKEN_FILENAME)

    @property
    def path(self) -> str:
        return self._path

    def _load_unlocked(self) -> DesktopCredentials | None:
        if not os.path.isfile(self._path):
            return None
        try:
            with open(self._path, encoding="utf-8") as fh:
                data = json.load(fh)
            return DesktopCredentials.from_dict(data)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def _save_unlocked(self, creds: DesktopCredentials) -> None:
        os.makedirs(self._dir, exist_ok=True)
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(creds.to_dict(), fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, self._path)

    def _clear_unlocked(self) -> bool:
        try:
            os.remove(self._path)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            # Best-effort — report failure rather than crash unlink UI.
            return False

    def load(self) -> DesktopCredentials | None:
        with _STORE_LOCK:
            return self._load_unlocked()

    def save(self, creds: DesktopCredentials) -> None:
        with _STORE_LOCK:
            self._save_unlocked(creds)

    def clear(self) -> bool:
        """Remove stored credentials if present; return True iff removed."""
        with _STORE_LOCK:
            return self._clear_unlocked()

    def clear_if_token(self, expected_token: str) -> bool:
        """Clear stored credentials only when they still match ``expected_token``."""
        if not expected_token:
            return False
        with _STORE_LOCK:
            current = self._load_unlocked()
            if current is None or current.desktop_token != expected_token:
                return False
            return self._clear_unlocked()


def require_confirmed_credentials(
    creds: DesktopCredentials | None,
) -> DesktopCredentials:
    """Gate uploads: token must exist and the user must have confirmed the account."""
    if creds is None or not creds.desktop_token:
        raise AccountNotConfirmed("Not linked to a GuruOwl account.")
    if not creds.account_confirmed:
        raise AccountNotConfirmed(
            "Confirm this is your GuruOwl account before sending decks."
        )
    return creds


def confirm_linked_account(
    store: TokenStore,
    creds: DesktopCredentials,
) -> DesktopCredentials:
    """Mark the linked account as confirmed and persist (Yes, this is me)."""
    creds.account_confirmed = True
    store.save(creds)
    return creds


def reject_linked_account(
    store: TokenStore,
    creds: DesktopCredentials | None = None,
    *,
    revoke_fn: Callable[[str], None] | None = None,
    cleared_out: list[bool] | None = None,
) -> bool:
    """Revoke the desktop token on the server (when given) and clear local store."""
    target = creds if creds is not None else store.load()
    token = target.desktop_token if target is not None else ""
    cleared = False
    try:
        if revoke_fn is not None and token:
            try:
                revoke_fn(token)
            except DesktopApiError as exc:
                # 401/410 means the server already rejected this token; local wipe still finishes.
                if not exc.is_unauthorized and not exc.is_gone:
                    raise
    finally:
        if token:
            cleared = store.clear_if_token(token)
        elif creds is None:
            cleared = store.clear()
        if cleared_out is not None:
            cleared_out.append(cleared)
    return cleared


def get_or_create_collection_key(profile: MutableMapping[str, Any]) -> str:
    """Return the UUID for this Anki profile, creating it once if needed."""
    existing = profile.get(COLLECTION_KEY_PROFILE_FIELD)
    if isinstance(existing, str) and existing.strip():
        return existing.strip()
    key = str(uuid.uuid4())
    profile[COLLECTION_KEY_PROFILE_FIELD] = key
    return key


def default_user_files_dir(package_dir: str | None = None) -> str:
    """``<addon_package>/user_files`` next to this package's modules."""
    root = package_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "user_files")
