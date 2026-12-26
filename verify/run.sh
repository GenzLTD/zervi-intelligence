#!/usr/bin/env bash
# One-shot mechanism verification: contract -> unit tests -> services -> e2e -> cleanup.
# All processes are children of this script and are killed by the EXIT trap.
set -uo pipefail
R="$(cd "$(dirname "$0")/.." && pwd)"
export ZI_REQUEST_STATE_SECRET="zi-verify-secret-0123456789abcdefghijklmnopqrstuvwxyz"
export ZI_RUN_DIR="$R/run"
mkdir -p "$ZI_RUN_DIR"
rm -f "$ZI_RUN_DIR"/*.jsonl "$ZI_RUN_DIR"/*.log

PY_PID=""; GW_PID=""
cleanup() {
  [ -n "$PY_PID" ] && kill "$PY_PID" 2>/dev/null
  [ -n "$GW_PID" ] && kill "$GW_PID" 2>/dev/null
  wait "$PY_PID" "$GW_PID" 2>/dev/null
}
trap cleanup EXIT

step() { printf '\n\033[1m[%s] %s\033[0m\n' "$1" "$2"; }

step 1/6 "Python 契约校验 + digest 生成"
python3 "$R/python/check_contract.py" || exit 1

step 2/6 "Python 单元校验（契约 / 治理内核）"
python3 "$R/python/tests/test_contract.py" 2>&1 | tail -5 || exit 1

step 3/6 "Rust 离线编译 + 契约独立校验"
(cd "$R/rust" && cargo test --offline --quiet 2>&1 | tail -12) || exit 1
(cd "$R/rust" && cargo build --offline --quiet 2>&1 | tail -5) || exit 1

step 4/6 "启动 Python 编排层 (:18701) 与 Rust 网关 (:18700)"
python3 "$R/python/server.py" > "$ZI_RUN_DIR/py.log" 2>&1 &
PY_PID=$!
"$R/rust/target/debug/zi-gateway" > "$ZI_RUN_DIR/gw.log" 2>&1 &
GW_PID=$!
ok=0
for _ in $(seq 1 60); do
  if curl -sf http://127.0.0.1:18701/health >/dev/null && curl -sf http://127.0.0.1:18700/health >/dev/null; then ok=1; break; fi
  sleep 0.25
done
if [ "$ok" != 1 ]; then
  echo "服务启动失败："; tail -20 "$ZI_RUN_DIR/py.log"; tail -20 "$ZI_RUN_DIR/gw.log"; exit 1
fi
echo "两个服务已就绪"

step 5/6 "端到端机制验证"
python3 "$R/verify/e2e.py"
RC=$?

step 6/6 "收尾"
echo "日志：$ZI_RUN_DIR/audit-gateway.jsonl, audit-orchestration.jsonl, ledger.jsonl"
exit "$RC"
