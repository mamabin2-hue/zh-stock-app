#!/bin/zsh
# launchd 呼叫：盤後資料管線（交易日 15:30、21:40 台北；非交易日腳本自行略過）
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
cd "$HOME/卓信工作區/zh-stock-app" || exit 1
mkdir -p _工具/日誌
LOG="_工具/日誌/$(TZ=Asia/Taipei date +%Y%m%d_%H%M).log"
/usr/bin/python3 _工具/盤後資料.py >> "$LOG" 2>&1
echo "結束碼 $?" >> "$LOG"
# 日誌保留 60 份
ls -1t _工具/日誌/*.log 2>/dev/null | tail -n +61 | xargs -I{} rm -f "{}"
