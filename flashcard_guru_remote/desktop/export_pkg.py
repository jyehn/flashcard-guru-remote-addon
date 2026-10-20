"""Export one top-level deck (with subdecks) to a temporary .apkg."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class ExportedPackage:
    deck_id: int
    deck_name: str
    path: str
    size_bytes: int


def export_deck_to_temp(
    col: Any,
    *,
    deck_id: int,
    deck_name: str,
    tmp_dir: str | None = None,
) -> ExportedPackage:
    """Call ``col.export_anki_package`` with scheduling + media + configs.

    Requires Anki 23.10+ APIs. Raises ``RuntimeError`` with a clear message
    if the export symbols are missing.
    """
    try:
        from anki.collection import ExportAnkiPackageOptions  # type: ignore
    except ImportError as exc:  # pragma: no cover — only in old Anki
        raise RuntimeError(
            "ExportAnkiPackageOptions is unavailable. "
            "Anki 23.10 or newer is required."
        ) from exc

    # DeckIdLimit moved between modules across Anki versions.
    DeckIdLimit = None
    for mod_name in (
        "anki.collection",
        "anki.import_export_pb2",
        "anki.exporting",
    ):
        try:
            mod = __import__(mod_name, fromlist=["DeckIdLimit"])
            DeckIdLimit = getattr(mod, "DeckIdLimit", None)
            if DeckIdLimit is not None:
                break
        except ImportError:
            continue
    if DeckIdLimit is None:
        # Newer protobuf wrappers sometimes expose it via collection helpers.
        DeckIdLimit = getattr(col, "DeckIdLimit", None)
    if DeckIdLimit is None:
        raise RuntimeError(
            "DeckIdLimit is unavailable. Anki 23.10 or newer is required."
        )

    directory = tmp_dir or tempfile.mkdtemp(prefix="guruowl-export-")
    os.makedirs(directory, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in deck_name)[:64]
    out_path = os.path.join(directory, f"{safe or 'deck'}-{deck_id}.apkg")

    options = ExportAnkiPackageOptions(
        with_scheduling=True,
        with_deck_configs=True,
        with_media=True,
        legacy=True,
    )
    # Anki 25.x: NamedTuple DeckIdLimit(deck_id=…). Older builds accept a bare int.
    try:
        limit = DeckIdLimit(deck_id=deck_id)
    except TypeError:
        limit = DeckIdLimit(deck_id)
    col.export_anki_package(out_path=out_path, options=options, limit=limit)
    size = os.path.getsize(out_path) if os.path.isfile(out_path) else 0
    return ExportedPackage(
        deck_id=deck_id,
        deck_name=deck_name,
        path=out_path,
        size_bytes=size,
    )


def cleanup_path(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        return
    except OSError:
        return


def cleanup_dir(path: str) -> None:
    """Remove a temp export directory and its contents."""
    if not path or not os.path.isdir(path):
        return
    for name in os.listdir(path):
        cleanup_path(os.path.join(path, name))
    try:
        os.rmdir(path)
    except OSError:
        return


ProgressFn = Callable[[str], None]
