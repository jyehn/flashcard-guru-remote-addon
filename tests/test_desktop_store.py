import json
import threading
import time
from pathlib import Path

import pytest

from flashcard_guru_remote.desktop.store import (
    COLLECTION_KEY_PROFILE_FIELD,
    AccountNotConfirmed,
    DesktopCredentials,
    TokenStore,
    confirm_linked_account,
    get_or_create_collection_key,
    reject_linked_account,
    require_confirmed_credentials,
)


def test_token_store_round_trip(tmp_path: Path):
    store = TokenStore(str(tmp_path / "user_files"))
    assert store.load() is None
    creds = DesktopCredentials(
        desktop_token="tok-abc",
        account_label="j***@gmail.com",
        device_name="Jam's Mac",
        account_confirmed=True,
    )
    store.save(creds)
    loaded = store.load()
    assert loaded is not None
    assert loaded.desktop_token == "tok-abc"
    assert loaded.account_label == "j***@gmail.com"
    assert loaded.account_confirmed is True
    raw = json.loads(Path(store.path).read_text(encoding="utf-8"))
    assert raw["desktopToken"] == "tok-abc"
    assert raw["accountConfirmed"] is True


def test_token_store_defaults_unconfirmed(tmp_path: Path):
    """Older token files without accountConfirmed must not allow upload."""
    store = TokenStore(str(tmp_path))
    path = Path(store.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"desktopToken": "legacy", "accountLabel": "a***@x.com"}),
        encoding="utf-8",
    )
    loaded = store.load()
    assert loaded is not None
    assert loaded.account_confirmed is False
    assert loaded.can_upload is False


def test_token_store_clear(tmp_path: Path):
    store = TokenStore(str(tmp_path))
    store.save(DesktopCredentials(desktop_token="x"))
    store.clear()
    assert store.load() is None
    store.clear()  # idempotent


def test_unconfirmed_token_cannot_upload():
    creds = DesktopCredentials(
        desktop_token="tok",
        account_label="j***@gmail.com",
        account_confirmed=False,
    )
    assert creds.can_upload is False
    with pytest.raises(AccountNotConfirmed):
        require_confirmed_credentials(creds)


def test_confirmed_token_can_upload():
    creds = DesktopCredentials(
        desktop_token="tok",
        account_label="j***@gmail.com",
        account_confirmed=True,
    )
    assert require_confirmed_credentials(creds) is creds


def test_reject_linked_account_clears_token(tmp_path: Path):
    store = TokenStore(str(tmp_path))
    store.save(
        DesktopCredentials(
            desktop_token="tok",
            account_label="hacker@evil.com",
            account_confirmed=False,
        )
    )
    reject_linked_account(store)
    assert store.load() is None
    with pytest.raises(AccountNotConfirmed):
        require_confirmed_credentials(store.load())


def test_reject_linked_account_calls_server_revoke_and_clears(tmp_path: Path):
    from flashcard_guru_remote.desktop.errors import DesktopApiError

    store = TokenStore(str(tmp_path))
    creds = DesktopCredentials(
        desktop_token="tok-revoke",
        account_label="jam1@gmail.com",
        account_confirmed=False,
    )
    store.save(creds)
    revoked: list[str] = []
    reject_linked_account(store, creds, revoke_fn=revoked.append)
    assert revoked == ["tok-revoke"]
    assert store.load() is None

    # Already-revoked 401 on server should succeed silently and clear store.
    store.save(creds)
    reject_linked_account(
        store,
        creds,
        revoke_fn=lambda _t: (_ for _ in ()).throw(DesktopApiError(401, "revoked")),
    )
    assert store.load() is None

    # Transient network error still clears local store in finally before raising.
    store.save(creds)
    with pytest.raises(RuntimeError, match="offline"):
        reject_linked_account(
            store,
            creds,
            revoke_fn=lambda _t: (_ for _ in ()).throw(RuntimeError("offline")),
        )
    assert store.load() is None


