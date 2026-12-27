# 第三方声明与数据出处

本仓采用 Apache-2.0（`LICENSE`）。白标化去除的是**路径耦合与品牌硬编码**，不抹去第三方授权与数据出处。

## 1. 会计技能包（规则语义参考）

- 项目：`github.com/kylin985ti/china-accounting-skills`，提交 `9ace803`（2026-05-09 Initial commit）
- 许可：**MIT**
- 使用方式：**未复制任何 `SKILL.md` 正文进本仓**；`tools/skill-authority/` 只保存其 25 个文件的 SHA-256 前缀基线（`skill-digest.json`）、针对其表述的正则断言（`authority_manifest.json` 的 `claimChecks`）与相对路径引用。校验时由调用方用 `--skills` / `ZI_SKILLS_DIR` 指向自行 clone 的技能包目录。
- 本仓新增实现：`verify.py`、`authority_manifest.json`、`tests/selftest.py` 及配套文档，均为独立编写，不属于该项目衍生作品。
- 该技能包为纯自然语言规则包，含免责声明「须 CPA/税务师审核」；**不得作为生产唯一事实源**。

## 2. 科目表权威快照（`tools/skill-authority/subject-authority.json`）

- 数据来源：本地 cw 财务系统实例（Apache-2.0 开源版）的 `fxy_financial_subject` 表，账套 `account_sets_id=2`，小企业会计准则，66 个一级科目 / 167 行。
- 导出方式：仅 `SELECT` 权限的只读账号；导出时间 `2026-12-27T14:22:56+08:00`；不含手机号、姓名、口令等个人信息。
- 白标化处理：`id` / `source` 改为中性口径，不与具体容器名、实例路径绑定；数据本身仅含科目编码、名称、余额方向、层级，供 C3 内容级比对。
- 刷新方式见 `tools/skill-authority/README.md`「事实源刷新」。

## 3. 官方法规锚点

`authority_manifest.json` 的 `anchors` 引用财政部、国家税务总局、中注协等官方公开页面 URL 与文号，仅用于引用完整性与可达性核查；**不代表本仓与上述机构存在关联，也不构成法规全文知识库**。`VERIFIED_STRUCTURAL` 仅表示编号与官方目录一致，未逐条核原文。

## 4. 与既有组件的关系

`fixtures/cw-readonly-snapshot.json`（G2 双读导出）与本工具互不耦合，两者分别服务 D3 前置的账套只读验证与技能包权威性校验。
