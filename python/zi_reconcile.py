"""Reverse full-scope reconciliation from audited annual financial statements.

Direction: audited statements (terminal truth) -> cross-statement identities ->
statement line items -> trial balance -> ledger -> vouchers -> audit adjustments.

Pure standard library. All amounts use Decimal quantized to 0.01 (cent) so that
floating point drift never becomes an accounting difference.
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
SCHEMA_VERSION = "0.1.0"

# Canonical item aliases (CAS / small-business accounting common variants).
ALIASES: dict[str, tuple[str, ...]] = {
    "cash": ("货币资金", "现金及现金等价物", "现金"),
    "total_assets": ("资产总计", "资产合计"),
    "total_liabilities": ("负债合计",),
    "total_equity": ("所有者权益合计", "股东权益合计", "所有者权益（或股东权益）合计"),
    "total_liabilities_and_equity": (
        "负债和所有者权益总计", "负债和所有者权益（或股东权益）总计",
        "负债及所有者权益总计", "负债和股东权益总计",
    ),
    "current_assets": ("流动资产合计",),
    "noncurrent_assets": ("非流动资产合计",),
    "current_liabilities": ("流动负债合计",),
    "noncurrent_liabilities": ("非流动负债合计",),
    "retained_earnings": ("未分配利润",),
    "revenue": ("营业收入",),
    "operating_cost": ("营业成本",),
    "taxes_and_surcharges": ("税金及附加", "营业税金及附加"),
    "selling_expenses": ("销售费用",),
    "admin_expenses": ("管理费用",),
    "rd_expenses": ("研发费用",),
    "finance_expenses": ("财务费用",),
    "other_income": ("其他收益",),
    "investment_income": ("投资收益", "投资收益（损失以“-”号填列）"),
    "fair_value_gain": ("公允价值变动收益", "公允价值变动损益"),
    "credit_impairment": ("信用减值损失",),
    "asset_impairment": ("资产减值损失",),
    "asset_disposal_gain": ("资产处置收益",),
    "operating_profit": ("营业利润",),
    "nonoperating_income": ("营业外收入",),
    "nonoperating_expense": ("营业外支出",),
    "profit_before_tax": ("利润总额",),
    "income_tax": ("所得税费用",),
    "net_profit": ("净利润",),
    "cfo": ("经营活动产生的现金流量净额",),
    "cfi": ("投资活动产生的现金流量净额",),
    "cff": ("筹资活动产生的现金流量净额",),
    "fx_effect": ("汇率变动对现金及现金等价物的影响",),
    "net_cash_change": ("现金及现金等价物净增加额",),
    "cash_beginning": ("期初现金及现金等价物余额",),
    "cash_ending": ("期末现金及现金等价物余额",),
}

CURRENT_ASSET_ITEMS = (
    "货币资金", "交易性金融资产", "衍生金融资产", "应收票据", "应收账款",
    "应收款项融资", "预付款项", "其他应收款", "存货", "合同资产",
    "持有待售资产", "一年内到期的非流动资产", "其他流动资产",
)
NONCURRENT_ASSET_ITEMS = (
    "债权投资", "其他债权投资", "长期应收款", "长期股权投资", "其他权益工具投资",
    "其他非流动金融资产", "投资性房地产", "固定资产", "在建工程", "生产性生物资产",
    "油气资产", "使用权资产", "无形资产", "开发支出", "商誉", "长期待摊费用",
    "递延所得税资产", "其他非流动资产",
)
CURRENT_LIABILITY_ITEMS = (
    "短期借款", "交易性金融负债", "应付票据", "应付账款", "预收款项", "合同负债",
    "应付职工薪酬", "应交税费", "其他应付款", "持有待售负债",
    "一年内到期的非流动负债", "其他流动负债",
)
NONCURRENT_LIABILITY_ITEMS = (
    "长期借款", "应付债券", "租赁负债", "长期应付款", "预计负债",
    "递延收益", "递延所得税负债", "其他非流动负债",
)
EQUITY_ITEMS = (
    "实收资本", "股本", "资本公积", "其他综合收益", "专项储备",
    "盈余公积", "未分配利润",
)


def dec(value: object) -> Decimal | None:
    """Parse an amount to Decimal with cent precision; None for missing/blank."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not a monetary amount")
    try:
        text = str(value).strip().replace(",", "").replace("，", "")
        return Decimal(text).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid monetary amount: {value!r}") from exc


