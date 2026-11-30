"""Turn untrusted HTML fragments into plain text with the stdlib parser.

ScubaGear embeds HTML in ``Requirement`` (``<div class='policy-indicators'>…``)
and ``Details``. Regular expressions are never used on untrusted HTML; the
standard ``html.parser`` tokenises it, text is kept, and every tag, attribute,
script and style body is dropped.
"""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Final

_SKIP_CONTENT: Final = frozenset({"script", "style", "template", "noscript"})
_BREAKS: Final = frozenset({"br", "p", "div", "li", "tr"})


class _TextExtractor(HTMLParser):
    def __init__(self, drop_classes: frozenset[str]) -> None:
        super().__init__(convert_charrefs=True)
        self._drop_classes = drop_classes
        self._skip_stack: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = set((dict(attrs).get("class") or "").split())
        if self._skip_stack:
            self._skip_stack.append(tag)
            return
        if tag in _SKIP_CONTENT or classes & self._drop_classes:
            self._skip_stack.append(tag)
            if tag in _BREAKS:
                self.parts.append(" ")
            return
        if tag in _BREAKS:
            self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._skip_stack and tag in _BREAKS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self._skip_stack:
            # Pop to the matching tag; tolerate unbalanced markup.
            while self._skip_stack:
                if self._skip_stack.pop() == tag:
                    break
            return
        if tag in _BREAKS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_stack:
            self.parts.append(data)


def html_to_text(fragment: str, *, drop_classes: frozenset[str] = frozenset()) -> str:
    """Plain text of ``fragment`` with whitespace collapsed."""
    parser = _TextExtractor(drop_classes)
    parser.feed(fragment)
    parser.close()
    return " ".join("".join(parser.parts).split())
