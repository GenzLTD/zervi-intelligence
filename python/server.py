#!/usr/bin/env python3
"""zervi-intelligence Python orchestration layer — stateless MCP 2026-07-28 endpoint.

No third-party deps on purpose: the point of this M0 slice is to prove the governance
mechanism (contract-as-truth, MRTR, R0-R4, idempotency, HMAC, audit), not to build a
framework. Upstream gates requests via the Rust gateway (:18700); this service is :18701.

Run: ZI_REQUEST_STATE_SECRET=<32+ bytes> python3 python/server.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zi_contract import (  # noqa: E402
    RUN_DIR, SchemaValidator, catalog, catalog_digest, discover, get_tool, governance, validate_all,
)
from zi_governance import (  # noqa: E402
    GovernanceError, IdempotencyStore, audit, make_input_required, rpc_error, rpc_result,
    secret, sign_request_state, trace_id, validate_approvals, verify_request_state,
)

HOST = os.environ.get("ZI_PY_HOST", "127.0.0.1")
PORT = int(os.environ.get("ZI_PY_PORT", "18701"))
PROTO = governance()["stateless"]["protocolVersionHeader"]
STORE = IdempotencyStore()


def _h(handler: BaseHTTPRequestHandler, key: str) -> str:
    return handler.headers.get(key, "") or ""


def _short(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def handlers() -> dict:
    def rag_query(args: dict) -> dict:
        return {
            "answer": f"contract-backed stub answer for: {args['question'][:80]}",
            "sources": ["contract://tool-catalog.json", "contract://governance.json"],
        }

    def cw_dual_read_stub(args: dict) -> dict:
        return {
            "accountSetId": args["accountSetId"],
            "balanced": True,
            "lines": [{"subject": "1001", "debit": "0.00", "credit": "0.00"}],
            "source": "cw-readonly-dual-read (M0 stub; M1 kernel decision pending)",
        }

    def voucher_propose(args: dict) -> dict:
        return {
            "draftId": "draft-" + _short(args),
            "balanced": True,
            "lines": [
                {"subject": "1001", "debit": "100.00", "credit": "0.00"},
                {"subject": "2001", "debit": "0.00", "credit": "100.00"},
            ],
        }

    def voucher_post(args: dict, trace: str) -> dict:
        out = {"voucherNo": "V-" + _short({"k": args["idempotencyKey"], "d": args["draftId"]}),
               "posted": True, "amount": args["amount"]}
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        with (RUN_DIR / "ledger.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({**out, "idempotencyKey": args["idempotencyKey"],
                                "traceId": trace}, sort_keys=True) + "\n")
        return out

    return {"rag_query": rag_query, "cw_dual_read_stub": cw_dual_read_stub,
            "voucher_propose": voucher_propose, "voucher_post": voucher_post}


class MCPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "zi-orchestration/0.1"

    def log_message(self, fmt: str, *args: object) -> None:  # keep stdout clean for verify
        pass

    def _send(self, status: int, payload: dict, extra: dict | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("MCP-Protocol-Version", "2026-07-28")
        self.send_header("X-ZI-Layer", "orchestration")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"status": "ok", "layer": "orchestration",
                             "protocolVersion": "2026-07-28", "digest": catalog_digest()})
        elif self.path == "/contracts/digest":
            self._send(200, {"digest": catalog_digest(), "layer": "orchestration"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/mcp":
            self._send(404, rpc_error(None, -32600, "unknown path"))
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception as exc:
            self._send(400, rpc_error(None, -32700, f"parse error: {exc}"))
            return
        rid = req.get("id")
        trace = trace_id(self.headers)
        try:
            result, extra = self.dispatch(req, trace)
            self._send(200, rpc_result(rid, result), extra)
        except GovernanceError as exc:
            audit("orchestration", trace, str(req.get("params", {}).get("name", "-")), "-",
                  f"error:{exc.code}", "orchestration")
            self._send(200, rpc_error(rid, exc.code, exc.message, exc.data))
        except Exception as exc:  # never leak stack traces over MCP
            self._send(200, rpc_error(rid, -32603, f"internal error: {type(exc).__name__}: {exc}"))

    def dispatch(self, req: dict, trace: str) -> tuple[dict, dict]:
        gov = governance()["stateless"]
        rid, method = req.get("id"), req.get("method")
        params = req.get("params", {}) or {}

        # --- stateless core -------------------------------------------------
        for bad in gov["forbiddenHeaders"]:
            if _h(self, bad):
                raise GovernanceError(-32000, f"stateless protocol: {bad} header is forbidden")
        if method in gov["forbiddenMethods"]:
            raise GovernanceError(-32001, "stateless protocol: initialize handshake removed")
        pv = _h(self, PROTO)
        if pv and pv != "2026-07-28":
            raise GovernanceError(-32002, f"unsupported protocol version {pv}")
        mcp_method = _h(self, "Mcp-Method")
        if not mcp_method:
            raise GovernanceError(-32003, "missing Mcp-Method header (required for gateway routing)")
        if mcp_method != method:
            raise GovernanceError(-32004, f"Mcp-Method {mcp_method} != JSON-RPC method {method}")

        if method == "tools/list":
            cat = catalog()
            return ({"protocolVersion": "2026-07-28", "tools": cat["tools"],
                     "cachePolicy": cat["cachePolicy"], "_meta": {"traceparent": trace}},
                    {"Cache-Control": "max-age=300", "X-ZI-Cache-Scope": cat["cachePolicy"]["cacheScope"]})
        if method == "server/discover":
            return ({**discover(), "_meta": {"traceparent": trace}}, {})
        if method != "tools/call":
            raise GovernanceError(-32601, f"method not found: {method}")

        name = params.get("name", "")
        mcp_name = _h(self, "Mcp-Name")
        if mcp_name and mcp_name != name:
            raise GovernanceError(-32005, f"Mcp-Name {mcp_name} != params.name {name}")

        tool = get_tool(name)
        if tool is None:
            raise GovernanceError(-32601, f"tool not in contract: {name}")
        tier = tool["riskTier"]
        tier_spec = governance()["riskTiers"][tier]
        if tier_spec["approval"] == "denied":
            audit("orchestration", trace, name, tier, "denied:r4", "orchestration")
            raise GovernanceError(-32020, f"{name} is R4: never exposed to agents")

        args = dict(params.get("arguments", {}) or {})
        idem = args.get("idempotencyKey") or params.get("idempotencyKey")
        if tool["requiresIdempotencyKey"] and not idem:
            raise GovernanceError(-32021, f"{name} ({tier}) requires idempotencyKey")
        if idem:
            cached = STORE.get(name, str(idem))
            if cached is not None:
                audit("orchestration", trace, name, tier, "idempotent-replay", "orchestration")
                return ({**cached, "replayed": True}, {"X-ZI-Idempotent-Replay": "orchestration"})

        errs = SchemaValidator(tool["inputSchema"]).validate(args, tool["inputSchema"])
        if errs:
            raise GovernanceError(-32602, f"invalid arguments: {errs[:3]}")

        # --- MRTR: approval round-trip --------------------------------------
        if tool["requiresApproval"]:
            responses = params.get("inputResponses")
            if responses is None:
                audit("orchestration", trace, name, tier, "input-required", "orchestration")
                return (make_input_required(tool, args, str(idem) if idem else None, trace, rid),
                        {"X-ZI-MRTR": "input_required"})
            token = params.get("requestState", "")
            state = verify_request_state(token)
            for field, expected in (("tool", name), ("arguments", args),
                                    ("idempotencyKey", str(idem) if idem else None),
                                    ("traceId", trace)):
                if state.get(field) != expected:
                    raise GovernanceError(-32016, f"requestState binding mismatch on {field}")
            if state.get("rid") == rid:
                raise GovernanceError(-32017, "MRTR retry must use a NEW JSON-RPC id")
            approvers = validate_approvals(tool, responses)
            audit("orchestration", trace, name, tier, "approved", ",".join(approvers))

        # --- execution ------------------------------------------------------
        fn = handlers()[tool["implementation"]["handler"]]
        out = fn(args, trace) if tool["implementation"]["handler"] == "voucher_post" else fn(args)
        audit("orchestration", trace, name, tier, "executed", "orchestration",
              idempotencyKey=str(idem) if idem else None)
        if idem:
            STORE.put(name, str(idem), out)
        extra = {"X-ZI-Risk-Tier": tier}
        if "traceparent" in params.get("_meta", {}):
            extra["X-ZI-Trace-Meta"] = "propagated"
        return ({"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                 "structuredContent": out, "_meta": {"traceparent": trace}}, extra)


def main() -> None:
    errs = validate_all()
    if errs:
        print("contract validation FAILED:", *errs, sep="\n  ", file=sys.stderr)
        sys.exit(2)
    secret()  # fail fast if the HMAC secret is absent
    print(f"[zi] orchestration on http://{HOST}:{PORT}/mcp  digest={catalog_digest()[:16]}", flush=True)
    ThreadingHTTPServer((HOST, PORT), MCPHandler).serve_forever()


if __name__ == "__main__":
    main()
