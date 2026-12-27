# skill-authority：技能包 ↔ 权威发布 持续校验器

`zervi-intelligence` 仓内**自有辅助工具**（Apache-2.0，stdlib-only）。用于把「会计准则/税率持续修订」变成可复跑的机器校验：事实源与校验逻辑解耦，准则变了只改事实源重跑，不改代码。

**定位**：不属于 `contracts/` 跨语言契约边界，不新增 MCP 工具，不接 `verify/run.sh` 与 CI 门禁；26/26 机制验证保持原样。详见 `docs/SKILL_AUTHORITY_INTEGRATION.md`。

## 白标化口径

| 项 | 处理 |
|---|---|
| 技能包目录 | 不写死任何第三方路径；由 `--skills` / `ZI_SKILLS_DIR` / `skillPackage.path` 三选一提供，皆空则报错退出（退出码 2） |
| 账套实例 | 科目表以仓内 `subject-authority.json` 快照为本地权威，不连接任何数据库实例 |
| 运行时产物 | 报告/缓存输出到 `run/skill-authority/`（已 gitignore）；`skill-digest.json` 是入仓事实源 |
| 品牌 | User-Agent / 权威 id / 变量名统一为 `zi-` 中性口径；**第三方授权与数据出处保留在 `THIRD_PARTY_NOTICES.md`** |

## 目录

| 文件 | 作用 |
|---|---|
| `verify.py` | 校验器，六类检查 C1~C6，退出码 0/1/2 |
| `authority_manifest.json` | 权威锚点注册表：官方 URL / 文号 / 生效失效日 / 8 条 claimChecks / 权威优先级 / 集成边界 |
| `subject-authority.json` | 本地账套权威快照（小企业准则，66 个一级科目 / 167 行） |
| `skill-digest.json` | 25 个 SKILL.md 的 SHA-256 前缀基线，用于漂移检测 |
| `LONG_RUN_POLICY.md` / `MONTHLY_LOG.md` | 长期运行制度 / append-only 月度台账 |
| `tests/selftest.py` | stdlib-only 自测，用最小合成技能包验证白标化改造未破坏逻辑 |

## 命令

```bash
# 技能包目录由调用方提供（三选一）
python3 tools/skill-authority/verify.py --skills /path/to/skills-package
ZI_SKILLS_DIR=/path/to/skills-package python3 tools/skill-authority/verify.py
# 或在 authority_manifest.json 的 skillPackage.path 填入路径

python3 tools/skill-authority/verify.py --skills <dir> --check-anchors   # 加做官方 URL 可达性
python3 tools/skill-authority/verify.py --skills <dir> --as-of 2028-01-01
python3 tools/skill-authority/verify.py --skills <dir> --strict          # STALE/DRIFT/UNVERIFIED 也计失败
python3 tools/skill-authority/tests/selftest.py                          # 无需外部技能包
```

产物：`run/skill-authority/skill-authority-report.json` 与 `SKILL_AUTHORITY_REPORT.md`；`anchor-cache.json` 仅在 `--check-anchors` 时生成。

## 六类检查

| 类别 | 内容 |
|---|---|
| C1 `citation_integrity` | 财会文号 / 财税公告 / CAS 编号 / 法律名称 vs 注册表 |
| C2 `temporal_validity` | 时间声明 + 锚点自身有效期，90 天预警窗口 |
| C3 `content_vs_local_authority` | 技能包科目表（小企业版 + 企业版）vs 本地权威快照 |
| C4 `claim_vs_official` | 内容级 claim 比对；`C4-Gxx` 拦「改一处漏一处」 |
| C5 `anchor_reachability` | 官方 URL 可达性（urllib 证书失败降级 curl），可达 ≠ 内容已核实 |
| C6 `drift_detection` | 技能包文件 SHA 基线对比 |

状态 `PASS/FAIL/STALE/UNVERIFIED/DRIFT`，**未核实绝不伪装成 PASS**。

## 事实源刷新（准则修订）

1. 新规发布 → `authority_manifest.json` 的 `anchors` 增改条目，关键数字写入 `claimChecks.expected`；**同一 claim 多处引用时所有 `expected` 必须一致**。
2. 科目表修订 → 用只读账号重新导出 `subject-authority.json`（保持 `id`/`standard`/`level1` 结构），或先改快照再回头核对账套。
3. 重跑 `--check-anchors`，按 `FAIL/STALE/DRIFT/UNVERIFIED` 清单 review 对应 SKILL.md；改完再跑。
4. 技能包被上游改动时 C6 报出具体文件，触发完整重校验；基线更新应随 PR 提交。

时间维度由 `--as-of` 与锚点 `effectiveUntil` 驱动：到 2028 年重跑会自动报「权威锚点已过有效期，注册表需更新」，无需改代码。

## 边界

- 锚点注册 + 半自动校验框架，**不是官方法规全文知识库**；`VERIFIED_STRUCTURAL` 仅表示文号/编号与官方目录一致，未逐条核原文。
- 权威优先级 `official_release > local_ledger > skill_package`；技能包不能当生产唯一事实源。
- 接入 CI 门禁的前置条件：G2 收敛 + D3 拍板；当前 G2 仍 FAIL、ADR-0002 暂不写。