def get_item(section: dict, canonical: str, column: str = "closing") -> Decimal | None:
    """Fetch a canonical report item, tolerating column wrappers and aliases."""
    if not isinstance(section, dict):
        return None
    keys = (canonical,) + ALIASES.get(canonical, ())
    for key in keys:
        if key not in section:
            continue
        raw = section[key]
        if isinstance(raw, dict):
            col = raw.get(column)
            if col is None and column in ("closing", "current"):
                col = raw.get("amount") or raw.get("value")
            return dec(col)
        return dec(raw)
    return None


def sum_items(section: dict, items: tuple[str, ...], column: str) -> tuple[Decimal, bool]:
    """Sum present detail items; second value indicates whether all were present."""
    total = ZERO
    complete = True
    found = False
    for name in items:
        val = get_item(section, name, column)
        if val is None:
            # Alias-keyed detail line (e.g. 股本 instead of 实收资本) may still exist.
            complete = False
            continue
        total += val
        found = True
    return total, (found and complete)


def _check(
    checks: list[dict],
    cid: str,
    layer: str,
    title: str,
    expected: Decimal | None,
    actual: Decimal | None,
    *,
    note: str = "",
) -> None:
    if expected is None or actual is None:
        checks.append({
            "id": cid, "layer": layer, "title": title, "status": "INSUFFICIENT",
            "expected": None, "actual": None, "diff": None, "note": "缺少必要数据",
        })
        return
    diff = (actual - expected).quantize(CENT)
    checks.append({
        "id": cid, "layer": layer, "title": title,
        "status": "PASS" if diff == ZERO else "FAIL",
        "expected": f"{expected:.2f}", "actual": f"{actual:.2f}",
        "diff": f"{diff:.2f}", "note": note,
    })


def _warn(checks: list[dict], cid: str, layer: str, title: str, note: str) -> None:
    checks.append({
        "id": cid, "layer": layer, "title": title, "status": "WARN",
        "expected": None, "actual": None, "diff": None, "note": note,
    })


