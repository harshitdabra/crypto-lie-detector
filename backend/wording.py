"""Wording rules for anything written about a project.

A verdict says whether a claim matches on-chain data. It never calls a project
names or says anything about intent. These words are blocked in every
analyst-written field, and a claim whose quote uses them is never published
automatically (a person has to look at it first).
"""

from __future__ import annotations

import re

BLOCKED_STEMS = ("fraud", "scam", "fake", "lie")

# Words that suggest intent or wrongdoing. Also blocked, so text written here
# only ever describes numbers.
INTENT_STEMS = (
    "deceive", "mislead", "cheat", "steal", "ponzi", "rug pull", "manipulate",
    "dishonest", "criminal", "illegal", "falsely",
)

_BLOCKED = re.compile(
    r"\b("
    r"fraud(s|ulent|ulently|ster|sters)?"
    r"|scam(s|med|mer|mers|ming|my)?"
    r"|fake(s|d|r|ry)?|faking"
    r"|lie(s|d)?|lying|liar(s)?"
    r"|defraud(s|ed|ing)?"
    r"|deceiv(e|es|ed|ing)|deceptive(ly)?|deception"
    r"|mislead(s|ing|ingly)?|misled"
    r"|cheat(s|ed|ing|er|ers)?"
    r"|steal(s|ing)?|stole(n)?|theft"
    r"|ponzi"
    r"|rug[\s-]?pull(s|ed|ing)?|rugged"
    r"|manipulat(e|es|ed|ing|ion|ive)"
    r"|dishonest(y|ly)?"
    r"|criminal(s|ly)?|illegal(ly)?"
    r"|false\s+claims?|falsely"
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
