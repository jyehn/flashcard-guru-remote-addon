# Flashcard Guru Remote — Changelog

## 0.2.0 (2026-12-04)

**Send to GuruOwl** (RFC-024 Phase 1), rebased onto 0.1.7 (Guru branding and
`guruowl.com` links): export selected top-level decks from Anki Desktop and
deliver them to your iPhone via GuruOwl's desktop bridge.

- New menu: `Tools → Send to GuruOwl…` (Anki 23.10+; older Anki shows an
  upgrade message when opened)
- Device pairing: QR + 8-character code, polled until the phone confirms,
  followed by account-label confirmation on desktop before upload
- Multipart upload (8 MiB parts, retries with backoff) with progress + cancel
- Sidecar JSON carries per-deck presets and collection-level FSRS settings
- Token stored in `user_files/` (survives upgrades); Unlink clears it locally
- Existing LAN remote-control flow is unchanged

## 0.1.7 (2026-11-17)

Listing and copy only, no behavior change. App Store links now use the app
id (the old slug URL returned 404). The app is now called Guru, and the
links point to guruowl.com. The in-app hint names the current iOS menu,
Settings → Desk Remote.

## 0.1.6 (2026-05-10)

Bug fix: 0.1.5 guessed wrong on the Reviewer method names — `show_answer`
doesn't exist either. Verified against ankitects/anki release branch
source: the actual API is `_showAnswer` (single underscore prefix,
camelCase), and `_answerCard`. The `_invoke_first` lookup now leads
with the real names. `mw.undo()` is the real undo entry point, not
`mw.onUndo()`.

Added `tests/test_anki_bridge.py` with parametrised tests against
fake reviewers in both `_showAnswer` (real Anki) and `show_answer`
(hypothetical future) spellings, so any future drift gets caught
before a release.

## 0.1.5 (2026-05-10)

Bug fix: pressing Show Answer / rating buttons / replay / undo on the
iPhone crashed Anki 25.x with `Reviewer object has no attribute
showAnswer` etc. Anki 25.x renamed the Reviewer methods from
camelCase → snake_case (PEP-8 housekeeping):

  showAnswer  → show_answer
  _answerCard → _answer_card
  replayAudio → replay_audio
  mw.onUndo   → mw.undo / mw.col.undo

The bridge now tries each name in order of recency and falls back to
the older camelCase form for 2.1.x users. Wrapped in a
`_invoke_first` helper so the dispatcher code stays clean.

## 0.1.4 (2026-05-10)

Fourth attempt at fixing the QR render on Qt 6.9 / macOS 15. 0.1.3's
`QPainter.fillRect` path still produced a small black blob instead of
the expected QR pattern. Switched the implementation to use
`QImage.setPixel` — the lowest-level pixel-buffer API in Qt — to write
each "on" module directly. No painter, no brush, no pen, no float
rounding. Then converted to QPixmap and nearest-neighbour-scaled to
display size.

Also drops a debug PNG of the raw 45×45 matrix to
`/tmp/flashcard-guru-qr-debug.png` and logs matrix + pixmap dimensions
to Anki's log, so if 0.1.4 still misrenders we can inspect ground
truth directly.

## 0.1.3 (2026-05-10)

Bug fix (third time, last time): 0.1.2's `painter.drawRect` rendering
collapsed the QR into a small black square in the upper-left of the
canvas on Qt 6.9 / macOS 15. Suspected cause: `setPen(Qt.PenStyle.
NoPen)` not actually disabling the pen on this Qt build, so each
module's "outline" overlapped its neighbours' fill into a blob.

Switched to a render path with no float math and no pen state at
all: paint a tiny `n × n` (one logical pixel per QR module + quiet
zone) pixmap with `painter.fillRect(int, int, 1, 1, brush)`, then
scale it up to the display size with `Qt.TransformationMode.Fast
Transformation` (nearest neighbour — module edges stay crisp).

`fillRect` ignores the pen entirely and 1×1 integer rects can't
round-collapse, so this should be the last QR-rendering fix needed.

## 0.1.2 (2026-05-10)

Bug fix: 0.1.1's SVG-based QR rendering produced a corrupted image
(modules collapsed into a single black block) on Qt 6.9 / macOS 15
because `QSvgRenderer` mis-handles qrcode's SVG output in some Qt
builds.

Switched to direct `QPainter` matrix rendering — bypasses both Pillow
*and* SVG entirely. We compute the QR module matrix in pure Python
via `qrcode.QRCode().make()`, then paint each "on" module as a black
rect into a `QPixmap`. Visually identical to the original PIL output,
zero indirect-rendering dependency.

## 0.1.1 (2026-05-10)

Bug fix: opening **Tools → Connect Phone…** crashed on Anki 25.x
(Python 3.13, Qt 6.9) with `ModuleNotFoundError: No module named 'PIL'`.
Older Anki point versions bundled Pillow alongside their Python; newer
ones don't, and the QR code library's PIL-backed PNG path fell over.

Switched QR rendering to the SVG path (`qrcode.image.svg.SvgImage`)
which is pure Python — no Pillow required. The Qt dialog now decodes
the SVG with `QSvgRenderer` into a `QPixmap` for display. Visually
identical; works on every Anki version we support (2.1.55 through
25.x).

## 0.1.0 (2026-05-09)

Published to AnkiWeb as code [`1196082853`](https://ankiweb.net/shared/info/1196082853).

Initial public release. Pairs with the Flashcard Guru iOS app via QR code
to drive Anki Desktop reviews from an iPhone.

- WebSocket server bound to a private LAN interface (default port 39847),
  rejects connections from outside RFC 1918 / loopback / link-local ranges.
- Token-based auth on the first frame; 3 failed attempts within 2 minutes
  ban the remote address. Constant-time token comparison.
- `Tools → Connect Phone (Flashcard Guru Remote)…` shows a QR code,
  manages a list of paired phones (multi-device supported).
- Multi-NIC dropdown for Macs with multiple active interfaces (Wi-Fi +
  Ethernet + VPN).
- Reviewer methods: `review.showAnswer`, `review.answerCard`,
  `review.replayAudio`, `review.undo`. State changes broadcast as
  `state.changed` events for live UI updates.
- Tested against Anki Desktop 2.1.55+ on macOS. Windows/Linux work but
  are not actively QA'd.
