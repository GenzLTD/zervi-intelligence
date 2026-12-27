# 月度校验台账（append-only）

每轮由自动化追加；已既有发现不算回归，只看**新增 / 消失**的 `FAIL` / `STALE` / `DRIFT` / `UNVERIFIED` 项。

---

## 第 0 期 · 白标化入仓基线（2026-12-27）

| 项 | 值 |
|---|---|
| asOf / 事实源版本 | `2026-12-27` / `1.0.0-zi` |
| 技能包 | `accounting-skills-package`，提交 `9ace803`（25 个 SKILL.md），目录由 `--skills` 注入 |
| 本地权威快照 | `zi-local-subject-authority`，小企业准则，66 个一级科目 / 167 行 |
| verdict / exitCode | `FAIL` / `1` |
| summary | 58 项：FAIL 9 / STALE 4 / DRIFT 0 / UNVERIFIED 0 / PASS 45 |
| 覆盖 | citations 24/24、temporal 10、coa 60/59、claims 8/8、anchors 7/7、drift 25 |

**等价性验证**：白标化前本地校验器同为 58 项、FAIL 9 / STALE 4 / PASS 45，逐项一致；`tools/skill-authority/tests/selftest.py` 10 项全 PASS。

**检出项性质（既有，非本轮新增）**：6 处科目名错位（存货类整体错位一格）、`5403` 旧科目名（财会[2016]22 号后应为「税金及附加」）、企业准则版误用风险（同名不同码 14 项）；4 处时间声明 STALE（含 `截至2026年5月`、`2025-2026` 进入 90 天预警窗口）。

**本轮事实源修正**：`mof-2023-12` 官方 URL 为税务总局法规库真实地址；`localAuthority.refreshCommand` 由不存在的 `--refresh-authority` 伪命令改为 README 所述的只读账号重导流程。官方锚点 7/7 可达（部分经 curl 降级）。

**锚点更新提议**：无。2027-01-01 首轮自动执行时重点核对本月新发布 / 本月起施行政策，并检查 `mof-2026-10` / `mof-2023-12` 的 `effectiveUntil=2027-12-31` 是否需随延续政策调整。

**机制验证（本地已通过）**：`--as-of 2028-01-01` 自动报锚点过期；只改 manifest 起征点 `10→15` 触发 `C4-01` FAIL；同政策漏改第二处被 `C4-Gxx` 拦下；改动 1 个 SKILL.md 被 C6 DRIFT 精确定位。

---
