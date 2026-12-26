# G2：cw 真实只读双读对照接入记录

> 承接 Issue #1 决议 D3「先 cw 真实只读双读对照，再定内核归属」。本文记录 `accountbook.read` 从 stub 换成真实 cw 脱敏账套只读数据后的接入口径、验收结果与门槛判定。

## 1. 接入范围

| 项 | 变更 |
|---|---|
| `accountbook.read` handler | `cw_dual_read_stub` → `cw_dual_read`（`python/server.py`） |
| 契约 | `contracts/tool-catalog.json` 的 `implementation.handler` 与 description 同步更新；digest 由 `check_contract.py` 重算 |
| 后端 | 新增 `python/zi_cw_readonly.py`，读 `fixtures/cw-readonly-snapshot.json` |
| 数据来源 | 真实 cw 本地实例账套 2（`13000000005` 会话可见），经 SELECT-only 账号 `zi_readonly` 导出；3 个会计期间 2022-12 / 2023-01 / 2023-02，30 张凭证 / 63 条分录，全部脱敏 |
| 回归 | 用例 9 改为真实账套断言（`balanced=True` 且 `voucherCount>0` 且 source 含 `cw-readonly snapshot`）；容器 `verify/run.sh` **26/26 PASS**，跨语言 digest 一致 |

**为什么用快照而不是实时 DB 调用**：M0 机制验证跑在 `rust:1.98` 容器内，无 docker CLI、也不应依赖本机服务状态。快照是真实 cw 数据的一次确定性导出，保证机制可复现；实时接口与报表口径留到 D3 拍板后的 M1。未知账套/期间返回 `balanced=false` + `reason`，不伪造通过。

## 2. 双读对照（两条独立只读通道）

通道 A = `zi_readonly`（仅 `SELECT`）直读 MySQL；通道 B = cw 自身 HTTP 只读 REST（登录会话 JSESSIONID）。脚本位于本机 `cw-local/g2/`，报告 `dual-read-report.json` / `G2_DUAL_READ_REPORT.md`。

| ID | 检查项 | 结果 |
|---|---|---|
| C1 | 逐笔借贷平衡（凭证头 ↔ 分录） | PASS，30 张凭证 0 异常 |
| C2 | 科目当期发生额（科目树汇总 ↔ HTTP 科目余额表） | FAIL，2 处（`1001` 科目 10.00 级差） |
| C3 | 结账期锁定 | INSUFFICIENT，账套 2 无 `status=2` 结账期 |
| C4 | 凭证号连续 | PASS，10 组 0 异常 |
| C5 | 报表项覆盖（HTTP 利润表 ↔ DB 公式项） | PASS，3 期均 32/32 |
| C6 | 报表金额（HTTP 利润表 ↔ DB 公式重算） | FAIL，87 可比项中 10 处差异 |
| C7 | 孤立分录（分录无对应凭证头） | FAIL，28 条 |

判定 **FAIL**（PASS 3 / FAIL 3 / INSUFFICIENT 1）。

## 3. 反向全量校验引擎实测

把账套 2 的 2023-02 期导出为 `reconcile.py` 标准输入（L3 `trial_balance` 来自 HTTP 科目余额表，L4 `vouchers` 来自 DB 分录），跑 `python3 python/reconcile.py --input ... --out ...`：

- 62 项检查：**45 PASS / 12 FAIL / 4 INSUFFICIENT / 1 WARN**，覆盖度 **78.95%**，verdict **FAIL**
- L4 逐笔穿透 39 PASS / 1 FAIL：凭证结构本身基本自洽
- L3 报表↔科目余额 6 PASS / 11 FAIL：集中在 `ROLLFORWARD` 符号与试算平衡，源于 cw 的 `balanceDirection` / `beginningDebitBalance` 约定与引擎 `opening + 借 - 贷` 口径不一致
- 报表接口不返回金额（项仅含 `itemId`），故 `statements` 显式填 `None` → 引擎标 INSUFFICIENT，**不把「没数据」伪装成 PASS**

## 4. 门槛判定与解读

**G2 门槛不通过。** 未通过项分三类，性质必须区分：

1. **数据源缺陷**：28 条孤立分录是 cw 演示账套自带历史脏数据，非通道差异；
2. **样本缺口**：无已结账期间，锁定不变量无法验收（显式 INSUFFICIENT）；
3. **口径未对齐**：C2/C6 与 L3 的差异来自外部近似重算（科目树汇总、`from_tag` + 借贷净额）未复刻 cw 报表引擎的取数规则（access_rules、期末余额/本年累计、余额方向调整）。应解读为**「cw 报表口径不可从外部确定性复算」**，而非「cw 数据必然错误」。

这正是 D3 内核归属不能提前拍板的原因。差异清零并补齐结账样本前，不得写 ADR-0002。

## 5. 本机实例持久化（附带实测）

`cw-local/docker-compose.yml` 全部使用 bind mount：`mysql/data`（205MB 实际落盘）、`redis`、`logs`、`nginx/wwwroot`、`server`。实测：

- 写入标记 → `docker restart financial_mysql8` → 读回一致；
- `docker compose up -d --force-recreate mysql` **重建容器**后，6 账套 / 39 凭证 / 117 分录全部保留；
- `init.sql` 仅在数据目录为空时执行，`down` + `up` 不会重置数据；`down -v` 对 bind mount 无效，**手动删除 `mysql/data/` 才会丢数据**；
- 重建同时让 compose 中新增的 `--sql-mode=...`（去掉 `ONLY_FULL_GROUP_BY`）真正生效，修复了利润表 500；口令已收敛到 `cw-local/.env`，不入脚本。

建议：定期 `mysqldump` 逻辑备份（Windows bind mount 的 InnoDB 文件不宜直接拷贝做备份）；`redis/` 目录当前为空，Redis 重启会丢会话但不动业务数据。
