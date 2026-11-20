#pragma once
#include "../Arduino.h"
struct hd44780_I2Cexp {
  int begin(int, int) { return 0; }
  void setCursor(int, int) {}
  void print(const char *) {}
};
