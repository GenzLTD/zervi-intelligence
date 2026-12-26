"""Tests for reverse full-scope statement reconciliation."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zi_reconcile import sample_data, validate  # noqa: E402


def _by_id(report: dict, cid: str) -> dict:
    for c in report["checks"]:
        if c["id"] == cid:
            return c
    raise AssertionError(f"check {cid} not found")


class ReconcileTest(unittest.TestCase):
    def test_self_consistent_sample_passes(self):
        report = validate(sample_data())
        self.assertEqual("PASS", report["summary"]["verdict"])
        self.assertEqual(0, report["summary"]["FAIL"])
        self.assertEqual(1.0, report["summary"]["coverage"])
        self.assertGreaterEqual(report["summary"]["PASS"], 14)

    def test_balance_sheet_imbalance_detected_with_exact_diff(self):
        data = sample_data()
        data["statements"]["balance_sheet"]["资产总计"]["closing"] = "4500001.23"
        report = validate(data)
        self.assertEqual("FAIL", report["summary"]["verdict"])
        check = _by_id(report, "L1.BS.BALANCE.closing")
        self.assertEqual("FAIL", check["status"])
        self.assertEqual("1.23", check["diff"])

    def test_income_statement_net_profit_error_detected(self):
        data = sample_data()
        data["statements"]["income_statement"]["净利润"]["current"] = "644999.99"
        report = validate(data)
        self.assertEqual("FAIL", report["summary"]["verdict"])
        self.assertEqual("FAIL", _by_id(report, "L1.IS.NET_PROFIT")["status"])
        self.assertEqual("-0.01", _by_id(report, "L1.IS.NET_PROFIT")["diff"])

    def test_cash_flow_ending_error_detected(self):
        data = sample_data()
        data["statements"]["cash_flow"]["期末现金及现金等价物余额"]["current"] = "1199999.00"
        report = validate(data)
        self.assertEqual("FAIL", report["summary"]["verdict"])
        self.assertEqual("FAIL", _by_id(report, "L1.CF.ENDING")["status"])

    def test_cash_vs_equivalents_diff_warns_until_restricted_cash_given(self):
        data = sample_data()
        data["statements"]["balance_sheet"]["货币资金"]["closing"] = "1250000.00"
        report = validate(data)
        self.assertEqual("WARN", _by_id(report, "L2.CF_BS.CASH.UNRECONCILED")["status"])
        data["statements"]["balance_sheet"]["受限货币资金"]["closing"] = "50000.00"
        report2 = validate(data)
        self.assertEqual("PASS", _by_id(report2, "L2.CF_BS.CASH")["status"])
        self.assertEqual("FAIL", _by_id(report2, "L1.BS.current_assets.closing.DETAIL_EXCEEDS_TOTAL")["status"])

    def test_trial_balance_and_voucher_penetration(self):
        data = sample_data()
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
        data["audit_report"]["adjustments"] = [
            {"description": "无调整分录的显式声明", "debit": {}, "credit": {}}
        ]
        report = validate(data)
        self.assertEqual("PASS", report["summary"]["verdict"])
        self.assertEqual(0, sum(1 for c in report["checks"]
                                if c["status"] == "WARN" and c["layer"] != "L1_STATEMENT_INTERNAL"))
        self.assertEqual("PASS", _by_id(report, "L3.TB.TRIAL_BALANCE.OPENING")["status"])
        self.assertEqual("PASS", _by_id(report, "L3.TB.TRIAL_BALANCE.CLOSING")["status"])
        self.assertEqual("PASS", _by_id(report, "L3.TB.LEDGER_TO_BS")["status"])
        self.assertEqual("PASS", _by_id(report, "L4.VOUCHER.SEQUENCE")["status"])
        self.assertEqual("PASS", _by_id(report, "L4.TB.1001.ACTIVITY")["status"])

    def test_unbalanced_voucher_and_audit_adjustment_detected(self):
        data = sample_data()
        data["vouchers"] = [
            {"no": 1, "lines": [
                {"code": "1001", "debit": "100000.00", "credit": "0.00"},
                {"code": "2202", "debit": "0.00", "credit": "99999.99"},
            ]}
        ]
        data["audit_report"]["adjustments"] = [
            {"description": "试算差异", "debit": {"1001": "1000.00"}, "credit": {"2202": "999.00"}}
        ]
        report = validate(data)
        self.assertEqual("FAIL", report["summary"]["verdict"])
        self.assertEqual("FAIL", _by_id(report, "L4.VOUCHER.1.BALANCE")["status"])
        self.assertEqual("FAIL", _by_id(report, "L6.AUDIT.ADJ.1.BALANCE")["status"])

    def test_non_unqualified_opinion_and_missing_scope_flagged(self):
        data = sample_data()
        data["audit_report"]["opinion"] = "保留意见"
        report = validate(data)
        self.assertIn("L6.AUDIT.OPINION", [c["id"] for c in report["checks"]])
        self.assertIn("trial_balance", report["requiredForFullScope"])
        with self.assertRaises(ValueError):
            validate({"entity": "bad"})

    def test_decimal_cent_precision(self):
        data = sample_data()
        data["statements"]["balance_sheet"]["资产总计"]["closing"] = "4500000.004"
        report = validate(data)
        self.assertEqual("PASS", report["summary"]["verdict"])


if __name__ == "__main__":
    unittest.main()
