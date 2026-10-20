"""Local persistence for desktopToken and per-profile collectionKey."""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from typing import Any, MutableMapping


TOKEN_FILENAME = "guruowl_desktop_token.json"
COLLECTION_KEY_PROFILE_FIELD = "guruowlCollectionKey"


@dataclass
class DesktopCredentials:
    desktop_token: str
    account_label: str = ""
    device_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "desktopToken": self.desktop_token,
            "accountLabel": self.account_label,
            "deviceName": self.device_name,
        }

    @classmethod
    def from_dict(cls, data: MappingLike) -> "DesktopCredentials":
        token = str(data.get("desktopToken") or data.get("desktop_token") or "")
        if not token:
            raise ValueError("missing desktopToken")
        return cls(
            desktop_token=token,
            account_label=str(
                data.get("accountLabel") or data.get("account_label") or ""
            ),
            device_name=str(
                data.get("deviceName") or data.get("device_name") or ""
            ),
        )


# Typing alias without importing Mapping (keep runtime light).
MappingLike = Any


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

    def load(self) -> DesktopCredentials | None:
        if not os.path.isfile(self._path):
            return None
        try:
            with open(self._path, encoding="utf-8") as fh:
                data = json.load(fh)
            return DesktopCredentials.from_dict(data)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def save(self, creds: DesktopCredentials) -> None:
        os.makedirs(self._dir, exist_ok=True)
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(creds.to_dict(), fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, self._path)

    def clear(self) -> None:
        try:
            os.remove(self._path)
        except FileNotFoundError:
            return
        except OSError:
            # Best-effort — leave orphaned file rather than crash unlink UI.
            return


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
