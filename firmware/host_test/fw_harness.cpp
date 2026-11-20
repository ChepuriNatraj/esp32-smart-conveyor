#include "Arduino.h"
#include "WiFi.h"
#include "Wire.h"
#include "ArduinoJson.h"
#include <deque>
#include <vector>
#include <map>
#include <cstdlib>

static uint32_t fakeMs = 1000;
static int pinIn[64];
static int pinOut[64];
static uint32_t duty[64];
static uint32_t adcMv[64];
std::map<std::string, double> prefStore;
float dhtTemp = 28.0f;
float dhtHum = 50.0f;
struct Q {
  std::deque<std::vector<uint8_t>> items;
  size_t size;
};
static std::vector<Q> queues;
SerialStub Serial;
WiFiStub WiFi;
WireStub Wire;

void pinMode(int, int) {}
void digitalWrite(int p, int v) { pinOut[p] = v; }
int digitalRead(int p) { return pinIn[p]; }
uint32_t millis() { return fakeMs; }
uint32_t micros() { return fakeMs * 1000; }
void delay(uint32_t n) { fakeMs += n; }
void delayMicroseconds(uint32_t) {}
uint32_t analogReadMilliVolts(int p) { return adcMv[p]; }
void analogSetPinAttenuation(int, int) {}
bool ledcAttach(int, int, int) { return true; }
void ledcWrite(int p, uint32_t v) { duty[p] = v; }
void attachInterrupt(int, void (*)(), int) {}
int digitalPinToInterrupt(int p) { return p; }
size_t strlcpy(char *d, const char *s, size_t n) {
  size_t l = strlen(s);
  if (n) {
    size_t c = l >= n ? n - 1 : l;
    memcpy(d, s, c);
    d[c] = 0;
  }
  return l;
}
QueueHandle_t xQueueCreate(int, int sz) {
  queues.push_back(Q{{}, (size_t)sz});
  return (QueueHandle_t)(intptr_t)queues.size();
}
int xQueueSend(QueueHandle_t h, const void *item, int) {
  Q &q = queues[(intptr_t)h - 1];
  q.items.emplace_back((const uint8_t *)item, (const uint8_t *)item + q.size);
  return 1;
}
int xQueueReceive(QueueHandle_t h, void *item, int) {
  Q &q = queues[(intptr_t)h - 1];
  if (q.items.empty()) return 0;
  memcpy(item, q.items.front().data(), q.size);
  q.items.pop_front();
  return 1;
}
void portENTER_CRITICAL(portMUX_TYPE *) {}
void portEXIT_CRITICAL(portMUX_TYPE *) {}
void xTaskCreatePinnedToCore(void (*)(void *), const char *, int, void *, int, void *, int) {}
void vTaskDelay(int) {}
size_t serializeJson(JsonDocument &, char *, size_t) { return 0; }
bool enableLoopWDT() { return true; }

#include "conveyor_esp32.ino"

static int failures = 0;
static int checks = 0;
#define CHECK(cond, msg) do { checks++; if (!(cond)) { failures++; printf("FAIL: %s (line %d)\n", msg, __LINE__); } else { printf("ok:   %s\n", msg); } } while (0)

static void run(uint32_t ms) {
  uint32_t end = fakeMs + ms;
  while (fakeMs < end) loop();
}

static void setCurrent(int motor, float amps) {
  float outMv = 2500.0f + 185.0f * amps;
  adcMv[motor == 1 ? PIN_CURRENT_1 : PIN_CURRENT_2] = (uint32_t)(outMv / 1.5f);
}

static void sendCmd(CmdType t, int motor, float a = 0, float b = 0, float c = 0, uint32_t cid = 0) {
  Cmd cm = {t, (int8_t)motor, a, b, c, cid};
  xQueueSend(cmdQueue, &cm, 0);
}

static bool lastAck(AckMsg &out) {
  bool got = false;
  AckMsg a;
  while (xQueueReceive(ackQueue, &a, 0) == 1) {
    out = a;
    got = true;
  }
  return got;
}

static void world() {
  fault = F_NONE;
  faultMotor = 0;
  estopPressed = false;
  estopRaw = false;
  tempValid = false;
  dhtFails = 0;
  vibPulses = 0;
  lastVibPulses = 0;
  vibStrikes = 0;
  prefStore.clear();
  queues.clear();
  memset(pinIn, 0, sizeof(pinIn));
  pinIn[PIN_BTN_START] = 1;
  pinIn[PIN_BTN_STOP] = 1;
  pinIn[PIN_IR] = 1;
  pinIn[PIN_ESTOP] = LOW;
  btnStart = {PIN_BTN_START, false, false, false, 0, 0};
  btnStop = {PIN_BTN_STOP, false, false, false, 0, 0};
  setCurrent(1, 0);
  setCurrent(2, 0);
  dhtTemp = 28.0f;
  lastCurrentMs = 0;
  lastDhtMs = 0;
  lastVibMs = fakeMs;
  setup();
  run(2500);
}

static uint32_t full(int pct) { return dutyValue(pct); }

