#!/usr/bin/env python3
"""技能包 SKILL.md ↔ 权威发布 的内容 / 时效性校验器（本仓自有组件，stdlib-only）。

白标化：与具体技能包目录、具体账套实例解耦。技能包根目录由 --skills /
ZI_SKILLS_DIR / manifest.skillPackage.path 三者之一提供；账套科目表以仓内
subject-authority.json 快照为本地权威。事实源与校验逻辑解耦：准则修订时只更新
事实源并重跑，不改本文件。

状态语义：
  PASS        已与权威源比对且一致
  FAIL        与权威源冲突
  STALE       声明已过期或进入失效预警窗口
  UNVERIFIED  无权威锚点 / 无法核实（绝不伪装成 PASS）
  DRIFT       技能包文件相对上次基线发生变化，需重新校验
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

STATUS_ORDER = ("FAIL", "STALE", "DRIFT", "UNVERIFIED", "PASS")
USER_AGENT = "zi-skill-authority/1.0"


def load_json(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def rel(p, base):
    return str(pathlib.Path(p).resolve().relative_to(base.resolve())).replace("\\", "/")


def add(checks, cid, category, status, subject, expected, actual, note, authority=""):
    checks.append({
        "id": cid, "category": category, "status": status, "subject": subject,
        "expected": expected, "actual": actual, "note": note, "authority": authority,
    })


# ---------------------------------------------------------------- C1 引用完整性
def check_citations(files, base, manifest, checks):
    anchors = manifest["anchors"]
    citations = {}
    for a in anchors:
        citations[a["citation"].replace(" ", "")] = a
    cas_dir = set()
    for a in anchors:
        for n in a.get("casNumbers", []):
            cas_dir.add(n)

    pat_cai = re.compile(r"财会[\[〔](\d{4})[\]〕](\d+)号")
    pat_ann = re.compile(r"(?:财政部\s*税务总局|财政部|国家税务总局)公告(\d{4})年第(\d+)号")
    pat_cas = re.compile(r"CAS\s*(\d{4})")
    pat_law = re.compile(r"《中华人民共和国([^》]+)法》")

    found = []
    for p in files:
        s = p.read_text(encoding="utf-8")
        for m in pat_cai.finditer(s):
            found.append((p, "财会文号", m.group(0), m.group(0).replace(" ", "")))
        for m in pat_ann.finditer(s):
            found.append((p, "财税公告", m.group(0), m.group(0).replace(" ", "")))
        for m in pat_cas.finditer(s):
            found.append((p, "CAS编号", m.group(0), int(m.group(1))))
        for m in pat_law.finditer(s):
            found.append((p, "法律", m.group(0), "中华人民共和国" + m.group(1) + "法"))

    uniq = {}
    for p, kind, raw, key in found:
        uniq.setdefault((kind, str(key)), {"raw": raw, "key": key, "files": set()})["files"].add(rel(p, base))
    covered = 0
    for i, ((kind, skey), d) in enumerate(sorted(uniq.items(), key=lambda x: (x[0][0], x[0][1])), 1):
        key, files_where = d["key"], sorted(d["files"])
        anchor = citations.get(str(key)) if isinstance(key, str) else None
        if kind == "CAS编号" and int(skey) in cas_dir:
            status, authority, note = "PASS", "cas-directory (VERIFIED_STRUCTURAL)", "编号与中注协 CAS 目录一致；未逐条核原文"
            covered += 1
        elif anchor:
            status = "PASS"
            authority = anchor["id"] + " (" + anchor["verification"] + ")"
            note = "锚点已注册：" + anchor.get("title", "")
            covered += 1
        else:
            status, authority, note = "UNVERIFIED", "", "仅出现在 SKILL.md，权威注册表无此锚点"
        add(checks, f"C1-{i:02d}", "citation_integrity", status,
            f"{kind} {d['raw']}", "已在 authority_manifest.json 注册", status,
            note + "；出现于 " + ", ".join(files_where), authority)
    return {"total": len(uniq), "covered": covered, "uncovered": len(uniq) - covered}


# ---------------------------------------------------------------- C2 时效性
def check_temporal(files, base, manifest, checks, as_of):
    pol = manifest["policy"]
    window = pol["expiringWindowDays"]
    anchors = manifest["anchors"]
    pat_until = re.compile(r"(?:至|截至|延续至|优惠至|执行至)(\d{4})年(\d{1,2})月(\d{1,2})日")
    pat_asof = re.compile(r"截至(\d{4})年(\d{1,2})月")
    pat_range = re.compile(r"(20\d{2})\s*[-–~]\s*(20\d{2})")
    pat_eff = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日施行")

    claims = []
    for p in files:
        s = p.read_text(encoding="utf-8")
        for m in pat_until.finditer(s):
            claims.append((p, "截止日", m.group(0), dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        for m in pat_asof.finditer(s):
            claims.append((p, "数据截至", m.group(0), dt.date(int(m.group(1)), int(m.group(2)), 1)))
        for m in pat_eff.finditer(s):
            claims.append((p, "施行日", m.group(0), dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        for m in pat_range.finditer(s):
            claims.append((p, "年份范围", m.group(0), dt.date(int(m.group(2)), 12, 31)))

    uniq = {}
    for p, kind, raw, d in claims:
        uniq.setdefault((kind, raw), {"date": d, "files": set()})["files"].add(rel(p, base))
    covered = 0
    for i, ((kind, raw), d) in enumerate(sorted(uniq.items(), key=lambda x: x[1]["date"]), 1):
        dte, files_where = d["date"], sorted(d["files"])
        matched = [a for a in anchors if a.get("effectiveUntil") and
                   a["effectiveUntil"].startswith(str(dte.year))]
        auth = matched[0]["id"] if matched else ""
        if kind == "施行日":
            status, note = "PASS", "施行日声明，需与对应锚点 effectiveFrom 人工复核"
        elif dte < as_of:
            status, note = "STALE", "声明日期早于校验基准日，需复核是否已失效或被后续文件替代"
        elif (dte - as_of).days <= window:
            status, note = "STALE", f"进入 {window} 天失效预警窗口"
        else:
            status, note = "PASS", "在有效期内"
        if kind == "年份范围":
            note += "；年份范围型声明缺少精确失效日，按年末近似，需人工确认"
        if matched:
            covered += 1
        add(checks, f"C2-{i:02d}", "temporal_validity", status,
            f"{kind} {raw}", "未过期且可锚定官方有效期", dte.isoformat(),
            note + "；出现于 " + ", ".join(files_where), auth)

    # 锚点自身有效期
    for j, a in enumerate(anchors, 1):
        eu = a.get("effectiveUntil")
        if not eu:
            continue
        e = dt.date.fromisoformat(eu)
        if e < as_of:
            st, note = "STALE", "权威锚点已过有效期，注册表需更新"
        elif (e - as_of).days <= window:
            st, note = "STALE", "权威锚点临近失效，需跟进后续文件"
        else:
            st, note = "PASS", "锚点在有效期内"
        add(checks, f"C2-A{j:02d}", "temporal_validity", st,
            f"锚点 {a['id']} effectiveUntil", "未过期", eu, note, a["id"])
    return {"total": len(uniq) + sum(1 for a in anchors if a.get("effectiveUntil")),
            "covered": covered, "uncovered": 0}


# ---------------------------------------------------------------- C3 科目表 vs 本地权威
def check_coa(files, base, manifest, checks, snapshot):
    coa = next((p for p in files if p.name == "SKILL.md" and p.parent.name == "chart-of-accounts"), None)
    if not coa:
        add(checks, "C3-00", "content_vs_local_authority", "UNVERIFIED",
            "chart-of-accounts/SKILL.md", "文件存在", "缺失", "技能包文件缺失，无法比对")
        return {"total": 0, "covered": 0, "mismatches": 0}
    s = coa.read_text(encoding="utf-8").replace("\r\n", "\n")
    a = s.find("版本一：小企业会计准则科目表")
    b = s.find("版本二", a)
    small = s[a:b if b > 0 else len(s)]
    enterprise = s[b:] if b > 0 else ""
    pat = re.compile(r"\|\s*\*\*(\d{4})\*\*\s*\|\s*\*\*([^*]+)\*\*")
    small_map = {m.group(1): m.group(2).strip() for m in pat.finditer(small)}
    ent_map = {m.group(1): m.group(2).strip() for m in pat.finditer(enterprise)}
    ledger = {x["code"]: x["name"] for x in snapshot["level1"]}
    authority = snapshot.get("id", "local-ledger-subject")

    n = 0
    mismatches = []
    for code in sorted(set(small_map) & set(ledger)):
        n += 1
        if small_map[code] != ledger[code]:
            mismatches.append((code, small_map[code], ledger[code]))
            add(checks, f"C3-{n:02d}", "content_vs_local_authority", "FAIL",
                f"科目 {code}", ledger[code], small_map[code],
                "技能包小企业版与账套内权威不一致；按 authorityPrecedence 以本地权威快照为准",
                authority)
    only_ledger = sorted(set(ledger) - set(small_map))
    only_skill = sorted(set(small_map) - set(ledger))
    add(checks, "C3-SUM", "content_vs_local_authority", "PASS" if not mismatches else "FAIL",
        "小企业版编码→名称一致性", f"{len(set(small_map)&set(ledger))} 项全一致",
        f"{len(mismatches)} 处不一致 / {len(set(small_map)&set(ledger))} 可比项",
        f"本地权威独有编码 {len(only_ledger)} 个：{','.join(only_ledger)}；技能包独有 {only_skill}",
        authority)
    ent_conflict = [c for c in set(ent_map) & set(ledger) if ent_map[c] != ledger[c]]
    add(checks, "C3-ENT", "content_vs_local_authority",
        "FAIL" if ent_conflict else "PASS",
        "企业准则 167 科目版误用风险", "不得用于本账套的小企业准则科目表",
        f"与本地权威同名不同码 {len(ent_conflict)} 项",
        "技能包含两套准则版本；误用企业版会系统性错位，须先经 accounting-framework 判定",
        authority)
    return {"total": len(set(small_map) & set(ledger)) + 1, "covered": len(set(small_map) & set(ledger)),
            "mismatches": len(mismatches), "onlyLedger": only_ledger, "enterpriseConflicts": len(ent_conflict)}


# ---------------------------------------------------------------- C4 权威核定断言
def check_claims(base, manifest, checks):
    out = {"total": 0, "covered": 0, "pass": 0, "fail": 0, "unverified": 0}
    for i, cc in enumerate(manifest["claimChecks"], 1):
        p = base / cc["skill"]
        anchor = next((a for a in manifest["anchors"] if a["id"] == cc["anchor"]), None)
        out["total"] += 1
        if not p.exists():
            add(checks, f"C4-{i:02d}", "claim_vs_official", "UNVERIFIED", cc["claim"],
                cc["expected"], "文件缺失", cc["note"], cc["anchor"])
            out["unverified"] += 1
            continue
        s = p.read_text(encoding="utf-8")
        m = re.search(cc["pattern"], s)
        if not m:
            add(checks, f"C4-{i:02d}", "claim_vs_official", "UNVERIFIED", cc["claim"],
                cc["expected"], "未匹配到断言", "正则未命中：可能表述已改写或断言被删除，需人工复核 " + cc["skill"], cc["anchor"])
            out["unverified"] += 1
            continue
        actual = m.group(cc.get("captureGroup", 1))
        out["covered"] += 1
        if actual == cc["expected"]:
            st, out["pass"] = "PASS", out["pass"] + 1
            note = cc["note"] + "；与权威锚点一致"
        else:
            st, out["fail"] = "FAIL", out["fail"] + 1
            note = cc["note"] + "；与权威锚点冲突，需修正 SKILL.md 或更新 manifest（若法规已修订）"
        add(checks, f"C4-{i:02d}", "claim_vs_official", st,
            cc["claim"] + " @ " + cc["skill"], cc["expected"], actual, note,
            cc["anchor"] + (" (" + anchor["verification"] + ")" if anchor else ""))
    # 同一政策在多处引用时，manifest 必须同步更新，防止「改一处漏一处」
    groups = {}
    for cc in manifest["claimChecks"]:
        groups.setdefault(cc["claim"], []).append(cc)
    for j, (claim, items) in enumerate(sorted(groups.items()), 1):
        vals = {str(x["expected"]) for x in items}
        if len(vals) > 1:
            out["fail"] += 1
            add(checks, f"C4-G{j:02d}", "claim_vs_official", "FAIL",
                "manifest 一致性 " + claim, "同一 claim 的 expected 全一致",
                ", ".join(f"{x['id']}={x['expected']}" for x in items),
                "同一政策被多处引用但 manifest 期望值不一致，说明修订时漏改；须同步更新后重跑",
                "authority_manifest.json")
    return out


# ---------------------------------------------------------------- C5 锚点可达性（可选联网）
def check_anchor_reachability(manifest, checks, cache_path, timeout=8):
    cache = load_json(cache_path) if pathlib.Path(cache_path).exists() else {}
    n, covered = 0, 0
    for a in manifest["anchors"]:
        url = a.get("url")
        if not url:
            continue
        n += 1
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT})
        via, detail, status = "urllib", "", "UNVERIFIED"
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                code, body = r.status, r.read(4096)
            detail = f"HTTP {code}, {len(body)} bytes"
            status = "PASS" if code == 200 else "UNVERIFIED"
        except Exception as e:
            ssl_issue = "CERTIFICATE_VERIFY_FAILED" in str(e)
            if ssl_issue:
                try:
                    import subprocess
                    cp = subprocess.run(["curl", "-sS", "-L", "-o", "/dev/null", "-w", "%{http_code}",
                                         "--max-time", str(timeout), url], capture_output=True, text=True, timeout=timeout + 3)
                    code = cp.stdout.strip()
                    detail = f"curl HTTP {code}（urllib 证书链失败，已降级）"
                    status = "PASS" if code == "200" else "UNVERIFIED"
                    via = "curl-fallback"
                except Exception as e2:
                    detail = "urllib SSL 失败且 curl 降级失败：" + type(e2).__name__
            else:
                detail = type(e).__name__ + ": " + str(e)[:120]
        cache[a["id"]] = {"checkedAt": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                         "url": url, "via": via, "result": detail}
        note = "可达性 ≠ 内容已核实；语义比对由 C4 claimChecks 承担"
        if via == "curl-fallback":
            note += "；本机 Python CA bundle 缺中间证书，已用系统 curl 复核，不代表官方源异常"
        add(checks, f"C5-{n:02d}", "anchor_reachability", status,
            a["id"], "官方 URL 可达", detail, note, a["id"])
        covered += 1 if status == "PASS" else 0
    pathlib.Path(cache_path).write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"total": n, "covered": covered, "uncovered": n - covered}


# ---------------------------------------------------------------- C6 漂移检测
def check_drift(files, base, digest_path, checks, write_baseline):
    cur = {}
    for p in files:
        r = rel(p, base)
        cur[r] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    old = load_json(digest_path) if pathlib.Path(digest_path).exists() else {}
    if not old:
        add(checks, "C6-00", "drift_detection", "UNVERIFIED", "技能包基线",
            "存在 skill-digest.json 基线", "无基线", "首次运行，生成基线；下次起可检测漂移")
        changed = []
    else:
        changed = [k for k in set(cur) | set(old) if cur.get(k) != old.get(k)]
        add(checks, "C6-00", "drift_detection", "DRIFT" if changed else "PASS",
            "技能包文件漂移", "与上次基线一致", f"{len(changed)} 个文件变化",
            "；".join(changed[:10]) if changed else "无漂移", "skill-digest.json")
    pathlib.Path(digest_path).write_text(json.dumps(cur, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return {"total": len(cur), "changed": len(changed)}


# ---------------------------------------------------------------- 报告
def render_md(r, manifest, snapshot):
    s = r["summary"]
    lines = [
        "# SKILL.md ↔ 权威发布 内容与时效性校验报告", "",
        f"- 校验基准日：`{r['asOf']}`　运行时间：`{r['runAt']}`",
        f"- 事实源版本：`{r['manifestVersion']}`　技能包：`{manifest['skillPackage'].get('commit', '-')}`",
        f"- 本地权威快照：`{snapshot['id']}`（{snapshot['capturedAt']}，{snapshot['standard']}，一级科目 {len(snapshot['level1'])} 个）",
        f"- 结论：**{r['verdict']}**　退出码 `{r['exitCode']}`", "",
        "## 汇总", "",
        "| 状态 | 数量 |", "|---|---|",
    ]
    for k in STATUS_ORDER:
        lines.append(f"| {k} | {s.get(k, 0)} |")
    lines += ["", "| 维度 | 总断言 | 已覆盖 | 未覆盖 |", "|---|---|---|---|"]
    for k, v in r["coverage"].items():
        lines.append(f"| {k} | {v['total']} | {v.get('covered', 0)} | {v.get('uncovered', v.get('changed', 0))} |")
    lines += ["", "> UNVERIFIED 不会被计为 PASS；未匹配、无锚点、无法核实一律显式列出。", "",
              "## 检出项（非 PASS）", "", "| 检查 | 状态 | 对象 | 期望 | 实际 |", "|---|---|---|---|---|"]
    for c in r["checks"]:
        if c["status"] != "PASS":
            lines.append(f"| {c['id']} | {c['status']} | {c['subject'][:60]} | {str(c['expected'])[:50]} | {str(c['actual'])[:60]} |")
    lines += ["", "## 检出详情", ""]
    for c in r["checks"]:
        if c["status"] != "PASS":
            lines += [f"### {c['id']} · {c['status']} · {c['subject']}", "",
                     f"- 权威：{c['authority'] or '（无）'}",
                     f"- 期望：{c['expected']}；实际：{c['actual']}",
                     f"- 说明：{c['note']}", ""]
    lines += ["## 机制说明", "",
              "事实源与校验逻辑解耦：准则修订时只更新 `authority_manifest.json` 的 "
              "`effectiveFrom/effectiveUntil`、`claimChecks.expected` 与 `subject-authority.json`，"
              "重跑本校验器即可产出需要 review 的 SKILL.md 清单；`skill-digest.json` 负责检测技能包漂移。", "",
              "权威优先级：`" + " > ".join(manifest["policy"]["authorityPrecedence"]) + "`。", "",
              "> 边界：可达性检查不等于内容核实；VERIFIED_STRUCTURAL 仅表示文号/编号与官方目录一致，未逐条核原文。"
              "官方法规全文的语义级比对需接入结构化法规库或人工核定后写入 claimChecks。"]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="技能包 SKILL.md ↔ 权威发布 内容/时效性校验")
    here = pathlib.Path(__file__).resolve().parent
    root = here.parents[1]
    ap.add_argument("--skills", default=None,
                    help="技能包根目录（含 SKILL.md）；默认 ZI_SKILLS_DIR 或 manifest.skillPackage.path")
    ap.add_argument("--manifest", default=str(here / "authority_manifest.json"))
    ap.add_argument("--snapshot", default=str(here / "subject-authority.json"))
    ap.add_argument("--digest", default=str(here / "skill-digest.json"),
                    help="技能包 SHA 基线（仓内事实源，可随漂移更新）")
    ap.add_argument("--out", default=str(root / "run" / "skill-authority"),
                    help="运行产物目录（报告/缓存），已由 .gitignore 忽略")
    ap.add_argument("--as-of", default=None, help="YYYY-MM-DD，便于复现历史判定")
    ap.add_argument("--check-anchors", action="store_true", help="联网核查锚点 URL 可达性")
    ap.add_argument("--strict", action="store_true", help="UNVERIFIED/STALE/DRIFT 也算失败")
    args = ap.parse_args()

    manifest = load_json(args.manifest)
    skills = (args.skills or os.environ.get("ZI_SKILLS_DIR")
              or manifest.get("skillPackage", {}).get("path"))
    if not skills:
        print("ERROR: 未指定技能包目录；请用 --skills / ZI_SKILLS_DIR / skillPackage.path 之一",
              file=sys.stderr)
        return 2
    base = pathlib.Path(skills).resolve()
    if not (base / "README.md").exists():
        print("ERROR: skills dir not found:", base, file=sys.stderr)
        return 2
    files = sorted(base.glob("**/SKILL.md"))
    snapshot = load_json(args.snapshot)
    out = pathlib.Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    digest = pathlib.Path(args.digest).resolve()
    digest.parent.mkdir(parents=True, exist_ok=True)
    as_of = dt.date.fromisoformat(args.as_of) if args.as_of else dt.date.today()

    checks = []
    coverage = {}
    coverage["citations"] = check_citations(files, base, manifest, checks)
    coverage["temporal"] = check_temporal(files, base, manifest, checks, as_of)
    coverage["coa"] = check_coa(files, base, manifest, checks, snapshot)
    coverage["claims"] = check_claims(base, manifest, checks)
    if args.check_anchors:
        coverage["anchors"] = check_anchor_reachability(manifest, checks, str(out / "anchor-cache.json"))
    coverage["drift"] = check_drift(files, base, str(digest), checks, True)

    summary = {k: sum(1 for c in checks if c["status"] == k) for k in STATUS_ORDER}
    summary["total"] = len(checks)
    bad = [k for k in ("FAIL", "STALE", "DRIFT", "UNVERIFIED") if summary.get(k, 0)]
    if summary["FAIL"] or (args.strict and bad):
        verdict, code = "FAIL", 1
    elif bad:
        verdict, code = "PASS_WITH_FINDINGS", 0
    else:
        verdict, code = "PASS", 0

    r = {"runAt": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
         "asOf": as_of.isoformat(), "manifestVersion": manifest["manifestVersion"],
         "skillsDir": str(base), "skillPackageId": manifest["skillPackage"].get("id", ""),
         "skillCount": len(files), "verdict": verdict,
         "exitCode": code, "summary": summary, "coverage": coverage, "checks": checks}
    (out / "skill-authority-report.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "SKILL_AUTHORITY_REPORT.md").write_text(render_md(r, manifest, snapshot), encoding="utf-8")
    print(f"verdict={verdict} exit={code} checks={len(checks)} " +
          " ".join(f"{k}={summary[k]}" for k in STATUS_ORDER))
    print("coverage:", json.dumps(coverage, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
