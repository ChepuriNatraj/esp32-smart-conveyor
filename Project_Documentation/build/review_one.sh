#!/usr/bin/env bash
f="$1"; n=$(basename "$f" .md); B=/home/user/esp32-smart-conveyor/Project_Documentation/build
cd /home/user/.hermes/cache/scratch
agy -p "$(cat "$f")" --model "GPT-OSS 120B (Medium)" --print-timeout 10m > "$B/review/$n.out" 2> "$B/review/$n.err"
echo "$n reviewed: $(wc -w < "$B/review/$n.out") words"
