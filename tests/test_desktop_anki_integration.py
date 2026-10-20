"""Live Anki 23.10+/25.x integration tests for export + sidecar FSRS.

Skipped automatically when the ``anki`` package is not importable (plain
dev venv). Run with the Anki 25.9.5 venv to exercise the real path:

  /path/to/ankivenv/bin/python -m pip install pytest
  /path/to/ankivenv/bin/python -m pytest tests/test_desktop_anki_integration.py -q
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

anki = pytest.importorskip("anki")

from anki.collection import (  # noqa: E402
    Collection,
    ImportAnkiPackageOptions,
    ImportAnkiPackageRequest,
)

from flashcard_guru_remote.desktop.export_pkg import export_deck_to_temp  # noqa: E402
from flashcard_guru_remote.desktop.sidecar import (  # noqa: E402
    collect_presets_for_decks,
    preset_from_deck_config,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "basic.apkg"


def _import_package(col: Collection, path: str | Path) -> None:
    col.import_anki_package(
        ImportAnkiPackageRequest(
            package_path=str(path),
            options=ImportAnkiPackageOptions(
                with_scheduling=True,
                with_deck_configs=True,
            ),
        )
    )


def _counts(col: Collection) -> tuple[int, int, int]:
    cards = int(col.db.scalar("select count() from cards") or 0)
    non_new = int(col.db.scalar("select count() from cards where type != 0") or 0)
    revlog = int(col.db.scalar("select count() from revlog") or 0)
    return cards, non_new, revlog


def _answer_available(col: Collection, n: int = 3) -> int:
    answered = 0
    # Ensure the scheduler sees imported cards.
    try:
        col.reset()
    except Exception:
        pass
    for _ in range(n):
        card = col.sched.getCard()
        if card is None:
            break
        col.sched.answerCard(card, 3)  # Good
        answered += 1
    return answered


@pytest.fixture
def tmp_col_dir():
    td = tempfile.mkdtemp(prefix="guruowl-anki-int-")
    yield td
    shutil.rmtree(td, ignore_errors=True)


def test_export_roundtrip_preserves_scheduling(tmp_col_dir):
    assert FIXTURE.is_file(), f"missing fixture {FIXTURE}"

    col = Collection(os.path.join(tmp_col_dir, "src.anki2"))
    try:
        _import_package(col, FIXTURE)
        answered = _answer_available(col, 3)
        assert answered >= 1, "fixture should yield at least one reviewable card"

        before = _counts(col)
        assert before[0] >= 1
        assert before[1] >= 1
        assert before[2] >= answered

        deck = next(iter(col.decks.all_names_and_ids()))
        exported = export_deck_to_temp(
            col,
            deck_id=int(deck.id),
            deck_name=str(deck.name),
            tmp_dir=tmp_col_dir,
        )
        assert exported.size_bytes > 0
        assert os.path.isfile(exported.path)
    finally:
        col.close()

    col2 = Collection(os.path.join(tmp_col_dir, "dst.anki2"))
    try:
        _import_package(col2, exported.path)
        after = _counts(col2)
        assert after[0] == before[0]
        assert after[1] == before[1]
        assert after[2] == before[2]
    finally:
        col2.close()


def test_sidecar_fsrs_enabled_follows_collection_switch(tmp_col_dir):
    assert FIXTURE.is_file(), f"missing fixture {FIXTURE}"

    col = Collection(os.path.join(tmp_col_dir, "fsrs.anki2"))
    try:
        _import_package(col, FIXTURE)
        confs = list(col.decks.all_config())
        assert confs

        col.set_config("fsrs", False)
        off = preset_from_deck_config(confs[0], fsrs_enabled=bool(col.get_config("fsrs", False)))
        assert off["fsrsEnabled"] is False

        col.set_config("fsrs", True)
        # Re-read configs after the switch — Anki may leave param arrays empty.
        confs = list(col.decks.all_config())
        on = preset_from_deck_config(confs[0], fsrs_enabled=bool(col.get_config("fsrs", False)))
        assert on["fsrsEnabled"] is True
        # Empty default param arrays → null weights + null version (phone defaults).
        assert on["fsrsWeights"] is None
        assert on["fsrsParamsVersion"] is None

        presets = collect_presets_for_decks(
            [int(confs[0]["id"])],
            confs,
            fsrs_enabled=True,
        )
        assert presets[0]["fsrsEnabled"] is True
    finally:
        col.close()
