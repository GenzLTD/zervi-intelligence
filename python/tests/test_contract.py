"""Unit checks for contract truth source + governance kernel (stdlib unittest)."""
from __future__ import annotations

import copy
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ZI_REQUEST_STATE_SECRET", "zi-verify-secret-0123456789abcdefghijklmnopqrstuvwxyz")

from zi_contract import SchemaValidator, catalog, catalog_digest, governance, schema, semantic_errors, validate_all  # noqa: E402
from zi_governance import (  # noqa: E402
    GovernanceError, check_elicitation_schema, make_input_required, sign_request_state,
    validate_approvals, verify_request_state,
)


class ContractTests(unittest.TestCase):
    def test_catalog_validates(self):
        self.assertEqual(validate_all(), [])

    def test_schema_rejects_bad_catalog(self):
        bad = copy.deepcopy(catalog())
        bad["protocolVersion"] = "2025-06-18"
        self.assertTrue(any("const" in e for e in SchemaValidator(schema()).validate(bad)))

    def test_semantic_rejects_r3_without_idempotency(self):
        bad = copy.deepcopy(catalog())
        for t in bad["tools"]:
            if t["riskTier"] == "R3":
                t["requiresIdempotencyKey"] = False
        self.assertTrue(any("idempotency key" in e for e in semantic_errors(bad)))

    def test_semantic_rejects_name_header_drift(self):
        bad = copy.deepcopy(catalog())
        bad["tools"][0]["mcpName"] = "rag.query.v2"
        self.assertTrue(any("mcpName != name" in e for e in semantic_errors(bad)))

    def test_digest_is_canonical(self):
        cat = catalog()
        self.assertEqual(catalog_digest(cat), catalog_digest(copy.deepcopy(cat)))
        self.assertEqual(len(catalog_digest(cat)), 64)

    def test_governance_consistency(self):
        gov = governance()
        self.assertEqual(gov["stateless"]["forbiddenMethods"][0], "initialize")
        self.assertGreaterEqual(gov["requestState"]["minSecretBytes"], 32)
        self.assertIn("idempotencyKey", gov["idempotency"]["argumentName"])


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.tool = next(t for t in catalog()["tools"] if t["name"] == "voucher.propose")

    def test_request_state_roundtrip(self):
        payload = {"tool": "voucher.propose", "arguments": {"text": "x"}, "rid": 1}
        state = sign_request_state(payload)
        self.assertEqual(verify_request_state(state), payload)

    def test_request_state_tamper_rejected(self):
        state = sign_request_state({"tool": "voucher.propose"})
        blob, mac = state.split(".")
        with self.assertRaises(GovernanceError) as ctx:
            verify_request_state(blob + "." + ("0" if mac[0] != "0" else "1") + mac[1:])
        self.assertEqual(ctx.exception.code, -32012)

    def test_elicitation_forbids_credentials(self):
        with self.assertRaises(GovernanceError) as ctx:
            check_elicitation_schema({"type": "object", "properties": {"apiKey": {"type": "string"}}})
        self.assertEqual(ctx.exception.code, -32013)

    def test_dual_review_needs_distinct_approvers(self):
        tool = next(t for t in catalog()["tools"] if t["name"] == "voucher.post")
        with self.assertRaises(GovernanceError):
            validate_approvals(tool, {"approvals": [{"approver": "a", "decision": "approve"}] * 2})
        self.assertEqual(
            validate_approvals(tool, {"approvals": [
                {"approver": "a", "decision": "approve"}, {"approver": "b", "decision": "approve"}]}),
            ["a", "b"])

    def test_input_required_has_embedded_elicitation(self):
        out = make_input_required(self.tool, {"text": "hello"}, None, "trace-1", 7)
        self.assertEqual(out["resultType"], "input_required")
        self.assertEqual(out["inputRequests"][0]["method"], "elicitation/create")
        self.assertEqual(out["inputRequests"][0]["params"]["mode"], "form")
        state = verify_request_state(out["requestState"])
        self.assertEqual(state["rid"], 7)
        self.assertEqual(state["tool"], "voucher.propose")


if __name__ == "__main__":
    unittest.main(verbosity=2)
