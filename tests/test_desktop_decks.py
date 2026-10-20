from flashcard_guru_remote.desktop.decks import (
    estimate_deck_bytes,
    format_bytes,
    list_top_level_decks,
)


def test_list_top_level_skips_subdecks_and_empty_default():
    decks = list_top_level_decks(
        names_and_ids=[
            ("AnKing", 1),
            ("AnKing::Extra", 2),
            ("Default", 3),
            ("Japanese", 4),
        ],
        card_count_fn=lambda did: {1: 100, 2: 5, 3: 0, 4: 20}[did],
        preset_id_fn=lambda did: 10,
        media_bytes_fn=lambda did: 1000 if did == 1 else 0,
    )
    names = [d.name for d in decks]
    assert names == ["AnKing", "Japanese"]
    anking = decks[0]
    assert anking.card_count == 100
    assert anking.estimated_bytes == estimate_deck_bytes(100, 1000)


def test_format_bytes():
    assert format_bytes(500) == "500 B"
    assert "KB" in format_bytes(2048)
    assert "MB" in format_bytes(3 * 1024 * 1024)
