"""Tests for the local accounting intervention experiment lab."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zi_experiment import compare_experiment, demo_data  # noqa: E402


class ExperimentTest(unittest.TestCase):
    def setUp(self):
        self.baseline = demo_data()
        self.experiment = {"operator": "test-user", "reason": "test subject reclassification"}

    def test_identical_inputs_have_no_data_or_check_changes(self):
        report = compare_experiment(self.baseline, copy.deepcopy(self.baseline),
                                   experiment=self.experiment)
        self.assertEqual("PASS", report["summary"]["baseline"]["verdict"])
        self.assertEqual("PASS", report["summary"]["variant"]["verdict"])
        self.assertEqual(0, report["summary"]["changedDataCount"])
        self.assertEqual(0, report["summary"]["changedCheckCount"])

    def test_manual_subject_change_is_detected_without_unbalancing_voucher(self):
        variant = copy.deepcopy(self.baseline)
        variant["vouchers"][0]["lines"][0]["code"] = "9999"
        report = compare_experiment(self.baseline, variant, experiment=self.experiment)
        self.assertEqual("PASS", report["summary"]["baseline"]["verdict"])
        self.assertEqual("FAIL", report["summary"]["variant"]["verdict"])
        self.assertTrue(any(
            item["id"] == "L4.TB.9999.ACTIVITY" and item["after"]["status"] == "FAIL"
            for item in report["checkChanges"]
        ))
        self.assertEqual("PASS", next(
            item["status"] for item in report["variantReport"]["checks"]
            if item["id"] == "L4.VOUCHER.1.BALANCE"
        ))

    def test_report_fingerprints_and_changes_are_reproducible(self):
        variant = copy.deepcopy(self.baseline)
        variant["vouchers"][0]["lines"][0]["code"] = "9999"
        first = compare_experiment(self.baseline, variant, experiment=self.experiment)
        second = compare_experiment(self.baseline, variant, experiment=self.experiment)
        self.assertEqual(first["inputs"], second["inputs"])
        self.assertEqual(first["dataChanges"], second["dataChanges"])
        self.assertNotEqual(first["inputs"]["baselineSha256"], first["inputs"]["variantSha256"])
        self.assertTrue(any(item["path"] == "$.vouchers[0].lines[0].code"
                            for item in first["dataChanges"]))

    def test_requires_intervention_provenance(self):
        with self.assertRaisesRegex(ValueError, "experiment.operator"):
            compare_experiment(self.baseline, self.baseline, experiment={"reason": "x"})

    def test_inputs_are_not_mutated(self):
        before = copy.deepcopy(self.baseline)
        compare_experiment(self.baseline, self.baseline, experiment=self.experiment)
        self.assertEqual(before, self.baseline)


if __name__ == "__main__":
    unittest.main()
