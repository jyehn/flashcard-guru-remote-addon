"""Top-level deck listing + size estimates (collection-facing helpers)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class TopLevelDeck:
    anki_deck_id: int
    name: str
    card_count: int
    estimated_bytes: int
    preset_id: int


def is_top_level_deck_name(name: str) -> bool:
    return "::" not in name


def estimate_deck_bytes(card_count: int, media_bytes: int = 0) -> int:
    """Rough package size: media + ~400 bytes of note/card/scheduling overhead."""
    return int(media_bytes) + int(card_count) * 400


def list_top_level_decks(
    *,
    names_and_ids: list[tuple[str, int]],
    card_count_fn: Callable[[int], int],
    preset_id_fn: Callable[[int], int],
    media_bytes_fn: Callable[[int], int] | None = None,
) -> list[TopLevelDeck]:
    """Pure listing so tests can inject fake collection accessors."""
    out: list[TopLevelDeck] = []
    for name, deck_id in names_and_ids:
        if not is_top_level_deck_name(name):
            continue
        if name == "Default" and card_count_fn(deck_id) == 0:
            # Skip empty Default noise — matches common Anki UI filtering.
            continue
        cards = int(card_count_fn(deck_id))
        media = int(media_bytes_fn(deck_id)) if media_bytes_fn else 0
        out.append(
            TopLevelDeck(
                anki_deck_id=int(deck_id),
                name=name,
                card_count=cards,
                estimated_bytes=estimate_deck_bytes(cards, media),
                preset_id=int(preset_id_fn(deck_id)),
            )
        )
    out.sort(key=lambda d: d.name.lower())
    return out


def format_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / (1024 * 1024 * 1024):.2f} GB"


def collect_from_anki_col(col: Any) -> list[TopLevelDeck]:
    """Build the list from a live ``mw.col`` (Anki 23.10+)."""
    names_and_ids: list[tuple[str, int]] = []
    try:
        for item in col.decks.all_names_and_ids(skip_empty_default=False):
            # DeckNameId has .name / .id
            names_and_ids.append((str(item.name), int(item.id)))
    except TypeError:
        for item in col.decks.all_names_and_ids():
            names_and_ids.append((str(item.name), int(item.id)))
    except Exception:
        for deck in col.decks.all():
            names_and_ids.append((str(deck["name"]), int(deck["id"])))

    def card_count(deck_id: int) -> int:
        try:
            return int(col.decks.card_count(deck_id, include_subdecks=True))
        except TypeError:
            try:
                return int(col.decks.card_count(deck_id, True))
            except Exception:
                pass
        except Exception:
            pass
        # Fallback: find tree counts
        try:
            return int(col.db.scalar(
                "select count() from cards where did in "
                f"{col.decks.deck_and_child_ids(deck_id)}"
            ) or 0)
        except Exception:
            return 0

    def preset_id(deck_id: int) -> int:
        try:
            conf = col.decks.config_dict_for_deck_id(deck_id)
            return int(conf.get("id", 1))
        except Exception:
            return 1

    def media_bytes(deck_id: int) -> int:
        # Best-effort: skip expensive media walk for the list view.
        # Size is an estimate; exact size comes from the exported .apkg.
        return 0

    return list_top_level_decks(
        names_and_ids=names_and_ids,
        card_count_fn=card_count,
        preset_id_fn=preset_id,
        media_bytes_fn=media_bytes,
    )
