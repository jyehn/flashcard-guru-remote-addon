"""Host / Anki / add-on version helpers (no aqt import at module level)."""
from __future__ import annotations

import json
import os
import platform
import socket
import sys
from typing import Any


def detect_platform() -> str:
    """Return ``mac`` | ``win`` | ``linux`` for the link/start payload."""
    sysname = sys.platform
    if sysname == "darwin":
        return "mac"
    if sysname.startswith("win"):
        return "win"
    return "linux"


def detect_device_name() -> str:
    try:
        name = socket.gethostname() or ""
    except Exception:
        name = ""
    name = name.strip()
    if name:
        return name
    return {
        "mac": "Mac",
        "win": "Windows PC",
        "linux": "Linux PC",
    }.get(detect_platform(), "Computer")


def read_addon_version(manifest_path: str | None = None) -> str:
    path = manifest_path or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "manifest.json",
    )
    # Inside the installed/flattened add-on, manifest sits next to the package.
    candidates = [
        path,
        os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "manifest.json",
        ),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "manifest.json"),
    ]
    for candidate in candidates:
        candidate = os.path.normpath(candidate)
        if not os.path.isfile(candidate):
            continue
        try:
            with open(candidate, encoding="utf-8") as fh:
                data = json.load(fh)
            ver = data.get("human_version")
            if isinstance(ver, str) and ver:
                return ver
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    return "0.2.0"


def parse_anki_version_tuple(version: str) -> tuple[int, ...]:
    """Parse ``23.10``, ``24.11.1``, or legacy ``2.1.66`` into an int tuple."""
    parts: list[int] = []
    for piece in version.strip().split("."):
        digits = ""
        for ch in piece:
            if ch.isdigit():
                digits += ch
            else:
                break
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts) if parts else (0,)


def anki_supports_send_to_guruowl(version: str) -> bool:
    """Send to GuruOwl requires Anki 23.10+ (export + QueryOp APIs)."""
    tup = parse_anki_version_tuple(version)
    if not tup:
        return False
    # Calendar versions: 23.10, 24.x, 25.x …
    if tup[0] >= 23:
        if tup[0] > 23:
            return True
        minor = tup[1] if len(tup) > 1 else 0
        return minor >= 10
    # Legacy 2.1.x never qualifies.
    return False


def detect_anki_version() -> str:
    """Best-effort Anki version string when running inside Anki."""
    try:
        from anki.buildinfo import version as build_version  # type: ignore

        if isinstance(build_version, str) and build_version:
            return build_version
    except Exception:
        pass
    try:
        import aqt  # type: ignore

        ver = getattr(aqt, "appVersion", None)
        if isinstance(ver, str) and ver:
            return ver
    except Exception:
        pass
    return "0"


def point_version_supports_send() -> bool:
    """Fallback check via Anki's integer pointVersion (231000 = 23.10)."""
    try:
        from anki.utils import pointVersion  # type: ignore

        return int(pointVersion()) >= 231000
    except Exception:
        return anki_supports_send_to_guruowl(detect_anki_version())