def _l1_statements(stmts: dict, checks: list[dict]) -> None:
    layer = "L1_STATEMENT_INTERNAL"
    bs = stmts.get("balance_sheet", {})
    is_ = stmts.get("income_statement", {})
    cf = stmts.get("cash_flow", {})

    for col, label in (("closing", "期末"), ("opening", "期初")):
        assets = get_item(bs, "total_assets", col)
        liab = get_item(bs, "total_liabilities", col)
        equity = get_item(bs, "total_equity", col)
        l_and_e = get_item(bs, "total_liabilities_and_equity", col)
        _check(checks, f"L1.BS.BALANCE.{col}", layer,
               f"资产负债表平衡（{label}）：资产总计 = 负债合计 + 所有者权益合计",
               (liab + equity) if liab is not None and equity is not None else None, assets)
        if assets is not None and l_and_e is not None:
            _check(checks, f"L1.BS.TOTAL.{col}", layer,
                   f"资产负债表总计一致（{label}）：资产总计 = 负债和所有者权益总计",
                   assets, l_and_e)

        for key, items in (
            ("current_assets", CURRENT_ASSET_ITEMS),
            ("noncurrent_assets", NONCURRENT_ASSET_ITEMS),
            ("current_liabilities", CURRENT_LIABILITY_ITEMS),
            ("noncurrent_liabilities", NONCURRENT_LIABILITY_ITEMS),
            ("total_equity", EQUITY_ITEMS),
        ):
            total = get_item(bs, key, col)
            detail, complete = sum_items(bs, items, col)
            found_count = sum(1 for name in items if get_item(bs, name, col) is not None)
            if total is not None and complete:
                _check(checks, f"L1.BS.{key}.{col}", layer,
                       f"资产负债表分项合计（{label}）：{key}", detail, total)
            elif total is not None and found_count >= 2:
                if detail > total:
                    _check(checks, f"L1.BS.{key}.{col}.DETAIL_EXCEEDS_TOTAL", layer,
                           f"资产负债表分项（{label}）：{key} 已提供明细之和不得超过合计",
                           total, detail)
                _warn(checks, f"L1.BS.{key}.{col}.PARTIAL", layer,
                      f"资产负债表分项合计（{label}）：{key}",
                      f"仅找到 {found_count}/{len(items)} 个明细项，未做分项重算")

        # 资产总计 = 流动资产合计 + 非流动资产合计
        ca, nca = get_item(bs, "current_assets", col), get_item(bs, "noncurrent_assets", col)
        if assets is not None and ca is not None and nca is not None:
            _check(checks, f"L1.BS.ASSET_SPLIT.{col}", layer,
                   f"资产结构（{label}）：资产总计 = 流动资产 + 非流动资产",
                   ca + nca, assets)

    # 利润表重算
    rev = get_item(is_, "revenue", "current")
    cost = get_item(is_, "operating_cost", "current")
    tax_s = get_item(is_, "taxes_and_surcharges", "current")
    sell = get_item(is_, "selling_expenses", "current")
    admin = get_item(is_, "admin_expenses", "current")
    rd = get_item(is_, "rd_expenses", "current")
    fin = get_item(is_, "finance_expenses", "current")
    op_profit = get_item(is_, "operating_profit", "current")
    if all(v is not None for v in (rev, cost, tax_s, sell, admin, fin, op_profit)):
        other_terms = ZERO
        for alias in ("other_income", "investment_income", "fair_value_gain",
                      "asset_disposal_gain"):
            other_terms += get_item(is_, alias, "current") or ZERO
        for alias in ("credit_impairment", "asset_impairment"):
            other_terms -= get_item(is_, alias, "current") or ZERO
        expected_op = rev - cost - tax_s - sell - admin - (rd or ZERO) - fin + other_terms
        _check(checks, "L1.IS.OPERATING_PROFIT", layer,
               "利润表：营业利润重算", expected_op, op_profit)

    pbt = get_item(is_, "profit_before_tax", "current")
    no_inc = get_item(is_, "nonoperating_income", "current")
    no_exp = get_item(is_, "nonoperating_expense", "current")
    if all(v is not None for v in (op_profit, pbt, no_inc, no_exp)):
        _check(checks, "L1.IS.PROFIT_BEFORE_TAX", layer,
               "利润表：利润总额 = 营业利润 + 营业外收入 - 营业外支出",
               op_profit + no_inc - no_exp, pbt)

    net = get_item(is_, "net_profit", "current")
    tax = get_item(is_, "income_tax", "current")
    if net is not None and pbt is not None and tax is not None:
        _check(checks, "L1.IS.NET_PROFIT", layer,
               "利润表：净利润 = 利润总额 - 所得税费用", pbt - tax, net)

    # 现金流量表重算
    cfo, cfi, cff = (get_item(cf, k, "current") for k in ("cfo", "cfi", "cff"))
    fx = get_item(cf, "fx_effect", "current") or ZERO
    net_change = get_item(cf, "net_cash_change", "current")
    if all(v is not None for v in (cfo, cfi, cff, net_change)):
        _check(checks, "L1.CF.NET_CHANGE", layer,
               "现金流量表：净增加额 = 经营 + 投资 + 筹资 + 汇率影响",
               cfo + cfi + cff + fx, net_change)
    cbeg, cend = get_item(cf, "cash_beginning", "current"), get_item(cf, "cash_ending", "current")
    if all(v is not None for v in (cbeg, cend, net_change)):
        _check(checks, "L1.CF.ENDING", layer,
               "现金流量表：期末现金 = 期初现金 + 净增加额", cbeg + net_change, cend)

    for group, in_key, out_key, net_key in (
        ("经营活动", "经营活动现金流入小计", "经营活动现金流出小计", "cfo"),
        ("投资活动", "投资活动现金流入小计", "投资活动现金流出小计", "cfi"),
        ("筹资活动", "筹资活动现金流入小计", "筹资活动现金流出小计", "cff"),
    ):
        inflow = get_item(cf, in_key, "current")
        outflow = get_item(cf, out_key, "current")
        net = get_item(cf, net_key, "current")
        if inflow is not None and outflow is not None and net is not None:
            _check(checks, f"L1.CF.{net_key}", layer,
                   f"现金流量表：{group}净额 = 流入小计 - 流出小计",
                   inflow - outflow, net)


