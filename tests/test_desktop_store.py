import json
from pathlib import Path

from flashcard_guru_remote.desktop.store import (
    COLLECTION_KEY_PROFILE_FIELD,
    DesktopCredentials,
    TokenStore,
    get_or_create_collection_key,
)


def test_token_store_round_trip(tmp_path: Path):
    store = TokenStore(str(tmp_path / "user_files"))
    assert store.load() is None
    creds = DesktopCredentials(
        desktop_token="tok-abc",
        account_label="j***@gmail.com",
        device_name="Jam's Mac",
    )
    store.save(creds)
    loaded = store.load()
    assert loaded is not None
    assert loaded.desktop_token == "tok-abc"
    assert loaded.account_label == "j***@gmail.com"
    raw = json.loads(Path(store.path).read_text(encoding="utf-8"))
    assert raw["desktopToken"] == "tok-abc"


def test_token_store_clear(tmp_path: Path):
    store = TokenStore(str(tmp_path))
    store.save(DesktopCredentials(desktop_token="x"))
    store.clear()
    assert store.load() is None
    store.clear()  # idempotent


def test_collection_key_stable():
    profile: dict = {}
    k1 = get_or_create_collection_key(profile)
    k2 = get_or_create_collection_key(profile)
    assert k1 == k2
    assert profile[COLLECTION_KEY_PROFILE_FIELD] == k1
    assert len(k1) == 36  # uuid4 string
