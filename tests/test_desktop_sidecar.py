from flashcard_guru_remote.desktop.sidecar import (
    build_sidecar,
    collect_presets_for_decks,
    preset_from_deck_config,
)


def test_build_sidecar_shape():
    doc = build_sidecar(
        anki_version="25.02",
        addon_version="0.2.0",
        collection_key="ck",
        decks=[{"ankiDeckId": 1, "name": "AnKing", "presetId": 10}],
        presets=[
            {
                "id": 10,
                "name": "Default",
                "fsrsEnabled": False,
                "fsrsWeights": None,
                "desiredRetention": None,
                "newPerDay": 20,
                "reviewsPerDay": 200,
            }
        ],
        exported_at="2026-10-19T12:00:00Z",
    )
    assert doc["ankiVersion"] == "25.02"
    assert doc["addonVersion"] == "0.2.0"
    assert doc["collectionKey"] == "ck"
    assert doc["exportedAt"] == "2026-10-19T12:00:00Z"
    assert doc["decks"][0]["presetId"] == 10
    assert doc["presets"][0]["fsrsEnabled"] is False


def test_preset_fsrs_disabled_when_no_weights():
    preset = preset_from_deck_config(
        {
            "id": 1,
            "name": "Default",
            "new": {"perDay": 15},
            "rev": {"perDay": 100},
        }
    )
    assert preset["fsrsEnabled"] is False
    assert preset["fsrsWeights"] is None
    assert preset["newPerDay"] == 15
    assert preset["reviewsPerDay"] == 100


def test_preset_fsrs_enabled_with_weights():
    weights = [0.4, 0.6, 2.4, 5.8]
    preset = preset_from_deck_config(
        {
            "id": 2,
            "name": "FSRS",
            "fsrsWeights": weights,
            "desiredRetention": 0.9,
            "new": {"perDay": 10},
            "rev": {"perDay": 50},
        }
    )
    assert preset["fsrsEnabled"] is True
    assert preset["fsrsWeights"] == weights
    assert preset["desiredRetention"] == 0.9


def test_collect_presets_unique_and_missing():
    configs = [
        {"id": 1, "name": "A", "new": {"perDay": 1}, "rev": {"perDay": 1}},
        {
            "id": 2,
            "name": "B",
            "fsrsWeights": [1.0],
            "desiredRetention": 0.85,
            "new": {"perDay": 2},
            "rev": {"perDay": 2},
        },
    ]
    presets = collect_presets_for_decks([2, 2, 99], configs)
    assert [p["id"] for p in presets] == [2, 99]
    assert presets[0]["fsrsEnabled"] is True
    assert presets[1]["fsrsEnabled"] is False
