# 反向全量校验：从年度三张表 + 审计报告穿透到底层账务

方向与传统记账相反：**以审计后三张表为终局真源，逐层向下反推校验**，而不是从凭证向上汇总。它是 Issue #1 决议 D3「先 cw 真实只读双读对照，再定内核归属」的验收工具，也是 G2 门槛的自动化检查器。

## 分层模型与数据边界

| 层 | 校验内容 | 必需输入 | 仅给「三张表 + 审计报告」时 |
|---|---|---|---|
| **L1 表内勾稽** | 资产负债表平衡（期末/期初）、资产结构、各分项合计；利润表营业利润/利润总额/净利润重算；现金流量表三大活动净额、净增加额、期末现金 | 三张表 | ✅ 全量可检 |
| **L2 三表间勾稽** | 未分配利润变动 = 净利润 - 提取盈余公积 - 分配；货币资金 - 受限资金 = 现金流量表期末现金等价物 | 三张表（+受限资金附注） | ✅ 可检；缺受限资金附注时差异记为 WARN 而非误判 FAIL |
| **L3 报表 ↔ 科目余额表** | 科目余额滚动（期初 + 借 - 贷 = 期末）、试算平衡、科目余额合计 ↔ 资产负债表总计 | `trial_balance` | ⚠️ 需补充科目余额表 |
| **L4 总账/明细账 ↔ 凭证** | 每张凭证借贷平衡、凭证号连续、按科目汇总发生额 ↔ 科目余额表 | `vouchers` | ⚠️ 需补充凭证导出 |
| **L6 审计报告 ↔ 报表** | 审计调整分录借贷平衡、调整后项目 ↔ 报表金额、主体/期间一致、非标意见提示 | `audit_report` | ✅ 可检（需把 PDF/Word 中的调整分录结构化） |

> **结论**：仅凭年度三张表 + 审计报告，可完成 **L1 + L2 + L6（报表层全量勾稽与审计口径核对）**；要达成「全量反向穿透」至每笔凭证，还需补齐科目余额表与凭证导出。引擎对缺失数据显式标注 `WARN`，不把「没数据」伪装成「通过」。

## 精度与判定口径

- 全部金额用 `Decimal` 量化到 **0.01 元（分）**，杜绝浮点漂移；逗号千分位自动兼容。
- 每条检查输出 `id / layer / title / status / expected / actual / diff / note`。约定 `expected` = 重算基准，`actual` = 报表列示值，`diff = actual - expected`。
- 状态：`PASS` / `FAIL` / `INSUFFICIENT` / `WARN`。总判定 `verdict`：任一 `FAIL` → `FAIL`；否则有 `INSUFFICIENT` → `INCOMPLETE`；否则 `PASS`。`WARN` 不阻断但显式列出证据缺口。

## 快速开始

```bash
# 1. 生成自洽输入模板（含真实勾稽关系，可直接改数）
python3 python/reconcile.py --sample --sample-out input.json

# 2. 执行校验，输出结构化报告
python3 python/reconcile.py --input input.json --out report.json

# 3. CI 模式：0=PASS, 1=FAIL, 2=INCOMPLETE
python3 python/reconcile.py --input input.json --check
```

## 输入格式

```json
{
  "entity": "某某有限公司",
  "period": "2025",
  "statements": {
    "balance_sheet": {
      "货币资金": {"closing": "1200000.00", "opening": "800000.00"},
      "资产总计": {"closing": "4500000.00", "opening": "3600000.00"}
    },
    "income_statement": {
      "营业收入": {"current": "5000000.00"},
      "净利润": {"current": "645000.00"}
    },
    "cash_flow": {
      "期末现金及现金等价物余额": {"current": "1200000.00"}
    }
  },
  "audit_report": {
    "entity": "某某有限公司",
    "period": "2025",
    "opinion": "标准无保留意见",
    "adjustments": [
      {"description": "审计调整说明", "debit": {"1001": "1000.00"}, "credit": {"2202": "1000.00"},
       "affected_items": {"货币资金": "1201000.00"}}
    ]
  },
  "trial_balance": [
    {"code": "1001", "direction": "借", "opening": "800000.00",
     "debit": "400000.00", "credit": "0.00", "closing": "1200000.00"}
  ],
  "vouchers": [
    {"no": 1, "lines": [
      {"code": "1001", "debit": "400000.00", "credit": "0.00"},
      {"code": "9998", "debit": "0.00", "credit": "400000.00"}
    ]}
  ]
}
```

- `balance_sheet` 用 `closing` / `opening`；`income_statement` 与 `cash_flow` 用 `current`（利润表利润分配项可用 `closing`）。也支持直接填数字。
- 报表项目支持常见别名自动归一（如「股本」/「实收资本」、「负债和所有者权益总计」/「负债和股东权益总计」）。
- `affected_items` 表示审计调整后的报表项目金额，用于与报表列示数直接核对。
- 企业提供的 Excel / PDF / Word 报表与审计报告，先解析为上述 JSON 再运行引擎。

## 与 M0 治理机制的关系

本模块当前是**独立确定性校验引擎**，未改动 `contracts/tool-catalog.json` 与 digest，因此 M0 的 26/26 e2e 与跨语言 HMAC 契约不受影响。后续按 D2 决议，可将其封装为 R0 只读 MCP 工具（如 `statement.reconcile`）纳入契约真源与网关白名单，由 Agent 调用、但判定结果完全确定性，符合「确定性不变量不交给 Agent」铁律。
