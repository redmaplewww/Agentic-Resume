#!/usr/bin/env bash
# 重启本地服务：先结束占用端口的旧进程，再用环境变量里的 LLM_API_KEY 启动。
# 用法：LLM_API_KEY=... bash scripts/restart.sh
set -e
cd "$(dirname "$0")/.."
PORT="${PORT:-8790}"
pid=$(netstat -ano | grep ":$PORT " | grep LISTENING | awk '{print $5}' | head -1 || true)
if [ -n "$pid" ]; then
  powershell -NoProfile -Command "Stop-Process -Id $pid -Force" >/dev/null 2>&1 || true
  sleep 1
  echo "已结束旧进程 $pid"
fi
py -3.12 -m uvicorn server.main:app --host "${HOST:-127.0.0.1}" --port "$PORT"
