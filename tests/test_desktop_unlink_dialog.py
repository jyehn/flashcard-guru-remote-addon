"""Tests for SendToGuruOwlDialog._unlink UX and fresh-token safety (R3)."""
from __future__ import annotations

import importlib
import os
import sys
import threading
import types
from pathlib import Path

import pytest

from flashcard_guru_remote.desktop.errors import DesktopApiError
from flashcard_guru_remote.desktop.store import DesktopCredentials, TokenStore


def _make_qt_stubs(info_calls: list[str], warning_calls: list[str]):
    class _Signal:
        def __init__(self) -> None:
            self._slots = []

        def connect(self, fn) -> None:
            self._slots.append(fn)

    class _Widget:
        def __init__(self, *args, **kwargs) -> None:
            self.clicked = _Signal()
            self.timeout = _Signal()
            self.text = ""
            self.enabled = True
            self.visible = True

        def setText(self, text: str) -> None:
            self.text = text

        def setEnabled(self, enabled: bool) -> None:
            self.enabled = enabled

        def show(self) -> None:
            self.visible = True

        def hide(self) -> None:
            self.visible = False

        def setWordWrap(self, _v: bool) -> None:
            return

        def setStyleSheet(self, _s: str) -> None:
            return

        def setAlignment(self, _a) -> None:
            return

        def setMinimumSize(self, _w: int, _h: int) -> None:
            return

        def setMinimumWidth(self, _w: int) -> None:
            return

        def setMinimumHeight(self, _h: int) -> None:
            return

        def setWindowTitle(self, _t: str) -> None:
            return

        def setSelectionMode(self, _m) -> None:
            return

        def setRange(self, _a: int, _b: int) -> None:
            return

        def setValue(self, _v: int) -> None:
            return

        def setDefault(self, _d: bool) -> None:
            return

        def addWidget(self, *_a, **_k) -> None:
            return

        def addLayout(self, *_a, **_k) -> None:
            return

        def addStretch(self, *_a) -> None:
            return

        def addSpacing(self, *_a) -> None:
            return

        def clear(self) -> None:
            return

        def start(self, *_a) -> None:
            return

        def stop(self) -> None:
            return

        def deleteLater(self) -> None:
            return

        def reject(self) -> None:
            return

    aqt_mod = types.ModuleType("aqt")
    aqt_mod.mw = None  # type: ignore[attr-defined]

    qt_mod = types.ModuleType("aqt.qt")
    for cls_name in (
        "QDialog",
        "QHBoxLayout",
        "QImage",
        "QLabel",
        "QListWidget",
        "QListWidgetItem",
        "QMessageBox",
        "QPixmap",
        "QProgressBar",
        "QPushButton",
        "QTimer",
        "QVBoxLayout",
    ):
        setattr(qt_mod, cls_name, _Widget)

    qt_mod.Qt = types.SimpleNamespace(  # type: ignore[attr-defined]
        AlignmentFlag=types.SimpleNamespace(AlignCenter=0)
    )
    qt_mod.QAbstractItemView = types.SimpleNamespace(  # type: ignore[attr-defined]
        SelectionMode=types.SimpleNamespace(ExtendedSelection=0)
    )
    qt_mod.qRgb = lambda r, g, b: (r << 16) | (g << 8) | b  # type: ignore[attr-defined]

    utils_mod = types.ModuleType("aqt.utils")
    utils_mod.showInfo = lambda msg, **_kw: info_calls.append(msg)  # type: ignore[attr-defined]
    utils_mod.showWarning = lambda msg, **_kw: warning_calls.append(msg)  # type: ignore[attr-defined]

    return {
        "aqt": aqt_mod,
        "aqt.qt": qt_mod,
        "aqt.utils": utils_mod,
    }


@pytest.fixture
def dialog_harness(monkeypatch, tmp_path: Path):
    info_calls: list[str] = []
    warning_calls: list[str] = []
    stubs = _make_qt_stubs(info_calls, warning_calls)
    for mod_name, mod_obj in stubs.items():
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)
    sys.modules.pop("flashcard_guru_remote.ui_send_dialog", None)

    ui_mod = importlib.import_module("flashcard_guru_remote.ui_send_dialog")
    store = TokenStore(str(tmp_path))
    monkeypatch.setattr(ui_mod, "_token_store", lambda: store)
    monkeypatch.setattr(ui_mod, "_base_url", lambda: "https://guruowl.com")

    yield ui_mod, store, info_calls, warning_calls
    sys.modules.pop("flashcard_guru_remote.ui_send_dialog", None)


