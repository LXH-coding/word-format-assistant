from __future__ import annotations

import re

CITATION_RE = re.compile(r"\[\s*\d{1,3}(?:\s*[-–—,，;；]\s*\d{1,3})*\s*\]")


def citation_spans(text: str) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in CITATION_RE.finditer(text or "")]
