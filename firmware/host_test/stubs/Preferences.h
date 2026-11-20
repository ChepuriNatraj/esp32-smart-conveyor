#pragma once
#include "Arduino.h"
#include <map>
extern std::map<std::string, double> prefStore;
struct Preferences {
  bool begin(const char *, bool) { return true; }
  template <class T> T get(const char *k, T d) { auto it = prefStore.find(k); return it == prefStore.end() ? d : (T)it->second; }
  float getFloat(const char *k, float d) { return get<float>(k, d); }
  int getInt(const char *k, int d) { return get<int>(k, d); }
  uint32_t getUInt(const char *k, uint32_t d) { return get<uint32_t>(k, d); }
  uint8_t getUChar(const char *k, uint8_t d) { return get<uint8_t>(k, d); }
  void putFloat(const char *k, float v) { prefStore[k] = v; }
  void putInt(const char *k, int v) { prefStore[k] = v; }
  void putUInt(const char *k, uint32_t v) { prefStore[k] = v; }
  void putUChar(const char *k, uint8_t v) { prefStore[k] = v; }
};
