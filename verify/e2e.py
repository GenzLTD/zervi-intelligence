#!/usr/bin/env python3
"""End-to-end mechanism verification for zervi-intelligence M0 slice (stdlib only).

Proves: contract-as-truth across languages, stateless MCP 2026-07-28, header routing,
R0-R4 policy, MRTR/InputRequiredResult, cross-language requestState HMAC, gateway +
orchestration idempotency, dual review, W3C trace propagation and JSONL audit chain.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = Path(__import__("os").environ.get("ZI_RUN_DIR", str(ROOT / "run")))
GW = "http://127.0.0.1:18700"
PY = "http://127.0.0.1:18701"
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"
KEY = "idem-e2e-20261226-0001"

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))


def get(url: str) -> tuple[int, dict, dict]:
    try:
        r = urllib.request.urlopen(url, timeout=5)
        return r.status, {k.lower(): v for k, v in dict(r.headers).items()}, json.loads(r.read())
    except Exception as exc:
        return 0, {}, {"_error": str(exc)}


def call(base: str, method: str, params: dict, rid: int, headers: dict) -> tuple[int, dict, dict]:
    h = {"Content-Type": "application/json", "MCP-Protocol-Version": "2026-07-28",
         "traceparent": TRACEPARENT, **headers}
    body = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode()
    req = urllib.request.Request(base + "/mcp", data=body, headers=h, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=8)
        status, hdrs, data = r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        status, hdrs, data = e.code, dict(e.headers), e.read()
    except Exception as e:
        return 0, {}, {"_error": str(e)}
    try:
        parsed = json.loads(data)
    except Exception:
        parsed = {"_raw": data.decode(errors="replace")}
    return status, {k.lower(): v for k, v in hdrs.items()}, parsed


def tool(name: str, args: dict | None = None, rid: int = 1, *, extra: dict | None = None,
         params_extra: dict | None = None, base: str = GW) -> tuple[int, dict, dict]:
    p = {"name": name, "arguments": args or {}}
    if params_extra:
        p.update(params_extra)
    h = {"Mcp-Method": "tools/call", "Mcp-Name": name}
    if extra:
        h.update(extra)
    return call(base, "tools/call", p, rid, h)


def err_code(resp: dict) -> int | None:
    return resp.get("error", {}).get("code")


def result(resp: dict) -> dict:
    return resp.get("result", {}) or {}


def ledger_count(key: str) -> int:
    f = RUN / "ledger.jsonl"
    if not f.exists():
        return 0
    return sum(1 for line in f.read_text(encoding="utf-8").splitlines()
               if line and json.loads(line).get("idempotencyKey") == key)


def audit_records(layer: str) -> list[dict]:
    f = RUN / f"audit-{layer}.jsonl"
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l]


def main() -> int:
    # ---------- 1. cross-language contract consistency ----------
    _, _, gh = get(GW + "/health")
    _, _, ph = get(PY + "/health")
    _, _, gd = get(GW + "/contracts/digest")
    _, _, pd = get(PY + "/contracts/digest")
    digest_file = json.loads((ROOT / "contracts/tool-catalog.digest.json").read_text())
    digests = {gh.get("digest"), ph.get("digest"), gd.get("digest"), pd.get("digest"), digest_file["sha256"]}
    check("P0 契约 digest 跨语言一致（4 端点 + digest 文件）", len(digests) == 1 and None not in digests,
          f"digest={digest_file['sha256'][:16]} tools={gd.get('toolCount')}")

    # ---------- 2. cacheable tools/list, stateless ----------
    s, h, b = call(GW, "tools/list", {}, 2, {"Mcp-Method": "tools/list"})
    r = result(b)
    check("tools/list 契约驱动 + 可缓存头", s == 200 and len(r.get("tools", [])) == 5
          and r.get("cachePolicy", {}).get("ttlMs", 0) > 0
          and r.get("cachePolicy", {}).get("cacheScope") == "global"
          and "max-age" in h.get("cache-control", ""), f"ttl={r.get('cachePolicy',{}).get('ttlMs')}")
    check("无状态：响应无 Mcp-Session-Id", "mcp-session-id" not in h)
    check("链路头 X-ZI-Chain 双层可见", h.get("x-zi-chain") == "gateway,orchestration", h.get("x-zi-chain", ""))

    # ---------- 3~6. stateless core denials ----------
    s, _, b = call(GW, "initialize", {}, 3, {"Mcp-Method": "initialize"})
    check("无状态：initialize 握手被拒", s == 403 and err_code(b) == -32001)
    s, _, b = tool("rag.query", {"question": "x"}, 4, extra={"Mcp-Session-Id": "sess-1"})
    check("无状态：Mcp-Session-Id 被拒", s == 403 and err_code(b) == -32000)
    s, _, b = call(GW, "tools/list", {}, 5, {})
    check("Mcp-Method 缺失被拒", s == 403 and err_code(b) == -32003)
    s, _, b = call(GW, "tools/list", {}, 6, {"Mcp-Method": "tools/call", "Mcp-Name": "rag.query"})
    check("Mcp-Method 与 JSON-RPC method 不一致被拒", s == 403 and err_code(b) == -32004)

    # ---------- 7. gateway whitelist ----------
    s, _, b = tool("ghost.tool", {"x": 1}, 7)
    check("契约白名单：未知工具在网关被拒", s == 403 and err_code(b) == -32030)

    # ---------- 8~9. R0 auto execute ----------
    s, h, b = tool("rag.query", {"question": "差旅费报销标准"}, 8)
    r = result(b)
    check("R0 rag.query 直通执行", s == 200 and "answer" in r.get("structuredContent", {}),
          f"tier={h.get('x-zi-risk-tier')}")
    check("R0 元数据透传 traceparent", r.get("_meta", {}).get("traceparent") == TRACE_ID)
    s, _, b = tool("accountbook.read", {"accountSetId": "2", "period": "2023-02"}, 9)
    sc = result(b).get("structuredContent", {})
    check("R0 cw 真实只读双读对照（快照）", s == 200 and sc.get("balanced") is True
          and sc.get("voucherCount", 0) > 0 and "cw-readonly snapshot" in sc.get("source", ""),
          f"vouchers={sc.get('voucherCount')} source={sc.get('source', '')[:40]}")

    # ---------- 10. MRTR input_required ----------
    args_r2 = {"text": "报销差旅费 100 元", "accountSetId": "AS-001"}
    s, h, b = tool("voucher.propose", args_r2, 10)
    r = result(b)
    state_r2 = r.get("requestState", "")
    req0 = (r.get("inputRequests") or [{}])[0]
    check("R2 返回 InputRequiredResult + 内嵌 elicitation/create",
          r.get("resultType") == "input_required" and req0.get("method") == "elicitation/create"
          and req0.get("params", {}).get("mode") == "form" and bool(state_r2),
          f"mrtr={h.get('x-zi-mrtr')}")
    props = req0.get("params", {}).get("requestedSchema", {}).get("properties", {})
    banned = {"password", "token", "secret", "apikey", "cvv", "credentials"}
    check("elicitation form 不含敏感凭证字段", not any(x.lower() in banned for x in props), ",".join(props))

    # ---------- 11~13. MRTR retry / HMAC ----------
    approvals = {"approvals": [{"approver": "alice", "decision": "approve"}]}
    s, h, b = tool("voucher.propose", args_r2, 110, params_extra={"inputResponses": approvals,
                                                                  "requestState": state_r2})
    check("MRTR 重试成功（Python 签发 HMAC → Rust 网关校验）",
          s == 200 and "draftId" in result(b).get("structuredContent", {}),
          f"chain={h.get('x-zi-chain')}")
    s, _, b = tool("voucher.propose", args_r2, 10, params_extra={"inputResponses": approvals,
                                                                 "requestState": state_r2})
    check("MRTR 必须用新 JSON-RPC id", err_code(b) == -32017)
    tampered = state_r2[:-1] + ("0" if state_r2[-1] != "0" else "1")
    s, _, b = tool("voucher.propose", args_r2, 111, params_extra={"inputResponses": approvals,
                                                                  "requestState": tampered})
    check("requestState 篡改被网关 HMAC 拒绝", s == 403 and err_code(b) == -32012)

    # ---------- 14~18. R3 dual review + idempotency ----------
    base_args = {"draftId": "draft-e2e-001", "amount": "100.00"}
    s, _, b = tool("voucher.post", base_args, 14)
    check("R3 缺 idempotencyKey 被网关拒绝", s == 403 and err_code(b) == -32021)
    args_r3 = {**base_args, "idempotencyKey": KEY}
    s, _, b = tool("voucher.post", args_r3, 15)
    r3 = result(b)
    state_r3 = r3.get("requestState", "")
    check("R3 带 key 返回待审（未执行）", r3.get("resultType") == "input_required" and ledger_count(KEY) == 0)
    one = {"approvals": [{"approver": "alice", "decision": "approve"}]}
    s, _, b = tool("voucher.post", args_r3, 160, params_extra={"inputResponses": one, "requestState": state_r3})
    check("R3 单人复核不足被拒", err_code(b) == -32014)
    same = {"approvals": [{"approver": "alice", "decision": "approve"}] * 2}
    s, _, b = tool("voucher.post", args_r3, 161, params_extra={"inputResponses": same, "requestState": state_r3})
    check("R3 双人复核要求不同审批人", err_code(b) == -32015)
    dual = {"approvals": [{"approver": "alice", "decision": "approve"},
                          {"approver": "bob", "decision": "approve"}]}
    s, _, b = tool("voucher.post", args_r3, 162, params_extra={"inputResponses": dual, "requestState": state_r3})
    check("R3 双人批准后入账一次", s == 200 and result(b).get("structuredContent", {}).get("posted") is True
          and ledger_count(KEY) == 1, f"ledger={ledger_count(KEY)}")

    # ---------- 19~20. idempotency replays ----------
    s, h, b = tool("voucher.post", args_r3, 19)
    check("网关幂等命中不转发、不重复入账", h.get("x-zi-idempotent-replay") == "gateway"
          and ledger_count(KEY) == 1, f"ledger={ledger_count(KEY)}")
    s, h, b = tool("voucher.post", args_r3, 20, base=PY)
    check("编排层幂等命中（绕过网关直连）", result(b).get("replayed") is True and ledger_count(KEY) == 1)

    # ---------- 21. R4 denial ----------
    s, _, b = tool("ledger.purge", {"confirm": "yes", "idempotencyKey": KEY + "-r4"}, 21)
    check("R4 永不开放给 Agent", s == 403 and err_code(b) == -32020)

    # ---------- 22. audit chain ----------
    required = {"ts", "traceId", "tool", "riskTier", "decision", "actor", "layer"}
    gw_log = [r for r in audit_records("gateway") if r.get("traceId") == TRACE_ID]
    py_log = [r for r in audit_records("orchestration") if r.get("traceId") == TRACE_ID]
    decisions = {r["decision"] for r in gw_log + py_log}
    check("审计链双层贯通 + traceId 一致", len(gw_log) >= 5 and len(py_log) >= 5
          and all(required.issubset(r) for r in gw_log + py_log)
          and {"whitelist-denied", "hmac-verified", "idempotent-replay", "approved", "executed"}.issubset(decisions),
          f"gateway={len(gw_log)} orchestration={len(py_log)} decisions={len(decisions)}")

    # ---------- report ----------
    print("\n=== zervi-intelligence M0 机制验证 ===")
    for name, ok, detail in RESULTS:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n=== {passed}/{len(RESULTS)} passed ===")
    if passed != len(RESULTS):
        print("失败项：", ", ".join(n for n, ok, _ in RESULTS if not ok))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
