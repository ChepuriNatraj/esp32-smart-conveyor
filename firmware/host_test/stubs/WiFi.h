#pragma once
#include "Arduino.h"
#define WL_CONNECTED 3
struct WiFiClient {};
struct WiFiStub {
  int status() { return 0; }
  void disconnect() {}
  void begin(const char *, const char *) {}
  void mode(int) {}
  void setAutoReconnect(bool) {}
  int RSSI() { return 0; }
};
extern WiFiStub WiFi;
#define WIFI_STA 1
