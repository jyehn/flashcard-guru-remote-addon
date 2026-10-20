# Flashcard Guru Remote

A free Anki desktop add-on that pairs with the [Guru](https://guruowl.com/app/) iOS app ([App Store](https://apps.apple.com/app/id6757980593)).

**Setup guide**: <https://guruowl.com/app/anki-remote/>
**Online remote tester** (8BitDo & Bluetooth page turners): <https://guruowl.com/anki-remote-tester>
**Support & bug reports**: <https://guruowl.com/app/support/>
**Source**: <https://github.com/jyehn/flashcard-guru-remote-addon>
**AnkiWeb**: <https://ankiweb.net/shared/info/1196082853>
**License**: LGPL-3.0-or-later

Two features share this add-on:

1. **Anki Remote** — turn your iPhone into a wireless review remote over LAN (supports cheap 8BitDo controllers bridged through your phone — test with the [Anki Remote Tester](https://guruowl.com/anki-remote-tester))
2. **Send to GuruOwl** — export decks from Anki Desktop and open them on your iPhone

> **Companion app required.** This add-on does nothing on its own — install the [Guru](https://apps.apple.com/app/id6757980593) iOS app ([learn more](https://guruowl.com/app/)) to use either feature.

## Install

**End users:**

1. In Anki Desktop, open `Tools → Add-ons → Get Add-ons…`
2. Paste the AnkiWeb code: **`1196082853`** ([listing](https://ankiweb.net/shared/info/1196082853))
3. Restart Anki
4. The first time the add-on starts, macOS asks **"Allow incoming connections?"** — click **Allow**. If you missed it, go to `System Settings → Network → Firewall → Options` and add Python.

**Sideload (testing pre-release builds):**

Run `./scripts/build_ankiaddon.sh` — this produces
`dist/flashcard-guru-remote-<version>.ankiaddon`. Drag that file onto
Anki, or `open -a Anki dist/flashcard-guru-remote-<version>.ankiaddon`.

## Use — Anki Remote (LAN)

1. In Anki: `Tools → Connect Phone (Flashcard Guru Remote)…` — a QR code appears
2. In the iOS app: `Settings → Desk Remote → Pair with Mac` — scan the QR code
3. Done — open any deck on your Mac and your iPhone takes over

Requires Anki Desktop **2.1.55+**. LAN only; no cloud.

## Use — Send to GuruOwl

Requires **Anki 23.10 or newer**. On older Anki, the menu item explains that an upgrade is needed.

1. In Anki: `Tools → Send to GuruOwl…`
2. First time: scan the QR code (or type the 8-character code) with your iPhone, then confirm the link in GuruOwl
3. Select one or more top-level decks → **Send**
4. On your iPhone, open GuruOwl — a banner appears when the package is ready to import

**Unlink this computer** in the dialog only deletes the local token. Also remove the Mac under GuruOwl → Settings → Linked computers.

### Privacy

Deck packages travel from Anki Desktop → GuruOwl servers → your own iPhone. After a successful import the server deletes the package. Unclaimed packages expire after **14 days**. GuruOwl does not use your decks for training or share them with other accounts.

### Cancelled uploads

If you cancel mid-upload, the add-on stops sending parts and does **not** call a separate abort API. Any partial package is left for the server's normal expiry cleanup (same 14-day window).

### Local / staging server

Default API host: `https://guruowl.com`.

Override for development:

- Environment: `GURUOWL_BASE_URL=http://localhost:3000`
- Or add-on config key `guruowl_base_url` (see `config.md`)

### Manual test checklist

| Anki | macOS | Pair QR | Send 1 small deck | Send deck with media | Cancel mid-upload | Unlink |
|------|-------|---------|-------------------|----------------------|-------------------|--------|
| 23.10 | ✓ | | | | | |
| 24.11 | ✓ | | | | | |
| 25.x | ✓ | | | | | |

Also verify: old Anki (<23.10) shows the upgrade message; LAN **Connect Phone** still works after installing 0.2.0.

## Development

```bash
# Install dev dependencies (only for running tests)
pip install pytest pytest-asyncio websockets 'qrcode[pil]'

# Run tests
pytest
```

Vendored runtime deps live under `flashcard_guru_remote/vendor/` and are populated by:

```bash
./scripts/vendor_deps.sh
```

To produce a release `.ankiaddon`:

```bash
./scripts/build_ankiaddon.sh
```

The output zip flattens the `flashcard_guru_remote/` package contents to
the zip root (Anki expects `__init__.py` at the top level of the addon
folder), so dev imports `from .server import …` keep working unchanged.

## Release process

See [`ANKIWEB.md`](ANKIWEB.md) for the listing copy + submission
checklist and [`CHANGELOG.md`](CHANGELOG.md) for the version history.

**Do not upload to AnkiWeb until jam approves.** Phase 1 ships the
`.ankiaddon` artifact only.

## License

LGPL-3.0-or-later. See `LICENSE`. The companion iOS app (Guru) is closed-source; only this add-on is open source.

## Requirements

- Anki Desktop **2.1.55+** for Anki Remote (Qt6 builds recommended)
- Anki Desktop **23.10+** for Send to GuruOwl
- macOS (officially supported); Windows works but is not actively QA'd
