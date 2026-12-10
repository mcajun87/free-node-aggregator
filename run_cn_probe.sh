#!/bin/bash
# 国内订阅自动刷新：拉当前主订阅 -> 用本机网络探活 -> 推 sub-cn.txt / sub-cn.json
set -u
cd /home/lenovo/free-node-aggregator || exit 1
LOG=/home/lenovo/free-node-aggregator/probe_cn.log
exec >> "$LOG" 2>&1
echo "===== $(date '+%F %T') start"

# 从仓库拉最新脚本，编译通过才替换（失败就沿用本地旧版）
for f in sync_nodes.py probe_local.py; do
  tmp="/tmp/$f.new"
  if curl -sf -m 90 --noproxy '*' -o "$tmp" \
      "https://gh-proxy.com/https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/$f"; then
    if python3 -m py_compile "$tmp" 2>/dev/null; then
      mv "$tmp" "$f"
      echo "updated $f"
    else
      echo "skip $f (compile failed)"
    fi
  else
    echo "skip $f (download failed)"
  fi
done

python3 -u probe_local.py
rc=$?
echo "===== $(date '+%F %T') done rc=$rc"

tail -c 200000 "$LOG" > /tmp/probe_cn.log && mv /tmp/probe_cn.log "$LOG"
