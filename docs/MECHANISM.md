# MCP 2026-07-28 治理机制落地说明

本文件记录 M0 切片里每个机制**怎么实现、怎么被验证、以及生产前要换掉什么**。契约定义见 `contracts/governance.json`，端到端用例见 `verify/e2e.py`。

## 1. 无状态协议内核

| 规范要点 | 实现 | 验证用例 |
|---|---|---|
| 移除 `initialize` 握手 | 网关 + 编排层都拒绝 `initialize` / `notifications/initialized` | `无状态：initialize 握手被拒` |
| 移除 `Mcp-Session-Id` |  forbiddenHeaders 检查，响应不写该头 | `无状态：Mcp-Session-Id 被拒`、`响应无 Mcp-Session-Id` |
| 每请求自描述 | `Mcp-Method` 必填且必须与 JSON-RPC `method` 一致；`MCP-Protocol-Version` 只允许 `2026-07-28` | `Mcp-Method 缺失/不一致被拒` |
| `tools/list` 可缓存 | 返回 `cachePolicy{ttlMs:300000,cacheScope:global}` + `Cache-Control: max-age=300` | `tools/list 契约驱动 + 可缓存头` |
| `Mcp-Method`/`Mcp-Name` 头路由鉴权 | 网关用白名单头查契约目录，非目录工具 403 | `契约白名单：未知工具在网关被拒` |
| `server/discover` 可选发现 | 返回 `contracts/discover.json` 内容（未实现完整协商） | 手工可测 |

## 2. MRTR 与人工审批

```
client ── tools/call (no inputResponses) ──▶ gateway ──▶ python
       ◀── InputRequiredResult{resultType:"input_required", requestState, inputRequests:[elicitation/create]} ──
client ── tools/call (+inputResponses, +requestState, NEW json-rpc id) ──▶ gateway(HMAC verify) ──▶ python(binding + approvals) ──▶ execute
```

- `requestState` = `base64url(json_payload) + "." + hex(HMAC-SHA256(secret, base64url_payload))`；payload 含 `tool / riskTier / arguments / idempotencyKey / traceId / rid / issuedAt`。
- **跨语言**：Python 用 `hmac` 标准库签发，Rust 用 `hmac 0.12 + sha2 0.10` 独立校验；两边 secret 同由 `ZI_REQUEST_STATE_SECRET` 注入（≥32 字节）。这是 MRTR 重试用例天然完成的互操作验证。
- 服务端收到 `inputResponses` 后逐字段比对 `requestState` 绑定（防错配），并要求新 JSON-RPC id（`rid` 写在签名 payload 里）。
- `elicitation/create` 用 form 模式，`check_elicitation_schema` 拒绝 `password/token/secret/apiKey/cvv/...` 字段（对应规范"form 模式不得收集敏感信息"）。
- 审批：`R2` 单人、`R3` 双人且审批人必须不同（`dualReviewRequiresDistinctApprovers`）。
- **不得缓存带 `inputResponses` 的请求**：网关只在"非 `input_required` 且执行成功"时写幂等缓存。

## 3. 风险分级与幂等

| 级别 | 策略 | 工具 |
|---|---|---|
| R0 | 自动执行 | `rag.query`、`accountbook.read` |
| R2 | 只出建议，单人复核 | `voucher.propose` |
| R3 | 待审单 + 双人复核 + 幂等键 | `voucher.post` |
| R4 | 直接拒绝，永不开放 | `ledger.purge`（只在目录里占位以证明拒绝） |

- 幂等键 `idempotencyKey` 由 **Agent 生成、网关落库去重**（本仓是进程内存），scope = `tool + key`；命中时返回原响应 + `X-ZI-Idempotent-Replay: gateway`，**不转发、不写 ledger**。
- 编排层另有一份独立幂等存储，用于证明"绕过网关直连也不重复入账"。
- `voucher.post` 成功才写 `run/ledger.jsonl`；26 个用例跑完该 key 恰好 1 行。

## 4. 审计与追踪

- W3C `traceparent` 头由网关透传，并注入 `params._meta.traceparent`；响应 `_meta` 带回 traceId。
- 双层 JSONL 审计：`run/audit-gateway.jsonl` 与 `run/audit-orchestration.jsonl`，字段 `ts/traceId/tool/riskTier/decision/actor/layer` 齐全。
- 决策枚举含 `passthrough / stateless-denied / whitelist-denied / hmac-verified / idempotent-replay / forwarded / input-required / approved / executed / denied:r4`。

## 5. 错误码

| code | 含义 | 触发层 |
|---|---|---|
| -32000 / -32001 | 会话头 / initialize 握手（无状态违规） | 网关、编排层 |
| -32002 / -32003 / -32004 / -32005 | 协议版本 / 缺 Mcp-Method / 头与 body 漂移 / Mcp-Name 漂移 | 网关、编排层 |
| -32012 | `requestState` HMAC 校验失败 | 网关（Rust） |
| -32014 / -32015 | 审批人数不足 / 双人复核非不同审批人 | 编排层 |
| -32016 / -32017 | `requestState` 绑定错配 / 重试未用新 JSON-RPC id | 编排层 |
| -32020 / -32021 | R4 拒绝 / R3 缺幂等键 | 网关 |
| -32030 | 工具不在契约白名单 | 网关 |
| -32040 | 上游不可达 | 网关 |
| -32601 / -32602 / -32700 | method 未找到 / 参数不合 Schema / JSON 解析失败 | 编排层 |

## 6. 契约真源的跨语言一致性

- Python：`SchemaValidator` 实现 JSON Schema 2020-12 关键字子集（`$ref`/`type`/`const`/`enum`/`pattern`/`required`/`properties`/`items`/`additionalProperties`/`min*`/`max*`），加语义断言（R3/R4 必须幂等、审批模式匹配、discover 一致）。
- Rust：**独立的结构断言**（不用 JSON Schema 引擎），`#[serde(deny_unknown_fields)]` + 手工不变量 + 与 `tool-catalog.digest.json` 比对 SHA256。
- Digest 口径：Python `json.dumps(sort_keys=True, separators=(",",":"), ensure_ascii=False)`、Rust `serde_json::to_vec(Value)`（BTreeMap 键有序），两边字节一致 → 同一份契约在两侧等价。改契约后必须先跑 `python/check_contract.py` 再跑 `verify/run.sh`。

## 7. 生产前必须替换

1. 进程内幂等 → 共享存储（多副本统一 `request-state-secret`，≥32 字节）。
2. 手写 MRTR → 官方 MCP Python SDK v2（`MCPServer` / `Resolve(fn)`）+ LangGraph `interrupt`。
3. 手写 HTTP 转发（tokio `TcpStream` + HTTP/1.1 报文）→ hyper/Tower 客户端，补超时、重试、连接池、TLS。
4. stub handler → 真实 RAG / cw 只读双读；`accountbook.read` 的 `java-readonly` 层落到实际接口。
5. 审计 `actor` 字符串 → 真实身份与同意链路；补 OTel exporter（规范 `_meta` 已定义 trace context 约定）。
6. 静态白名单 → `server/discover` 动态发现 + 可缓存 `tools/list` 的失效策略。
