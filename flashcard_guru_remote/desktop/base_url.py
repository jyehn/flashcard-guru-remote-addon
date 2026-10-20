"""Resolve the GuruOwl API base URL.

Default production host is ``https://guruowl.com``. Override via:

- environment variable ``GURUOWL_BASE_URL`` (highest priority)
- add-on config key ``guruowl_base_url``
"""
from __future__ import annotations

import os
from typing import Any, Mapping

DEFAULT_BASE_URL = "https://guruowl.com"
ENV_VAR = "GURUOWL_BASE_URL"
CONFIG_KEY = "guruowl_base_url"


def resolve_base_url(config: Mapping[str, Any] | None = None) -> str:
    env = os.environ.get(ENV_VAR, "").strip()
    if env:
        return env.rstrip("/")

    if config:
        raw = config.get(CONFIG_KEY)
        if isinstance(raw, str) and raw.strip():
            return raw.strip().rstrip("/")

    return DEFAULT_BASE_URL
