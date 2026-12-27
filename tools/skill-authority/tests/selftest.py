#!/usr/bin/env python3
"""stdlib-only 自测：用最小合成技能包验证白标化后的校验器，不依赖任何外部仓库或网络。

覆盖：
  1. --skills 显式注入可运行（不再依赖硬编码第三方路径）
  2. 六类检查 C1~C6 类别齐全，状态取值受限
  3. C6 首次无基线 -> UNVERIFIED，二次 -> PASS（不伪装 PASS）
  4. C4 内容级 claim 命中且 PASS
  5. --as-of 未来基准日触发锚点 STALE
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
TOOL = HERE.parent
VERIFY = TOOL / "verify.py"
ALLOWED = {"PASS", "FAIL", "STALE", "UNVERIFIED", "DRIFT"}


def make_fixture(root):
    skills = root / "skills"
    (skills / "business" / "chart-of-accounts").mkdir(parents=True)
    (skills / "shared" / "tax-rates-reference").mkdir(parents=True)
    (skills / "README.md").write_text("# fixture skills package\n", encoding="utf-8")
    (skills / "shared" / "tax-rates-reference" / "SKILL.md").write_text(
        "月销售额 ≤ **10万元** 免征增值税\n依据《中华人民共和国增值税法》\n", encoding="utf-8")
    (skills / "business" / "chart-of-accounts" / "SKILL.md").write_text(
        "版本一：小企业会计准则科目表\n| **1001** | **库存现金** |\n"
        "版本二：企业会计准则科目表\n| **1001** | **库存现金** |\n", encoding="utf-8")

    manifest = {
        "schemaVersion": "1.0", "manifestVersion": "selftest",
        "policy": {"expiringWindowDays": 90,
                   "authorityPrecedence": ["official_release", "local_ledger", "skill_package"]},
        "anchors": [{"id": "a1", "citation": "测试公告", "title": "fixture", "url": None,
                     "effectiveFrom": "2026-01-01", "effectiveUntil": "2027-12-31",
                     "verification": "VERIFIED_STRUCTURAL"}],
        "claimChecks": [{"id": "cc-01", "anchor": "a1", "claim": "threshold",
                         "skill": "shared/tax-rates-reference/SKILL.md",
                         "pattern": "月销售额\\s*≤\\s*\\*\\*(10)万元\\*\\*",
                         "expected": "10", "note": "fixture"}],
        "localAuthority": {"id": "fixture-ledger"},
        "skillPackage": {"id": "fixture", "path": None, "commit": "-",
                         "digestFile": "skill-digest.json"},
    }
    mf = root / "manifest.json"
    mf.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    snap = {"id": "fixture-ledger", "standard": "小企业会计准则", "capturedAt": "2026-12-27T00:00:00+08:00",
            "level1": [{"code": "1001", "name": "库存现金", "balanceDirection": "借"}]}
    sf = root / "snapshot.json"
    sf.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    return skills, mf, sf


def run(root, skills, mf, sf, digest, out, *extra):
    cmd = [sys.executable, str(VERIFY), "--skills", str(skills), "--manifest", str(mf),
           "--snapshot", str(sf), "--digest", str(digest), "--out", str(out), *extra]
    cp = subprocess.run(cmd, capture_output=True, text=True)
    if cp.returncode not in (0, 1):
        raise AssertionError(f"verify.py 异常退出 {cp.returncode}: {cp.stderr[:400]}")
    return json.loads((out / "skill-authority-report.json").read_text(encoding="utf-8"))


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  OK", msg)


def main():
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        skills, mf, sf = make_fixture(root)
        digest, out = root / "digest.json", root / "out"

        r1 = run(root, skills, mf, sf, digest, out)
        cats = {c["category"] for c in r1["checks"]}
        check({"citation_integrity", "temporal_validity", "content_vs_local_authority",
               "claim_vs_official", "drift_detection"} <= cats, "C1~C4/C6 类别齐全")
        check({c["status"] for c in r1["checks"]} <= ALLOWED, "状态取值受限")
        c6 = next(c for c in r1["checks"] if c["id"] == "C6-00")
        check(c6["status"] == "UNVERIFIED", "首次无基线 -> UNVERIFIED（不伪装 PASS）")
        c4 = next(c for c in r1["checks"] if c["id"] == "C4-01")
        check(c4["status"] == "PASS" and c4["actual"] == "10", "C4 内容级 claim 命中")
        check(any(c["id"] == "C3-SUM" for c in r1["checks"]), "C3 科目表比对执行")
        check(r1["skillPackageId"] == "fixture", "报告带白标化 skillPackageId")
        check(any(c["category"] == "citation_integrity" and c["status"] == "UNVERIFIED"
                  for c in r1["checks"]), "未注册引用显式 UNVERIFIED")

        r2 = run(root, skills, mf, sf, digest, out)
        c6b = next(c for c in r2["checks"] if c["id"] == "C6-00")
        check(c6b["status"] == "PASS", "二次运行 C6 -> PASS（基线生效）")

        r3 = run(root, skills, mf, sf, digest, out, "--as-of", "2030-01-01")
        check(any(c["id"].startswith("C2-A") and c["status"] == "STALE"
                  for c in r3["checks"]), "未来基准日触发锚点 STALE")

        # 无 --skills 且无环境变量时不得猜测路径
        env = os.environ.copy()
        env.pop("ZI_SKILLS_DIR", None)
        cp = subprocess.run([sys.executable, str(VERIFY), "--manifest", str(mf),
                             "--out", str(out)], capture_output=True, text=True, env=env)
        check(cp.returncode == 2 and "未指定技能包目录" in cp.stderr,
              "未指定技能包目录 -> 退出码 2 且明确报错")
    print("selftest: ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
