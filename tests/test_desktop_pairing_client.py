"""Pairing client against a tiny stdlib HTTP server."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from flashcard_guru_remote.desktop.errors import DesktopApiError
from flashcard_guru_remote.desktop.pairing_client import DesktopPairingClient


class _State:
    def __init__(self) -> None:
        self.start_count = 0
        self.poll_count = 0
        self.approve_on_poll = 2  # become approved on Nth poll
        self.me_status = 200
        self.poll_status_override: int | None = None
        self.account_email = "jam@gmail.com"
        self.revoked_tokens: set[str] = set()
        self.unlink_calls: list[str] = []


def _make_handler(state: _State):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # noqa: A003
            return

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def _json(self, code: int, payload: dict):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802
            if self.path == "/api/desktop/link/start":
                state.start_count += 1
                _ = self._read_json()
                self._json(
                    200,
                    {
                        "linkCode": "K7Q4M2XD",
                        "pollToken": "poll-token-1",
                        "expiresAt": "2099-01-01T00:00:00Z",
                        "linkUrl": "https://guruowl.com/l/desktop?code=K7Q4M2XD",
                    },
                )
                return
            if self.path == "/api/desktop/link/poll":
                state.poll_count += 1
                _ = self._read_json()
                if state.poll_status_override is not None:
                    self._json(state.poll_status_override, {"message": "gone"})
                    return
                if state.poll_count >= state.approve_on_poll:
                    self._json(
                        200,
                        {
                            "status": "approved",
                            "desktopToken": "desk-token-xyz",
                            "accountLabel": state.account_email,
                        },
                    )
                else:
                    self._json(200, {"status": "pending"})
                return
            if self.path == "/api/desktop/unlink":
                auth = self.headers.get("Authorization", "")
                if not auth.startswith("Bearer "):
                    self._json(401, {"message": "unauthorized"})
                    return
                token = auth[len("Bearer ") :].strip()
                if token in state.revoked_tokens:
                    self._json(
                        401,
                        {"message": "revoked", "error_code": "desktop.token_revoked"},
                    )
                    return
                state.revoked_tokens.add(token)
                state.unlink_calls.append(token)
                self._json(200, {"revoked": True})
                return
            self._json(404, {"message": "not found"})

        def do_GET(self):  # noqa: N802
            if self.path == "/api/desktop/me":
                auth = self.headers.get("Authorization", "")
                token = auth[len("Bearer ") :].strip() if auth.startswith("Bearer ") else ""
                if (
                    state.me_status == 401
                    or not token
                    or token in state.revoked_tokens
                ):
                    self._json(401, {"message": "unauthorized"})
                    return
                self._json(
                    200,
                    {"accountLabel": state.account_email, "deviceName": "Jam's Mac"},
                )
                return
            self._json(404, {"message": "not found"})

    return Handler


@pytest.fixture
def pairing_server():
    state = _State()
    server = HTTPServer(("127.0.0.1", 0), _make_handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base = f"http://{host}:{port}"
    yield base, state
    server.shutdown()


def test_start_and_display_code(pairing_server):
    base, state = pairing_server
    client = DesktopPairingClient(base)
    link = client.start(
        device_name="Mac",
        platform="mac",
        addon_version="0.2.0",
        anki_version="25.02",
    )
    assert state.start_count == 1
    assert link.link_code == "K7Q4M2XD"
    assert link.display_code == "K7Q4-M2XD"
    assert "code=K7Q4M2XD" in link.link_url


def test_poll_until_approved(pairing_server):
    base, state = pairing_server
    state.approve_on_poll = 3
    client = DesktopPairingClient(base)
    sleeps: list[float] = []
    result = client.poll_until_approved(
        "poll-token-1",
        interval_s=0.01,
        timeout_s=5,
        sleep_fn=sleeps.append,
        monotonic_fn=lambda: 0.0,  # never times out in this test
    )
    assert result.approved
    assert result.desktop_token == "desk-token-xyz"
    assert result.account_label == "jam@gmail.com"
    assert state.poll_count == 3
    assert len(sleeps) == 2


def test_poll_expired(pairing_server):
    base, state = pairing_server
    state.poll_status_override = 410
    client = DesktopPairingClient(base)
    with pytest.raises(DesktopApiError) as ei:
        client.poll("x")
    assert ei.value.is_gone


def test_me_ok_and_401(pairing_server):
    base, state = pairing_server
    client = DesktopPairingClient(base)
    me = client.me("good-token")
    assert me.account_label == "jam@gmail.com"
    state.me_status = 401
    with pytest.raises(DesktopApiError) as ei:
        client.me("good-token")
    assert ei.value.is_unauthorized


def test_full_email_distinguishes_same_prefix_accounts(pairing_server):
    base, state = pairing_server
    client = DesktopPairingClient(base)

    state.approve_on_poll = 1
    state.account_email = "jam1@gmail.com"
    p1 = client.poll("poll-1")
    m1 = client.me("tok-1")

    state.account_email = "jam2@gmail.com"
    p2 = client.poll("poll-2")
    m2 = client.me("tok-2")

    assert p1.account_label == "jam1@gmail.com"
    assert m1.account_label == "jam1@gmail.com"
    assert p2.account_label == "jam2@gmail.com"
    assert m2.account_label == "jam2@gmail.com"
    assert p1.account_label != p2.account_label


def test_unlink_revokes_server_token(pairing_server):
    base, state = pairing_server
    client = DesktopPairingClient(base)
    assert client.me("desk-token-xyz").account_label == "jam@gmail.com"

    client.unlink("desk-token-xyz")
    assert state.unlink_calls == ["desk-token-xyz"]

    with pytest.raises(DesktopApiError) as ei:
        client.me("desk-token-xyz")
    assert ei.value.is_unauthorized
