#define main fw_harness_main
#include "fw_harness.cpp"
#undef main

static int dchecks = 0;
static int dfail = 0;
#define DCHECK(cond, msg) do { dchecks++; if (!(cond)) { dfail++; printf("FAIL: %s (line %d)\n", msg, __LINE__); } else { printf("ok:   %s\n", msg); } } while (0)

static bool allFit(const OledFrame &f) {
  for (int r = 0; r < OLED_ROWS; r++) {
    if (strlen(f.row[r]) > OLED_COLS) return false;
  }
  return strlen(f.row[0]) > 0;
}

static Snapshot sample() {
  Snapshot s;
  memset(&s, 0, sizeof(s));
  s.state = ST_RUNNING;
  s.fault = F_NONE;
  s.motor[0].speed = 55;
  s.motor[1].speed = 70;
  s.motor[0].current = 0.46f;
  s.motor[1].current = 0.56f;
  s.tempValid = true;
  s.temp = 34.2f;
  s.hum = 51.0f;
  s.vib = 3.8f;
  s.count = 41;
  s.boot = 4;
  s.limits.temp = 45.0f;
  s.limits.current = 1.0f;
  s.limits.vib = 8.0f;
  return s;
}

int main() {
  printf("--- OLED layout\n");
  Snapshot s = sample();
  OledFrame f;
  bool fit = true;
  for (int page = 0; page < 4; page++) {
    buildFrame(s, page * OLED_PAGE_MS, f);
    fit = fit && allFit(f);
  }
  DCHECK(fit, "all four running pages fit the 21 character width");
  buildFrame(s, 0, f);
  DCHECK(strstr(f.row[0], "RUNNING") && strstr(f.row[0], "1/4"), "page 1 header shows state and page number");
  DCHECK(strstr(f.row[1], " 55%") && strstr(f.row[2], " 70%"), "page 1 shows both motor speeds");
  DCHECK(strstr(f.row[3], "41"), "page 1 shows the item count");
  buildFrame(s, 2 * OLED_PAGE_MS, f);
  DCHECK(strstr(f.row[1], "--") && strstr(f.row[2], "--"), "page 3 shows no Wi-Fi or MQTT when the link is down");
  buildFrame(s, 3 * OLED_PAGE_MS, f);
  DCHECK(strstr(f.row[1], "45") && strstr(f.row[2], "1.0"), "page 4 shows the safety limits");
  s.tempValid = false;
  buildFrame(s, 0, f);
  DCHECK(strstr(f.row[4], "--.-"), "missing temperature reading shows dashes");

  s = sample();
  s.state = ST_FAULT;
  s.fault = F_OVERCURRENT;
  s.faultMotor = 2;
  buildFrame(s, 0, f);
  DCHECK(allFit(f) && strstr(f.row[0], "OVERCURRENT") && strstr(f.row[1], "Motor 2"), "over-current fault names the fault and motor 2");
  DCHECK(strstr(f.row[4], "RESET"), "fault tells the operator to reset");
  s.fault = F_ESTOP;
  s.faultMotor = 0;
  buildFrame(s, 0, f);
  DCHECK(allFit(f) && strstr(f.row[4], "Release") && strstr(f.row[1], "Whole"), "E-stop fault asks to release the button");

  printf("--- OLED driver calls\n");
  oledLog = OledLog();
  oledValid = false;
  DCHECK(oledStart(), "display starts when the I2C address answers");
  Wire.present = false;
  DCHECK(!oledStart(), "display start fails and is retried later when nothing answers");
  Wire.present = true;
  oledStart();
  int base = oledLog.shows;
  s = sample();
  buildFrame(s, 0, f);
  drawFrame(f);
  DCHECK(oledLog.shows == base + 1 && oledLog.last[OLED_HEADER_H + 3].find("Motor 1") == 0, "first frame is drawn");
  drawFrame(f);
  DCHECK(oledLog.shows == base + 1, "an unchanged frame is not redrawn");
  s.motor[0].speed = 60;
  buildFrame(s, 0, f);
  drawFrame(f);
  DCHECK(oledLog.shows == base + 2, "a changed frame is redrawn");
  DCHECK(oledLog.maxY <= OLED_HEIGHT, "no text is drawn below the bottom edge");

  printf("\n%d display checks, %d failed\n", dchecks, dfail);
  return dfail ? 1 : 0;
}
