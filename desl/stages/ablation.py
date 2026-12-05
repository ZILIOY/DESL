"""Input adapters for module-removal experiments."""
from __future__ import annotations

import re
from typing import Any, Dict, List

STOP_WORDS = {
    "show", "me", "the", "a", "an", "and", "or", "is", "are", "can",
    "please", "give", "tell", "what", "which", "every", "each", "for",
    "that", "worked", "on", "with", "of",
}


def lexical_entities(question: str) -> List[Dict[str, Any]]:
    """Keep surface words and adjacent word pairs as NSSL source entities."""
    words = re.sub(r"[^\w\s]", " ", question).split()
    entities: List[Dict[str, Any]] = []
    seen = set()
    for word in words:
        if word.lower() not in STOP_WORDS and len(word) > 2 and word.lower() not in seen:
            entities.append({"entity": word, "divergent_entities": []})
            seen.add(word.lower())
    for left, right in zip(words, words[1:]):
        phrase = f"{left} {right}"
        if phrase.lower() not in seen:
            entities.append({"entity": phrase, "divergent_entities": []})
            seen.add(phrase.lower())
    return entities
