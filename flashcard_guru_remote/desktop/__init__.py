"""Send to GuruOwl — desktop bridge (RFC-024 Phase 1).

Pure-Python clients (pairing, upload, sidecar) live here so they can be
unit-tested without aqt. Qt UI is in ``ui_send_dialog.py``.
"""
from __future__ import annotations

from .errors import DesktopApiError, UploadCancelled
from .pairing_client import DesktopPairingClient, LinkStart, PollResult
from .store import TokenStore, get_or_create_collection_key
from .uploader import DesktopUploader, UploadProgress

__all__ = [
    "DesktopApiError",
    "DesktopPairingClient",
    "DesktopUploader",
    "LinkStart",
    "PollResult",
    "TokenStore",
    "UploadCancelled",
    "UploadProgress",
    "get_or_create_collection_key",
]
