"""`Tools → Send to GuruOwl…` dialog (RFC-024 §5).

Imports ``aqt.qt`` at module level — only load inside Anki Desktop.
"""
from __future__ import annotations

import logging
import os
import tempfile
import threading
from typing import Callable

from aqt import mw  # type: ignore
from aqt.qt import (  # type: ignore
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QImage,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPixmap,
    QProgressBar,
    QPushButton,
    Qt,
    QTimer,
    QVBoxLayout,
    qRgb,
)
from aqt.utils import showInfo, showWarning  # type: ignore

from .config import RemoteConfig
from .desktop.base_url import resolve_base_url
from .desktop.decks import TopLevelDeck, collect_from_anki_col, format_bytes
from .desktop.errors import DesktopApiError, UploadCancelled
from .desktop.export_pkg import cleanup_dir, export_deck_to_temp
from .desktop.pairing_client import DesktopPairingClient, LinkStart
from .desktop.platform_info import (
    detect_anki_version,
    detect_device_name,
    detect_platform,
    read_addon_version,
)
from .desktop.sidecar import build_sidecar, collect_presets_for_decks, preset_from_deck_config
from .desktop.store import (
    AccountNotConfirmed,
    DesktopCredentials,
    TokenStore,
    confirm_linked_account,
    default_user_files_dir,
    get_or_create_collection_key,
    reject_linked_account,
    require_confirmed_credentials,
)
from .desktop.uploader import DeckMeta, DesktopUploader, UploadProgress
from .pairing import QRDependencyMissing, compute_qr_matrix_from_text

log = logging.getLogger(__name__)

QR_DISPLAY_PX = 220
POLL_INTERVAL_MS = 2000
POLL_TIMEOUT_S = 600


def _token_store() -> TokenStore:
    return TokenStore(default_user_files_dir())


def _base_url() -> str:
    cfg = RemoteConfig.load()
    return resolve_base_url(
        {"guruowl_base_url": cfg.guruowl_base_url} if cfg.guruowl_base_url else None
    )


def _save_profile() -> None:
    try:
        if mw is not None and mw.pm is not None:
            mw.pm.save()
    except Exception:
        log.exception("Failed to save Anki profile after collectionKey write")


def _collection_key() -> str:
    profile = {}
    try:
        profile = mw.pm.profile  # type: ignore[assignment]
    except Exception:
        profile = {}
    key = get_or_create_collection_key(profile)
    _save_profile()
    return key


def _all_deck_configs(col) -> list[dict]:
    try:
        return list(col.decks.all_config())
    except Exception:
        try:
            return [col.decks.get_config(cid) for cid in col.decks.all_config_ids()]
        except Exception:
            return []


def _user_message_for_error(exc: BaseException) -> str:
    if isinstance(exc, UploadCancelled):
        return "Upload cancelled."
    if isinstance(exc, DesktopApiError):
        if exc.is_unauthorized:
            return "Session expired. Please pair again."
        if exc.is_too_large:
            # Spec: show the 413 explanation as returned by the server.
            return exc.message
        if exc.is_unavailable:
            return "GuruOwl is temporarily unavailable. Try again later."
        if exc.status == 0 and exc.message.startswith("Network error"):
            return exc.message
        return exc.message
    return str(exc) or "Something went wrong."


