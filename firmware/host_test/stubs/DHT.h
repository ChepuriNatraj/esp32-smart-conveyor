#pragma once
#define DHT22 22
extern float dhtTemp;
extern float dhtHum;
struct DHT {
  DHT(int, int) {}
  void begin() {}
  float readTemperature() { return dhtTemp; }
  float readHumidity() { return dhtHum; }
};
