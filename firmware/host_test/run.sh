#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
FLAGS="-std=c++17 -w -DBTN_ENABLE=1 -x c++ -include Arduino.h -Istubs -I../conveyor_esp32"
g++ $FLAGS fw_harness.cpp -o fw_harness
./fw_harness
rm -f fw_harness
g++ $FLAGS display_harness.cpp -o display_harness
./display_harness
rm -f display_harness
