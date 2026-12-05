"""Multipart inbox uploader (RFC-024 §4.3).

Flow: ``init`` → 8 MiB ``PUT`` parts (≤3 retries each) → ``complete``.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .errors import DesktopApiError, UploadCancelled
from .http_util import put_bytes, request_json

PART_SIZE = 8 * 1024 * 1024  # 8 MiB
MAX_PART_ATTEMPTS = 4  # 1 try + 3 retries
MAX_COMPLETE_ATTEMPTS = 3
BACKOFF_BASE_S = 1.0


@dataclass(frozen=True)
class DeckMeta:
    anki_deck_id: int
    name: str
    card_count: int

    def to_api(self) -> dict:
        return {
            "ankiDeckId": self.anki_deck_id,
            "name": self.name,
            "cardCount": self.card_count,
        }


@dataclass(frozen=True)
class UploadInit:
    package_id: str
    part_size: int
    part_count: int


@dataclass(frozen=True)
class UploadProgress:
    phase: str  # hashing | uploading | completing
    bytes_done: int
    bytes_total: int
    part_index: int | None = None
    part_count: int | None = None


ProgressCb = Callable[[UploadProgress], None]
CancelCb = Callable[[], bool]


class DesktopUploader:
    def __init__(
        self,
        base_url: str,
        desktop_token: str,
        *,
        request_fn=request_json,
        put_fn=put_bytes,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token = desktop_token
        self._request = request_fn
        self._put = put_fn
        self._sleep = sleep_fn

    def sha256_file(self, path: str | Path, *, chunk_size: int = 1024 * 1024) -> str:
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def init_upload(
        self,
        *,
        collection_key: str,
        decks: list[DeckMeta],
        size_bytes: int,
        sha256: str,
        sidecar: dict,
    ) -> UploadInit:
        data = self._request(
            "POST",
            f"{self._base}/api/desktop/inbox",
            token=self._token,
            body={
                "collectionKey": collection_key,
                "decks": [d.to_api() for d in decks],
                "sizeBytes": size_bytes,
                "sha256": sha256,
                "sidecar": sidecar,
            },
        )
        if not isinstance(data, dict):
            raise DesktopApiError(0, "Invalid inbox init response")
        try:
            return UploadInit(
                package_id=str(data["packageId"]),
                part_size=int(data.get("partSize", PART_SIZE)),
                part_count=int(data["partCount"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise DesktopApiError(0, f"Invalid inbox init response: {exc}") from exc

    def upload_file(
        self,
        path: str | Path,
        *,
        collection_key: str,
        decks: list[DeckMeta],
        sidecar: dict,
        on_progress: ProgressCb | None = None,
        should_cancel: CancelCb | None = None,
    ) -> str:
        """Hash → init → put parts → complete. Returns ``packageId``."""
        path = Path(path)
        size_bytes = path.stat().st_size

        def _check_cancel() -> None:
            if should_cancel is not None and should_cancel():
                raise UploadCancelled()

        _check_cancel()
        if on_progress:
            on_progress(
                UploadProgress(
                    phase="hashing",
                    bytes_done=0,
                    bytes_total=size_bytes,
                )
            )
        sha = self.sha256_file(path)
        _check_cancel()

        init = self.init_upload(
            collection_key=collection_key,
            decks=decks,
            size_bytes=size_bytes,
            sha256=sha,
            sidecar=sidecar,
        )
        part_size = init.part_size or PART_SIZE

        def _upload_and_complete() -> None:
            self._upload_all_parts(
                path,
                package_id=init.package_id,
                part_size=part_size,
                part_count=init.part_count,
                size_bytes=size_bytes,
                on_progress=on_progress,
                should_cancel=should_cancel,
            )
            _check_cancel()
            if on_progress:
                on_progress(
                    UploadProgress(
                        phase="completing",
                        bytes_done=size_bytes,
                        bytes_total=size_bytes,
                        part_count=init.part_count,
                    )
                )
            self._complete_with_retry(
                init.package_id,
                should_cancel=should_cancel,
            )

        try:
            _upload_and_complete()
        except DesktopApiError as exc:
            if not exc.is_reupload_required:
                raise
            # S3: stale late-landing part overwrote an R2 part ETag; re-upload all parts once.
            _upload_and_complete()
        return init.package_id

    def _upload_all_parts(
        self,
        path: str | Path,
        *,
        package_id: str,
        part_size: int,
        part_count: int,
        size_bytes: int,
        on_progress: ProgressCb | None,
        should_cancel: CancelCb | None,
    ) -> None:
        bytes_done = 0
        with open(path, "rb") as fh:
            for part_n in range(1, part_count + 1):
                if should_cancel is not None and should_cancel():
                    raise UploadCancelled()
                chunk = fh.read(part_size)
                if not chunk:
                    raise DesktopApiError(
                        0,
                        f"Unexpected EOF before part {part_n}/{part_count}",
                    )
                self._put_part_with_retry(
                    package_id,
                    part_n,
                    chunk,
                    should_cancel=should_cancel,
                )
                bytes_done += len(chunk)
                if on_progress:
                    on_progress(
                        UploadProgress(
                            phase="uploading",
                            bytes_done=bytes_done,
                            bytes_total=size_bytes,
                            part_index=part_n,
                            part_count=part_count,
                        )
                    )

    def complete(self, package_id: str) -> None:
        self._request(
            "POST",
            f"{self._base}/api/desktop/inbox/{package_id}/complete",
            token=self._token,
            body={},
        )

    def _complete_with_retry(
        self,
        package_id: str,
        *,
        should_cancel: CancelCb | None = None,
    ) -> None:
        for attempt in range(MAX_COMPLETE_ATTEMPTS):
            if should_cancel is not None and should_cancel():
                raise UploadCancelled()
            try:
                self.complete(package_id)
                return
            except DesktopApiError as exc:
                if not exc.is_complete_retryable or attempt + 1 >= MAX_COMPLETE_ATTEMPTS:
                    raise
                delay = max(
                    BACKOFF_BASE_S * (2**attempt),
                    exc.retry_after or 0.0,
                )
                self._sleep(delay)
                if should_cancel is not None and should_cancel():
                    raise UploadCancelled()

    def _put_part_with_retry(
        self,
        package_id: str,
        part_n: int,
        chunk: bytes,
        *,
        should_cancel: CancelCb | None,
    ) -> None:
        url = f"{self._base}/api/desktop/inbox/{package_id}/parts/{part_n}"
        last_err: Exception | None = None
        for attempt in range(MAX_PART_ATTEMPTS):
            if should_cancel is not None and should_cancel():
                raise UploadCancelled()
            try:
                self._put(url, chunk, token=self._token)
                return
            except DesktopApiError as exc:
                last_err = exc
                # Don't retry auth / size / maintenance — surface immediately.
                if exc.status in (401, 413, 503):
                    raise
                if attempt + 1 >= MAX_PART_ATTEMPTS:
                    raise
                self._sleep(BACKOFF_BASE_S * (2**attempt))
        if last_err:
            raise last_err
