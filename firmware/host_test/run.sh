#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
g++ -std=c++17 -w -DBTN_ENABLE=1 -x c++ -include Arduino.h -Istubs -I../conveyor_esp32 fw_harness.cpp -o fw_harness
./fw_harness
rm -f fw_harness
