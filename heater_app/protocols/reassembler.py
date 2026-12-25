"""Stitches BLE notifications back into whole heater frames."""
from __future__ import annotations

import time
from typing import Callable, List, Optional

MIN_HEAD = 6
MAX_FRAME = 160       # a V2.1 heater's list of 15 timers is 130


class Reassembler:
    """Buffers split BLE notifications until a full frame is assembled."""

    def __init__(
        self,
        length_of: Callable[[bytes], Optional[int]],
        mono: Callable[[], float] = time.monotonic,
        stale_after_s: float = 0.3,
        min_head: int = MIN_HEAD,
        is_partial_head: Optional[Callable[[bytes], bool]] = None,
        is_complete_on_stale: Optional[Callable[[bytes], bool]] = None,
        starts_frame: Optional[Callable[[bytes], bool]] = None,
    ) -> None:
        self._length_of = length_of
        self._mono = mono
        self._stale_after_s = stale_after_s
        self._min_head = min_head
        self._is_partial_head = is_partial_head or (lambda _b: False)
        self._is_complete_on_stale = is_complete_on_stale or (lambda _b: False)
        self._starts_frame = starts_frame or (lambda _b: False)
        self._buf = bytearray()
        self._started_at = 0.0

    def push(self, chunk: bytes) -> List[bytes]:
        now = self._mono()
        out: List[bytes] = []
        if self._buf and now - self._started_at > self._stale_after_s:
            raw = bytes(self._buf)
            if self._is_complete_on_stale(raw):
                out.append(raw)
            self._buf.clear()
        if self._buf and self._starts_frame(chunk):
            self._buf.clear()          # the rest of the old frame was lost
        fresh = not self._buf
        if fresh:
            self._started_at = now
        self._buf.extend(chunk)
        first = True
        while self._buf:
            raw = bytes(self._buf)
            n = self._length_of(raw)
            if n is not None and not (1 <= n <= MAX_FRAME):
                n = None
            if n is None:
                if self._is_partial_head(raw) or (not (first and fresh) and len(raw) < self._min_head):
                    break
                out.append(raw)
                self._buf.clear()
                break
            if len(raw) < n:
                break
            out.append(raw[:n])
            del self._buf[:n]
            self._started_at = now
            first = False
        return out
