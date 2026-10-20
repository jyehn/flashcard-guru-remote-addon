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
    ``presets`` items: ``{id, name, fsrsEnabled, fsrsWeights, fsrsParamsVersion,
    desiredRetention, newPerDay, reviewsPerDay}``
    """
    return {
        "ankiVersion": anki_version,
        "addonVersion": addon_version,
        "exportedAt": exported_at or utc_now_iso(),
        "collectionKey": collection_key,
        "decks": [dict(d) for d in decks],
        "presets": [dict(p) for p in presets],
    }


def _nonempty_params(value: Any) -> list[float] | None:
    """Return a float list when Anki stored real FSRS params; else None.

    Empty lists count as absent — Anki 25.x keeps ``fsrsParams6: []`` on
    presets until the user (or optimizer) writes weights.
    """
    if not value:
        return None
    if not isinstance(value, (list, tuple)):
        return None
    try:
        return [float(x) for x in value]
    except (TypeError, ValueError):
        return None


def extract_fsrs_params(
    conf: Mapping[str, Any],
) -> tuple[list[float] | None, int | None]:
    """Pick the newest FSRS param vector on a deck config.

    Preference order (Anki 25.x → older):
      ``fsrsParams6`` (version 6) → ``fsrsParams5`` (5) → ``fsrsWeights`` (4).

    Returns ``(weights, version)``. Both are ``None`` when no params are
    stored — the phone should fall back to its defaults.
    """
    for key, version in (
        ("fsrsParams6", 6),
        ("fsrsParams5", 5),
        ("fsrsWeights", 4),
        # Defensive snake_case aliases if a future build renames the dict keys.
        ("fsrs_params6", 6),
        ("fsrs_params5", 5),
        ("fsrs_weights", 4),
    ):
        params = _nonempty_params(conf.get(key))
        if params is not None:
            return params, version
    return None, None


def preset_from_deck_config(
    conf: Mapping[str, Any],
    *,
    fsrs_enabled: bool,
) -> dict[str, Any]:
    """Map an Anki deck-config dict to a sidecar preset entry.

    ``fsrs_enabled`` is the **collection-level** switch
    (``col.get_config("fsrs", False)``). Anki 23.10+ does not store an
    on/off flag per preset.
    """
    weights, params_version = extract_fsrs_params(conf)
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
        "fsrsEnabled": bool(fsrs_enabled),
        "fsrsWeights": weights,
        "fsrsParamsVersion": params_version,
        "desiredRetention": float(desired) if desired is not None else None,
        "newPerDay": int(new_per_day or 0),
        "reviewsPerDay": int(reviews_per_day or 0),
    }


def empty_preset_stub(preset_id: int, *, fsrs_enabled: bool) -> dict[str, Any]:
    return {
        "id": int(preset_id),
        "name": "",
        "fsrsEnabled": bool(fsrs_enabled),
        "fsrsWeights": None,
        "fsrsParamsVersion": None,
        "desiredRetention": None,
        "newPerDay": 0,
        "reviewsPerDay": 0,
    }


def collect_presets_for_decks(
    deck_preset_ids: Iterable[int],
    all_configs: Sequence[Mapping[str, Any]],
    *,
    fsrs_enabled: bool,
) -> list[dict[str, Any]]:
    """Return unique presets referenced by the selected decks."""
    wanted = {int(x) for x in deck_preset_ids}
    by_id = {int(c.get("id", -1)): c for c in all_configs}
    out: list[dict[str, Any]] = []
    for pid in sorted(wanted):
        conf = by_id.get(pid)
        if conf is None:
            out.append(empty_preset_stub(pid, fsrs_enabled=fsrs_enabled))
        else:
            out.append(preset_from_deck_config(conf, fsrs_enabled=fsrs_enabled))
    return out
