from flashcard_guru_remote.desktop.sidecar import (
    build_sidecar,
    collect_presets_for_decks,
    extract_fsrs_params,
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
                "fsrsParamsVersion": None,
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


def test_fsrs_enabled_follows_collection_switch_not_weights():
    """Bug fix: collection fsrs=True must set fsrsEnabled even with empty params."""
    conf = {
        "id": 1,
        "name": "Default",
        "fsrsWeights": [],
        "fsrsParams5": [],
        "fsrsParams6": [],
        "desiredRetention": 0.9,
        "new": {"perDay": 15},
        "rev": {"perDay": 100},
    }
    on = preset_from_deck_config(conf, fsrs_enabled=True)
    assert on["fsrsEnabled"] is True
    assert on["fsrsWeights"] is None
    assert on["fsrsParamsVersion"] is None
    assert on["desiredRetention"] == 0.9

    off = preset_from_deck_config(conf, fsrs_enabled=False)
    assert off["fsrsEnabled"] is False


def test_extract_prefers_params6_then_5_then_weights():
    assert extract_fsrs_params(
        {"fsrsParams6": [0.1, 0.2], "fsrsParams5": [9.0], "fsrsWeights": [8.0]}
    ) == ([0.1, 0.2], 6)
    assert extract_fsrs_params(
        {"fsrsParams6": [], "fsrsParams5": [1.0, 2.0], "fsrsWeights": [3.0]}
    ) == ([1.0, 2.0], 5)
    assert extract_fsrs_params(
        {"fsrsParams6": [], "fsrsParams5": [], "fsrsWeights": [0.4, 0.6]}
    ) == ([0.4, 0.6], 4)
    assert extract_fsrs_params({}) == (None, None)


def test_preset_includes_params_version():
    preset = preset_from_deck_config(
        {
            "id": 2,
            "name": "FSRS",
            "fsrsParams6": [0.4, 0.6, 2.4, 5.8],
            "desiredRetention": 0.9,
            "new": {"perDay": 10},
            "rev": {"perDay": 50},
        },
        fsrs_enabled=True,
    )
    assert preset["fsrsEnabled"] is True
    assert preset["fsrsWeights"] == [0.4, 0.6, 2.4, 5.8]
    assert preset["fsrsParamsVersion"] == 6


def test_collect_presets_unique_and_missing():
    configs = [
        {"id": 1, "name": "A", "new": {"perDay": 1}, "rev": {"perDay": 1}},
        {
            "id": 2,
            "name": "B",
            "fsrsParams5": [1.0],
            "desiredRetention": 0.85,
            "new": {"perDay": 2},
            "rev": {"perDay": 2},
        },
    ]
    presets = collect_presets_for_decks(
        [2, 2, 99], configs, fsrs_enabled=True
    )
    assert [p["id"] for p in presets] == [2, 99]
    assert presets[0]["fsrsEnabled"] is True
    assert presets[0]["fsrsParamsVersion"] == 5
    assert presets[1]["fsrsEnabled"] is True
    assert presets[1]["fsrsWeights"] is None
    assert presets[1]["fsrsParamsVersion"] is None