def _l2_cross_statements(stmts: dict, checks: list[dict]) -> None:
    layer = "L2_CROSS_STATEMENT"
    bs, is_, cf = (stmts.get(k, {}) for k in ("balance_sheet", "income_statement", "cash_flow"))
    re_close, re_open = (get_item(bs, "retained_earnings", c) for c in ("closing", "opening"))
    net = get_item(is_, "net_profit", "current")
    if all(v is not None for v in (re_close, re_open, net)):
        adjustments = ZERO
        for alias in ("提取盈余公积", "对所有者（或股东）的分配", "利润分配"):
            val = get_item(bs, alias, "closing")
            if val is None:
                val = get_item(is_, alias, "closing")
            if val is None:
                val = get_item(is_, alias, "current")
            if val is not None:
                adjustments -= val
        _check(checks, "L2.IS_BS.RETAINED_EARNINGS", layer,
               "三表勾稽：期末未分配利润 - 期初 = 净利润 - 提取盈余公积 - 分配股利",
               net + adjustments, re_close - re_open,
               note="若存在其他权益内部结转，需补充利润分配明细")

    cash_bs = get_item(bs, "cash", "closing")
    cash_cf = get_item(cf, "cash_ending", "current")
    if cash_bs is not None and cash_cf is not None:
        restricted = get_item(bs, "受限货币资金", "closing")
        if restricted is not None and restricted != ZERO:
            _check(checks, "L2.CF_BS.CASH", layer,
                   "三表勾稽：资产负债表货币资金 - 受限资金 = 现金流量表期末现金等价物",
                   cash_cf, cash_bs - restricted)
        else:
            diff = (cash_bs - cash_cf).quantize(CENT)
            if diff == ZERO:
                _check(checks, "L2.CF_BS.CASH", layer,
                       "三表勾稽：资产负债表货币资金 = 现金流量表期末现金等价物",
                       cash_cf, cash_bs)
            else:
                _warn(checks, "L2.CF_BS.CASH.UNRECONCILED", layer,
                      "货币资金与现金等价物存在差异",
                      f"差异 {diff:.2f} 元；请提供受限资金/非现金等价物明细以完成精确核对")


def _l3_trial_balance(data: dict, checks: list[dict]) -> None:
    layer = "L3_REPORT_TO_TB"
    tb = data.get("trial_balance")
    if not tb:
        _warn(checks, "L3.TB.MISSING", layer, "报表 ↔ 科目余额表穿透",
              "未提供 trial_balance：仅能完成报表层勾稽，无法穿透至科目余额")
        return
    total_dr_close = total_cr_close = ZERO
    total_dr_open = total_cr_open = ZERO
    for idx, row in enumerate(tb):
        code = row.get("code", f"#{idx}")
        direction = row.get("direction", "借")
        opening = dec(row.get("opening")) or ZERO
        dr = dec(row.get("debit")) or ZERO
        cr = dec(row.get("credit")) or ZERO
        expected = opening + dr - cr if direction == "借" else opening + cr - dr
        closing = dec(row.get("closing"))
        if closing is not None:
            _check(checks, f"L3.TB.{code}.ROLLFORWARD", layer,
                   f"科目 {code} 期末余额滚动", expected, closing)
        if direction == "借":
            total_dr_open += opening
            total_dr_close += expected
        else:
            total_cr_open += opening
            total_cr_close += expected
    _check(checks, "L3.TB.TRIAL_BALANCE.OPENING", layer,
           "科目余额表试算平衡（期初）", total_dr_open, total_cr_open)
    _check(checks, "L3.TB.TRIAL_BALANCE.CLOSING", layer,
           "科目余额表试算平衡（期末）", total_dr_close, total_cr_close)
    _check(checks, "L3.TB.LEDGER_TO_BS", layer,
           "科目余额表 → 资产负债表总计",
           total_dr_close,
           get_item(data.get("statements", {}).get("balance_sheet", {}), "total_assets", "closing"))
    _check(checks, "L3.TB.LEDGER_TO_L_E", layer,
           "科目余额表 → 负债和所有者权益总计",
           total_cr_close,
           get_item(data.get("statements", {}).get("balance_sheet", {}),
                    "total_liabilities_and_equity", "closing"))


