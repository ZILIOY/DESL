"""JSON recovery, SQL clean-up and prompt-rendering helpers."""
from desl.parsing import clean_sql, parse_direct_sqls, parse_entities, parse_interpretations, parse_links, parse_sql_variants
from desl.prompts import render

DDL = """CREATE TABLE Cars (
  id INTEGER PRIMARY KEY,
  name TEXT,
  price REAL
);
CREATE TABLE Owners (
  oid INTEGER PRIMARY KEY,
  cid INTEGER,
  FOREIGN KEY (cid) REFERENCES Cars(id)
);
INSERT INTO Cars VALUES (1,'a',1.0);"""


def test_schema_summary_skips_constraints():
    summary = render.schema_summary(DDL)
    assert "Table 'Cars' has columns: ['id', 'name', 'price']" in summary
    assert "FOREIGN" not in summary


def test_prune_ddl_keeps_linked_tables_and_fk_referrers():
    pruned = render.prune_ddl(DDL, [{"entity": "cars", "matched_schema": [{"table": "Cars", "column": "name"}]}])
    # Owners is retained because its DDL references Cars through a foreign key
    assert "CREATE TABLE Cars" in pruned and "REFERENCES Cars(id)" in pruned
    assert render.prune_ddl(DDL, []) == DDL


def test_link_blocks_are_deterministic_and_wording_correct():
    links = [
        {"entity": "cars", "matched_schema": [
            {"table": "Cars", "column": "name"},
            {"table": "Cars", "column": "price"},
            {"table": "Cars", "column": "name"},     # duplicate must collapse
        ]}
    ]
    sql_block = render.links_block_for_sql(links)
    assert sql_block == "- 'cars' maps to: Column Cars.name, Column Cars.price"
    interp_block = render.links_block_for_interp(links)
    assert interp_block.startswith("- 'cars' could mean: Column Cars.name, Column Cars.price")
    assert render.links_block_for_sql([]) == "No specific mappings."


def test_reference_block_layout():
    block = render.reference_block([{"page": "doc", "section": "s1", "text": "body"}], top_k=1, max_chars=10)
    assert "Reference Knowledge" in block and "[doc.html#s1]" in block and "body" in block


def test_parsers_handle_fenced_and_dirty_outputs():
    entities = parse_entities('Sure!\n```json\n[{"entity": "cars", "divergent_entities": ["vehicles"]}]\n```', "which cars?")
    assert entities == [{"entity": "cars", "divergent_entities": ["vehicles"]}]
    assert parse_links('[{"table": "Cars", "column": null}]')[0]["table"] == "Cars"
    interps = parse_interpretations('{"interpretations": [{"interpretation": "a", "note": "n"}]}')
    assert interps == [{"interpretation": "a", "note": "n"}]
    variants = parse_sql_variants('[{"sql": "SELECT 1;", "reason": "r"}, {"sql": "SELECT  1", "reason": "dup"}]')
    assert len(variants) == 1
    assert clean_sql("```sql\nSELECT a FROM t WHERE 1;\n```") == "SELECT a FROM t WHERE 1;"
    assert parse_direct_sqls('{"sqls": ["SELECT 1;"]}') == ["SELECT 1;"]
