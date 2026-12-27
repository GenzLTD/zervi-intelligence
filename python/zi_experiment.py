"""Compare accounting validation results before and after a manual intervention."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from zi_reconcile import validate

REPORT_NOTE = (
    "本报告仅比较确定性勾稽校验结果，不构成审计意见，也不判断会计处理的专业正确性。"
)
CHECK_FIELDS = ("status", "expected", "actual", "diff", "note")


def demo_data() -> dict:
    """Build a deterministic, balanced example with voucher-to-trial-balance linkage."""
    from zi_reconcile import sample_data

    data = copy.deepcopy(sample_data())
    data["trial_balance"] = [
        {"code": "1001", "direction": "借", "opening": "800000.00",
         "debit": "400000.00", "credit": "0.00", "closing": "1200000.00"},
        {"code": "9999", "direction": "借", "opening": "2800000.00",
         "debit": "500000.00", "credit": "0.00", "closing": "3300000.00"},
        {"code": "2202", "direction": "贷", "opening": "600000.00",
         "debit": "0.00", "credit": "255000.00", "closing": "855000.00"},
        {"code": "9997", "direction": "贷", "opening": "500000.00",
         "debit": "0.00", "credit": "0.00", "closing": "500000.00"},
        {"code": "9998", "direction": "贷", "opening": "2500000.00",
         "debit": "0.00", "credit": "645000.00", "closing": "3145000.00"},
    ]
    data["vouchers"] = [
        {"no": 1, "lines": [
            {"code": "1001", "debit": "400000.00", "credit": "0.00"},
            {"code": "9998", "debit": "0.00", "credit": "400000.00"},
        ]},
        {"no": 2, "lines": [
            {"code": "9999", "debit": "500000.00", "credit": "0.00"},
            {"code": "2202", "debit": "0.00", "credit": "255000.00"},
            {"code": "9998", "debit": "0.00", "credit": "245000.00"},
        ]},
    ]
    return data


def _canonical_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _diff_values(before: Any, after: Any, path: str = "$", limit: int = 500) -> list[dict]:
    changes: list[dict] = []

    def walk(left: Any, right: Any, current: str) -> None:
        if len(changes) >= limit:
            return
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(left.keys() | right.keys()):
                child = f"{current}.{key}"
                if key not in left:
                    changes.append({"path": child, "before": None, "after": right[key]})
                elif key not in right:
                    changes.append({"path": child, "before": left[key], "after": None})
                else:
                    walk(left[key], right[key], child)
                if len(changes) >= limit:
                    return
        elif isinstance(left, list) and isinstance(right, list):
            for index in range(max(len(left), len(right))):
                child = f"{current}[{index}]"
                if index >= len(left):
                    changes.append({"path": child, "before": None, "after": right[index]})
                elif index >= len(right):
                    changes.append({"path": child, "before": left[index], "after": None})
                else:
                    walk(left[index], right[index], child)
                if len(changes) >= limit:
                    return
        elif left != right:
            changes.append({"path": current, "before": left, "after": right})

    walk(before, after, path)
    if len(changes) == limit:
        changes.append({"path": "...", "before": None, "after": None, "truncated": True})
    return changes


def compare_experiment(
    baseline: dict,
    variant: dict,
    *,
    experiment: dict[str, str],
) -> dict:
    if not isinstance(experiment, dict):
        raise ValueError("experiment metadata must be an object")
    for key in ("operator", "reason"):
        if not isinstance(experiment.get(key), str) or not experiment[key].strip():
            raise ValueError(f"experiment.{key} is required")

    baseline_input = copy.deepcopy(baseline)
    variant_input = copy.deepcopy(variant)
    baseline_report = validate(baseline_input)
    variant_report = validate(variant_input)
    before_checks = {item["id"]: item for item in baseline_report["checks"]}
    after_checks = {item["id"]: item for item in variant_report["checks"]}
    check_changes = []

    for check_id in sorted(before_checks.keys() | after_checks.keys()):
        before = before_checks.get(check_id)
        after = after_checks.get(check_id)
        if before is None or after is None or any(
            before.get(field) != after.get(field) for field in CHECK_FIELDS
        ):
            check_changes.append({
                "id": check_id,
                "before": {field: before.get(field) for field in CHECK_FIELDS} if before else None,
                "after": {field: after.get(field) for field in CHECK_FIELDS} if after else None,
            })

    data_changes = _diff_values(baseline, variant)
    return {
        "reportVersion": "1.0.0",
        "experiment": dict(experiment),
        "inputs": {
            "baselineSha256": _canonical_hash(baseline),
            "variantSha256": _canonical_hash(variant),
        },
        "summary": {
            "baseline": baseline_report["summary"],
            "variant": variant_report["summary"],
            "changedCheckCount": len(check_changes),
            "changedDataCount": len(data_changes),
        },
        "dataChanges": data_changes,
        "checkChanges": check_changes,
        "baselineReport": baseline_report,
        "variantReport": variant_report,
        "interpretation": REPORT_NOTE,
    }


def markdown_report(report: dict) -> str:
    before = report["summary"]["baseline"]
    after = report["summary"]["variant"]
    rows = [
        "# 会计干预实验对比",
        "",
        f"- 实验：{report['experiment'].get('name', '未命名')}",
        f"- 操作者：{report['experiment']['operator']}",
        f"- 干预说明：{report['experiment']['reason']}",
        f"- 基线 SHA-256：`{report['inputs']['baselineSha256']}`",
        f"- 变体 SHA-256：`{report['inputs']['variantSha256']}`",
        "",
        "| 指标 | 基线 | 干预后 |",
        "|---|---:|---:|",
        f"| 判定 | {before['verdict']} | {after['verdict']} |",
        f"| PASS | {before['PASS']} | {after['PASS']} |",
        f"| FAIL | {before['FAIL']} | {after['FAIL']} |",
        f"| WARN | {before['WARN']} | {after['WARN']} |",
        f"| INSUFFICIENT | {before['INSUFFICIENT']} | {after['INSUFFICIENT']} |",
        "",
        "## 输入数据变化",
        "",
    ]
    changes = report["dataChanges"]
    if changes:
        rows.extend(
            f"- `{item['path']}`：`{item.get('before')}` → `{item.get('after')}`"
            for item in changes
        )
    else:
        rows.append("- 输入无变化。")
    rows.extend(["", "## 校验项变化", ""])
    checks = report["checkChanges"]
    if checks:
        for item in checks:
            before_check, after_check = item["before"], item["after"]
            before_status = before_check["status"] if before_check else "新增"
            after_status = after_check["status"] if after_check else "移除"
            rows.append(f"- `{item['id']}`：{before_status} → {after_status}")
            if before_check and after_check:
                rows.append(
                    f"  - expected `{before_check['expected']}` → `{after_check['expected']}`, "
                    f"actual `{before_check['actual']}` → `{after_check['actual']}`, "
                    f"diff `{before_check['diff']}` → `{after_check['diff']}`"
                )
    else:
        rows.append("- 校验结果无变化。")
    rows.extend(["", f"> {report['interpretation']}", ""])
    return "\n".join(rows)
