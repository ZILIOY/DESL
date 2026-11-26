"""Prompt builders, one per stage.

Each builder returns the OpenAI-style ``messages`` list a stage sends, and is a pure
function of the artifacts it is given. The template text itself comes from
``templates.py`` (the exact prompt texts of the paper) so results stay reproducible;
:mod:`desl.prompts.rules` assembles the SQL rules from two switches.

Prompt options
--------------
``dse``     one template, no options.
``nssl``    ``chatml`` keeps the Qwen chat template embedded in the prompt text;
            ``plain`` strips it into a system/user pair for non-Qwen backends.
``interp``  one template, no options.
``sql``     base rules always on, plus ``requested_columns_only`` and
            ``single_row_extrema`` (see :mod:`desl.prompts.rules`), plus AmbiQT extras.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from ..config import SqlRules
from . import render, rules
from .templates import PROMPTS

NSSL_PROFILES = ("chatml", "plain")


# --------------------------------------------------------------------------- stage 1
def dse_messages(db_dump: str, question: str) -> List[Dict[str, str]]:
    """Divergent semantic expansion: schema + question -> JSON entity list."""
    system = PROMPTS["prompts.py::system_prompt_entity_extraction"]
    user = PROMPTS["prompts.py::user_message_entity_extraction"].format(db_dump, question)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


# --------------------------------------------------------------------------- stage 2
def nssl_messages(
    db_dump: str,
    content_hints: str,
    question: str,
    entities: Sequence[str],
    *,
    profile: str = "plain",
) -> List[Dict[str, str]]:
    """Neuro-symbolic linking: schema + hints + entities -> JSON link list."""
    import json

    if profile not in NSSL_PROFILES:
        raise KeyError(f"unknown NSSL profile {profile!r}; choose from {NSSL_PROFILES}")
    filled = PROMPTS["generate_links.py::PROMPT_SCHEMA_LINKING_V2"].format(
        db_dump, content_hints, question, json.dumps(list(entities), ensure_ascii=False)
    )
    if profile == "chatml":
        return [{"role": "user", "content": filled}]
    system, user = render.split_chat_template(filled)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    return messages


# --------------------------------------------------------------------------- stage 3
def interp_messages(
    db_dump: str,
    links: Sequence[Dict[str, Any]],
    question: str,
    *,
    num_interpretations: int = 3,
    prune: bool = True,
) -> List[Dict[str, str]]:
    """Intent interpretation: pruned DDL + grounded links -> JSON interpretations."""
    pruned = render.prune_ddl(db_dump, links) if prune else db_dump
    summary = render.links_block_for_interp(links)
    prompt = PROMPTS["generate_interp.py::user_message_nlg_stage"].format(
        db_dump=pruned,
        links_summary=summary,
        question=question,
        num_explanations=num_interpretations,
    )
    return [{"role": "user", "content": prompt}]


# --------------------------------------------------------------------------- stage 4
def sql_messages(
    db_dump: str,
    links: Sequence[Dict[str, Any]],
    interpretation: str,
    *,
    num_variations: int = 3,
    dataset_type: str = "ambrosia",
    rule_options: SqlRules | None = None,
    reference: Optional[str] = None,
    include_schema_summary: bool = True,
) -> List[Dict[str, str]]:
    """SQL translation for one interpretation -> JSON list of SQL variants."""
    user = PROMPTS["generate_sql.py::USER_PROMPT_TEMPLATE"].format(
        schema_summary=render.schema_summary(db_dump) if include_schema_summary else "",
        db_dump=db_dump,
        links_str=render.links_block_for_sql(links),
        interp_text=interpretation,
        num_variations=num_variations,
    )
    if reference:
        marker = "### 4. Target Interpretation"
        if marker in user:
            user = user.replace(marker, reference + "\n\n" + marker)
    return [
        {"role": "system", "content": rules.system_prompt(dataset_type=dataset_type, rules=rule_options)},
        {"role": "user", "content": user},
    ]


# --------------------------------------------------------------------------- baselines
def direct_messages(
    dataset_type: str,
    db_dump: str,
    question: str,
    *,
    num_variations: int = 5,
) -> List[Dict[str, str]]:
    """Single-call baseline (no decomposition)."""
    key = (
        "prompts.py::end_to_end_ambrosia"
        if dataset_type == "ambrosia"
        else "prompts.py::end_to_end_ambiqt"
    )
    prompt = PROMPTS[key].format(schema=db_dump, question=question, num_vari=num_variations)
    return [{"role": "user", "content": prompt}]


__all__ = [
    "NSSL_PROFILES",
    "dse_messages",
    "nssl_messages",
    "interp_messages",
    "sql_messages",
    "direct_messages",
    "render",
    "rules",
]
