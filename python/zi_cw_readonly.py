#!/usr/bin/env python3
"""accountbook.read real read-only backend (G2 dual-read candidate).

Backed by fixtures/cw-readonly-snapshot.json: a deterministic, desensitised
export of a REAL cw account set (id=2, periods 2022-12/2023-01/2023-02), taken
through the SELECT-only channel of the G2 dual-read adapter. No invented numbers.

The snapshot (rather than a live DB call) keeps the M0 mechanism verification
reproducible inside the rust:1.98 container where no docker CLI is available.
Live mode is intentionally left to M1, when the D3 kernel decision is made.
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "fixtures" / "cw-readonly-snapshot.json"


def _dec(v: object) -> Decimal:
    if v is None or v in ("", "NULL", "null"):
        return Decimal("0.00")
    return Decimal(str(v)).quantize(Decimal("0.01"))


def load_snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def read(account_set_id: str, period: str | None = None) -> dict:
    """Return the accountbook.read output shape from real cw read-only data."""
    snap = load_snapshot()
    periods = snap["periods"]
    if account_set_id != snap["accountSetId"]:
        return {"accountSetId": account_set_id, "balanced": False, "lines": [],
                "reason": f"unknown account set; available={snap['accountSetId']}",
                "source": "cw-readonly snapshot (G2 dual-read)"}
    selected = [period] if period and period in periods else periods
    if period and period not in periods:
        return {"accountSetId": account_set_id, "balanced": False, "lines": [],
                "reason": f"unknown period {period}; available={periods}",
                "source": "cw-readonly snapshot (G2 dual-read)"}

    by_subject: dict[str, list[Decimal]] = {}
    head_d = head_c = det_d = det_c = Decimal("0.00")
    vouchers = 0
    for p in selected:
        for v in snap["vouchers"][p]:
            vouchers += 1
            head_d += _dec(v["debit_amount"])
            head_c += _dec(v["credit_amount"])
        for d in snap["details"][p]:
            code = (d["subject_code"] or "").strip()
            dr, cr = _dec(d["debit_amount"]), _dec(d["credit_amount"])
            det_d += dr
            det_c += cr
            acc = by_subject.setdefault(code, [Decimal("0.00"), Decimal("0.00")])
            acc[0] += dr
            acc[1] += cr

    lines = [{"subject": code, "debit": f"{v[0]:.2f}", "credit": f"{v[1]:.2f}"}
             for code, v in sorted(by_subject.items())]
    return {
        "accountSetId": account_set_id,
        "balanced": head_d == head_c == det_d == det_c,
        "lines": lines,
        "source": "cw-readonly snapshot (G2 dual-read; real cw account set 2)",
        "periods": selected,
        "voucherCount": vouchers,
        "detailCount": sum(len(snap["details"][p]) for p in selected),
        "totals": {"debit": f"{det_d:.2f}", "credit": f"{det_c:.2f}"},
    }
