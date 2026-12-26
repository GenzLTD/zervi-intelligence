# 契约真源 / Contract-as-truth

本目录是 `zervi-intelligence` 的**唯一跨语言边界**。Python 编排层与 Rust 网关都只读取这里的文件，
不得在各自代码里另写一份工具清单、风险分级或治理规则。

| 文件 | 作用 |
|---|---|
| `tool-catalog.schema.json` | JSON Schema 2020-12，定义工具目录结构（Python 校验器实现的关键字子集见 `python/zi_contract.py`） |
| `tool-catalog.json` | 工具目录：名称、`mcpMethod`/`mcpName` 头、输入/输出 Schema、R0–R4 分级、幂等要求、实现层 |
| `governance.json` | 无状态约束、风险分级语义、幂等、`requestState` HMAC、elicitation 禁用字段、审计规范、白名单 |
| `discover.json` | `server/discover` 清单与 `ttlMs`/`cacheScope` |
| `tool-catalog.digest.json` | 由 `python/check_contract.py` 生成：目录 SHA256 + 工具数 + 版本，供跨语言一致性比对 |

## 规则

1. 改契约必须同时通过 `verify/run.sh` 的 Python 契约校验、Rust 契约断言与端到端用例。
2. 新增工具先改 `tool-catalog.json`，网关白名单自动生效；R3/R4 工具必须带 `requiresIdempotencyKey: true`。
3. 契约不含任何运行期密钥；`requestState` 密钥由环境变量 `ZI_REQUEST_STATE_SECRET` 注入（≥32 字节）。
4. Java 侧（cw）在 M0 只做只读双读对照，不在此目录内声明写操作，确定性内核归属推迟到 M1。
