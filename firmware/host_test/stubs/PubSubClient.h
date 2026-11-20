#pragma once
#include "WiFi.h"
struct PubSubClient {
  PubSubClient(WiFiClient &) {}
  void setServer(const char *, int) {}
  void setCallback(void (*)(char *, byte *, unsigned int)) {}
  void setBufferSize(int) {}
  void setSocketTimeout(int) {}
  bool connected() { return false; }
  bool connect(const char *, const char *, const char *, const char *, int, bool, const char *) { return false; }
  bool publish(const char *, const char *, bool) { return false; }
  bool publish(const char *, const uint8_t *, unsigned, bool) { return false; }
  bool subscribe(const char *, int) { return false; }
  void loop() {}
};