def test_reject_linked_account_preserves_newly_paired_token(tmp_path: Path):
    store = TokenStore(str(tmp_path))
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="jam1@gmail.com",
        account_confirmed=True,
    )
    fresh_creds = DesktopCredentials(
        desktop_token="tok-fresh",
        account_label="jam2@gmail.com",
        account_confirmed=False,
    )

    # Case 1: user completes a new pairing while old revoke succeeds -> keep fresh token.
    store.save(old_creds)

    def revoke_and_repair(_tok: str) -> None:
        store.save(fresh_creds)

    reject_linked_account(store, old_creds, revoke_fn=revoke_and_repair)
    loaded = store.load()
    assert loaded is not None
    assert loaded.desktop_token == "tok-fresh"

    # Case 2: user completes a new pairing while old revoke fails -> still keep fresh token.
    store.save(old_creds)

    def revoke_fail_after_repair(_tok: str) -> None:
        store.save(fresh_creds)
        raise RuntimeError("offline")

    with pytest.raises(RuntimeError, match="offline"):
        reject_linked_account(store, old_creds, revoke_fn=revoke_fail_after_repair)
    loaded2 = store.load()
    assert loaded2 is not None
    assert loaded2.desktop_token == "tok-fresh"


def test_confirm_linked_account_persists(tmp_path: Path):
    store = TokenStore(str(tmp_path))
    creds = DesktopCredentials(
        desktop_token="tok",
        account_label="j***@gmail.com",
        account_confirmed=False,
    )
    store.save(creds)
    confirm_linked_account(store, creds)
    loaded = store.load()
    assert loaded is not None
    assert loaded.account_confirmed is True
    assert loaded.can_upload is True


def test_collection_key_stable():
    profile: dict = {}
    k1 = get_or_create_collection_key(profile)
    k2 = get_or_create_collection_key(profile)
    assert k1 == k2
    assert profile[COLLECTION_KEY_PROFILE_FIELD] == k1
    assert len(k1) == 36  # uuid4 string


def test_clear_returns_true_only_when_file_removed(tmp_path: Path, monkeypatch):
    store = TokenStore(str(tmp_path))
    assert store.clear() is False

    creds = DesktopCredentials(desktop_token="tok-rm", account_confirmed=True)
    store.save(creds)
    assert store.clear() is True
    assert store.load() is None
    assert store.clear() is False

    store.save(creds)

    def _deny(_path: str) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr("flashcard_guru_remote.desktop.store.os.remove", _deny)
    assert store.clear() is False
    assert store.clear_if_token("tok-rm") is False
    assert store.load() is not None


def test_clear_if_token_does_not_clobber_concurrent_save(
    tmp_path: Path, monkeypatch
):
    """Codex race: background reads old token, new pairing saves, background clears."""
    store = TokenStore(str(tmp_path))
    old_creds = DesktopCredentials(
        desktop_token="tok-old",
        account_label="old@example.com",
        account_confirmed=True,
    )
    fresh_creds = DesktopCredentials(
        desktop_token="tok-fresh",
        account_label="new@example.com",
        account_confirmed=False,
    )
    store.save(old_creds)

    read_old = threading.Event()
    orig_from_dict = DesktopCredentials.from_dict

    def slowed_from_dict(cls, data):
        parsed = orig_from_dict(data)
        if parsed.desktop_token == "tok-old":
            read_old.set()
            time.sleep(0.05)
        return parsed

    monkeypatch.setattr(
        DesktopCredentials, "from_dict", classmethod(slowed_from_dict)
    )

    cleared: list[bool] = []
    t_clear = threading.Thread(
        target=lambda: cleared.append(store.clear_if_token("tok-old"))
    )
    t_save = threading.Thread(target=lambda: store.save(fresh_creds))

    t_clear.start()
    assert read_old.wait(timeout=2)
    t_save.start()
    t_clear.join(timeout=5)
    t_save.join(timeout=5)

    loaded = store.load()
    assert loaded is not None
    assert loaded.desktop_token == "tok-fresh"
    assert cleared == [True]
