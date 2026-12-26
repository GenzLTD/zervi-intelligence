"""CLI for reverse full-scope reconciliation of audited annual statements.

Usage:
  python3 python/reconcile.py --sample --sample-out input.json
  python3 python/reconcile.py --input input.json --out report.json
  python3 python/reconcile.py --input input.json --check   # exit 0=PASS, 1=FAIL, 2=INCOMPLETE
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zi_reconcile import sample_data, validate  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Reverse reconciliation from audited statements")
    parser.add_argument("--sample", action="store_true", help="emit a self-consistent input template")
    parser.add_argument("--sample-out", help="write the sample template to this path")
    parser.add_argument("--input", help="input JSON path")
    parser.add_argument("--out", help="write the verification report to this path")
    parser.add_argument("--check", action="store_true", help="exit with verdict status code")
    args = parser.parse_args()

    if args.sample or args.sample_out:
        payload = json.dumps(sample_data(), ensure_ascii=False, indent=2)
        if args.sample_out:
            Path(args.sample_out).write_text(payload + "\n", encoding="utf-8")
        else:
            print(payload)
        return 0

    if not args.input:
        parser.error("--input is required unless --sample is used")

    raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = validate(raw)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"verdict={report['summary']['verdict']} "
              f"PASS={report['summary']['PASS']} FAIL={report['summary']['FAIL']} "
              f"WARN={report['summary']['WARN']} coverage={report['summary']['coverage']} "
              f"-> {args.out}")
    else:
        print(text)

    if args.check:
        return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2}[report["summary"]["verdict"]]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
