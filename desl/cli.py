"""Command-line entry point.

    desl run      --config example/offline.yaml --input example/case.json
    desl eval     --predictions artifacts/<run>/sql.json --dataset ambrosia [--schema]
    desl baseline --config configs/paper/table2/direct_llama8b_ambrosia.yaml
    desl show     --config <yaml>

Every subcommand prints a compact report and exits non-zero when questions failed, so a
batch job can never look green while silently dropping rows.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .config import PipelineConfig, load_config
from .io.jsonl_store import StageStore
from .io.manifest import RunManifest, StageTimer


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="desl", description="DESL ambiguity-aware Text-to-SQL pipeline")
    parser.add_argument("--version", action="version", version=f"desl {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run pipeline stages")
    _add_config_args(run)
    run.add_argument("--stages", default="dse,nssl,interp,sql", help="ordered prefix of dse,nssl,interp,sql (stages cannot be skipped)")
    run.add_argument("--limit", type=int, default=None, help="only the first N benchmark questions")
    run.add_argument("--input", type=Path, help="single JSON case with question and SQLite database")
    run.add_argument("--run-id", default=None, help="artifact directory name")

    ev = sub.add_parser("eval", help="evaluate stage-4 predictions")
    ev.add_argument("--predictions", required=True)
    ev.add_argument("--dataset", required=True, choices=["ambrosia", "ambiqt"])
    ev.add_argument("--out", default=None, help="output directory (default: next to predictions)")
    ev.add_argument("--benchmark-root", default=None)
    ev.add_argument("--schema", action="store_true", help="also compute schema coverage")
    ev.add_argument("--ambig-only", action="store_true", help="schema coverage on ambiguous rows only")

    base = sub.add_parser("baseline", help="single-call direct baseline")
    _add_config_args(base)
    base.add_argument("--limit", type=int, default=None)

    show = sub.add_parser("show", help="print the resolved config")
    _add_config_args(show)
    return parser


def _add_config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", required=True, help="task YAML (see configs/)")
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY.PATH=VALUE",
        help="override a config leaf, repeatable",
    )


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "show":
        print(_dump(load_config(args.config, args.overrides)), end="")
        return 0
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "eval":
        return _cmd_eval(args)
    if args.command == "baseline":
        return _cmd_baseline(args)
    return 2


# --------------------------------------------------------------------------- helpers
def _dump(config: PipelineConfig) -> str:
    import yaml

    return yaml.safe_dump(config.to_dict(redact_secrets=True), sort_keys=False, allow_unicode=True)


def _banner(config: PipelineConfig, run_id: str, artefact_dir: Path, case_path: Path | None = None) -> None:
    dse, nssl, interp, sql = config.dse, config.nssl, config.interp, config.sql
    print(f"DESL {__version__}  run={run_id}  ->  {artefact_dir}")
    if case_path:
        print(f"  data    : local SQLite case from {case_path}")
    else:
        print(f"  data    : {config.data.name}/{config.data.split} subset={config.data.subset}"
              + (f" limit={config.data.limit}" if config.data.limit else ""))
    print(f"  backbones: DSE={dse.model.name} | NSSL={nssl.model.name} | "
          f"Interp={interp.model.name} | SQL={sql.model.name}")
    print(f"  prompts : nssl={nssl.prompt or 'plain'} | columns_only={config.sql_rules.requested_columns_only} | extrema={config.sql_rules.single_row_extrema} | variants={config.sql_variants}")
    if not config.nssl_parts.is_default_configuration():
        print(f"  NSSL parts: {config.nssl_parts.ablation_switches()}")
    if config.ablation.dse_mode != "expanded" or not config.ablation.nssl_enabled:
        print(f"  components: DSE={config.ablation.dse_mode} | "
              f"NSSL={'enabled' if config.ablation.nssl_enabled else 'disabled'} | "
              f"prompts={config.ablation.prompt_profile}")


def _cmd_run(args) -> int:
    config = load_config(args.config, args.overrides)
    if args.limit is not None:
        if args.limit < 1 or args.input is not None:
            raise SystemExit("--limit must be positive and is only supported for benchmark input")
        config.data.limit = args.limit
    if args.run_id:
        config.run.run_id = args.run_id

    from .data.registry import dataset_statistics, load_records

    if args.input is not None:
        from .data.local import load_case

        records = [load_case(args.input, dataset=config.data.name)]
    else:
        records = load_records(
            config.data.name,
            split=config.data.split,
            subset=config.data.subset,
            root=config.data.root,
            limit=config.data.limit,
            sample_method=config.data.sample_method,
            seed=config.run.seed,
            split_ids=config.data.split_ids,
        )
    if not records:
        raise SystemExit("no input questions matched the requested dataset and split")

    stages = [name.strip() for name in args.stages.split(",") if name.strip()]
    order = ("dse", "nssl", "interp", "sql")
    if not stages or stages != list(order[:len(stages)]):
        raise SystemExit("--stages must be an ordered prefix of dse,nssl,interp,sql; stages cannot be skipped")
    if args.input is not None and stages != list(order):
        raise SystemExit("--input runs all four stages")

    run_id = config.run.resolve_run_id()
    if Path(run_id).name != run_id or run_id in {".", ".."}:
        raise SystemExit("--run-id must be a directory name, not a path")
    artefact_dir = Path(config.run.out_dir) / run_id
    artefact_dir.mkdir(parents=True, exist_ok=config.run.resume)
    _banner(config, run_id, artefact_dir, args.input)
    print(f"  questions: {dataset_statistics(records)}")

    from .llm import build_client

    retriever = None
    if "sql" in stages and config.retrieval is not None:
        from .retrieval import Retriever

        retriever = Retriever.from_config(config.retrieval)

    manifest = RunManifest.create(run_id, artefact_dir, config.to_dict(redact_secrets=True),
                                  notes=f"{config.description} | stages={args.stages}")
    from .llm.dummy import ScriptedClient

    def needs_model(name):
        if name == "dse":
            return config.ablation.dse_mode == "expanded"
        if name == "nssl":
            return config.ablation.nssl_enabled and config.nssl_parts.neural
        return True

    clients = {
        name: (build_client(config.stage_spec(name).model, max_retries=config.run.max_retry, cache=False)
               if needs_model(name) else ScriptedClient(name=f"{name}-adapter"))
        for name in stages
    }

    # records accumulate from stage to stage; they start from the data layer
    current = records
    failed_total = 0
    for name in stages:
        module = _stage_module(name)
        store = StageStore(artefact_dir / f"{name}.json", resume=config.run.resume)
        stats = manifest.start_stage(name)
        with StageTimer(stats):
            if name == "sql":
                result = module.run(config, current, store, clients[name], retriever=retriever)
            else:
                result = module.run(config, current, store, clients[name])
        store.finalize(meta={
            "stage": name, "config_digest": _digest(config), "dataset": config.data.name,
            "expected_questions": len(records),
        })
        stats.questions, stats.failed, stats.calls = result.questions, result.failed, result.tokens["calls"]
        stats.prompt_tokens = result.tokens["prompt_tokens"]
        stats.completion_tokens = result.tokens["completion_tokens"]
        manifest.finish_stage(stats)
        print(f"  {result.summary()}")
        failed_total += result.failed
        current = list(store.iter_records())

    if failed_total:
        print(f"\n[FAILURE] {failed_total} question(s) failed; see run.json and the stage .jsonl files")
        return 1
    if args.input is not None:
        from .io.records import sql_entries

        for number, entry in enumerate(sql_entries(current[0]), start=1):
            print(f"\nInterpretation {number}: {entry['interpretation']}")
            for candidate in entry["sqls"]:
                print(candidate["sql"])
    print(f"\nArtifacts: {artefact_dir}")
    return 0


def _stage_module(name: str):
    from .stages import dse, interp, nssl, sql

    modules = {"dse": dse, "nssl": nssl, "interp": interp, "sql": sql}
    if name not in modules:
        raise SystemExit(f"unknown stage {name!r}; choose from {sorted(modules)}")
    return modules[name]


def _digest(config: PipelineConfig) -> str:
    import hashlib
    import json

    payload = json.dumps(config.to_dict(redact_secrets=True), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _cmd_eval(args) -> int:
    from .eval import evaluate, headline_metrics, schema_coverage

    predictions = Path(args.predictions)
    out_dir = Path(args.out) if args.out else predictions.parent
    eval_json = evaluate(predictions, args.dataset, out_dir,
                         benchmark_root=args.benchmark_root, no_schema_check=True)
    metrics = headline_metrics(eval_json)
    print(f"\nAmbig Total  one_found={metrics['one_found']}  all_found={metrics['all_found']}  "
          f"recall={metrics['recall']}  precision={metrics['precision']}  f1={metrics['f1']}  "
          f"n={metrics['count']}")
    print(f"eval json: {eval_json}")
    if args.schema:
        schema_coverage(eval_json, args.dataset, out_dir, ambig_only=args.ambig_only)
    return 0


def _cmd_baseline(args) -> int:
    from .baselines.direct import run_direct

    config = load_config(args.config, args.overrides)
    if args.limit:
        config.data.limit = args.limit
    return run_direct(config)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
