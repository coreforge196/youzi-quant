#!/usr/bin/env bash
# 从任意目录启动。只读取经过校验的两个整数，不执行 .env 中的内容。
set -eu
cd -- "$(dirname -- "$0")"
settings=$(uv run --frozen python -m youzi_quant.cli --settings)
read -r APP_PORT WEB_CONCURRENCY <<< "$settings"
export APP_PORT WEB_CONCURRENCY
export YOUZI_MODE=production
export UV_FROZEN=1

uv run uvicorn app.main:app --host 0.0.0.0 --port "$APP_PORT" --workers "$WEB_CONCURRENCY" &
pid=$!
# 保持启动脚本前台存活，收到停止信号时通知服务进程。
trap 'kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; exit 0' TERM INT
wait "$pid"
