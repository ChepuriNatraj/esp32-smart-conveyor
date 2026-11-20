#pragma once
#include "Arduino.h"
struct WireStub {
  void begin(int, int) {}
  void setClock(int) {}
  void setTimeOut(int) {}
};
extern WireStub Wire;
