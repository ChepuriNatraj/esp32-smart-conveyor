#pragma once
#include "Arduino.h"
struct JsonVariant {
  template <class T> JsonVariant &operator=(T) { return *this; }
  template <class T> T operator|(T d) const { return d; }
  const char *operator|(const char *d) const { return d; }
  JsonVariant operator[](const char *) const { return {}; }
  template <class T> T to() { return T(); }
  template <class T> T add() { return T(); }
};
struct JsonObject : JsonVariant {};
struct JsonArray : JsonVariant {};
struct JsonDocument : JsonVariant {};
template <class T> int deserializeJson(JsonDocument &, T *, unsigned) { return 0; }
size_t serializeJson(JsonDocument &, char *, size_t);
inline String serialized(String s) { return s; }
