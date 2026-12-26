# 本地开发环境与协作流程

记录 2026-12-26 在 Dell Inspiron（Win11 中文）上的实测结论，供新成员快速上手。M0 契约与治理机制的语言中立边界见 `docs/MECHANISM.md`。

## 工具链基线

| 组件 | 实测版本 | 用途 |
|---|---|---|
| Python | 3.13.14（纯标准库） | 契约校验、治理内核、编排层、单测、e2e 驱动 |
| Rust | 1.98.1（GNU ABI） / 容器 `rust:1.98` | 网关数据面、HMAC 校验、幂等去重 |
| Docker | 29.1.3 | **Windows 上的 Rust 构建与 e2e 推荐入口** |
| Git | 2.49 / 2.55 | 需配合 `.gitattributes` 保证 `*.sh` 为 LF |

首次构建需联网执行一次 `cargo fetch --locked --manifest-path rust/Cargo.toml`，把 crates 拉进 `CARGO_HOME`；此后 `verify/run.sh` 的 `cargo --offline` 可离线编译。

## Windows 原生：Python 侧

Python 编排与契约校验可直接在 Windows 上改、直接跑：

```bash
python3 python/check_contract.py
python3 -m unittest discover -s python/tests -v
```

## Windows 上的 Rust 侧：走 Docker Linux 容器

裸 Windows GNU 工具链在本机实测失败：`rustc` 链接阶段报 `dlltool.exe: CreateProcess`；把 `rust-mingw/self-contained/`（1.98.1、1.99.1 两版）加入 PATH 仍失败。因此**不要在裸 Windows 上做 Rust 编译**，改用已就绪的 `rust:1.98` 镜像：

```bash
# 在仓库根目录执行（Git Bash）
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "$PWD:/workspace" \
  -v "$HOME/.cargo/registry:/usr/local/cargo/registry" \
  -w /workspace rust:1.98 \
  bash -c 'bash ./verify/run.sh'
```

说明：

- `-v "$HOME/.cargo/registry:/usr/local/cargo/registry"` 复用宿主机已缓存的 crates，避免每次重新下载。
- `.gitattributes` 已强制 `*.sh text eol=lf`，容器内无需 `sed` 兜底；若旧检出仍是 CRLF，执行 `git checkout --renormalize .` 重新规范化即可。
- 成功口径：Python 契约校验 OK、Python 单测 11/11、Rust `cargo test` 7/7、端到端 **26/26 PASS**、契约 digest `096bdc0e79e595af...` 不变。

若坚持在 Windows 原生编译 Rust，可改用 MSVC toolchain（`rustup toolchain install stable-x86_64-pc-windows-msvc` + Visual Studio Build Tools），但不作为团队基线。

## 协作 PR 流程

1. 从 `main` 拉特性分支：`git checkout -b <type>/<short-name>`（如 `feat/dual-read-cw`）。
2. 改契约（`contracts/`）时先跑 `python3 python/check_contract.py` 更新/校验 digest，再跑完整 `verify/run.sh`。
3. 提 PR 关联 `Issue #1` 对应决策项，说明验证口径（26/26 或具体变更用例）。
4. CI `verify (report only)` 为**报告型检查**：红叉提示但不拦截合并（团队决策 2026-12-26，M0 阶段协作优先）；进入 M1 接真实账套/密钥前开启 required status checks + 分支保护。
5. 至少一名组织成员 review 后 squash 合并；不直推 `main`。

### 双账号分工与交叉审批（2026-12-26 团队确认）

两个账号均为 `GenzLTD` 组织 admin 与本仓 admin，权限等价，按凭据能力分工：

| 账号 | 职责 | 凭据要点 |
|---|---|---|
| `szpeter2026` | 开发、提交、改动 `.github/workflows/` | OAuth token 含 `workflow` scope，可用 `gh` / HTTPS 推送 workflow 文件 |
| `zervi-genz` | 交叉审批（Approve）与合并 | OAuth token 无 `workflow` scope，不改 workflow 文件；含 `admin:public_key` |

GitHub 禁止 approve 自己的 PR，因此由 `szpeter2026` 提的 PR 由 `zervi-genz` 审批（反之亦然）：

```bash
# 以 szpeter2026 提 PR 后，切换审批账号
gh auth switch --user zervi-genz
gh pr review <N> -R GenzLTD/zervi-intelligence --approve
gh pr merge <N> -R GenzLTD/zervi-intelligence --squash
gh auth switch --user szpeter2026   # 切回开发账号
```

> 治理提醒：两个账号若由同一人操作，交叉审批只满足「形式双人」，不等于独立第二人复核。进入 M1 接真实账套/密钥前，应把其他组织成员（如 `szjason72`、`8bt8rcrg95-coder`）纳入 required review，并开启分支保护。

## 已知边界（M0）

工具 handler 全是确定性 stub，幂等存储为进程内 HashMap，无 TLS / 真实身份 / 多租户。M1 启动前需按 Issue #1 的 D2~D4 决议与双读对照验收标准推进。