def test_unlink_shows_info_only_after_server_revoke_succeeds(dialog_harness):
    ui_mod, store, info_calls, warning_calls = dialog_harness
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="jam@gmail.com",
        account_confirmed=True,
    )

    started = threading.Event()
    release = threading.Event()
    done = threading.Event()
    revoked: list[str] = []

    class FakeClient:
        def __init__(self, _base: str) -> None:
            pass

        def unlink(self, token: str) -> None:
            revoked.append(token)
            started.set()
            assert release.wait(timeout=5)
            done.set()

    ui_mod.DesktopPairingClient = FakeClient
    dlg = ui_mod.SendToGuruOwlDialog()
    store.save(old_creds)
    dlg._creds = old_creds
    dlg._show_paired()

    orig_done = getattr(dlg, "_on_unlink_done", None)
    finished = threading.Event()
    if orig_done is not None:

        def wrapped_done(err, *args, **kwargs):
            try:
                orig_done(err, *args, **kwargs)
            finally:
                finished.set()

        dlg._on_unlink_done = wrapped_done

    dlg._unlink()
    assert started.wait(timeout=5)
    # Must NOT claim unlinked before server revoke completes!
    assert info_calls == []
    assert warning_calls == []

    release.set()
    assert done.wait(timeout=5)
    if orig_done is not None:
        assert finished.wait(timeout=5)
    assert revoked == ["tok-old"]
    assert store.load() is None
    assert info_calls == ["This computer was unlinked."]
    assert warning_calls == []


def test_unlink_failure_clears_local_store_and_shows_warning(dialog_harness):
    ui_mod, store, info_calls, warning_calls = dialog_harness
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="jam@gmail.com",
        account_confirmed=True,
    )
    done = threading.Event()

    class FailingClient:
        def __init__(self, _base: str) -> None:
            pass

        def unlink(self, _token: str) -> None:
            raise DesktopApiError(500, "internal server error")

    ui_mod.DesktopPairingClient = FailingClient
    dlg = ui_mod.SendToGuruOwlDialog()
    store.save(old_creds)
    dlg._creds = old_creds
    dlg._show_paired()

    orig_done = getattr(dlg, "_on_unlink_done", None)
    if orig_done is not None:

        def wrapped_done(err, *args, **kwargs):
            try:
                orig_done(err, *args, **kwargs)
            finally:
                done.set()

        dlg._on_unlink_done = wrapped_done

    dlg._unlink()
    assert done.wait(timeout=5)
    assert store.load() is None
    assert info_calls == []
    assert len(warning_calls) == 1
    assert "local" in warning_calls[0].lower() or "removed" in warning_calls[0].lower()


def test_unlink_in_flight_does_not_wipe_freshly_paired_credentials(
    dialog_harness,
):
    ui_mod, store, info_calls, warning_calls = dialog_harness
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="old@gmail.com",
        account_confirmed=True,
    )
    fresh_creds = DesktopCredentials(
        desktop_token="tok-fresh",
        account_label="new@gmail.com",
        account_confirmed=False,
    )
    started = threading.Event()
    release = threading.Event()
    done = threading.Event()

    class SlowFailingClient:
        def __init__(self, _base: str) -> None:
            pass

        def unlink(self, _token: str) -> None:
            started.set()
            assert release.wait(timeout=5)
            raise RuntimeError("offline")

    ui_mod.DesktopPairingClient = SlowFailingClient
    dlg = ui_mod.SendToGuruOwlDialog()
    store.save(old_creds)
    dlg._creds = old_creds
    dlg._show_paired()

    orig_done = getattr(dlg, "_on_unlink_done", None)
    if orig_done is not None:

        def wrapped_done(err, *args, **kwargs):
            try:
                orig_done(err, *args, **kwargs)
            finally:
                done.set()

        dlg._on_unlink_done = wrapped_done

    dlg._unlink()
    assert started.wait(timeout=5)

    # Simulate user starting & finishing a fresh pairing while old unlink is in flight.
    store.save(fresh_creds)
    dlg._creds = fresh_creds

    release.set()
    if orig_done is not None:
        assert done.wait(timeout=5)

    loaded = store.load()
    assert loaded is not None
    assert loaded.desktop_token == "tok-fresh"
    assert dlg._creds is not None
    assert dlg._creds.desktop_token == "tok-fresh"
    assert info_calls == []
    assert len(warning_calls) == 1


