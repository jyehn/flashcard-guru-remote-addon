# Send to GuruOwl — bridge-addon result

Branch: `feat/send-to-guruowl` (not pushed)

## Commits

1. **`b55120b`** — `feat(desktop): add GuruOwl pairing client, uploader, and sidecar`
   - Pure-Python modules under `flashcard_guru_remote/desktop/`
   - Pairing client (`/link/start`, `/link/poll`, `/me`), token store in `user_files/`, collectionKey helpers, sidecar builder, 8 MiB multipart uploader with retries/cancel, deck listing helpers, export wrapper
   - pytest against fake HTTP servers

2. **`fd6d06d`** — `feat(desktop): wire Send to GuruOwl dialog into Tools menu`
   - `ui_send_dialog.py` + `_anki_entry.py` menu entry
   - Pairing QR/code UI, deck multi-select, QueryOp export, upload progress, unlink

3. **`25023e2`** — `docs: ship Send to GuruOwl as 0.2.0`
   - README section (usage, privacy, cancel behavior, manual QA matrix)
   - CHANGELOG 0.2.0, `manifest.json` → `0.2.0`, config.md base URL note

4. **`68d6c76`** — `docs: add Send to GuruOwl handoff result`
   - This file

## pytest

**Default (no Anki):**

```
105 passed, 1 skipped
```

(`tests/test_desktop_anki_integration.py` skipped via `pytest.importorskip("anki")`.)

**Anki 25.9.5 venv** (`…/scratchpad/ankivenv/bin/python`):

```
107 passed
```

(Includes live export round-trip + collection-level FSRS sidecar assertions.)

## `.ankiaddon`

```
/Users/jam/codes/flashcard-guru-remote-addon/dist/flashcard-guru-remote-0.2.0.ankiaddon
```

Built with `./scripts/build_ankiaddon.sh`. Not uploaded to AnkiWeb.

## Review round 1 fix

- `fsrsEnabled` now follows **collection** `col.get_config("fsrs")`, not presence of weights.
- `fsrsWeights` prefers `fsrsParams6` → `fsrsParams5` → `fsrsWeights`; empty arrays → `null`.
- New `fsrsParamsVersion`: `6` / `5` / `4` / `null`.

## Spec deviations / decisions

- **Cancel / abort**: no abort API in RFC §4.3. Cancel stops further PUTs and skips `complete`; partial packages rely on server 14-day expiry. Documented in README.
- **Menu visibility**: `Send to GuruOwl…` is always listed; Anki &lt; 23.10 shows an upgrade message on click (matches BRIEF “老版本点开后提示”).
- **Size estimate in deck list**: card-count heuristic only (no media walk) for responsiveness; exact size comes from the exported `.apkg` at upload time.
- **One package per selected top-level deck**: each deck is exported and uploaded as its own inbox package (matches RFC §5 “各导一个包”).
- **`DeckIdLimit` import**: tries `anki.collection` / `anki.import_export_pb2` / `anki.exporting` for cross-version Anki 23.10–25.x compatibility — not verified in a live Anki yet.

## Not verified in real Anki

- QR rendering / pairing against a live GuruOwl server
- `QueryOp` + `col.export_anki_package` on Anki 23.10 / 24.11 / 25.x
- End-to-end upload → iPhone inbox
- macOS firewall / profile `collectionKey` persistence across restarts
- Unlink + token clear + re-pair flow on device

Please sideload `dist/flashcard-guru-remote-0.2.0.ankiaddon` and run the README manual checklist.