def _l4_vouchers(data: dict, checks: list[dict]) -> None:
    layer = "L4_LEDGER_TO_VOUCHER"
    vouchers = data.get("vouchers")
    if not vouchers:
        _warn(checks, "L4.VOUCHERS.MISSING", layer, "明细账 ↔ 凭证穿透",
              "未提供 vouchers：无法逐笔核对借贷平衡、凭证号连续与发生额")
        return
    by_code: dict[str, tuple[Decimal, Decimal]] = {}
    numbers: list[int] = []
    for idx, v in enumerate(vouchers):
        vid = str(v.get("no", f"#{idx}"))
        lines = v.get("lines", [])
        dr = sum((dec(x.get("debit")) or ZERO for x in lines), ZERO)
        cr = sum((dec(x.get("credit")) or ZERO for x in lines), ZERO)
        _check(checks, f"L4.VOUCHER.{vid}.BALANCE", layer,
               f"凭证 {vid} 借贷平衡", dr, cr)
        for x in lines:
            code = str(x.get("code", ""))
            if code:
                d, c = by_code.get(code, (ZERO, ZERO))
                by_code[code] = (d + (dec(x.get("debit")) or ZERO),
                                 c + (dec(x.get("credit")) or ZERO))
        if str(v.get("no", "")).isdigit():
            numbers.append(int(v["no"]))
    if len(numbers) > 1:
        expected_seq = list(range(min(numbers), max(numbers) + 1))
        gaps = sorted(set(expected_seq) - set(numbers))
        checks.append({
            "id": "L4.VOUCHER.SEQUENCE", "layer": layer, "title": "凭证号连续性",
            "status": "PASS" if not gaps else "FAIL",
            "expected": f"{min(numbers)}..{max(numbers)} 无缺号",
            "actual": f"缺号 {gaps[:20]}" if gaps else "连续",
            "diff": str(len(gaps)), "note": "",
        })
    tb = data.get("trial_balance") or []
    if tb:
        for row in tb:
            code = str(row.get("code", ""))
            if code in by_code:
                d, c = by_code[code]
                _check(checks, f"L4.TB.{code}.ACTIVITY", layer,
                       f"科目 {code} 本期借方发生额 = 凭证汇总",
                       d, dec(row.get("debit")))
                _check(checks, f"L4.TB.{code}.ACTIVITY.CR", layer,
                       f"科目 {code} 本期贷方发生额 = 凭证汇总",
                       c, dec(row.get("credit")))


def _l6_audit(data: dict, checks: list[dict]) -> None:
    layer = "L6_AUDIT_LINKAGE"
    audit = data.get("audit_report")
    if not audit:
        _warn(checks, "L6.AUDIT.MISSING", layer, "审计报告 ↔ 报表一致性",
              "未提供 audit_report：无法核对审计调整与意见类型")
        return
    meta = data.get("entity"), data.get("period")
    if audit.get("entity") and audit["entity"] != meta[0]:
        _warn(checks, "L6.AUDIT.ENTITY", layer, "审计主体一致性",
              f"报表主体 {meta[0]} vs 审计报告主体 {audit['entity']}")
    if audit.get("period") and str(audit["period"]) != str(meta[1]):
        _warn(checks, "L6.AUDIT.PERIOD", layer, "审计期间一致性",
              f"报表期间 {meta[1]} vs 审计期间 {audit['period']}")
    opinion = str(audit.get("opinion", ""))
    if opinion and "无保留意见" not in opinion:
        _warn(checks, "L6.AUDIT.OPINION", layer, "非标准无保留意见需专项关注",
              f"审计意见：{opinion}")
    adjustments = audit.get("adjustments", [])
    if not adjustments:
        _warn(checks, "L6.AUDIT.ADJUSTMENTS.NONE", layer, "审计调整分录穿透",
              "未列示审计调整分录；若确无调整请显式提供 adjustments: []")
        return
    for idx, adj in enumerate(adjustments):
        dr = sum((dec(x) or ZERO for x in adj.get("debit", {}).values()), ZERO)
        cr = sum((dec(x) or ZERO for x in adj.get("credit", {}).values()), ZERO)
        _check(checks, f"L6.AUDIT.ADJ.{idx + 1}.BALANCE", layer,
               f"审计调整分录 #{idx + 1} 借贷平衡", dr, cr,
               note=str(adj.get("description", "")))
        for item, amount in (adj.get("affected_items") or {}).items():
            reported = get_item(data.get("statements", {}).get("balance_sheet", {}), item) or \
                get_item(data.get("statements", {}).get("income_statement", {}), item)
            if reported is not None:
                expected = dec(amount)
                _check(checks, f"L6.AUDIT.ADJ.{idx + 1}.{item}", layer,
                       f"审计调整#{idx + 1} 后报表项目 {item} 金额一致", expected, reported)


