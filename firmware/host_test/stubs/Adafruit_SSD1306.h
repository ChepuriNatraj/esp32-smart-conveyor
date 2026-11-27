#pragma once
#include <map>
#include <string>
#include "Arduino.h"
#include "Wire.h"
#define SSD1306_SWITCHCAPVCC 2
#define SSD1306_WHITE 1
#define SSD1306_BLACK 0

struct OledLog {
  int shows = 0;
  int clears = 0;
  int maxY = 0;
  std::map<int, std::string> rows;
  std::map<int, std::string> last;
};
inline OledLog oledLog;

struct Adafruit_SSD1306 {
  int cy = 0;
  Adafruit_SSD1306(int, int, WireStub *, int) {}
  bool begin(int, int, bool, bool) { return true; }
  void clearDisplay() {
    oledLog.clears++;
    oledLog.rows.clear();
  }
  void display() {
    oledLog.shows++;
    oledLog.last = oledLog.rows;
  }
  void fillRect(int, int, int, int, int) {}
  void setTextSize(int) {}
  void setTextColor(int) {}
  void setCursor(int, int y) { cy = y; }
  size_t print(const char *t) {
    oledLog.rows[cy] += t;
    if (cy + 8 > oledLog.maxY) oledLog.maxY = cy + 8;
    return strlen(t);
  }
};
