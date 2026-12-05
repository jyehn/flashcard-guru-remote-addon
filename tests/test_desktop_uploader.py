"""Uploader against a fake inbox HTTP server."""
from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from flashcard_guru_remote.desktop.errors import DesktopApiError, UploadCancelled
from flashcard_guru_remote.desktop.uploader import (
    PART_SIZE,
    DeckMeta,
    DesktopUploader,
)


class _InboxState:
    def __init__(self) -> None:
        self.parts: dict[int, bytes] = {}
        self.part_attempts: dict[int, int] = {}
        self.fail_part_n: int | None = None
        self.fail_times: int = 0  # fail this many times before succeeding
        self.init_status = 200
        self.init_message = "ok"
        self.complete_called = False
        self.complete_calls = 0
        self.complete_reupload_failures = 0
        self.complete_responses: list[tuple[int, dict[str, str], dict]] = []
        self.received_sha = ""
        self.package_id = "pkg-1"
        self.forced_part_count: int | None = None


def _make_handler(state: _InboxState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # noqa: A003
            return

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if length else b""

        def _json(
            self,
            code: int,
            payload: dict,
            headers: dict[str, str] | None = None,
        ):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if headers:
                for key, value in headers.items():
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802
            if self.path == "/api/desktop/inbox":
                data = json.loads(self._read_body().decode("utf-8"))
                state.received_sha = data.get("sha256", "")
                if state.init_status != 200:
                    self._json(state.init_status, {"message": state.init_message})
                    return
                size = int(data["sizeBytes"])
                part_count = state.forced_part_count or (
                    (size + PART_SIZE - 1) // PART_SIZE or 1
                )
                self._json(
                    200,
                    {
                        "packageId": state.package_id,
                        "partSize": PART_SIZE,
                        "partCount": part_count,
                    },
                )
                return
            if self.path.endswith("/complete"):
                state.complete_called = True
                state.complete_calls += 1
                if state.complete_responses:
                    status, headers, payload = state.complete_responses.pop(0)
                    self._json(status, payload, headers)
                    return
                if state.complete_calls <= state.complete_reupload_failures:
                    self._json(
                        409,
                        {
                            "error": "Multipart completion failed: etag mismatch",
                            "error_code": "desktop.reupload_required",
                        },
                    )
                    return
                self._json(200, {"ok": True})
                return
            self._json(404, {"message": "nope"})

        def do_PUT(self):  # noqa: N802
            # /api/desktop/inbox/:id/parts/:n
            parts = self.path.strip("/").split("/")
            try:
                n = int(parts[-1])
            except ValueError:
                self._json(400, {"message": "bad part"})
                return
            body = self._read_body()
            state.part_attempts[n] = state.part_attempts.get(n, 0) + 1
            if state.fail_part_n == n and state.part_attempts[n] <= state.fail_times:
                self._json(500, {"message": "transient"})
                return
            state.parts[n] = body
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Handler


@pytest.fixture
def inbox_server():
    state = _InboxState()
    server = HTTPServer(("127.0.0.1", 0), _make_handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    yield f"http://{host}:{port}", state
    server.shutdown()


def _write_file(path: Path, size: int) -> bytes:
    data = bytes((i * 17) % 256 for i in range(size))
    path.write_bytes(data)
    return data


def test_upload_small_file_single_part(inbox_server, tmp_path: Path):
    base, state = inbox_server
    path = tmp_path / "deck.apkg"
    data = _write_file(path, 1024)
    uploader = DesktopUploader(base, "tok", sleep_fn=lambda _s: None)
    progress = []
    pkg_id = uploader.upload_file(
        path,
        collection_key="ck",
        decks=[DeckMeta(1, "A", 10)],
        sidecar={"ankiVersion": "25"},
        on_progress=progress.append,
    )
    assert pkg_id == "pkg-1"
    assert state.complete_called
    assert state.parts[1] == data
    assert state.received_sha == hashlib.sha256(data).hexdigest()
    assert any(p.phase == "uploading" for p in progress)
    assert progress[-1].phase == "completing"


def test_part_retry_then_success(inbox_server, tmp_path: Path):
    base, state = inbox_server
    state.fail_part_n = 1
    state.fail_times = 2  # fail twice, succeed on 3rd attempt
    path = tmp_path / "deck.apkg"
    _write_file(path, 64)
    sleeps: list[float] = []
    uploader = DesktopUploader(base, "tok", sleep_fn=sleeps.append)
    uploader.upload_file(
        path,
        collection_key="ck",
        decks=[DeckMeta(1, "A", 1)],
        sidecar={},
    )
    assert state.part_attempts[1] == 3
    assert len(sleeps) == 2
    assert sleeps[0] == 1.0
    assert sleeps[1] == 2.0


def test_cancel_mid_upload(inbox_server, tmp_path: Path):
    base, state = inbox_server
    # Force two parts so we can cancel between them.
    path = tmp_path / "deck.apkg"
    _write_file(path, PART_SIZE + 10)
    state.forced_part_count = 2
    calls = {"n": 0}

    def should_cancel() -> bool:
        calls["n"] += 1
        # Cancel after hashing + init + first part progress checks.
        return calls["n"] > 4

    uploader = DesktopUploader(base, "tok", sleep_fn=lambda _s: None)
    with pytest.raises(UploadCancelled):
        uploader.upload_file(
            path,
            collection_key="ck",
            decks=[DeckMeta(1, "A", 1)],
            sidecar={},
            should_cancel=should_cancel,
        )
    assert state.complete_called is False


def test_init_413_surfaces_message(inbox_server, tmp_path: Path):
    base, state = inbox_server
    state.init_status = 413
    state.init_message = (
        "Inbox full: unfinished packages total 4 GiB. Import or delete on phone."
    )
    path = tmp_path / "deck.apkg"
    _write_file(path, 16)
    uploader = DesktopUploader(base, "tok", sleep_fn=lambda _s: None)
    with pytest.raises(DesktopApiError) as ei:
        uploader.upload_file(
            path,
            collection_key="ck",
            decks=[DeckMeta(1, "A", 1)],
            sidecar={},
        )
    assert ei.value.is_too_large
    assert "4 GiB" in ei.value.message


def test_init_401(inbox_server, tmp_path: Path):
    base, state = inbox_server
    state.init_status = 401
    state.init_message = "revoked"
    path = tmp_path / "deck.apkg"
    _write_file(path, 8)
    uploader = DesktopUploader(base, "tok", sleep_fn=lambda _s: None)
    with pytest.raises(DesktopApiError) as ei:
        uploader.upload_file(
            path,
            collection_key="ck",
            decks=[DeckMeta(1, "A", 1)],
            sidecar={},
        )
    assert ei.value.is_unauthorized


def test_init_503(inbox_server, tmp_path: Path):
    base, state = inbox_server
    state.init_status = 503
    state.init_message = "maintenance"
    path = tmp_path / "deck.apkg"
    _write_file(path, 8)
    uploader = DesktopUploader(base, "tok", sleep_fn=lambda _s: None)
    with pytest.raises(DesktopApiError) as ei:
        uploader.upload_file(
            path,
            collection_key="ck",
            decks=[DeckMeta(1, "A", 1)],
            sidecar={},
        )
    assert ei.value.is_unavailable


def test_complete_reupload_required_retries_all_parts_once(
    inbox_server, tmp_path: Path
):
    base, state = inbox_server
    state.complete_reupload_failures = 1
    path = tmp_path / "deck.apkg"
    data = _write_file(path, PART_SIZE + 17)
    state.forced_part_count = 2
    uploader = DesktopUploader(base, "tok", sleep_fn=lambda _s: None)
    pkg_id = uploader.upload_file(
        path,
        collection_key="ck",
        decks=[DeckMeta(1, "A", 1)],
        sidecar={},
    )
    assert pkg_id == "pkg-1"
    assert state.complete_calls == 2
    assert state.part_attempts[1] == 2
    assert state.part_attempts[2] == 2
    assert state.parts[1] + state.parts[2] == data


def test_complete_reupload_required_stops_after_one_retry(
    inbox_server, tmp_path: Path
):
    base, state = inbox_server
    state.complete_reupload_failures = 5
    path = tmp_path / "deck.apkg"
    _write_file(path, 32)
    uploader = DesktopUploader(base, "tok", sleep_fn=lambda _s: None)
    with pytest.raises(DesktopApiError) as ei:
        uploader.upload_file(
            path,
            collection_key="ck",
            decks=[DeckMeta(1, "A", 1)],
            sidecar={},
        )
    assert ei.value.status == 409
    assert state.complete_calls == 2
    assert state.part_attempts[1] == 2


def test_complete_retries_503_complete_retry_and_409_lease_with_retry_after_without_reuploading_parts(
    inbox_server, tmp_path: Path
):
    base, state = inbox_server
    state.complete_responses = [
        (503, {"Retry-After": "3"}, {"error": "temp", "error_code": "desktop.complete_retry"}),
        (409, {}, {"error": "busy", "error_code": "desktop.complete_in_progress"}),
        (200, {}, {"status": "ready"}),
    ]
    path = tmp_path / "deck.apkg"
    _write_file(path, 64)
    sleeps: list[float] = []
    uploader = DesktopUploader(base, "tok", sleep_fn=sleeps.append)
    pkg_id = uploader.upload_file(
        path,
        collection_key="ck",
        decks=[DeckMeta(1, "A", 1)],
        sidecar={},
    )
    assert pkg_id == "pkg-1"
    assert state.complete_calls == 3
    assert state.part_attempts[1] == 1
    assert sleeps == [3.0, 2.0]


def test_complete_retries_409_parts_in_flight_then_succeeds(
    inbox_server, tmp_path: Path
):
    base, state = inbox_server
    state.complete_responses = [
        (409, {}, {"error": "in flight", "error_code": "desktop.parts_in_flight"}),
        (200, {}, {"status": "ready"}),
    ]
    path = tmp_path / "deck.apkg"
    _write_file(path, 64)
    sleeps: list[float] = []
    uploader = DesktopUploader(base, "tok", sleep_fn=sleeps.append)
    pkg_id = uploader.upload_file(
        path,
        collection_key="ck",
        decks=[DeckMeta(1, "A", 1)],
        sidecar={},
    )
    assert pkg_id == "pkg-1"
    assert state.complete_calls == 2
    assert state.part_attempts[1] == 1
    assert sleeps == [1.0]


def test_complete_stops_retrying_after_three_attempts(
    inbox_server, tmp_path: Path
):
    base, state = inbox_server
    state.complete_responses = [
        (503, {"Retry-After": "1"}, {"error": "temp", "error_code": "desktop.complete_retry"}),
        (503, {"Retry-After": "1"}, {"error": "temp", "error_code": "desktop.complete_retry"}),
        (503, {"Retry-After": "1"}, {"error": "temp", "error_code": "desktop.complete_retry"}),
        (503, {"Retry-After": "1"}, {"error": "temp", "error_code": "desktop.complete_retry"}),
    ]
    path = tmp_path / "deck.apkg"
    _write_file(path, 64)
    sleeps: list[float] = []
    uploader = DesktopUploader(base, "tok", sleep_fn=sleeps.append)
    with pytest.raises(DesktopApiError) as ei:
        uploader.upload_file(
            path,
            collection_key="ck",
            decks=[DeckMeta(1, "A", 1)],
            sidecar={},
        )
    assert ei.value.status == 503
    assert ei.value.error_code == "desktop.complete_retry"
    assert state.complete_calls == 3
    assert state.part_attempts[1] == 1
    assert sleeps == [1.0, 2.0]
