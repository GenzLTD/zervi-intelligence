# 长期运行制度：技能包 ↔ 权威发布 月度校验

登记日期：2026-12-27　归属：`zervi-intelligence` 仓内辅助工具

> 会计准则随经济发展持续修订，科目表错位不是「修一次就好」的 bug，而是常态。目标是**事实源与校验逻辑解耦**：准则变了只改事实源重跑，代码不动，由机器持续盯着「哪些 SKILL.md 需要 review」。

## 一、频率判定：按月可行，但单月一次不够

**结论：`FREQ=MONTHLY;BYMONTHDAY=1,15;BYHOUR=9;BYMINUTE=0`**（每月 1 日与 15 日 09:00，一条自动化表达，不拆两条）。

### 依据（取自 `authority_manifest.json` 的 7 个锚点）

| 锚点 | 生效/失效日 | 粒度 |
|---|---|---|
| `mof-2026-10` | 2026-01-01 → 2027-12-31 | 年初 / 年末 |
| `mof-2023-12` | 2023-01-01 → 2027-12-31 | 年初 / 年末 |
| `vat-law-2026` | 2026-01-01 | 年初 |
| `ck-2011-17` | 2013-01-01 | 年初 |
| `ck-2006-3` | 2007-01-01 | 年初 |
| `ck-2016-22` | 2016-12-03 | **月内任意日**（自发布之日起施行） |
| `cas-directory` | 无日期 | 目录型 |

生效/失效边界绝大多数落在 `YYYY-MM-01` / `YYYY-12-31`，与「会计期间以月为单位」一致 → **按月扫描是对齐的下限频率**。C2 的 90 天失效预警窗口按月跑约 3 次机会，够用。

### 两个必须补的不等价

1. **「生效」≠「发布」**：`公告2026年第10号` 2026-01-30 发布却追溯自 2026-01-01 施行；「自发布之日起施行」类（`ck-2016-22`）可落月内任意日。若只在每月 1 日跑，从政策发布到被检出最多滞后近 30 天。
2. **C6 漂移是事件驱动**：上游技能包被改动与政策周期无关，不该被月频绑定；上游 `pull` / 重新 clone 后应手动加跑一次。

故用 **1 日对齐生效边界 + 15 日兜住月中发布**；`--as-of` 可随时复现历史判定，月频之外临时加跑不受限制。政策密集期（12 月末→1 月初、汇算清缴前后）可扩到 `BYMONTHDAY=1,15,25`，**不要新建第二条自动化**。

## 二、自动化登记

| 项 | 值 |
|---|---|
| 名称 | `SKILL.md ↔ 权威发布 月度内容与时效性校验` |
| ID | `2e87df54-0ab7-4eaa-aa73-2a7c5a311601` |
| 规则 | `FREQ=MONTHLY;BYMONTHDAY=1,15;BYHOUR=9;BYMINUTE=0` |
| 状态 | ACTIVE｜首次执行 2027-01-01 09:00 (UTC+8) |
| 工作目录 | 原为本地实例目录，白标化后应指向 `tools/skill-authority/` 并由 `--skills` 提供技能包目录 |
| 留痕 | `MONTHLY_LOG.md`（append-only）+ `run/skill-authority/` 下每轮覆盖的报告 |

**运行依赖已核实**：`verify.py` stdlib-only，C3 读仓内 `subject-authority.json` 快照而非实时连账套；仅 `--check-anchors` 走网络（urllib 失败降级 curl）。因此**不依赖任何本地容器或服务在运行**。

> 自动化 prompt 当前仍写「工作目录已设为 cw-local/skill-verify，以下均为该目录下相对路径」。白标化落仓后应由维护者把 `cwds` 改为本仓 `tools/skill-authority/`，并把命令改为 `python3 verify.py --skills <技能包目录> --check-anchors`；本 PR 不代改自动化配置（越出仓库范围）。

## 三、每轮执行清单

1. 记录上轮 `skill-authority-report.json` 摘要与非 PASS 项 ID 作为基线；
2. 检索本月财政部 / 税务总局 / 会计司新发布或本月起施行的新规，检查 `anchors` / `claimChecks` 是否漏覆盖 —— **只核实与提议，不自动改写权威事实源**；
3. `python3 verify.py --skills <dir> --check-anchors`；
4. 与上轮做**增量对比**，新增的 `FAIL/STALE/DRIFT/UNVERIFIED` 即待人工 review 清单（已知 9 FAIL / 4 STALE 属既有发现，不算回归）；
5. append 写入 `MONTHLY_LOG.md`；
6. 若锚点过 `effectiveUntil`、官方 URL 不可达、C6 报上游变动、或检到未覆盖新规 → 明确列出事实源更新动作，走 PR review 后再 finalize。

## 四、准则修订时的动作（不改代码）

1. `authority_manifest.json` 增改 `anchors` 与 `claimChecks.expected`；**同一 claim 多处引用时所有 `expected` 必须一致**，`C4-Gxx` 会拦「改一处漏一处」；
2. 科目表修订 → 用只读账号重导 `subject-authority.json`；
3. 重跑 `--check-anchors`，按报告清单 review 对应 SKILL.md，改完再跑；
4. 事实源变更随 PR 提交（含 `skill-digest.json` 基线更新），按已固化分工 `szpeter2026` 开发 → `zervi-genz` 交叉审批。

## 五、边界

- 锚点注册 + 半自动校验框架，**不是官方法规全文知识库**；官方 URL 可达 ≠ 内容已核实。
- 权威优先级 `official_release > local_ledger > skill_package`。
- 本工具**不进** `verify/run.sh`、不改 `contracts/`、不接 CI 门禁；接入门禁须等 **G2 收敛 + D3 拍板**，当前 G2 仍 FAIL、ADR-0002 暂不写。
