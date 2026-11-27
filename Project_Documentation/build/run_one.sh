#!/usr/bin/env bash
f="$1"; n=$(basename "$f" .md); B=/home/user/esp32-smart-conveyor/Project_Documentation/build
cd /home/user/.hermes/cache/scratch
agy -p "$(cat "$f")" --model "Gemini 3.8 Flash (High)" --print-timeout 10m > "$B/sections/$n.md" 2> "$B/sections/$n.err"
echo "$n done: $(wc -w < "$B/sections/$n.md") words"
