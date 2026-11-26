"""Compose SQL instructions from pinned text and explicit constraint switches.

Four schema/SQL rules are always included. Optional projection and extrema constraints
are configured through SqlRules; AmbiQT adds join and cast guidance automatically.
"""

from __future__ import annotations

import re
from typing import Dict, Tuple

from ..config import SqlRules

from .templates import PROMPTS

_TEMPLATE = PROMPTS["generate_sql.py::_SYSTEM_PROMPT_TEMPLATE"]
_PARTS = re.split(r"(?m)^(\d+)\. \*\*", _TEMPLATE)

HEADER: str = _PARTS[0]
RULE_TEXT: Dict[int, str] = {int(_PARTS[i]): _PARTS[i + 1] for i in range(1, len(_PARTS), 2)}

#: the last rule carries the dataset-specific placeholder; split it out so that rule
#: subsets can be assembled in the same shape
_PLACEHOLDER_TAIL = "{extra_rules}\n"
_LAST_RULE = max(RULE_TEXT)
if not RULE_TEXT[_LAST_RULE].endswith(_PLACEHOLDER_TAIL):  # pragma: no cover
    raise RuntimeError("unexpected SQL system prompt layout")
RULE_TEXT[_LAST_RULE] = RULE_TEXT[_LAST_RULE][: -len(_PLACEHOLDER_TAIL)]

BASE_RULES: Tuple[int, ...] = (1, 2, 3, 4)
COLUMN_RULE = 5
EXTREMA_RULE = 6

EXTRA_RULES: Dict[str, str] = {
    "ambrosia": PROMPTS["generate_sql.py::_get_extra_rules::default"],
    "ambiqt": PROMPTS["generate_sql.py::_get_extra_rules::ambiqt"],
}


def rule_numbers(requested_columns_only: bool = True, single_row_extrema: bool = False) -> Tuple[int, ...]:
    """Rule numbers implied by the two switches."""
    numbers = list(BASE_RULES)
    if requested_columns_only:
        numbers.append(COLUMN_RULE)
    if single_row_extrema:
        numbers.append(EXTREMA_RULE)
    return tuple(numbers)


def rule_titles() -> Dict[int, str]:
    """Short human-readable label per rule (first phrase of the bold lead-in)."""
    return {number: text.split("**", 1)[0].strip().rstrip(":") for number, text in RULE_TEXT.items()}


def system_prompt(
    dataset_type: str = "ambrosia",
    rules: SqlRules | None = None,
) -> str:
    """Assemble the SQL translator system prompt for a dataset and rule selection."""
    selection = rules if rules is not None else SqlRules()
    numbers = rule_numbers(selection.requested_columns_only, selection.single_row_extrema)
    body = "".join(f"{number}. **{RULE_TEXT[number]}" for number in numbers)
    extras = EXTRA_RULES.get(dataset_type, "")
    return HEADER + body + _PLACEHOLDER_TAIL.replace("{extra_rules}", extras)


#: Pinned SHA-256 prefixes of supported system prompts, with trailing newlines removed.
KNOWN_PROMPTS = {
    ("ambrosia", False, False): "2969b64fefa4",
    ("ambrosia", True, False): "e261a7b5bb0a",
    ("ambrosia", True, True): "7537a267f08c",
    ("ambiqt", False, False): "a7457636d22e",
    ("ambiqt", True, False): "cb7e910033c7",
    ("ambiqt", True, True): "8be03a6ff589",
}


def assert_parity() -> None:
    """Verify that supported prompt combinations retain their pinned checksums."""
    import hashlib

    for (dataset, columns_only, extrema), expected in KNOWN_PROMPTS.items():
        text = system_prompt(dataset, SqlRules(columns_only, extrema)).rstrip("\n")
        digest = hashlib.sha256(text.encode()).hexdigest()[:12]
        if digest != expected:
            raise AssertionError(
                f"{dataset} requested_columns_only={columns_only} single_row_extrema={extrema} "
                f"hashes to {digest}, expected {expected}"
            )
