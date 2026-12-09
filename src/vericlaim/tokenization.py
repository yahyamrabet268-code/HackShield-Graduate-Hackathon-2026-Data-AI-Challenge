"""Prepare policy text and questions consistently for retrieval."""

import re
import unicodedata


TOKEN_PATTERN = re.compile(r"c-\d+|[a-z0-9]+")

STOP_WORDS = set("""
a an the and or of to in on at for from with
is are was were be been do does did can could would should
i me my we our you your it its this that these those
what which who how when where why please tell explain
policy insurance cover covered coverage
""".split())

ALIASES = {
    "accident": "collision",
    "accidents": "collision",
    "crash": "collision",
    "crashes": "collision",
    "breakdown": "failure",
    "breakdowns": "failure",
    "failures": "failure",
    "damages": "damage",
    "document": "evidence",
    "documents": "evidence",
    "franchise": "deductible",
    "deductibles": "deductible",
    "contradictions": "contradiction",
    "inconsistencies": "contradiction",
    "requires": "require",
    "required": "require",
    "requirement": "require",
    "requirements": "require",
    "need": "require",
    "needed": "require",
}


def tokenize(text: str) -> list[str]:
    """Return normalized search tokens; original policy text stays intact."""
    normalized = unicodedata.normalize("NFKD", text.lower())
    normalized = "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    )

    words = TOKEN_PATTERN.findall(normalized)

    return [
        ALIASES.get(word, word)
        for word in words
        if word not in STOP_WORDS
    ]