#!/usr/bin/env python3
"""Create and compare local accounting intervention experiments.

Example:
  python3 python/experiment_lab.py init --dir run/accounting-lab/demo
  # Edit variant.json, keeping baseline.json unchanged.
  python3 python/experiment_lab.py compare --baseline run/accounting-lab/demo/baseline.json \
      --variant run/accounting-lab/demo/variant.json --operator local-user \
      --reason "Change expense subject to test audit-check impact" \
      --out run/accounting-lab/demo/result.json
  python3 python/experiment_lab.py demo --dir run/accounting-lab/demo-change
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zi_experiment import compare_experiment, demo_data, markdown_report  # noqa: E402


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_json(path: str | Path) -> dict:
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _compare(args: argparse.Namespace) -> int:
    report = compare_experiment(
        _load_json(args.baseline),
        _load_json(args.variant),
        experiment={
            "name": args.name or Path(args.out).stem,
            "operator": args.operator,
            "reason": args.reason,
        },
    )
    out = Path(args.out).resolve()
    baseline = Path(args.baseline).resolve()
    variant = Path(args.variant).resolve()
    if out in (baseline, variant):
        raise ValueError("report output must not overwrite either input file")
    out.parent.mkdir(parents=True, exist_ok=True)
    _write_json(out, report)
    markdown_path = out.with_suffix(".md")
    markdown_path.write_text(markdown_report(report), encoding="utf-8")
    before, after = report["summary"]["baseline"], report["summary"]["variant"]
    print(
        f"baseline={before['verdict']} PASS={before['PASS']} FAIL={before['FAIL']} "
        f"-> variant={after['verdict']} PASS={after['PASS']} FAIL={after['FAIL']}"
    )
    print(f"changed inputs={report['summary']['changedDataCount']} "
          f"checks={report['summary']['changedCheckCount']}")
    print(f"reports: {out} ; {markdown_path}")
    return 0


def _init(args: argparse.Namespace, *, intervention: bool) -> int:
    directory = Path(args.dir)
    directory.mkdir(parents=True, exist_ok=False)
    baseline = demo_data()
    variant = json.loads(json.dumps(baseline, ensure_ascii=False))
    if intervention:
        variant["vouchers"][0]["lines"][0]["code"] = "9999"
    _write_json(directory / "baseline.json", baseline)
    _write_json(directory / "variant.json", variant)
    _write_json(directory / "experiment.json", {
        "name": directory.name,
        "operator": "replace-with-your-name",
        "reason": "Describe the single accounting intervention being tested",
    })
    print(f"experiment inputs created in {directory.resolve()}")
    if intervention:
        _write_json(directory / "result.json", compare_experiment(
            baseline,
            variant,
            experiment={
                "name": directory.name,
                "operator": args.operator,
                "reason": "Demo: reclassify one voucher line from 1001 to 9999",
            },
        ))
        (directory / "result.md").write_text(
            markdown_report(_load_json(directory / "result.json")), encoding="utf-8"
        )
        print("demo intervention applied; see result.md and result.json")
    else:
        print("Edit variant.json only, then run compare; baseline.json is your control.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Local accounting intervention experiment lab")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create an editable baseline and identical variant")
    init.add_argument("--dir", required=True)

    compare = commands.add_parser("compare", help="compare two reconciliation input JSON files")
    compare.add_argument("--baseline", required=True)
    compare.add_argument("--variant", required=True)
    compare.add_argument("--out", required=True)
    compare.add_argument("--operator", required=True)
    compare.add_argument("--reason", required=True)
    compare.add_argument("--name")

    demo = commands.add_parser("demo", help="run a sample manual subject reclassification")
    demo.add_argument("--dir", required=True)
    demo.add_argument("--operator", default="local-demo")

    args = parser.parse_args()
    try:
        if args.command == "init":
            return _init(args, intervention=False)
        if args.command == "demo":
            return _init(args, intervention=True)
        return _compare(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
