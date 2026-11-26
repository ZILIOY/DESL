# Case studies (paper Tables 8-10)

The traces below are the ones quoted in the paper. To reproduce the corresponding fields
from a run, load a stage-4 record and read its candidate list:

```python
import json
payload = json.load(open("artifacts/<run_id>/sql.json"))
record = next(r for r in payload["results"] if "laboratory technicians" in r["question"].lower())
for candidate in record["candidates"]:
    print("-", candidate["interpretation"], "| note:", candidate["note"])
    for sql in candidate["sqls"]:
        print("   ", sql["sql"])
```

## Case A — attachment ambiguity (Table 8)

*Question.* "Display female laboratory technicians and research scientists."
Gold readings apply the gender filter to both occupations, or to the second one only.

DESL separates the two attachment readings and keeps both across the union, e.g.

1. "Display all Laboratory Technicians who are female, and also display all Research
   Scientists who are female."
2. "Display all Laboratory Technicians who are female, and also display all Research
   Scientists regardless of their gender."

The corresponding candidates are two `UNION` queries that match both gold executions. A
single-query baseline instead tries to `JOIN` the two occupation tables on `Gender`, or to
`INTERSECT` them, and recovers neither execution.

## Case B — explicit output-format constraint (Table 9)

*Question.* "Can you show female research scientists and female laboratory technicians? Show
them in one table."

DESL treats "in one table" as an output-format constraint: the schema evidence keeps the
occupations and the gender values anchored to existing columns, and the translator realises
the combined result with `UNION`. Baselines that satisfy the surface wording by inventing
columns (`salary * 4`) produce unexecutable or mismatched SQL.

## Case C — omitted interpretation (Table 10)

*Question.* "Display chalets and cabins that cost $200 per night."

Both gold readings combine chalet and cabin names; one applies the price to both groups, the
other only to cabins. The observed failure is a *missing* interpretation: the second reading
is never stated, and the saved candidates query the two groups separately without `UNION`, so
neither gold execution is recovered even though both tables were linked.

## Case D — scope reading lost between text and SQL (Table 10)

*Question.* "What kind of crop does each farm offer?"

The gold distinction separates farm-crop pairs from crops shared by all farms. Here the link
set covers every gold table and column, and the per-farm execution is recovered, but the
collective reading is not: the interpretation note says "intersection of crops offered by all
farms" while the body stays underspecified, and the SQL lists pairs without the universal
condition. This identifies a failure mode beyond schema coverage — the note, the
interpretation text and the SQL do not express the same reading — which motivates
consistency checks between the three.
