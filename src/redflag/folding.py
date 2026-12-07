"""Text as the published matching rule compares it: without case and without accents."""

from __future__ import annotations

import unicodedata


def fold(text: str) -> str:
    """``text`` in lower case and without accents."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))
