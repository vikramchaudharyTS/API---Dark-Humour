"""Cuts text that is still being written into pieces that sound right when spoken one after the other."""

from __future__ import annotations

import re

_ABBREVIATION = re.compile(r"(?:\b(?:mr|mrs|ms|dr|prof|st|vs|etc|e\.g|i\.e|approx|no|a\.m|p\.m)|\b[A-Z]|^\s*\d+)\.$", re.IGNORECASE)
_END = re.compile(r"[.!?…]+[\"'”’)]*(?=\s)|\n+")
_PAUSE = re.compile(r"[,;:](?=\s)|\s[–—-](?=\s)")


class Sentences:
    """add() returns the sentences that are complete by now, rest() whatever is left."""

    def __init__(self, first: int = 60):
        self._text, self._first = "", first  # the first piece may end at a comma, so speaking starts sooner

    def add(self, text: str) -> list[str]:
        self._text += text
        done, start = [], 0
        for match in _END.finditer(self._text):
            piece = self._text[start:match.end()]
            if _ABBREVIATION.search(piece.rstrip()):
                continue
            if piece.strip():
                done.append(piece.strip())
            start = match.end()
        self._text = self._text[start:]
        if done:
            self._first = 0
        elif self._first and len(self._text) > self._first:
            pauses = [m.end() for m in _PAUSE.finditer(self._text) if m.end() >= self._first // 2]
            if pauses:
                done, self._text, self._first = [self._text[:pauses[0]].strip()], self._text[pauses[0]:], 0
        return done

    def rest(self) -> list[str]:
        text, self._text = self._text.strip(), ""
        return [text] if text else []