def test_unlink_warns_truthfully_when_local_clear_and_server_unlink_both_fail(
    dialog_harness, monkeypatch
):
    ui_mod, store, info_calls, warning_calls = dialog_harness
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="jam@gmail.com",
        account_confirmed=True,
    )
    done = threading.Event()

    class FailingClient:
        def __init__(self, _base: str) -> None:
            pass

        def unlink(self, _token: str) -> None:
            raise DesktopApiError(500, "server down")

    ui_mod.DesktopPairingClient = FailingClient
    dlg = ui_mod.SendToGuruOwlDialog()
    store.save(old_creds)
    dlg._creds = old_creds
    dlg._show_paired()

    monkeypatch.setattr(
        "flashcard_guru_remote.desktop.store.os.remove",
        lambda _p: (_ for _ in ()).throw(PermissionError("denied")),
    )

    orig_done = getattr(dlg, "_on_unlink_done")

    def wrapped_done(err, *args, **kwargs):
        try:
            orig_done(err, *args, **kwargs)
        finally:
            done.set()

    dlg._on_unlink_done = wrapped_done
    dlg._unlink()
    assert done.wait(timeout=5)

    loaded = store.load()
    assert loaded is not None
    assert loaded.desktop_token == "tok-old"
    assert info_calls == []
    assert len(warning_calls) == 1
    msg_lower = warning_calls[0].lower()
    assert "server down" in msg_lower
    assert "removed local credentials" not in msg_lower
    assert "could not remove local credentials" in msg_lower


def test_confirm_no_warns_truthfully_when_local_clear_and_server_unlink_both_fail(
    dialog_harness, monkeypatch
):
    ui_mod, store, info_calls, warning_calls = dialog_harness
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="jam@gmail.com",
        account_confirmed=False,
    )
    done = threading.Event()

    class FailingClient:
        def __init__(self, _base: str) -> None:
            pass

        def unlink(self, _token: str) -> None:
            raise DesktopApiError(500, "server down")

    ui_mod.DesktopPairingClient = FailingClient
    dlg = ui_mod.SendToGuruOwlDialog()
    store.save(old_creds)
    dlg._creds = old_creds
    dlg._show_awaiting_account_confirm()

    monkeypatch.setattr(
        "flashcard_guru_remote.desktop.store.os.remove",
        lambda _p: (_ for _ in ()).throw(PermissionError("denied")),
    )

    orig_done = getattr(dlg, "_on_confirm_no_done")

    def wrapped_done(err, *args, **kwargs):
        try:
            orig_done(err, *args, **kwargs)
        finally:
            done.set()

    dlg._on_confirm_no_done = wrapped_done
    dlg._on_confirm_no()
    assert done.wait(timeout=5)

    loaded = store.load()
    assert loaded is not None
    assert loaded.desktop_token == "tok-old"
    assert info_calls == []
    assert len(warning_calls) == 1
    msg_lower = warning_calls[0].lower()
    assert "server down" in msg_lower
    assert "removed credentials" not in msg_lower
    assert "could not remove local credentials" in msg_lower


@pytest.mark.parametrize("use_confirm_no", [False, True])
def test_unlink_and_confirm_no_do_not_claim_removed_when_remove_fails_and_stat_raises_permission_denied(
    dialog_harness, monkeypatch, use_confirm_no: bool
):
    ui_mod, store, info_calls, warning_calls = dialog_harness
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="jam@gmail.com",
        account_confirmed=not use_confirm_no,
    )
    done = threading.Event()

    class FailingClient:
        def __init__(self, _base: str) -> None:
            pass

        def unlink(self, _token: str) -> None:
            raise DesktopApiError(500, "server down")

    ui_mod.DesktopPairingClient = FailingClient
    dlg = ui_mod.SendToGuruOwlDialog()
    store.save(old_creds)
    dlg._creds = old_creds
    if use_confirm_no:
        dlg._show_awaiting_account_confirm()
    else:
        dlg._show_paired()

    target_path = os.path.abspath(store.path)
    orig_remove = os.remove
    orig_stat = os.stat
    stat_blocked = {"active": False}

    def fake_remove(path, *args, **kwargs):
        if os.path.abspath(os.fspath(path)) == target_path:
            stat_blocked["active"] = True
            raise PermissionError("remove denied")
        return orig_remove(path, *args, **kwargs)

    def fake_stat(path, *args, **kwargs):
        if (
            stat_blocked["active"]
            and isinstance(path, (str, bytes, os.PathLike))
            and os.path.abspath(os.fspath(path)) == target_path
        ):
            raise PermissionError("stat denied")
        return orig_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "remove", fake_remove)
    monkeypatch.setattr(os, "stat", fake_stat)

    done_attr = "_on_confirm_no_done" if use_confirm_no else "_on_unlink_done"
    orig_done = getattr(dlg, done_attr)

    def wrapped_done(err, *args, **kwargs):
        try:
            orig_done(err, *args, **kwargs)
        finally:
            done.set()

    setattr(dlg, done_attr, wrapped_done)
    if use_confirm_no:
        dlg._on_confirm_no()
    else:
        dlg._unlink()
    assert done.wait(timeout=5)

    assert stat_blocked["active"] is True
    assert os.path.exists(store.path) is False
    assert info_calls == []
    assert len(warning_calls) == 1
    msg_lower = warning_calls[0].lower()
    assert "server down" in msg_lower
    assert "removed" not in msg_lower
    assert "could not remove local credentials" in msg_lower
