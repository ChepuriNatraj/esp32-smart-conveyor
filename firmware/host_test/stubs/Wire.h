#pragma once
#include "Arduino.h"
struct WireStub {
  bool present = true;
  void begin(int, int) {}
  void setClock(int) {}
  void setTimeOut(int) {}
  void beginTransmission(int) {}
  int endTransmission() { return present ? 0 : 2; }
};
extern WireStub Wire;