class SendToGuruOwlDialog(QDialog):
    """Pairing status + deck multi-select + send progress."""

    def __init__(self, parent=None):
        super().__init__(parent or mw)
        self.setWindowTitle("Send to GuruOwl")
        self.setMinimumWidth(480)
        self.setMinimumHeight(520)

        self._store = _token_store()
        self._creds: DesktopCredentials | None = self._store.load()
        self._link: LinkStart | None = None
        self._poll_timer: QTimer | None = None
        self._poll_started_at: float | None = None
        self._cancel_upload = threading.Event()
        self._busy = False
        self._unlink_local_cleared = True
        self._decks: list[TopLevelDeck] = []

        self._build_ui()
        self._refresh_deck_list()
        self._bootstrap_pairing_state()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        self._status_label = QLabel()
        self._status_label.setWordWrap(True)
        self._status_label.setStyleSheet("font-weight: 600; font-size: 13pt;")
        layout.addWidget(self._status_label)

        self._account_label = QLabel()
        self._account_label.setWordWrap(True)
        layout.addWidget(self._account_label)

        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setMinimumSize(QR_DISPLAY_PX, QR_DISPLAY_PX)
        self._qr_label.hide()
        layout.addWidget(self._qr_label)

        self._code_label = QLabel()
        self._code_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._code_label.setStyleSheet("font-size: 18pt; letter-spacing: 2px;")
        self._code_label.hide()
        layout.addWidget(self._code_label)

        self._pair_hint = QLabel(
            "Scan with your iPhone camera, then confirm in GuruOwl."
        )
        self._pair_hint.setWordWrap(True)
        self._pair_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pair_hint.hide()
        layout.addWidget(self._pair_hint)

        self._pair_warning = QLabel(
            "Only scan this with your own iPhone. "
            "Anyone who approves this code receives the decks you send."
        )
        self._pair_warning.setWordWrap(True)
        self._pair_warning.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pair_warning.setStyleSheet("color: #666; font-size: 11px;")
        self._pair_warning.hide()
        layout.addWidget(self._pair_warning)

        self._confirm_label = QLabel()
        self._confirm_label.setWordWrap(True)
        self._confirm_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._confirm_label.hide()
        layout.addWidget(self._confirm_label)

        confirm_row = QHBoxLayout()
        confirm_row.addStretch()
        self._confirm_yes_btn = QPushButton("Yes, this is me")
        self._confirm_yes_btn.clicked.connect(self._on_confirm_yes)
        self._confirm_yes_btn.hide()
        confirm_row.addWidget(self._confirm_yes_btn)
        self._confirm_no_btn = QPushButton("No, unlink")
        self._confirm_no_btn.clicked.connect(self._on_confirm_no)
        self._confirm_no_btn.hide()
        confirm_row.addWidget(self._confirm_no_btn)
        confirm_row.addStretch()
        layout.addLayout(confirm_row)

        pair_row = QHBoxLayout()
        pair_row.addStretch()
        self._pair_btn = QPushButton("Pair with GuruOwl…")
        self._pair_btn.clicked.connect(self._start_pairing)
        pair_row.addWidget(self._pair_btn)
        self._unlink_btn = QPushButton("Unlink this computer")
        self._unlink_btn.clicked.connect(self._unlink)
        pair_row.addWidget(self._unlink_btn)
        pair_row.addStretch()
        layout.addLayout(pair_row)

        layout.addSpacing(8)
        decks_title = QLabel("Decks to send")
        decks_title.setStyleSheet("font-weight: 600;")
        layout.addWidget(decks_title)

        self._deck_list = QListWidget()
        self._deck_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self._deck_list.setMinimumHeight(180)
        layout.addWidget(self._deck_list)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.hide()
        layout.addWidget(self._progress)

        self._progress_label = QLabel()
        self._progress_label.setWordWrap(True)
        self._progress_label.hide()
        layout.addWidget(self._progress_label)

        btn_row = QHBoxLayout()
        self._cancel_btn = QPushButton("Cancel upload")
        self._cancel_btn.clicked.connect(self._on_cancel_upload)
        self._cancel_btn.hide()
        btn_row.addWidget(self._cancel_btn)
        btn_row.addStretch()
        self._send_btn = QPushButton("Send")
        self._send_btn.setDefault(True)
        self._send_btn.clicked.connect(self._on_send)
        btn_row.addWidget(self._send_btn)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    # ------------------------------------------------------------------
    # Pairing state
    # ------------------------------------------------------------------

    def _bootstrap_pairing_state(self) -> None:
        if self._creds is None:
            self._show_unpaired()
            return

        def work() -> None:
            client = DesktopPairingClient(_base_url())
            try:
                me = client.me(self._creds.desktop_token)  # type: ignore[union-attr]
            except DesktopApiError as exc:
                if exc.is_unauthorized:
                    self._store.clear()
                    self._creds = None
                    self._run_on_main(self._show_unpaired)
                    return
                self._run_on_main(
                    lambda: self._show_paired_with_warning(_user_message_for_error(exc))
                )
                return
            except Exception as exc:  # noqa: BLE001
                self._run_on_main(
                    lambda: self._show_paired_with_warning(_user_message_for_error(exc))
                )
                return

            assert self._creds is not None
            self._creds.account_label = me.account_label or self._creds.account_label
            self._creds.device_name = me.device_name or self._creds.device_name
            self._store.save(self._creds)
            if self._creds.account_confirmed:
                self._run_on_main(self._show_paired)
            else:
                self._run_on_main(self._show_awaiting_account_confirm)

        threading.Thread(target=work, daemon=True).start()
        self._status_label.setText("Checking link…")
        self._account_label.setText("")
        self._send_btn.setEnabled(False)

    def _hide_confirm_ui(self) -> None:
        self._confirm_label.hide()
        self._confirm_yes_btn.hide()
        self._confirm_no_btn.hide()

    def _show_unpaired(self) -> None:
        self._stop_poll()
        self._creds = None
        self._status_label.setText("Not linked")
        self._account_label.setText(
            "Pair this computer with your GuruOwl account to send decks."
        )
        self._qr_label.hide()
        self._code_label.hide()
        self._pair_hint.hide()
        self._pair_warning.hide()
        self._hide_confirm_ui()
        self._pair_btn.show()
        self._pair_btn.setEnabled(True)
        self._unlink_btn.hide()
        self._send_btn.setEnabled(False)

    def _show_awaiting_account_confirm(self) -> None:
        """Post-pair gate: user must confirm the account label before Send."""
        self._stop_poll()
        label = (self._creds.account_label if self._creds else "") or "an unknown account"
        self._status_label.setText("Confirm account")
        self._account_label.setText("")
        self._qr_label.hide()
        self._code_label.hide()
        self._pair_hint.hide()
        self._pair_warning.hide()
        self._pair_btn.hide()
        self._unlink_btn.hide()
        self._send_btn.setEnabled(False)
        self._confirm_label.setText(
            f"Connected to {label}. Is this your GuruOwl account?"
        )
        self._confirm_label.show()
        self._confirm_yes_btn.show()
        self._confirm_no_btn.show()

    def _show_paired(self) -> None:
        self._stop_poll()
        self._hide_confirm_ui()
        label = (self._creds.account_label if self._creds else "") or "your account"
        self._status_label.setText("Linked")
        self._account_label.setText(f"Connected: {label}")
        self._qr_label.hide()
        self._code_label.hide()
        self._pair_hint.hide()
        self._pair_warning.hide()
        self._pair_btn.hide()
        self._unlink_btn.show()
        can_send = (
            self._creds is not None
            and self._creds.can_upload
            and not self._busy
        )
        self._send_btn.setEnabled(can_send)

    def _show_paired_with_warning(self, message: str) -> None:
        if self._creds is not None and not self._creds.account_confirmed:
            self._show_awaiting_account_confirm()
            self._account_label.setText(f"Warning: {message}")
            return
        self._show_paired()
        self._account_label.setText(
            f"Connected: {(self._creds.account_label if self._creds else '') or '—'}\n"
            f"Warning: {message}"
        )

    def _on_confirm_yes(self) -> None:
        if self._creds is None:
            self._show_unpaired()
            return
        self._creds = confirm_linked_account(self._store, self._creds)
        self._show_paired()

    def _is_local_cleared(self, expected_token: str, cleared: bool) -> bool:
        if cleared:
            return True
        if not os.path.exists(self._store.path):
            return True
        remaining = self._store.load()
        if (
            expected_token
            and remaining is not None
            and remaining.desktop_token != expected_token
        ):
            return True
        return False

    def _on_confirm_no(self) -> None:
        creds = self._creds or self._store.load()
        self._creds = None
        token = creds.desktop_token if creds and creds.desktop_token else ""
        cleared_before = (
            self._store.clear_if_token(token) if token else self._store.clear()
        )
        self._confirm_yes_btn.setEnabled(False)
        self._confirm_no_btn.setEnabled(False)
        self._status_label.setText("Unlinking…")

        def work() -> None:
            err: BaseException | None = None
            cleared_after = False
            try:
                cleared_after = reject_linked_account(
                    self._store,
                    creds,
                    revoke_fn=DesktopPairingClient(_base_url()).unlink,
                )
            except Exception as exc:  # noqa: BLE001
                err = exc
            self._unlink_local_cleared = self._is_local_cleared(
                token, cleared_before or cleared_after
            )
            self._run_on_main(lambda: self._on_confirm_no_done(err))

        threading.Thread(target=work, daemon=True).start()

    def _finish_unlink_ui(self, cleared: bool) -> None:
        if self._creds is not None or self._link is not None:
            return
        if not cleared:
            self._creds = self._store.load()
            if self._creds is not None:
                if self._creds.account_confirmed:
                    self._show_paired()
                else:
                    self._show_awaiting_account_confirm()
                return
        self._show_unpaired()

    def _on_confirm_no_done(
        self, err: BaseException | None, local_cleared: bool | None = None
    ) -> None:
        self._confirm_yes_btn.setEnabled(True)
        self._confirm_no_btn.setEnabled(True)
        cleared = (
            self._unlink_local_cleared
            if local_cleared is None
            else local_cleared
        )
        self._finish_unlink_ui(cleared)
        if err is not None:
            if cleared:
                showWarning(
                    "Removed credentials from this computer, but could not reach "
                    f"GuruOwl ({_user_message_for_error(err)}).\n\n"
                    "Open GuruOwl → Settings → Linked computers on your iPhone to "
                    "confirm this computer is removed.",
                    title="Send to GuruOwl",
                )
            else:
                showWarning(
                    "Could not remove local credentials from this computer, and could "
                    f"not reach GuruOwl ({_user_message_for_error(err)}).\n\n"
                    f"Try unlinking again or remove {self._store.path} manually.",
                    title="Send to GuruOwl",
                )
            return
        if not cleared:
            showWarning(
                "Unlinked on GuruOwl, but could not remove local credentials from "
                f"this computer ({self._store.path}).",
                title="Send to GuruOwl",
            )
            return
        showInfo(
            "Unlinked. Pair again and approve on your own iPhone.",
            title="Send to GuruOwl",
        )

    def _start_pairing(self) -> None:
        if self._busy:
            return
        self._pair_btn.setEnabled(False)
        self._status_label.setText("Starting pairing…")

        def work() -> None:
            client = DesktopPairingClient(_base_url())
            try:
                link = client.start(
                    device_name=detect_device_name(),
                    platform=detect_platform(),
                    addon_version=read_addon_version(),
                    anki_version=detect_anki_version(),
                )
            except Exception as exc:  # noqa: BLE001
                self._run_on_main(lambda: self._on_pair_start_failed(exc))
                return
            self._run_on_main(lambda: self._on_pair_started(link))

        threading.Thread(target=work, daemon=True).start()

    def _on_pair_start_failed(self, exc: BaseException) -> None:
        self._pair_btn.setEnabled(True)
        self._show_unpaired()
        showWarning(_user_message_for_error(exc), title="Send to GuruOwl")

    def _on_pair_started(self, link: LinkStart) -> None:
        self._link = link
        self._status_label.setText("Waiting for confirmation…")
        self._account_label.setText("")
        self._hide_confirm_ui()
        self._code_label.setText(link.display_code)
        self._code_label.show()
        self._pair_hint.show()
        self._pair_warning.show()
        self._pair_btn.hide()
        self._unlink_btn.hide()
        self._send_btn.setEnabled(False)
        self._render_qr(link.link_url)
        self._start_poll()

    def _render_qr(self, link_url: str) -> None:
        try:
            matrix, border = compute_qr_matrix_from_text(link_url)
        except QRDependencyMissing as exc:
            log.error("QR render failed: %s", exc)
            self._qr_label.hide()
            return
        n = len(matrix)
        total = n + 2 * border
        img = QImage(total, total, QImage.Format.Format_RGB32)
        img.fill(qRgb(255, 255, 255))
        black = qRgb(0, 0, 0)
        for r in range(n):
            row = matrix[r]
            for c in range(n):
                if row[c]:
                    img.setPixel(c + border, r + border, black)
        pixmap = QPixmap.fromImage(img).scaled(
            QR_DISPLAY_PX,
            QR_DISPLAY_PX,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self._qr_label.setPixmap(pixmap)
        self._qr_label.show()

    def _start_poll(self) -> None:
        self._stop_poll()
        import time

        self._poll_started_at = time.monotonic()
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_once)
        self._poll_timer.start(POLL_INTERVAL_MS)
        self._poll_once()

    def _stop_poll(self) -> None:
        if self._poll_timer is not None:
            self._poll_timer.stop()
            self._poll_timer.deleteLater()
            self._poll_timer = None
        self._poll_started_at = None

    def _poll_once(self) -> None:
        if self._link is None:
            return
        import time

        if (
            self._poll_started_at is not None
            and time.monotonic() - self._poll_started_at > POLL_TIMEOUT_S
        ):
            self._stop_poll()
            self._show_unpaired()
            showWarning("Pairing timed out. Start again.", title="Send to GuruOwl")
            return

        link = self._link

        def work() -> None:
            client = DesktopPairingClient(_base_url())
            try:
                result = client.poll(link.poll_token)
            except DesktopApiError as exc:
                if exc.is_gone:
                    self._run_on_main(self._on_poll_expired)
                    return
                # Transient errors: keep polling.
                log.warning("poll error: %s", exc)
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("poll error: %s", exc)
                return
            if result.approved and result.desktop_token:
                creds = DesktopCredentials(
                    desktop_token=result.desktop_token,
                    account_label=result.account_label or "",
                    account_confirmed=False,
                )
                self._run_on_main(lambda: self._on_poll_approved(creds))

        threading.Thread(target=work, daemon=True).start()

    def _on_poll_expired(self) -> None:
        self._stop_poll()
        self._show_unpaired()
        showWarning("This pairing code has expired.", title="Send to GuruOwl")

    def _on_poll_approved(self, creds: DesktopCredentials) -> None:
        self._stop_poll()
        # Persist unconfirmed — Send stays disabled until the user says Yes.
        creds.account_confirmed = False
        self._store.save(creds)
        self._creds = creds
        self._link = None
        self._show_awaiting_account_confirm()

    def _unlink(self) -> None:
        creds = self._creds or self._store.load()
        self._creds = None
        token = creds.desktop_token if creds and creds.desktop_token else ""
        cleared_before = (
            self._store.clear_if_token(token) if token else self._store.clear()
        )
        if not token:
            if not self._is_local_cleared("", cleared_before):
                self._creds = self._store.load()
                showWarning(
                    "Could not remove local credentials from this computer "
                    f"({self._store.path}).",
                    title="Send to GuruOwl",
                )
                return
            self._show_unpaired()
            showInfo(
                "This computer was unlinked.",
                title="Send to GuruOwl",
            )
            return

        self._unlink_btn.setEnabled(False)
        self._send_btn.setEnabled(False)
        self._status_label.setText("Unlinking…")

        def work() -> None:
            err: BaseException | None = None
            cleared_after = False
            try:
                cleared_after = reject_linked_account(
                    self._store,
                    creds,
                    revoke_fn=DesktopPairingClient(_base_url()).unlink,
                )
            except Exception as exc:  # noqa: BLE001
                err = exc
            self._unlink_local_cleared = self._is_local_cleared(
                token, cleared_before or cleared_after
            )
            self._run_on_main(lambda: self._on_unlink_done(err))

        threading.Thread(target=work, daemon=True).start()

    def _on_unlink_done(
        self, err: BaseException | None, local_cleared: bool | None = None
    ) -> None:
        self._unlink_btn.setEnabled(True)
        cleared = (
            self._unlink_local_cleared
            if local_cleared is None
            else local_cleared
        )
        self._finish_unlink_ui(cleared)
        if err is not None:
            log.warning("Server unlink request failed: %s", err)
            if cleared:
                showWarning(
                    "Removed local credentials from this computer, but could not revoke "
                    f"the link on GuruOwl ({_user_message_for_error(err)}).\n\n"
                    "Open GuruOwl → Settings → Linked computers on your iPhone to "
                    "confirm this computer is removed.",
                    title="Send to GuruOwl",
                )
            else:
                showWarning(
                    "Could not remove local credentials from this computer, and could "
                    f"not revoke the link on GuruOwl ({_user_message_for_error(err)}).\n\n"
                    f"Try unlinking again or remove {self._store.path} manually.",
                    title="Send to GuruOwl",
                )
            return
        if not cleared:
            showWarning(
                "Revoked the link on GuruOwl, but could not remove local credentials "
                f"from this computer ({self._store.path}).",
                title="Send to GuruOwl",
            )
            return
        showInfo(
            "This computer was unlinked.",
            title="Send to GuruOwl",
        )

    # ------------------------------------------------------------------
    # Decks
    # ------------------------------------------------------------------

    def _refresh_deck_list(self) -> None:
        self._deck_list.clear()
        self._decks = []
        if mw is None or mw.col is None:
            return
        try:
            self._decks = collect_from_anki_col(mw.col)
        except Exception:
            log.exception("Failed to list decks")
            return
        for deck in self._decks:
            label = (
                f"{deck.name}  ·  {deck.card_count} cards  ·  "
                f"~{format_bytes(deck.estimated_bytes)}"
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, deck.anki_deck_id)
            self._deck_list.addItem(item)

    def _selected_decks(self) -> list[TopLevelDeck]:
        ids = set()
        for item in self._deck_list.selectedItems():
            did = item.data(Qt.ItemDataRole.UserRole)
            if did is not None:
                ids.add(int(did))
        return [d for d in self._decks if d.anki_deck_id in ids]

    # ------------------------------------------------------------------
    # Send
    # ------------------------------------------------------------------

    def _on_send(self) -> None:
        if self._busy:
            return
        try:
            creds = require_confirmed_credentials(self._creds)
        except AccountNotConfirmed as exc:
            if self._creds is not None and not self._creds.account_confirmed:
                self._show_awaiting_account_confirm()
            showWarning(str(exc), title="Send to GuruOwl")
            return
        selected = self._selected_decks()
        if not selected:
            showWarning("Select at least one deck.", title="Send to GuruOwl")
            return
        if mw is None or mw.col is None:
            showWarning("Open a profile first.", title="Send to GuruOwl")
            return

        self._busy = True
        self._cancel_upload.clear()
        self._send_btn.setEnabled(False)
        self._cancel_btn.show()
        self._progress.show()
        self._progress_label.show()
        self._progress.setValue(0)
        self._progress_label.setText("Exporting…")

        base = _base_url()
        collection_key = _collection_key()
        addon_version = read_addon_version()
        anki_version = detect_anki_version()

        # Snapshot deck configs + collection FSRS switch on the main thread.
        try:
            all_configs = _all_deck_configs(mw.col)
        except Exception:
            all_configs = []
        try:
            fsrs_enabled = bool(mw.col.get_config("fsrs", False))
        except Exception:
            fsrs_enabled = False

        def run_send() -> None:
            tmp_dir = tempfile.mkdtemp(prefix="guruowl-send-")
            sent = 0
            try:
                total = len(selected)
                for index, deck in enumerate(selected):
                    if self._cancel_upload.is_set():
                        raise UploadCancelled()

                    self._set_progress(
                        phase_text=f"Exporting {deck.name} ({index + 1}/{total})…",
                        percent=int(100 * index / max(total, 1)),
                    )
                    exported = self._export_on_anki_thread(deck, tmp_dir)

                    if self._cancel_upload.is_set():
                        raise UploadCancelled()

                    sidecar = self._build_sidecar_for_deck(
                        deck,
                        collection_key=collection_key,
                        anki_version=anki_version,
                        addon_version=addon_version,
                        all_configs=all_configs,
                        fsrs_enabled=fsrs_enabled,
                    )
                    uploader = DesktopUploader(base, creds.desktop_token)

                    def on_progress(p: UploadProgress, dname=deck.name, i=index, t=total):
                        if p.phase == "hashing":
                            text = f"Preparing {dname}…"
                            pct = int(100 * i / max(t, 1))
                        elif p.phase == "completing":
                            text = f"Finishing {dname}…"
                            pct = int(100 * (i + 0.95) / max(t, 1))
                        else:
                            frac = (
                                p.bytes_done / p.bytes_total if p.bytes_total else 0
                            )
                            text = (
                                f"Uploading {dname} ({i + 1}/{t})… "
                                f"{format_bytes(p.bytes_done)} / {format_bytes(p.bytes_total)}"
                            )
                            pct = int(100 * (i + frac) / max(t, 1))
                        self._set_progress(phase_text=text, percent=min(99, pct))

                    uploader.upload_file(
                        exported.path,
                        collection_key=collection_key,
                        decks=[
                            DeckMeta(
                                anki_deck_id=deck.anki_deck_id,
                                name=deck.name,
                                card_count=deck.card_count,
                            )
                        ],
                        sidecar=sidecar,
                        on_progress=on_progress,
                        should_cancel=self._cancel_upload.is_set,
                    )
                    sent += 1
                    try:
                        os.remove(exported.path)
                    except OSError:
                        pass

                msg = (
                    f"Sent {sent} deck{'s' if sent != 1 else ''}. "
                    "Open GuruOwl on your iPhone to import them."
                )
                self._run_on_main(lambda: self._on_send_done(True, msg))
            except Exception as exc:  # noqa: BLE001
                if isinstance(exc, DesktopApiError) and exc.is_unauthorized:
                    self._store.clear()
                    self._creds = None
                self._run_on_main(
                    lambda: self._on_send_done(False, _user_message_for_error(exc))
                )
            finally:
                cleanup_dir(tmp_dir)

        threading.Thread(target=run_send, daemon=True).start()

    def _export_on_anki_thread(self, deck: TopLevelDeck, tmp_dir: str):
        """Export via ``QueryOp`` (must be started on the GUI thread)."""
        result: dict = {}
        done = threading.Event()

        def start_on_main() -> None:
            try:
                from aqt.operations import QueryOp  # type: ignore
            except ImportError as exc:  # pragma: no cover
                result["error"] = RuntimeError(
                    "QueryOp is unavailable. Anki 23.10 or newer is required."
                )
                result["error"].__cause__ = exc
                done.set()
                return

            def _op(col):
                return export_deck_to_temp(
                    col,
                    deck_id=deck.anki_deck_id,
                    deck_name=deck.name,
                    tmp_dir=tmp_dir,
                )

            def _success(exported) -> None:
                result["value"] = exported
                done.set()

            def _failure(exc: Exception) -> None:
                result["error"] = exc
                done.set()

            op = QueryOp(parent=mw, op=_op, success=_success)
            if hasattr(op, "failure"):
                op = op.failure(_failure)
            if hasattr(op, "with_progress"):
                op = op.with_progress(f"Exporting {deck.name}…")
            op.run_in_background()

        self._run_on_main(start_on_main)
        if not done.wait(timeout=600):
            raise TimeoutError(f"Export timed out for {deck.name}")
        if "error" in result:
            raise result["error"]
        return result["value"]

    def _build_sidecar_for_deck(
        self,
        deck: TopLevelDeck,
        *,
        collection_key: str,
        anki_version: str,
        addon_version: str,
        all_configs: list,
        fsrs_enabled: bool,
    ) -> dict:
        presets = collect_presets_for_decks(
            [deck.preset_id],
            all_configs,
            fsrs_enabled=fsrs_enabled,
        )
        if not presets:
            # Ensure at least a stub preset so the schema stays stable.
            for conf in all_configs:
                if int(conf.get("id", -1)) == deck.preset_id:
                    presets = [
                        preset_from_deck_config(conf, fsrs_enabled=fsrs_enabled)
                    ]
                    break
        return build_sidecar(
            anki_version=anki_version,
            addon_version=addon_version,
            collection_key=collection_key,
            decks=[
                {
                    "ankiDeckId": deck.anki_deck_id,
                    "name": deck.name,
                    "presetId": deck.preset_id,
                }
            ],
            presets=presets,
        )

    def _on_cancel_upload(self) -> None:
        self._cancel_upload.set()
        self._progress_label.setText("Cancelling…")

    def _on_send_done(self, ok: bool, message: str) -> None:
        self._busy = False
        self._cancel_btn.hide()
        self._progress.hide()
        self._progress_label.hide()
        self._progress.setValue(0)
        if self._creds is None:
            self._show_unpaired()
        else:
            self._send_btn.setEnabled(True)
        if ok:
            showInfo(message, title="Send to GuruOwl")
        else:
            showWarning(message, title="Send to GuruOwl")
            if self._creds is None:
                self._show_unpaired()

    def _set_progress(self, *, phase_text: str, percent: int) -> None:
        def apply() -> None:
            self._progress_label.setText(phase_text)
            self._progress.setValue(max(0, min(100, percent)))

        self._run_on_main(apply)

    # ------------------------------------------------------------------
    # Thread marshaling
    # ------------------------------------------------------------------

    def _run_on_main(self, fn: Callable[[], None]) -> None:
        if mw is None:
            fn()
            return
        try:
            mw.taskman.run_on_main(fn)
        except Exception:
            fn()

    def reject(self) -> None:  # type: ignore[override]
        self._stop_poll()
        self._cancel_upload.set()
        super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._stop_poll()
        self._cancel_upload.set()
        super().closeEvent(event)