def validate(data: dict) -> dict:
    """Run layered reverse reconciliation and return a structured verdict."""
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")
    statements = data.get("statements")
    if not isinstance(statements, dict) or not any(
        isinstance(statements.get(k), dict)
        for k in ("balance_sheet", "income_statement", "cash_flow")
    ):
        raise ValueError("statements must include at least one of balance_sheet / income_statement / cash_flow")

    checks: list[dict] = []
    _l1_statements(statements, checks)
    _l2_cross_statements(statements, checks)
    _l3_trial_balance(data, checks)
    _l4_vouchers(data, checks)
    _l6_audit(data, checks)

    counts = {s: sum(1 for c in checks if c["status"] == s)
              for s in ("PASS", "FAIL", "INSUFFICIENT", "WARN")}
    decisive = counts["PASS"] + counts["FAIL"]
    coverage = round(counts["PASS"] / decisive, 4) if decisive else 0.0
    verdict = "FAIL" if counts["FAIL"] else ("INCOMPLETE" if counts["INSUFFICIENT"] else "PASS")
    return {
        "schemaVersion": SCHEMA_VERSION,
        "entity": data.get("entity"),
        "period": data.get("period"),
        "checks": checks,
        "summary": {**counts, "total": len(checks), "decisive": decisive,
                    "coverage": coverage, "verdict": verdict},
        "requiredForFullScope": [
            "statements.balance_sheet", "statements.income_statement", "statements.cash_flow",
            "audit_report.adjustments", "trial_balance", "vouchers",
        ],
    }


def sample_data() -> dict:
    """A self-consistent annual dataset for self-test and onboarding."""
    return {
        "entity": "示例制造有限公司", "period": "2025",
        "statements": {
            "balance_sheet": {
                "货币资金": {"closing": "1200000.00", "opening": "800000.00"},
                "应收账款": {"closing": "900000.00", "opening": "700000.00"},
                "存货": {"closing": "600000.00", "opening": "500000.00"},
                "流动资产合计": {"closing": "2700000.00", "opening": "2000000.00"},
                "固定资产": {"closing": "1800000.00", "opening": "1600000.00"},
                "非流动资产合计": {"closing": "1800000.00", "opening": "1600000.00"},
                "资产总计": {"closing": "4500000.00", "opening": "3600000.00"},
                "应付账款": {"closing": "855000.00", "opening": "600000.00"},
                "流动负债合计": {"closing": "855000.00", "opening": "600000.00"},
                "长期借款": {"closing": "500000.00", "opening": "500000.00"},
                "非流动负债合计": {"closing": "500000.00", "opening": "500000.00"},
                "负债合计": {"closing": "1355000.00", "opening": "1100000.00"},
                "实收资本": {"closing": "1000000.00", "opening": "1000000.00"},
                "盈余公积": {"closing": "230000.00", "opening": "150000.00"},
                "未分配利润": {"closing": "1915000.00", "opening": "1350000.00"},
                "所有者权益合计": {"closing": "3145000.00", "opening": "2500000.00"},
                "负债和所有者权益总计": {"closing": "4500000.00", "opening": "3600000.00"},
                "受限货币资金": {"closing": "0.00"},
            },
            "income_statement": {
                "营业收入": {"current": "5000000.00"},
                "营业成本": {"current": "3200000.00"},
                "税金及附加": {"current": "50000.00"},
                "销售费用": {"current": "300000.00"},
                "管理费用": {"current": "400000.00"},
                "研发费用": {"current": "150000.00"},
                "财务费用": {"current": "50000.00"},
                "营业利润": {"current": "850000.00"},
                "营业外收入": {"current": "20000.00"},
                "营业外支出": {"current": "10000.00"},
                "利润总额": {"current": "860000.00"},
                "所得税费用": {"current": "215000.00"},
                "净利润": {"current": "645000.00"},
                "提取盈余公积": {"closing": "80000.00"},
            },
            "cash_flow": {
                "经营活动现金流入小计": {"current": "5400000.00"},
                "经营活动现金流出小计": {"current": "4900000.00"},
                "经营活动产生的现金流量净额": {"current": "500000.00"},
                "投资活动产生的现金流量净额": {"current": "-200000.00"},
                "筹资活动产生的现金流量净额": {"current": "100000.00"},
                "汇率变动对现金及现金等价物的影响": {"current": "0.00"},
                "现金及现金等价物净增加额": {"current": "400000.00"},
                "期初现金及现金等价物余额": {"current": "800000.00"},
                "期末现金及现金等价物余额": {"current": "1200000.00"},
            },
        },
        "audit_report": {
            "entity": "示例制造有限公司", "period": "2025",
            "opinion": "标准无保留意见",
            "adjustments": [],
        },
    }


if __name__ == "__main__":
    import sys
    raw = json.load(sys.stdin)
    print(json.dumps(validate(raw), ensure_ascii=False, indent=2))
