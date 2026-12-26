"""Wording rules for anything written about a project.

A verdict says whether a claim matches on-chain data. It never calls a project
names. These words are blocked in every analyst-written field.
"""

from __future__ import annotations

import re

BLOCKED_STEMS = ("fraud", "scam", "fake", "lie")

_BLOCKED = re.compile(
    r"\b("
    r"fraud(s|ulent|ulently|ster|sters)?"
    r"|scam(s|med|mer|mers|ming|my)?"
    r"|fake(s|d|r|ry)?|faking"
    r"|lie(s|d)?|lying|liar(s)?"
    r")\b",
    re.IGNORECASE,
)


def find_blocked_words(text: str | None) -> list[str]:
    """Return blocked words found in text, lower case, in order of appearance."""
    if not text:
        return []
    return [m.group(0).lower() for m in _BLOCKED.finditer(text)]


def check_wording(text: str | None, field_name: str) -> None:
    found = find_blocked_words(text)
    if found:
        raise ValueError(
            f"{field_name} uses blocked word(s): {', '.join(sorted(set(found)))}. "
            "Describe what the data shows instead."
        )
