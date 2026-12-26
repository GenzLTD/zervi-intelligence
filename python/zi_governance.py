"""Governance kernel shared by the Python orchestration layer (stdlib only).

Implements MCP 2026-07-28 MRTR decision handling: InputRequiredResult, signed
requestState, R0-R4 policy, idempotency, elicitation form-mode restrictions and
JSONL audit with W3C trace context.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from typing import Any

from zi_contract import RUN_DIR, governance

SECRET_ENV = "ZI_REQUEST_STATE_SECRET"


class GovernanceError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data or {}


def secret() -> bytes:
    raw = os.environ.get(SECRET_ENV, "")
    b = raw.encode("utf-8")
    if len(b) < governance()["requestState"]["minSecretBytes"]:
        raise GovernanceError(-32010, f"{SECRET_ENV} missing or shorter than 32 bytes")
    return b


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_request_state(payload: dict) -> str:
    blob = _b64u(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    mac = hmac.new(secret(), blob.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{blob}.{mac}"


def verify_request_state(token: str) -> dict:
    if not isinstance(token, str) or token.count(".") != 1:
        raise GovernanceError(-32011, "malformed requestState")
    blob, mac = token.split(".")
    expected = hmac.new(secret(), blob.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, expected):
        raise GovernanceError(-32012, "requestState HMAC verification failed (tampered or wrong secret)")
    try:
        return json.loads(_unb64u(blob).decode("utf-8"))
    except Exception as exc:
        raise GovernanceError(-32011, f"requestState payload undecodable: {exc}") from exc


def trace_id(headers: Any) -> str:
    tp = ""
    for key in ("traceparent", "Traceparent", "HTTP_TRACEPARENT"):
        try:
            tp = headers.get(key, "") or ""
        except Exception:
            tp = ""
        if tp:
            break
    m = re.match(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$", tp)
    return m.group(1) if m else "no-trace"


def audit(layer: str, trace: str, tool: str, tier: str, decision: str, actor: str, **extra: Any) -> None:
    gov = governance()["audit"]
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "traceId": trace,
        "tool": tool,
        "riskTier": tier,
        "decision": decision,
        "actor": actor,
        "layer": layer,
        **extra,
    }
    assert set(gov["requiredFields"]).issubset(rec), "audit record missing required fields"
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    with (RUN_DIR / f"audit-{layer}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")


def rpc_result(rid: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def rpc_error(rid: Any, code: int, message: str, data: Any = None) -> dict:
    e: dict = {"code": code, "message": message}
    if data:
        e["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": e}


def check_elicitation_schema(schema: dict) -> None:
    forbidden = set(governance()["elicitation"]["formModeForbiddenFields"])
    props = schema.get("properties", {})
    for key in props:
        kl = key.lower()
        for bad in forbidden:
            if bad.lower() in kl:
                raise GovernanceError(-32013, f"elicitation form mode forbids field {key!r} (sensitive credential)")


def make_input_required(tool: dict, arguments: dict, idem: str | None, trace: str, rid: Any) -> dict:
    """Build InputRequiredResult with an embedded elicitation/create request."""
    tier = tool["riskTier"]
    mode = tool.get("approvalMode", "none")
    message = f"Approval required for {tool['name']} ({tier}, {mode} review)"
    requested = {
        "type": "object",
        "properties": {
            "approvals": {
                "type": "array",
                "description": "approver ids with decision=approve; dual review needs 2 distinct approvers",
                "items": {"type": "object"},
            }
        },
        "required": ["approvals"],
    }
    check_elicitation_schema(requested)
    payload = {
        "tool": tool["name"],
        "riskTier": tier,
        "arguments": arguments,
        "idempotencyKey": idem,
        "traceId": trace,
        "rid": rid,
        "issuedAt": int(time.time()),
    }
    return {
        "resultType": "input_required",
        "requestState": sign_request_state(payload),
        "inputRequests": [
            {"method": "elicitation/create", "params": {"mode": "form", "message": message, "requestedSchema": requested}}
        ],
    }


def validate_approvals(tool: dict, responses: Any) -> list[str]:
    """Return normalized approver ids; raise on missing/distinct-approver violations."""
    gov = governance()["elicitation"]
    approvals: list[dict] = []
    if isinstance(responses, dict):
        approvals = responses.get("approvals", []) or []
    elif isinstance(responses, list):
        approvals = responses
    accepted = []
    for a in approvals:
        if isinstance(a, dict) and a.get("decision") in ("approve", "approved", True):
            who = a.get("approver") or a.get("actor")
            if who:
                accepted.append(str(who))
    need = 2 if tool.get("approvalMode") == "dual" else 1
    if len(accepted) < need:
        raise GovernanceError(-32014, f"{tool['name']} requires {need} approval(s), got {len(accepted)}")
    if gov["dualReviewRequiresDistinctApprovers"] and need == 2 and len(set(accepted)) < 2:
        raise GovernanceError(-32015, "dual review requires distinct approvers")
    return accepted


class IdempotencyStore:
    """In-process store; scope = tool + key (gateway has its own independent store)."""

    def __init__(self) -> None:
        self._seen: dict[str, Any] = {}

    @staticmethod
    def scope(tool: str, key: str) -> str:
        return f"{tool}:{key}"

    def get(self, tool: str, key: str) -> Any | None:
        return self._seen.get(self.scope(tool, key))

    def put(self, tool: str, key: str, value: Any) -> None:
        self._seen[self.scope(tool, key)] = value
