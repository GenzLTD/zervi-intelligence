# zervi-intelligence

新仓 M0 最小切片：**验证「契约真源 + MCP 2026-07-28 无状态治理机制」是否真能跨 Python / Rust 跑通**，而不是先堆框架或接真实 LLM。

依据：`docs/MECHANISM.md`（机制落地说明）、`contracts/README.md`（契约真源口径）与路线决议 Issue #1（语言栈研判、老仓治理缺口与 D1~D5 决议跟踪）。

## 架构（三层分工，边界是协议不是语言）

```
                  contracts/  ← 唯一跨语言边界（语言中立）
       tool-catalog.json / governance.json / discover.json / *.schema.json
                                    │  MCP 2026-07-28 无状态 Streamable HTTP
   ┌──────────────────────────────────┼──────────────────────────────────┐
   │                                  │                                  │
Rust 网关 (:18700)              Python 编排层 (:18701)            Java 存量（cw）
白名单 / 头路由 / 幂等           R0-R4 / MRTR / HITL            只读双读对照 stub
requestState HMAC 校验          InputRequiredResult             M1 再决定内核归属
限审计 / trace 透传             requestState 签发 / 执行 / 审计
```

- **Python 主导**：契约校验器、治理内核、无状态 MCP 端点、MRTR 审批往返（纯标准库，可平滑换成 LangGraph interrupt ↔ MCP elicitation）。
- **Rust 数据面**：`axum + tokio` 网关，按 `Mcp-Method` / `Mcp-Name` 头做契约白名单路由、网关侧幂等去重、校验 Python 签发的 `requestState` HMAC。
- **Java 不扩张**：`accountbook.read` 的 `java-readonly` 层接真实 cw 脱敏账套的只读快照（`fixtures/cw-readonly-snapshot.json`，G2 双读导出），M0 仍不写账务内核；实时接口与报表口径待 D3 拍板后在 M1 落地。

## 快速开始

```bash
./verify/run.sh
```

一键完成：Python 契约校验 → Python 11 项单测 → Rust 离线 `cargo test`（7 项）→ 启动两个服务 → 26 项端到端验证 → 自动清理进程与端口。依赖仅 Python 3.13+ 标准库 + Rust 1.95+；首次运行前若本地 crate 缓存不完整，先执行一次 `cargo fetch --locked --manifest-path rust/Cargo.toml`，此后 `--offline` 可编译，无需 Docker。

手工启动：

```bash
export ZI_REQUEST_STATE_SECRET=">=32字节的共享密钥"
python3 python/server.py                  # :18701
(cd rust && cargo run --offline)          # :18700
curl -H 'Mcp-Method: tools/list' -H 'Content-Type: application/json' \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' \
     http://127.0.0.1:18700/mcp
```

## 目录

| 路径 | 内容 |
|---|---|
| `contracts/` | 契约真源：工具目录 Schema、5 个工具的目录、治理规则、`server/discover`、digest |
| `python/` | `zi_contract.py`（迷你 JSON Schema 校验器）、`zi_governance.py`（治理内核）、`server.py`、单测 |
| `rust/` | `contract.rs`（独立契约断言 + digest）、`governance.rs`（HMAC/审计/幂等）、`main.rs`（网关） |
| `verify/` | `e2e.py`（26 个用例）、`run.sh`（一键） |
| `tools/skill-authority/` | 辅助工具：技能包 `SKILL.md` ↔ 权威发布 内容/时效性校验（**不属契约边界、不接 CI 门禁**），见 `docs/SKILL_AUTHORITY_INTEGRATION.md` |
| `docs/MECHANISM.md` | 机制落地细节、错误码、验证映射、生产前需替换项 |
| `THIRD_PARTY_NOTICES.md` | 第三方授权与数据出处声明 |

## 已验证（26/26，2026-12-26）

| 组 | 验证点 |
|---|---|
| 契约真源 | 4 个端点 + digest 文件的 SHA256 完全一致（Python canonical ↔ Rust canonical） |
| 无状态内核 | 拒绝 `initialize` / `Mcp-Session-Id`；`tools/list` 带 `ttlMs`/`cacheScope`/`Cache-Control` |
| 头路由 | `Mcp-Method` 必填且与 body 一致、`Mcp-Name` 与 `params.name` 一致、未知工具网关 403 |
| 风险分级 | R0 自动执行；R2 只出草案；R3 双人复核 + 幂等键；R4 永不开放 |
| MRTR | `InputRequiredResult` + `inputRequests` 内嵌 `elicitation/create`；新 JSON-RPC id 重试；form 模式不收敏感凭证 |
| 跨语言 HMAC | Python 签发 `requestState` → Rust 网关独立校验；篡改即拒 |
| 幂等 | 网关命中不转发、编排层命中不重复入账，ledger 始终 1 行 |
| 审计与追踪 | W3C `traceparent` 透传到 `_meta`，双层 JSONL 审计字段齐全 |

## 边界（这是机制验证，不是生产实现）

- 工具 handler 全是**确定性 stub**，无真实 LLM / ChromaDB / cw 数据库连接。
- 幂等存储是**进程内 HashMap**，生产需换成共享存储（网关多副本统一去重）。
- 无 TLS、无真实身份体系（审计 `actor` 是层名/审批人字符串），未接 SaaS 多租户。
- `requestState` 密钥由环境变量注入，仓内不含任何真实密钥。
- `server/discover` 与 `tools/list` 只验证可缓存性，未实现 `server/discover` 的完整发现协商。
- `tools/skill-authority/` 是**独立辅助校验工具**：不改变 `contracts/` 契约真源、不进 `verify/run.sh` 的 26 项 e2e、不接 CI 门禁；接入门禁须等 G2 收敛 + D3 拍板。

## 下一步（M1 之前）

1. 用 LangGraph `interrupt` + 官方 MCP Python SDK v2 替换手写 MRTR，保留同一份契约与同一组 e2e 用例作回归。
2. 接 `looma-zervi` 的 FastMCP sidecar 工具面与 cw 真实只读双读，把 `accountbook.read` 的 stub 换成实测不变量（借贷平衡、结账）。
3. 幂等与审计迁到共享存储，再拍板 D3（是否新写 BigDecimal 内核）。

## 许可证

本项目采用 Apache-2.0 许可证，详见 `LICENSE`（与老仓 cw 保持一致，不沿用 GitCode 页面标注的 GPL-3.0）。
