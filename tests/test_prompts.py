"""Prompt integrity: the stored prompt texts are reproduced byte-for-byte."""
from desl.config import SqlRules
from desl.prompts import NSSL_PROFILES, dse_messages, interp_messages, nssl_messages, rules, sql_messages
from desl.prompts.templates import PROMPTS


def test_sql_rule_parity():
    # reassembling v6 must equal the stored reference text (the reproducibility guarantee)
    rules.assert_parity()


def test_rule_switches_compose():
    neither = rules.system_prompt("ambrosia", SqlRules(False, False))
    columns = rules.system_prompt("ambrosia", SqlRules(True, False))
    both = rules.system_prompt("ambrosia", SqlRules(True, True))
    assert len(neither) < len(columns) < len(both)
    assert "No Unneccessary Columns" not in neither
    assert "No Unneccessary Columns" in columns and "No Unneccessary Columns" in both
    assert "Extrema Handling" not in columns and "Extrema Handling" in both
    assert rules.rule_numbers(False, False) == (1, 2, 3, 4)
    assert rules.rule_numbers(True, True) == (1, 2, 3, 4, 5, 6)


def test_ambiqt_extras_appended():
    prompt = rules.system_prompt("ambiqt", SqlRules(True, True))
    assert "DEFAULT TO INNER JOIN" in prompt and "DO NOT use `CAST()`" in prompt
    assert prompt != rules.system_prompt("ambrosia", SqlRules(True, True))


def test_dse_messages_shape():
    messages = dse_messages("CREATE TABLE t (a INT);", "List the items")
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"] == PROMPTS["prompts.py::system_prompt_entity_extraction"]


def test_nssl_plain_profile_roundtrip():
    wrapped = nssl_messages("CREATE TABLE t (a INT);", "hint", "q?", ["e"], profile="chatml")
    plain = nssl_messages("CREATE TABLE t (a INT);", "hint", "q?", ["e"], profile="plain")
    assert "<|im_start|>" in wrapped[0]["content"]
    assert all("<|im_start|>" not in m["content"] for m in plain)
    # the payload survives the split
    assert '"e"' in plain[-1]["content"] and "CREATE TABLE t" in plain[-1]["content"]+plain[0]["content"]


def test_interp_and_sql_messages():
    links = [{"entity": "cars", "matched_schema": [{"table": "Cars", "column": "name"}]}]
    interp = interp_messages("CREATE TABLE Cars (name TEXT);", links, "which cars?")
    assert "could mean" not in interp[0]["content"]
    assert "Cars.name" in interp[0]["content"]
    sql = sql_messages("CREATE TABLE Cars (name TEXT);", links, "List car names.", num_variations=3)
    assert sql[0]["role"] == "system" and "CRITICAL RULES" in sql[0]["content"]
    assert "Generate 3 distinct SQLite queries" in sql[1]["content"]
    assert "3" in sql[1]["content"]


def test_profiles_are_registered():
    assert set(NSSL_PROFILES) == {"chatml", "plain"}
    assert len(rules.KNOWN_PROMPTS) == 6
