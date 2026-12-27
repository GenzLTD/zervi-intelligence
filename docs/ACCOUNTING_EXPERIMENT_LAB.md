# 本地会计干预实验台

实验台用于比较一份基线账务数据与人工调整版本的确定性校验结果。它是隔离的研究工具，不连接 TaxHacker、cw 数据库或运行中的 MCP 服务，也不会向 cw 写账。

## 快速验证

需要 Python 3.12+（仅标准库；复用仓内 `zi_reconcile.py`）。

```powershell
docker run --rm -v "${PWD}:/workspace" -w /workspace python:3.12 `
  python python/experiment_lab.py demo --dir run/accounting-lab/demo
```

示例会在被 `.gitignore` 忽略的 `run/accounting-lab/demo/` 生成一份自洽基线及一个演示变体。演示把一行凭证科目从 `1001` 调整到 `9999`，但不改凭证借贷金额；对账引擎应保留凭证借贷平衡 PASS，同时发现凭证汇总与科目余额表发生额不一致。

## 做自己的实验

```powershell
docker run --rm -v "${PWD}:/workspace" -w /workspace python:3.12 `
  python python/experiment_lab.py init --dir run/accounting-lab/my-case
```

编辑 `variant.json`，保持 `baseline.json` 不变；每轮实验最好只改一个因素。然后运行：

```powershell
docker run --rm -v "${PWD}:/workspace" -w /workspace python:3.12 `
  python python/experiment_lab.py compare `
  --baseline run/accounting-lab/my-case/baseline.json `
  --variant run/accounting-lab/my-case/variant.json `
  --operator "实验操作者" `
  --reason "记录本次科目/凭证调整及假设" `
  --out run/accounting-lab/my-case/result.json
```

工具会保存 JSON 与 Markdown 报告，包括输入 SHA-256、变化字段、基线/变体的 PASS/FAIL/WARN/INSUFFICIENT 数量，以及逐项校验差异。相同输入会产生相同指纹与校验结果；报告文件不得覆盖输入。

## 三个系统在实验中的分工

1. **TaxHacker**：人工上传票据并复核识别出的交易字段；本阶段通过人工导出或复制结构化字段进入实验，不读取其 PostgreSQL 内部表。
2. **实验台 / zervi-intelligence**：固定基线，比较人工调整前后的数据与校验结果。后续可在此加入显式科目映射规则和桥接草案格式。
3. **cw**：作为单独的账套与报表参照。第一阶段不写正在运行的 cw 实例；只有完成隔离账套副本、导入/回读和备份恢复演练后，才可进行真实 cw 导入实验。

## 本地启动 TaxHacker（可选）

需要 Docker Compose、网络访问及首次镜像/依赖下载。覆盖配置将 TaxHacker 与 PostgreSQL 数据放入独立 Docker named volumes，不会写入 TaxHacker 源码目录，也不连接 cw。它还在容器启动时规范化 Windows 检出的 shell 脚本换行，并显式设置 Next.js 启动命令；不修改 TaxHacker 源码。服务端口为 `127.0.0.1:7331`（应用）和 `127.0.0.1:5432`（仅本机 PostgreSQL）。

在 PowerShell 仓库根目录运行以下命令，生成仅用于本地实验的随机密码文件，然后启动：

```powershell
$dir = Join-Path $PWD "run\accounting-lab"
New-Item -ItemType Directory -Force $dir | Out-Null
$bytes = New-Object byte[] 48
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$secret = ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()
@("POSTGRES_USER=zi_experiment", "POSTGRES_DB=zi_experiment",
  "POSTGRES_PASSWORD=$secret", "BETTER_AUTH_SECRET=$secret") |
  Set-Content -Encoding ascii (Join-Path $dir "taxhacker.env")
$taxhacker = "C:\Users\dell\WorkBuddy\2026-12-26-09-30-34\TaxHacker"
docker compose --project-name zi-accounting-lab `
  --env-file (Join-Path $dir "taxhacker.env") `
  -f (Join-Path $taxhacker "docker-compose.build.yml") `
  -f (Join-Path $PWD "experiments\accounting-lab\taxhacker.compose.override.yml") `
  up -d --build
```

默认不启动 `cron` 定时邮件同步服务；本地票据实验不需要它。

健康检查：

```powershell
Invoke-WebRequest http://127.0.0.1:7331 -UseBasicParsing
docker compose --project-name zi-accounting-lab `
  --env-file run\accounting-lab\taxhacker.env `
  -f "$taxhacker\docker-compose.build.yml" `
  -f "$PWD\experiments\accounting-lab\taxhacker.compose.override.yml" ps
```

停止服务但保留实验数据：对同一组 compose 参数执行 `down`；确认不再需要该实验数据后，才用 `down --volumes` 删除专用 named volumes。不要对 cw 的 compose 项目执行清理命令。首次登录后，TaxHacker 的 AI/OCR provider 还需在其设置中明确配置；本实验台不会自动发送票据给在线模型。

## 解释边界与后续缺口

- 报告是校验项变化，不是审计意见；当前引擎不能仅凭金额勾稽判断科目语义、税务处理或会计政策是否正确。
- 当前样例是合成的机制验证，不是 TaxHacker→桥接→cw 的实账闭环。还缺 TaxHacker 稳定导出/API、cw 隔离账套副本、36 列凭证导入适配器、科目/税额映射规则及导入后回读。
- cw G2 双读结论仍未收敛。真实账套实验结果需标注数据来源、期间与规则版本，不能把演示用例的 PASS 当作 G2 通过。
- 不使用任何在线 LLM、外部 OCR API 或现有 cw 写接口；本实验台不会改变账套，也不会推断“人工干预导致审计意见改变”。
