# 技能包权威性校验工具接入说明（白标化）

> 承接 G2 双读对照与 `china-accounting-skills` 深读评估：会计准则持续修订，权威发布与技能包 `SKILL.md` 的内容/时效性校验是**长期任务**。本文说明它如何以「仓内自有辅助工具」身份接入 `zervi-intelligence`，以及为什么不接契约、不接 CI 门禁。

## 1. 结论与集成边界

| 维度 | 决定 |
|---|---|
| 形态 | `tools/skill-authority/` 下 **stdlib-only 辅助工具 + 事实源 + 制度文档**，Apache-2.0 随仓 |
| 契约 | **零影响**：不新增 MCP 工具、不改 `contracts/tool-catalog.json` / digest / governance.json / schema |
| 验证 | **零影响**：不接 `verify/run.sh`，不改 `.github/workflows/verify.yml`，26/26 机制验证保持原样 |
| 运行时依赖 | 不连接数据库或容器；C3 读仓内 `subject-authority.json` 快照，仅 C5 可选联网 |
| 门禁 | 不接 CI required check；接入前置条件 = **G2 收敛 + D3 拍板**（当前 G2 仍 FAIL、ADR-0002 暂不写） |

这与 `docs/G2_READONLY_INTEGRATION.md` 的边界一致：M0 只验证机制，不在门槛未过时扩张内核或工具面。

## 2. 为什么这样集成，而不是加 MCP 工具

`accountbook.read` 是 `java-readonly` 层的双读快照；`voucher.propose` 是 R2 需审批的工具。技能包权威性校验是**离线、周期性、只读文件比对**，与 MCP 工具面的「按请求调用 + 风险分级 + 幂等 + HMAC」模型不同构：

- 没有请求/响应语义，放进 `tool-catalog.json` 会污染唯一跨语言边界，导致 Python/Rust 双侧 digest 必须同步改动；
- 它验证的是**外部知识包**而非账套数据，与 `rag.query` 语料治理更接近，适合放在 `tools/` 由自动化或人工触发；
- 未来若要 MCP 化（`skill.authority.verify`），也应等 G2 收敛 + D3 拍板后按契约流程单独立项，而不是本次顺手加。

## 3. 白标化清单

| 原（本地实例 `cw-local/skill-verify/`） | 白标化后 | 目的 |
|---|---|---|
| `verify_skills.py` 默认 `--skills` 硬编码 `../../china-accounting-skills` | `verify.py`；`--skills` > `ZI_SKILLS_DIR` > `skillPackage.path` 三选一，皆空退出码 2 并明确报错 | 与第三方仓库路径解耦 |
| `--snapshot` 默认 `cw-subject-authority.json`、`id=cw-fxy-financial-subject` | `subject-authority.json`、`id=zi-local-subject-authority` | 与具体账套实例名解耦 |
| 报告/缓存/基线写工具目录 | 报告与缓存 → `run/skill-authority/`（gitignore）；`skill-digest.json` 留作入仓事实源 | 运行产物不污染工作树，基线可随 PR 更新 |
| User-Agent `skill-authority-verify/1.0`、变量名 `cw`、文案「以 cw 为准」 | `zi-skill-authority/1.0`、`ledger`、「以本地权威快照为准」 | 中性品牌口径 |
| `refreshCommand` 指向**不存在**的 `--refresh-authority` 参数 | 改为 README 所述的只读账号重导流程 | 修掉一处文档伪命令 |
| 无归属说明 | 新增 `THIRD_PARTY_NOTICES.md`（MIT 技能包、数据出处、官方法规锚点） | **白标化不抹授权与溯源** |
| 无集成声明 | manifest 新增 `integration` 段，明确契约/CI/门禁影响均为 `none` | 机器可读的边界声明 |

## 4. 与仓内现有组件的关系

| 组件 | 关系 |
|---|---|
| `contracts/` | 不触碰，仍是唯一跨语言边界 |
| `python/`、`rust/` | 不触碰，`check_contract.py` digest 不变 |
| `verify/e2e.py`（26 用例） | 不触碰；CI 仍只跑 `verify/run.sh` |
| `fixtures/cw-readonly-snapshot.json` | 互不耦合：一个服务账套只读验证，一个服务技能包权威性校验 |
| `docs/G2_READONLY_INTEGRATION.md` | 互补：G2 判定 FAIL 是 D3 前置；本工具是长期知识治理 |
| `tools/skill-authority/tests/selftest.py` | 新增自测，**独立运行**，不占 26/26 名额 |

## 5. 实跑验证（白标化未改变行为）

| 验证 | 结果 |
|---|---|
| `tools/skill-authority/tests/selftest.py` | 10/10 PASS：C1~C4/C6 类别齐全、C6 首次 UNVERIFIED→二次 PASS、C4 命中、`--as-of` 触发 STALE、未指定技能包退出码 2 |
| 真实技能包 `--skills <clone>`（离线） | 51 项：FAIL 9 / STALE 4 / DRIFT 0 / UNVERIFIED 0 / PASS 38 |
| 真实技能包 `--check-anchors` | **58 项：FAIL 9 / STALE 4 / PASS 45**，与白标化前本地校验器**逐项一致** |
| `verify/run.sh` | 未执行（本 PR 未改其任何输入），由 CI 在 PR 上复跑 26/26 |
| 覆盖度 | citations 24/24、claims 8/8、anchors 7/7、coa 60/59、drift 25 |

已知 9 FAIL（6 处科目名错位 + `5403` 旧名 + C3-SUM + C3-ENT）与 4 STALE 属既有发现，**不是本次回归**，由月度自动化持续盯着。

## 6. 长期运行与后续路径

- 自动化 `2e87df54-0ab7-4eaa-aa73-2a7c5a311601`，`FREQ=MONTHLY;BYMONTHDAY=1,15;BYHOUR=9;BYMINUTE=0`；制度见 `tools/skill-authority/LONG_RUN_POLICY.md`，台账 `MONTHLY_LOG.md`。
- 白标化落仓后，维护者需把该自动化的 `cwds` 改到本仓 `tools/skill-authority/`、命令改为 `python3 verify.py --skills <dir> --check-anchors`（本 PR 不改仓外自动化配置）。
- **P0**：25 个 SKILL.md 装入 `rag.query` 语料（版本 pin）；把 `journal-entry` / `balance-sheet` 规则翻译为 `zi_reconcile.py` 检查项。
- **P1**：`month-end-close` 做结账锁定校验，补 G2 的「无 `status=2` 结账期」INSUFFICIENT 缺口；audit skills 做 R2 复核清单。
- **P2**：G2 收敛 + D3 拍板后再评估 MCP 化与 CI 门禁接入。

## 7. 分工

沿用 PR #5 固化口径：`szpeter2026` 开发与改 CI → `zervi-genz` 交叉审批与合并。本 PR 仅新增 `tools/`、`docs/`、`THIRD_PARTY_NOTICES.md` 与 `.gitignore` 一行，不触碰契约。