int main() {
  printf("--- start, independent speeds, acks\n");
  world();
  sendCmd(CMD_START, 0, 0, 0, 0, 11);
  run(50);
  AckMsg a;
  CHECK(lastAck(a) && a.cid == 11 && a.ok, "start both acked");
  CHECK(pinOut[PIN_STBY] == HIGH && pinOut[PIN_AIN1] == HIGH && pinOut[PIN_AIN2] == LOW, "driver enabled, shared direction pins set");
  CHECK(duty[PIN_PWMA] == full(60) && duty[PIN_PWMB] == full(60), "both channels at default 60 percent");
  sendCmd(CMD_SPEED, 2, 70, 0, 0, 12);
  run(50);
  CHECK(lastAck(a) && a.cid == 12 && a.ok && a.motor == 2, "motor 2 speed acked");
  CHECK(duty[PIN_PWMA] == full(60) && duty[PIN_PWMB] == full(70), "only motor 2 PWM changed 60 to 70");
  sendCmd(CMD_SPEED, 1, 40, 0, 0, 13);
  run(50);
  CHECK(duty[PIN_PWMA] == full(40) && duty[PIN_PWMB] == full(70), "motor 1 now 40, motor 2 still 70");
  sendCmd(CMD_SPEED, 1, 10, 0, 0, 14);
  run(50);
  CHECK(lastAck(a) && a.cid == 14 && !a.ok && duty[PIN_PWMA] == full(40), "out of range speed rejected, duty unchanged");
  sendCmd(CMD_STOP, 1, 0, 0, 0, 15);
  run(50);
  CHECK(duty[PIN_PWMA] == 0 && duty[PIN_PWMB] == full(70) && pinOut[PIN_STBY] == HIGH, "motor 1 stopped alone, motor 2 keeps running");
  sendCmd(CMD_STOP, 0, 0, 0, 0, 16);
  run(50);
  CHECK(pinOut[PIN_STBY] == LOW && duty[PIN_PWMB] == 0 && deriveState() == ST_STOPPED, "stop both puts driver in standby");

  printf("--- per-motor overcurrent stops both and names the motor\n");
  world();
  sendCmd(CMD_START, 0);
  run(2000);
  setCurrent(2, 2.0f);
  run(400);
  CHECK(fault == F_OVERCURRENT && faultMotor == 2, "motor 2 hard overcurrent latched, motor 2 blamed");
  CHECK(duty[PIN_PWMA] == 0 && duty[PIN_PWMB] == 0 && pinOut[PIN_STBY] == LOW, "both motors off and driver in standby");
  CHECK(prefStore["fault"] == F_OVERCURRENT && prefStore["fmotor"] == 2, "fault written to flash");
  setCurrent(2, 0);
  run(1000);
  CHECK(fault == F_OVERCURRENT, "fault stays latched when the current falls");
  sendCmd(CMD_START, 0, 0, 0, 0, 21);
  run(50);
  CHECK(lastAck(a) && !a.ok && !mot[0].running && !mot[1].running, "start refused while latched");
  sendCmd(CMD_RESET, 0, 0, 0, 0, 22);
  run(50);
  CHECK(lastAck(a) && a.ok && fault == F_NONE && !mot[0].running, "explicit reset clears the latch and stays stopped");
  CHECK(prefStore["fault"] == F_NONE, "flash latch cleared");

  printf("--- sustained overcurrent needs 0.5 s, grace skips the start surge\n");
  world();
  sendCmd(CMD_START, 1);
  run(100);
  setCurrent(1, 1.3f);
  run(1000);
  CHECK(fault == F_NONE, "surge during the 1.5 s start grace does not trip");
  world();
  sendCmd(CMD_START, 1);
  run(2000);
  setCurrent(1, 1.2f);
  run(300);
  CHECK(fault == F_NONE, "1.2 A on motor 1 not tripped before 0.5 s");
  run(500);
  CHECK(fault == F_OVERCURRENT && faultMotor == 1, "1.2 A sustained trips motor 1");
  world();
  sendCmd(CMD_START, 1);
  run(2000);
  setCurrent(2, 1.4f);
  run(2000);
  CHECK(fault == F_NONE, "motor 2 overcurrent is ignored while motor 2 is stopped");

  printf("--- speed increase restarts grace, decrease does not\n");
  world();
  sendCmd(CMD_START, 0);
  run(2000);
  sendCmd(CMD_SPEED, 1, 90);
  run(50);
  setCurrent(1, 1.3f);
  run(700);
  CHECK(fault == F_NONE, "surge right after a speed increase is tolerated");

  printf("--- emergency stop\n");
  world();
  sendCmd(CMD_START, 0);
  run(500);
  pinIn[PIN_ESTOP] = HIGH;
  run(100);
  CHECK(fault == F_ESTOP && pinOut[PIN_STBY] == LOW, "e-stop contact opening stops both within 100 ms");
  sendCmd(CMD_RESET, 0, 0, 0, 0, 31);
  run(50);
  CHECK(lastAck(a) && !a.ok && fault == F_ESTOP, "reset refused while e-stop pressed");
  pinIn[PIN_ESTOP] = LOW;
  run(100);
  CHECK(fault == F_ESTOP, "releasing e-stop alone does not restart anything");
  sendCmd(CMD_RESET, 0, 0, 0, 0, 32);
  run(50);
  CHECK(lastAck(a) && a.ok && fault == F_NONE, "reset accepted after release");
  world();
  pinIn[PIN_ESTOP] = HIGH;
  setup();
  CHECK(fault == F_ESTOP, "e-stop already pressed at power up latches a fault");

  printf("--- temperature, vibration, sensor failures\n");
  world();
  sendCmd(CMD_START, 0);
  run(2500);
  dhtTemp = 46.0f;
  run(2500);
  CHECK(fault == F_OVERTEMP && deriveState() == ST_FAULT, "over temperature trips");
  sendCmd(CMD_RESET, 0, 0, 0, 0, 41);
  run(50);
  CHECK(lastAck(a) && !a.ok && fault == F_OVERTEMP, "reset refused while still hot");
  dhtTemp = 30.0f;
  run(2500);
  sendCmd(CMD_RESET, 0, 0, 0, 0, 42);
  run(50);
  CHECK(lastAck(a) && a.ok && fault == F_NONE, "reset accepted once cooled");
  world();
  sendCmd(CMD_START, 0);
  run(2000);
  for (int s = 0; s < 4 && fault == F_NONE; s++) {
    vibPulses += 20;
    run(1000);
  }
  CHECK(fault == F_VIBRATION, "vibration above limit for 3 s trips");
  world();
  sendCmd(CMD_START, 0);
  run(500);
  dhtTemp = NAN;
  run(12000);
  CHECK(fault == F_SENSOR && faultMotor == 0, "dead temperature sensor trips while running");

  printf("--- current sensor plausibility\n");
  world();
  adcMv[PIN_CURRENT_2] = 0;
  run(1500);
  sendCmd(CMD_START, 2, 0, 0, 0, 51);
  run(50);
  CHECK(lastAck(a) && !a.ok && !mot[1].running, "motor 2 start refused with a dead current sensor");
  sendCmd(CMD_START, 1, 0, 0, 0, 52);
  run(50);
  CHECK(lastAck(a) && a.ok && mot[0].running, "motor 1 can still start");
  world();
  sendCmd(CMD_START, 0);
  run(500);
  adcMv[PIN_CURRENT_1] = 4000;
  run(1500);
  CHECK(fault == F_SENSOR && faultMotor == 1, "current sensor going out of range while running trips, motor 1 blamed");

  printf("--- physical buttons work with no network\n");
  world();
  pinIn[PIN_BTN_START] = 0;
  run(100);
  pinIn[PIN_BTN_START] = 1;
  run(100);
  CHECK(mot[0].running && mot[1].running, "START button starts both motors");
  pinIn[PIN_BTN_STOP] = 0;
  run(100);
  pinIn[PIN_BTN_STOP] = 1;
  run(100);
  CHECK(!mot[0].running && !mot[1].running && pinOut[PIN_STBY] == LOW, "STOP button stops both motors");
  world();
  sendCmd(CMD_START, 0);
  run(500);
  setCurrent(1, 2.0f);
  run(2000);
  CHECK(fault == F_OVERCURRENT, "fault latched for button test");
  setCurrent(1, 0);
  pinIn[PIN_BTN_START] = 0;
  run(500);
  pinIn[PIN_BTN_START] = 1;
  run(100);
  CHECK(fault == F_OVERCURRENT && !mot[0].running, "short START press cannot clear or restart a latched fault");
  pinIn[PIN_BTN_START] = 0;
  run(3200);
  pinIn[PIN_BTN_START] = 1;
  run(100);
  CHECK(fault == F_NONE && !mot[0].running && !mot[1].running, "holding START 3 s resets the fault and leaves the belt stopped");

  printf("--- latched fault survives a restart\n");
  world();
  sendCmd(CMD_START, 0);
  run(500);
  setCurrent(2, 2.0f);
  run(2000);
  CHECK(fault == F_OVERCURRENT, "tripped");
  fault = F_NONE;
  faultMotor = 0;
  restoreFault();
  CHECK(fault == F_OVERCURRENT && faultMotor == 2, "fault restored from flash after reboot");

  printf("--- limits\n");
  world();
  sendCmd(CMD_LIMITS, 0, 0, 3.0f, 0, 61);
  run(50);
  CHECK(lastAck(a) && !a.ok && limits.current == DEFAULT_LIMIT_CURRENT_A, "current limit above the driver rating refused");
  sendCmd(CMD_LIMITS, 0, 0, 0.8f, 0, 62);
  run(50);
  CHECK(lastAck(a) && a.ok && limits.current == 0.8f, "valid current limit applied");

  printf("--- boot counter\n");
  CHECK(bootId >= 1, "boot id incremented");

  printf("\n%d checks, %d failed\n", checks, failures);
  return failures ? 1 : 0;
}
