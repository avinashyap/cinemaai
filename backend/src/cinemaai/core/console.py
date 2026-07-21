"""Console output safety.

Windows consoles default to a legacy code page (cp1252/cp437) whose encoder
cannot represent the characters used throughout our output — `£`, `·`, `→`,
`—`. `print()` to such a console raises UnicodeEncodeError and kills the run,
*separately* from any file-encoding problem: the filesystem and the console are
different encoders and both must be handled.

`configure_stdio()` reconfigures the streams to UTF-8 where the platform allows
it, and installs a lossless-degradation fallback where it does not. A validation
run must never die because a terminal cannot draw a pound sign.
"""
from __future__ import annotations

import sys
from typing import TextIO

# Characters we emit -> ASCII equivalents, used only when the console genuinely
# cannot encode UTF-8. Meaning is preserved; only the glyph degrades.
_ASCII_FALLBACKS = {
    "£": "GBP ", "€": "EUR ", "·": "-", "→": "->", "⇄": "<->",
    "—": "--", "–": "-", "…": "...", "✓": "OK", "✗": "X",
    "'": "'", "'": "'", '"': '"', '"': '"',
}


def _degrade(text: str) -> str:
    for unicode_char, ascii_char in _ASCII_FALLBACKS.items():
        text = text.replace(unicode_char, ascii_char)
    # Anything still unrepresentable is replaced rather than raised on.
    return text.encode("ascii", errors="replace").decode("ascii")


class SafeStream:
    """Wraps a stream whose encoder cannot handle our output.

    Writes are attempted as-is; on UnicodeEncodeError the text is degraded to
    ASCII rather than raising. Output quality drops; the run survives.
    """

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        try:
            return self._stream.write(text)
        except UnicodeEncodeError:
            return self._stream.write(_degrade(text))

    def __getattr__(self, name: str):
        return getattr(self._stream, name)


def configure_stdio() -> None:
    """Make stdout/stderr safe for our output on every platform.

    Call once at process entry. Idempotent.
    """
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue

        encoding = (getattr(stream, "encoding", "") or "").lower()
        if encoding.replace("-", "") in ("utf8", "utf_8"):
            continue                                    # already safe

        # Python 3.7+: ask the stream to re-encode as UTF-8 in place. This is
        # the good path on modern Windows terminals.
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
                continue
            except (ValueError, OSError):
                pass                                    # fall through to wrapper

        # Legacy console that cannot be reconfigured: degrade gracefully.
        setattr(sys, name, SafeStream(stream))
