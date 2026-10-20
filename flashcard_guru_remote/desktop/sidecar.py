"""Build the sidecar JSON shipped with each inbox package (RFC-024 §5)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def build_sidecar(
    *,
    anki_version: str,
    addon_version: str,
    collection_key: str,
    decks: Sequence[Mapping[str, Any]],
    presets: Sequence[Mapping[str, Any]],
    exported_at: str | None = None,
) -> dict[str, Any]:
    """Assemble the sidecar document.

    ``decks`` items: ``{ankiDeckId, name, presetId}``
    ``presets`` items: ``{id, name, fsrsEnabled, fsrsWeights, desiredRetention,
    newPerDay, reviewsPerDay}``
    """
    return {
        "ankiVersion": anki_version,
        "addonVersion": addon_version,
        "exportedAt": exported_at or utc_now_iso(),
        "collectionKey": collection_key,
        "decks": [dict(d) for d in decks],
        "presets": [dict(p) for p in presets],
    }


def preset_from_deck_config(conf: Mapping[str, Any]) -> dict[str, Any]:
    """Map an Anki deck-config dict to a sidecar preset entry.

    FSRS is considered enabled when the config carries usable FSRS weights
    (Anki stores them on the preset once the user turns FSRS on).
    """
    weights = conf.get("fsrsWeights")
    if weights is None:
        weights = conf.get("fsrs_weights")
    fsrs_enabled = bool(weights)
    desired = conf.get("desiredRetention")
    if desired is None:
        desired = conf.get("desired_retention")

    new_block = conf.get("new") or {}
    rev_block = conf.get("rev") or {}
    new_per_day = new_block.get("perDay", new_block.get("perday", 0))
    reviews_per_day = rev_block.get("perDay", rev_block.get("perday", 0))

    return {
        "id": int(conf.get("id", 0)),
        "name": str(conf.get("name") or ""),
        "fsrsEnabled": fsrs_enabled,
        "fsrsWeights": list(weights) if fsrs_enabled else None,
        "desiredRetention": float(desired) if desired is not None else None,
        "newPerDay": int(new_per_day or 0),
        "reviewsPerDay": int(reviews_per_day or 0),
    }


def collect_presets_for_decks(
    deck_preset_ids: Iterable[int],
    all_configs: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Return unique presets referenced by the selected decks."""
    wanted = {int(x) for x in deck_preset_ids}
    by_id = {int(c.get("id", -1)): c for c in all_configs}
    out: list[dict[str, Any]] = []
    for pid in sorted(wanted):
        conf = by_id.get(pid)
        if conf is None:
            out.append(
                {
                    "id": pid,
                    "name": "",
                    "fsrsEnabled": False,
                    "fsrsWeights": None,
                    "desiredRetention": None,
                    "newPerDay": 0,
                    "reviewsPerDay": 0,
                }
            )
        else:
            out.append(preset_from_deck_config(conf))
    return out
