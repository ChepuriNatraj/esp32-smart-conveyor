#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <Preferences.h>
#include <Wire.h>
#include <stdarg.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "config.h"

enum State : uint8_t { ST_STOPPED, ST_RUNNING, ST_FAULT };
enum Fault : uint8_t { F_NONE, F_OVERTEMP, F_OVERCURRENT, F_VIBRATION, F_ESTOP, F_SENSOR };
enum CmdType : uint8_t { CMD_START, CMD_STOP, CMD_SPEED, CMD_RESET, CMD_LIMITS, CMD_CALIBRATE };

const char *const STATE_NAMES[] = {"STOPPED", "RUNNING", "FAULT"};
const char *const FAULT_NAMES[] = {"NONE", "OVERTEMP", "OVERCURRENT", "VIBRATION", "ESTOP", "SENSOR"};
const char *const CMD_NAMES[] = {"start", "stop", "speed", "reset", "limits", "calibrate"};

struct Limits {
  float temp;
  float current;
  float vib;
};

struct Cmd {
  CmdType type;
  int8_t motor;
  float a;
  float b;
  float c;
  uint32_t cid;
};

struct EventMsg {
  char level[8];
  char type[16];
  char text[72];
};

struct AckMsg {
  uint32_t cid;
  char cmd[12];
  int8_t motor;
  bool ok;
  char reason[64];
};

struct MotorState {
  bool running;
  int speed;
  float currentA;
  float offsetMv;
  uint32_t runStartMs;
  uint32_t overSinceMs;
  uint8_t sensorFails;
};

struct MotorSnap {
  bool running;
  int speed;
  float current;
  bool sensorOk;
};

struct Snapshot {
  State state;
  Fault fault;
  uint8_t faultMotor;
  MotorSnap motor[2];
  bool tempValid;
  float temp;
  float hum;
  float vib;
  uint32_t count;
  uint32_t boot;
  bool estop;
  Limits limits;
};

struct Button {
  uint8_t pin;
  bool raw;
  bool stable;
  bool longDone;
  uint32_t changeMs;
  uint32_t pressMs;
};

enum ButtonEdge : uint8_t { BTN_NONE, BTN_DOWN, BTN_UP, BTN_LONG };

DHT dht(PIN_DHT, DHT22);
Preferences prefs;
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
Adafruit_SSD1306 oled(OLED_WIDTH, OLED_HEIGHT, &Wire, -1);
volatile uint8_t netLevel = 0;

QueueHandle_t cmdQueue;
QueueHandle_t eventQueue;
QueueHandle_t ackQueue;
portMUX_TYPE snapMux = portMUX_INITIALIZER_UNLOCKED;
Snapshot snap;

volatile uint32_t irCount = 0;
volatile uint32_t irLastUs = 0;
volatile uint32_t vibPulses = 0;
volatile uint32_t vibLastUs = 0;
volatile bool telemetryNow = false;

MotorState mot[2];
Fault fault = F_NONE;
uint8_t faultMotor = 0;
Limits limits = {DEFAULT_LIMIT_TEMP_C, DEFAULT_LIMIT_CURRENT_A, DEFAULT_LIMIT_VIB_PER_S};
uint32_t bootId = 0;

float tempC = 0;
float humidity = 0;
bool tempValid = false;
float vibRate = 0;

uint32_t anyStartMs = 0;
uint32_t faultStartMs = 0;
uint32_t lastCurrentMs = 0;
uint32_t lastDhtMs = 0;
uint32_t lastVibMs = 0;
uint32_t lastVibPulses = 0;
uint8_t vibStrikes = 0;
uint8_t dhtFails = 0;

bool estopPressed = false;
bool estopRaw = false;
uint32_t estopChangeMs = 0;

Button btnStart = {PIN_BTN_START, false, false, false, 0, 0};
Button btnStop = {PIN_BTN_STOP, false, false, false, 0, 0};

void IRAM_ATTR onIrPulse() {
  uint32_t now = micros();
  if (now - irLastUs > IR_DEBOUNCE_US) {
    irCount++;
    irLastUs = now;
  }
}

void IRAM_ATTR onVibPulse() {
  uint32_t now = micros();
  if (now - vibLastUs > VIB_DEBOUNCE_US) {
    vibPulses++;
    vibLastUs = now;
  }
}

void pushEvent(const char *level, const char *type, const char *text) {
  EventMsg e;
  strlcpy(e.level, level, sizeof(e.level));
  strlcpy(e.type, type, sizeof(e.type));
  strlcpy(e.text, text, sizeof(e.text));
  xQueueSend(eventQueue, &e, 0);
}

void pushAck(const Cmd &c, bool ok, const char *reason) {
  if (c.cid == 0) return;
  AckMsg a;
  a.cid = c.cid;
  strlcpy(a.cmd, CMD_NAMES[c.type], sizeof(a.cmd));
  a.motor = c.motor;
  a.ok = ok;
  strlcpy(a.reason, reason, sizeof(a.reason));
  xQueueSend(ackQueue, &a, 0);
  telemetryNow = true;
}

bool anyRunning() {
  return mot[0].running || mot[1].running;
}

State deriveState() {
  if (fault != F_NONE) return ST_FAULT;
  return anyRunning() ? ST_RUNNING : ST_STOPPED;
}

uint32_t dutyValue(int pct) {
  float fraction = (pct / 100.0f) * MAX_DUTY_FRACTION;
  return (uint32_t)lroundf(fraction * ((1 << PWM_BITS) - 1));
}

void applyMotors() {
  bool live = fault == F_NONE && anyRunning();
  if (!live) {
    ledcWrite(PIN_PWMA, 0);
    ledcWrite(PIN_PWMB, 0);
    digitalWrite(PIN_AIN1, LOW);
    digitalWrite(PIN_AIN2, LOW);
    digitalWrite(PIN_STBY, LOW);
    return;
  }
  digitalWrite(PIN_AIN1, HIGH);
  digitalWrite(PIN_AIN2, LOW);
  digitalWrite(PIN_STBY, HIGH);
  ledcWrite(PIN_PWMA, mot[0].running ? dutyValue(mot[0].speed) : 0);
  ledcWrite(PIN_PWMB, mot[1].running ? dutyValue(mot[1].speed) : 0);
}

void persistFault() {
  prefs.putUChar("fault", (uint8_t)fault);
  prefs.putUChar("fmotor", faultMotor);
}

void trip(Fault f, uint8_t motorId, const char *text) {
  if (fault != F_NONE && !(f == F_ESTOP && fault != F_ESTOP)) return;
  fault = f;
  faultMotor = motorId;
  faultStartMs = millis();
  for (int i = 0; i < 2; i++) {
    mot[i].running = false;
    mot[i].overSinceMs = 0;
  }
  vibStrikes = 0;
  applyMotors();
  persistFault();
  pushEvent("fault", FAULT_NAMES[f], text);
  telemetryNow = true;
  Serial.printf("FAULT %s motor %u: %s\n", FAULT_NAMES[f], motorId, text);
}

bool motorSelected(int8_t target, int index) {
  return target == 0 || target == index + 1;
}

void markTransient(int index, uint32_t now) {
  mot[index].runStartMs = now;
  mot[index].overSinceMs = 0;
  anyStartMs = now;
  vibStrikes = 0;
}

void rejectCmd(const Cmd &c, const char *text) {
  pushEvent("warning", "REJECTED", text);
  pushAck(c, false, text);
}

void startMotors(const Cmd &c) {
  if (fault != F_NONE) {
    rejectCmd(c, "Start rejected: fault is latched, reset first");
    return;
  }
  if (estopPressed) {
    rejectCmd(c, "Start rejected: emergency stop is pressed");
    return;
  }
  if (tempValid && tempC >= limits.temp) {
    rejectCmd(c, "Start rejected: temperature above limit");
    return;
  }
  for (int i = 0; i < 2; i++) {
    if (motorSelected(c.motor, i) && ACS_PLAUSIBILITY_CHECK && mot[i].sensorFails >= ACS_FAIL_LIMIT) {
      rejectCmd(c, i == 0 ? "Start rejected: motor 1 current sensor invalid" : "Start rejected: motor 2 current sensor invalid");
      return;
    }
  }
  uint32_t now = millis();
  bool started = false;
  for (int i = 0; i < 2; i++) {
    if (motorSelected(c.motor, i) && !mot[i].running) {
      mot[i].running = true;
      markTransient(i, now);
      started = true;
    }
  }
  applyMotors();
  if (started) pushEvent("info", "START", c.motor == 0 ? "Conveyor started" : (c.motor == 1 ? "Motor 1 started" : "Motor 2 started"));
  pushAck(c, true, started ? "started" : "already running");
}

void stopMotors(const Cmd &c) {
  bool stopped = false;
  for (int i = 0; i < 2; i++) {
    if (motorSelected(c.motor, i) && mot[i].running) {
      mot[i].running = false;
      mot[i].overSinceMs = 0;
      stopped = true;
    }
  }
  applyMotors();
  if (stopped) pushEvent("info", "STOP", c.motor == 0 ? "Conveyor stopped" : (c.motor == 1 ? "Motor 1 stopped" : "Motor 2 stopped"));
  pushAck(c, true, stopped ? "stopped" : "already stopped");
}

void setSpeed(const Cmd &c) {
  int value = (int)lroundf(c.a);
  if (value < MIN_SPEED_PCT || value > 100) {
    rejectCmd(c, "Speed must be 20 to 100 percent");
    return;
  }
  uint32_t now = millis();
  for (int i = 0; i < 2; i++) {
    if (!motorSelected(c.motor, i)) continue;
    bool faster = value > mot[i].speed;
    mot[i].speed = value;
    if (mot[i].running && faster) markTransient(i, now);
  }
  prefs.putInt("spd1", mot[0].speed);
  prefs.putInt("spd2", mot[1].speed);
  applyMotors();
  pushEvent("info", "SPEED", "Speed changed");
  pushAck(c, true, "speed applied");
}

float readSensorMv(int pin, int samples) {
  uint32_t sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogReadMilliVolts(pin);
    delayMicroseconds(100);
  }
  return (sum / (float)samples) * ADC_DIVIDER_RATIO;
}

int currentPin(int index) {
  return index == 0 ? PIN_CURRENT_1 : PIN_CURRENT_2;
}

float readCurrentA(int index, float *rawMv) {
  float mv = readSensorMv(currentPin(index), CURRENT_SAMPLES);
  if (rawMv) *rawMv = mv;
  return fabsf(mv - mot[index].offsetMv) / ACS_MV_PER_A;
}

void calibrateCurrent(const Cmd &c) {
  if (anyRunning()) {
    rejectCmd(c, "Calibration needs the motors stopped");
    return;
  }
  char msg[64];
  float zero[2] = {mot[0].offsetMv, mot[1].offsetMv};
  for (int i = 0; i < 2; i++) {
    if (!motorSelected(c.motor, i)) continue;
    float mv = readSensorMv(currentPin(i), 500);
    if (mv < ACS_ZERO_MIN_MV || mv > ACS_ZERO_MAX_MV) {
      snprintf(msg, sizeof(msg), "Motor %d zero %.0f mV out of range, check sensor", i + 1, mv);
      rejectCmd(c, msg);
      return;
    }
    zero[i] = mv;
  }
  for (int i = 0; i < 2; i++) {
    if (!motorSelected(c.motor, i)) continue;
    mot[i].offsetMv = zero[i];
    mot[i].sensorFails = 0;
  }
  pushEvent("info", "CALIBRATE", "Current sensor zero set");
  pushAck(c, true, "zero set");
}

void loadSettings() {
  limits.temp = prefs.getFloat("lim_temp", DEFAULT_LIMIT_TEMP_C);
  limits.current = prefs.getFloat("lim_cur", DEFAULT_LIMIT_CURRENT_A);
  limits.vib = prefs.getFloat("lim_vib", DEFAULT_LIMIT_VIB_PER_S);
  if (limits.current > DRIVER_MAX_CONTINUOUS_A) limits.current = DRIVER_MAX_CONTINUOUS_A;
  mot[0].speed = constrain(prefs.getInt("spd1", DEFAULT_SPEED_PCT), MIN_SPEED_PCT, 100);
  mot[1].speed = constrain(prefs.getInt("spd2", DEFAULT_SPEED_PCT), MIN_SPEED_PCT, 100);
}

void saveLimits() {
  prefs.putFloat("lim_temp", limits.temp);
  prefs.putFloat("lim_cur", limits.current);
  prefs.putFloat("lim_vib", limits.vib);
}

void handleLimits(const Cmd &c) {
  bool changed = false;
  Limits next = limits;
  if (c.a > 0) {
    if (c.a < 30.0f || c.a > 100.0f) {
      rejectCmd(c, "Temperature limit must be 30 to 100 C");
      return;
    }
    next.temp = c.a;
    changed = true;
  }
  if (c.b > 0) {
    if (c.b < 0.2f || c.b > DRIVER_MAX_CONTINUOUS_A) {
      rejectCmd(c, "Current limit must be 0.2 A to the driver rating");
      return;
    }
    next.current = c.b;
    changed = true;
  }
  if (c.c > 0) {
    if (c.c < 1.0f || c.c > 50.0f) {
      rejectCmd(c, "Vibration limit must be 1 to 50 per s");
      return;
    }
    next.vib = c.c;
    changed = true;
  }
  if (changed) {
    limits = next;
    saveLimits();
    pushEvent("info", "LIMITS", "Safety limits updated");
  }
  pushAck(c, true, changed ? "limits applied" : "no change");
}

void handleReset(const Cmd &c) {
  if (estopPressed) {
    rejectCmd(c, "Reset rejected: release the emergency stop first");
    return;
  }
  if (fault == F_OVERTEMP && tempValid && tempC >= limits.temp - TEMP_RESET_MARGIN_C) {
    rejectCmd(c, "Reset rejected: motor still too hot");
    return;
  }
  if (fault == F_NONE) {
    pushAck(c, true, "no fault latched");
    return;
  }
  fault = F_NONE;
  faultMotor = 0;
  dhtFails = 0;
  for (int i = 0; i < 2; i++) {
    mot[i].running = false;
    mot[i].overSinceMs = 0;
  }
  persistFault();
  applyMotors();
  pushEvent("info", "RESET", "Fault cleared, conveyor stopped and ready");
  pushAck(c, true, "fault cleared");
}

void processCommands() {
  Cmd c;
  while (xQueueReceive(cmdQueue, &c, 0) == pdTRUE) {
    if (c.motor < 0 || c.motor > 2) {
      rejectCmd(c, "Unknown motor number");
      continue;
    }
    switch (c.type) {
      case CMD_START:
        startMotors(c);
        break;
      case CMD_STOP:
        stopMotors(c);
        break;
      case CMD_SPEED:
        setSpeed(c);
        break;
      case CMD_RESET:
        handleReset(c);
        break;
      case CMD_LIMITS:
        handleLimits(c);
        break;
      case CMD_CALIBRATE:
        calibrateCurrent(c);
        break;
    }
  }
}

void pollEstop(uint32_t now) {
  bool raw = digitalRead(PIN_ESTOP) == ESTOP_PRESSED_LEVEL;
  if (raw != estopRaw) {
    estopRaw = raw;
    estopChangeMs = now;
  }
  if (now - estopChangeMs >= ESTOP_DEBOUNCE_MS && estopPressed != estopRaw) {
    estopPressed = estopRaw;
    if (estopPressed) {
      trip(F_ESTOP, 0, "Emergency stop pressed");
    }
  }
}

ButtonEdge pollButton(Button &b, uint32_t now) {
  bool raw = digitalRead(b.pin) == LOW;
  if (raw != b.raw) {
    b.raw = raw;
    b.changeMs = now;
  }
  if (now - b.changeMs >= BTN_DEBOUNCE_MS && b.stable != b.raw) {
    b.stable = b.raw;
    if (b.stable) {
      b.pressMs = now;
      b.longDone = false;
      return BTN_DOWN;
    }
    return BTN_UP;
  }
  if (b.stable && !b.longDone && now - b.pressMs >= RESET_HOLD_MS) {
    b.longDone = true;
    return BTN_LONG;
  }
  return BTN_NONE;
}

void pollButtons(uint32_t now) {
  ButtonEdge s = pollButton(btnStart, now);
  ButtonEdge p = pollButton(btnStop, now);
  Cmd c = {CMD_STOP, 0, 0, 0, 0, 0};
  if (p == BTN_DOWN) {
    stopMotors(c);
    return;
  }
  if (s == BTN_UP && !btnStart.longDone) {
    c.type = CMD_START;
    startMotors(c);
  } else if (s == BTN_LONG) {
    c.type = CMD_RESET;
    handleReset(c);
  }
}

void checkOverCurrent(uint32_t now) {
  for (int i = 0; i < 2; i++) {
    MotorState &m = mot[i];
    if (!m.running || now - m.runStartMs < STARTUP_GRACE_MS) {
      m.overSinceMs = 0;
      continue;
    }
    if (m.currentA > limits.current * CURRENT_HARD_FACTOR) {
      trip(F_OVERCURRENT, i + 1, i == 0 ? "Motor 1 current far above limit, stall or jam" : "Motor 2 current far above limit, stall or jam");
      return;
    }
    if (m.currentA > limits.current) {
      if (m.overSinceMs == 0) m.overSinceMs = now;
      if (now - m.overSinceMs >= CURRENT_TRIP_MS) {
        trip(F_OVERCURRENT, i + 1, i == 0 ? "Motor 1 current above limit" : "Motor 2 current above limit");
        return;
      }
    } else {
      m.overSinceMs = 0;
    }
  }
}

void sampleCurrents(uint32_t now) {
  for (int i = 0; i < 2; i++) {
    float mv = 0;
    mot[i].currentA = readCurrentA(i, &mv);
    if (ACS_PLAUSIBILITY_CHECK) {
      bool bad = mv < ACS_VALID_MIN_MV || mv > ACS_VALID_MAX_MV;
      if (bad) {
        if (mot[i].sensorFails < 255) mot[i].sensorFails++;
        if (mot[i].sensorFails >= ACS_FAIL_LIMIT && mot[i].running) {
          trip(F_SENSOR, i + 1, i == 0 ? "Motor 1 current sensor not responding" : "Motor 2 current sensor not responding");
        }
      } else {
        mot[i].sensorFails = 0;
      }
    }
  }
  checkOverCurrent(now);
}

void readTemperature() {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (isnan(t) || isnan(h)) {
    if (dhtFails < 255) dhtFails++;
    if (dhtFails >= DHT_FAIL_LIMIT && anyRunning()) {
      trip(F_SENSOR, 0, "Temperature sensor not responding");
    }
    return;
  }
  dhtFails = 0;
  tempC = t;
  humidity = h;
  tempValid = true;
  if (anyRunning() && tempC >= limits.temp) {
    trip(F_OVERTEMP, 0, "Temperature reached the safety limit");
  }
}

void checkVibration(uint32_t now) {
  uint32_t pulses = vibPulses;
  uint32_t delta = pulses - lastVibPulses;
  lastVibPulses = pulses;
  float dt = (now - lastVibMs) / 1000.0f;
  lastVibMs = now;
  vibRate = dt > 0 ? delta / dt : 0;
  if (!anyRunning() || now - anyStartMs < STARTUP_GRACE_MS) {
    vibStrikes = 0;
    return;
  }
  if (vibRate > limits.vib) {
    vibStrikes++;
    if (vibStrikes >= VIB_TRIP_SAMPLES) {
      trip(F_VIBRATION, 0, "Abnormal vibration for several seconds");
    }
  } else {
    vibStrikes = 0;
  }
}

void updateIndicators(uint32_t now) {
  bool green = false;
  bool red = false;
  bool buzz = false;
  State st = deriveState();
  if (st == ST_RUNNING) {
    green = true;
  } else if (st == ST_STOPPED) {
    green = (now / 800) % 2 == 0;
  } else {
    red = true;
    if (now - faultStartMs < BUZZER_MAX_MS) buzz = (now / 250) % 2 == 0;
  }
  digitalWrite(PIN_LED_GREEN, green);
  digitalWrite(PIN_LED_RED, red);
  digitalWrite(PIN_BUZZER, buzz);
}

void updateSnapshot() {
  portENTER_CRITICAL(&snapMux);
  snap.state = deriveState();
  snap.fault = fault;
  snap.faultMotor = faultMotor;
  for (int i = 0; i < 2; i++) {
    snap.motor[i].running = mot[i].running;
    snap.motor[i].speed = mot[i].speed;
    snap.motor[i].current = mot[i].currentA;
    snap.motor[i].sensorOk = mot[i].sensorFails < ACS_FAIL_LIMIT;
  }
  snap.tempValid = tempValid;
  snap.temp = tempC;
  snap.hum = humidity;
  snap.vib = vibRate;
  snap.count = irCount;
  snap.boot = bootId;
  snap.estop = estopPressed;
  snap.limits = limits;
  portEXIT_CRITICAL(&snapMux);
}

void onMessage(char *topic, byte *payload, unsigned int length) {
  JsonDocument doc;
  if (deserializeJson(doc, payload, length)) return;
  const char *name = doc["cmd"] | "";
  Cmd c = {CMD_STOP, 0, 0, 0, 0, 0};
  c.motor = (int8_t)(doc["motor"] | 0);
  c.cid = doc["cid"] | 0u;
  if (!strcmp(name, "start")) {
    c.type = CMD_START;
  } else if (!strcmp(name, "stop")) {
    c.type = CMD_STOP;
  } else if (!strcmp(name, "speed")) {
    c.type = CMD_SPEED;
    c.a = doc["value"] | -1.0f;
  } else if (!strcmp(name, "reset")) {
    c.type = CMD_RESET;
  } else if (!strcmp(name, "limits")) {
    c.type = CMD_LIMITS;
    c.a = doc["temp"] | 0.0f;
    c.b = doc["current"] | 0.0f;
    c.c = doc["vib"] | 0.0f;
  } else if (!strcmp(name, "calibrate")) {
    c.type = CMD_CALIBRATE;
  } else {
    return;
  }
  xQueueSend(cmdQueue, &c, 0);
}

void publishTelemetry() {
  Snapshot s;
  portENTER_CRITICAL(&snapMux);
  s = snap;
  portEXIT_CRITICAL(&snapMux);
  JsonDocument doc;
  doc["state"] = STATE_NAMES[s.state];
  doc["fault"] = FAULT_NAMES[s.fault];
  doc["fault_motor"] = s.faultMotor;
  int speedSum = 0;
  int speedRunning = 0;
  float currentSum = 0;
  for (int i = 0; i < 2; i++) {
    currentSum += s.motor[i].current;
    if (s.motor[i].running) {
      speedSum += s.motor[i].speed;
      speedRunning++;
    }
  }
  int idleSpeed = s.motor[0].speed > s.motor[1].speed ? s.motor[0].speed : s.motor[1].speed;
  doc["speed"] = speedRunning ? speedSum / speedRunning : idleSpeed;
  if (s.tempValid) {
    doc["temp"] = serialized(String(s.temp, 1));
    doc["hum"] = serialized(String(s.hum, 1));
  }
  doc["current"] = serialized(String(currentSum, 3));
  doc["vib"] = serialized(String(s.vib, 1));
  doc["count"] = s.count;
  doc["boot"] = s.boot;
  doc["estop"] = s.estop;
  doc["rssi"] = WiFi.RSSI();
  doc["uptime"] = millis() / 1000;
  JsonArray motors = doc["motors"].to<JsonArray>();
  for (int i = 0; i < 2; i++) {
    JsonObject m = motors.add<JsonObject>();
    m["id"] = i + 1;
    m["state"] = s.state == ST_FAULT ? "FAULT" : (s.motor[i].running ? "RUNNING" : "STOPPED");
    m["speed"] = s.motor[i].speed;
    m["duty"] = s.motor[i].running ? (int)lroundf(s.motor[i].speed * MAX_DUTY_FRACTION) : 0;
    m["current"] = serialized(String(s.motor[i].current, 3));
    m["sensor_ok"] = s.motor[i].sensorOk;
  }
  JsonObject lim = doc["limits"].to<JsonObject>();
  lim["temp"] = s.limits.temp;
  lim["current"] = s.limits.current;
  lim["vib"] = s.limits.vib;
  char buf[TELEMETRY_JSON_BYTES];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  mqtt.publish(TOPIC_TELEMETRY, (const uint8_t *)buf, n, false);
}

void publishEvents() {
  EventMsg e;
  while (xQueueReceive(eventQueue, &e, 0) == pdTRUE) {
    JsonDocument doc;
    doc["level"] = e.level;
    doc["type"] = e.type;
    doc["message"] = e.text;
    char buf[192];
    size_t n = serializeJson(doc, buf, sizeof(buf));
    mqtt.publish(TOPIC_EVENT, (const uint8_t *)buf, n, false);
  }
}

void publishAcks() {
  AckMsg a;
  while (xQueueReceive(ackQueue, &a, 0) == pdTRUE) {
    JsonDocument doc;
    doc["cid"] = a.cid;
    doc["cmd"] = a.cmd;
    doc["motor"] = a.motor;
    doc["ok"] = a.ok;
    doc["reason"] = a.reason;
    char buf[256];
    size_t n = serializeJson(doc, buf, sizeof(buf));
    mqtt.publish(TOPIC_ACK, (const uint8_t *)buf, n, false);
  }
}

bool connectMqtt() {
  bool ok;
  if (strlen(MQTT_USER) > 0) {
    ok = mqtt.connect(DEVICE_ID, MQTT_USER, MQTT_PASS, TOPIC_STATUS, 1, true, "offline");
  } else {
    ok = mqtt.connect(DEVICE_ID, nullptr, nullptr, TOPIC_STATUS, 1, true, "offline");
  }
  if (!ok) return false;
  mqtt.publish(TOPIC_STATUS, "online", true);
  mqtt.subscribe(TOPIC_CMD, 1);
  pushEvent("info", "ONLINE", "Controller connected to broker");
  return true;
}

void networkTask(void *) {
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
  mqtt.setBufferSize(MQTT_BUFFER_BYTES);
  mqtt.setSocketTimeout(2);
  uint32_t lastWifiTry = 0;
  uint32_t lastMqttTry = 0;
  uint32_t lastPublish = 0;
  for (;;) {
    uint32_t now = millis();
    if (WiFi.status() != WL_CONNECTED) {
      if (now - lastWifiTry > WIFI_RETRY_MS) {
        lastWifiTry = now;
        WiFi.disconnect();
        WiFi.begin(WIFI_SSID, WIFI_PASS);
      }
    } else if (!mqtt.connected()) {
      if (now - lastMqttTry > MQTT_RETRY_MS) {
        lastMqttTry = now;
        connectMqtt();
      }
    } else {
      mqtt.loop();
      publishEvents();
      publishAcks();
      if (telemetryNow || now - lastPublish >= TELEMETRY_PERIOD_MS) {
        telemetryNow = false;
        lastPublish = now;
        publishTelemetry();
      }
    }
    netLevel = WiFi.status() == WL_CONNECTED ? (mqtt.connected() ? 2 : 1) : 0;
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

const char *const FAULT_LONG[] = {"", "OVERTEMP", "OVERCURRENT", "VIBRATION", "E-STOP", "SENSOR"};
const char *const STATE_LONG[] = {"STOPPED", "RUNNING", "FAULT"};

struct OledFrame {
  char row[OLED_ROWS][OLED_COLS + 1];
};

OledFrame oledShown;
bool oledValid = false;

void oledSet(OledFrame &f, uint8_t row, const char *fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(f.row[row], OLED_COLS + 1, fmt, ap);
  va_end(ap);
}

void buildFrame(const Snapshot &s, uint32_t now, OledFrame &f) {
  memset(&f, 0, sizeof(f));
  char t[12];
  char h[12];
  if (s.tempValid) {
    snprintf(t, sizeof(t), "%.1f", s.temp);
    snprintf(h, sizeof(h), "%.0f", s.hum);
  } else {
    strlcpy(t, "--.-", sizeof(t));
    strlcpy(h, "--", sizeof(h));
  }

  if (s.state == ST_FAULT) {
    oledSet(f, 0, "FAULT %s", FAULT_LONG[s.fault]);
    if (s.faultMotor) {
      oledSet(f, 1, "Motor %u", s.faultMotor);
    } else {
      oledSet(f, 1, "Whole conveyor");
    }
    oledSet(f, 2, "Temperature %s C", t);
    oledSet(f, 3, "I1 %.2f  I2 %.2f A", s.motor[0].current, s.motor[1].current);
    oledSet(f, 4, "%s", s.fault == F_ESTOP ? "Release the E-stop" : "Press RESET to clear");
    return;
  }

  uint8_t page = (now / OLED_PAGE_MS) % 4;
  oledSet(f, 0, "%s  %u/4", STATE_LONG[s.state], page + 1);
  if (page == 0) {
    oledSet(f, 1, "Motor 1 %3d%%  %.2fA", s.motor[0].speed, s.motor[0].current);
    oledSet(f, 2, "Motor 2 %3d%%  %.2fA", s.motor[1].speed, s.motor[1].current);
    oledSet(f, 3, "Items %lu", (unsigned long)(s.count % 1000000UL));
    oledSet(f, 4, "Temperature %s C", t);
  } else if (page == 1) {
    oledSet(f, 1, "Current 1 %.2f A", s.motor[0].current);
    oledSet(f, 2, "Current 2 %.2f A", s.motor[1].current);
    oledSet(f, 3, "Vibration %.1f /s", s.vib);
    oledSet(f, 4, "Humidity %s %%", h);
  } else if (page == 2) {
    uint8_t net = netLevel;
    oledSet(f, 1, "Wi-Fi  %s", net >= 1 ? "OK" : "--");
    oledSet(f, 2, "MQTT   %s", net >= 2 ? "OK" : "--");
    oledSet(f, 3, "Boot %lu", (unsigned long)s.boot);
    oledSet(f, 4, "E-stop %s", s.estop ? "PRESSED" : "released");
  } else {
    oledSet(f, 1, "Temp limit %.0f C", s.limits.temp);
    oledSet(f, 2, "Current limit %.1f A", s.limits.current);
    oledSet(f, 3, "Vibration %.0f /s", s.limits.vib);
  }
}

void drawFrame(const OledFrame &f) {
  if (oledValid && memcmp(&f, &oledShown, sizeof(f)) == 0) return;
  oled.clearDisplay();
  oled.fillRect(0, 0, OLED_WIDTH, OLED_HEADER_H, SSD1306_WHITE);
  oled.setTextSize(1);
  oled.setTextColor(SSD1306_BLACK);
  oled.setCursor(1, 1);
  oled.print(f.row[0]);
  oled.setTextColor(SSD1306_WHITE);
  for (uint8_t r = 1; r < OLED_ROWS; r++) {
    int y = OLED_HEADER_H + 3 + (r - 1) * OLED_LINE_H;
    if (y + 8 > OLED_HEIGHT) break;
    oled.setCursor(0, y);
    oled.print(f.row[r]);
  }
  oled.display();
  memcpy(&oledShown, &f, sizeof(f));
  oledValid = true;
}

bool oledStart() {
  Wire.beginTransmission(OLED_ADDR);
  if (Wire.endTransmission() != 0) return false;
  if (!oled.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR, false, false)) return false;
  oled.clearDisplay();
  oled.display();
  oledValid = false;
  return true;
}

void displayTask(void *) {
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(OLED_I2C_HZ);
  Wire.setTimeOut(OLED_I2C_TIMEOUT_MS);
  bool ready = false;
  uint32_t lastTry = (uint32_t)(0 - OLED_RETRY_MS);
  uint32_t lastDraw = 0;
  for (;;) {
    uint32_t now = millis();
    if (!ready) {
      if (now - lastTry >= OLED_RETRY_MS) {
        lastTry = now;
        ready = oledStart();
        if (ready) {
          OledFrame splash;
          memset(&splash, 0, sizeof(splash));
          oledSet(splash, 0, "SMART CONVEYOR");
          oledSet(splash, 1, "Starting...");
          drawFrame(splash);
          vTaskDelay(pdMS_TO_TICKS(OLED_SPLASH_MS));
        } else {
          Serial.println("OLED not found on I2C");
        }
      }
    } else if (now - lastDraw >= OLED_PERIOD_MS) {
      lastDraw = now;
      Snapshot s;
      portENTER_CRITICAL(&snapMux);
      s = snap;
      portEXIT_CRITICAL(&snapMux);
      OledFrame f;
      buildFrame(s, now, f);
      drawFrame(f);
    }
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

void restoreFault() {
  uint8_t stored = prefs.getUChar("fault", F_NONE);
  if (stored == F_NONE || stored > F_SENSOR) return;
  fault = (Fault)stored;
  faultMotor = prefs.getUChar("fmotor", 0);
  faultStartMs = millis();
  pushEvent("fault", FAULT_NAMES[fault], "Fault restored after restart, reset required");
}

void setup() {
  pinMode(PIN_STBY, OUTPUT);
  digitalWrite(PIN_STBY, LOW);
  pinMode(PIN_AIN1, OUTPUT);
  pinMode(PIN_AIN2, OUTPUT);
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, LOW);
  ledcAttach(PIN_PWMA, PWM_FREQ_HZ, PWM_BITS);
  ledcAttach(PIN_PWMB, PWM_FREQ_HZ, PWM_BITS);
  ledcWrite(PIN_PWMA, 0);
  ledcWrite(PIN_PWMB, 0);

  Serial.begin(115200);

  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_ESTOP, INPUT_PULLUP);
  pinMode(PIN_IR, INPUT_PULLUP);
  pinMode(PIN_VIB, INPUT);
  pinMode(PIN_BTN_START, INPUT_PULLUP);
  pinMode(PIN_BTN_STOP, INPUT);
  analogSetPinAttenuation(PIN_CURRENT_1, ADC_11db);
  analogSetPinAttenuation(PIN_CURRENT_2, ADC_11db);

  memset(mot, 0, sizeof(mot));
  for (int i = 0; i < 2; i++) mot[i].offsetMv = 2500.0f;

  prefs.begin("conveyor", false);
  loadSettings();
  bootId = prefs.getUInt("boot", 0) + 1;
  prefs.putUInt("boot", bootId);

  dht.begin();

  cmdQueue = xQueueCreate(8, sizeof(Cmd));
  eventQueue = xQueueCreate(16, sizeof(EventMsg));
  ackQueue = xQueueCreate(16, sizeof(AckMsg));

  attachInterrupt(digitalPinToInterrupt(PIN_IR), onIrPulse, FALLING);
  attachInterrupt(digitalPinToInterrupt(PIN_VIB), onVibPulse, RISING);

  for (int i = 0; i < 2; i++) {
    float mv = readSensorMv(currentPin(i), 500);
    if (mv >= ACS_ZERO_MIN_MV && mv <= ACS_ZERO_MAX_MV) mot[i].offsetMv = mv;
  }

  estopRaw = digitalRead(PIN_ESTOP) == ESTOP_PRESSED_LEVEL;
  estopPressed = estopRaw;
  lastVibMs = millis();
  restoreFault();
  if (estopPressed) trip(F_ESTOP, 0, "Emergency stop pressed at power up");

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);

  updateSnapshot();
  if (LOOP_WDT_ENABLE) enableLoopWDT();
  xTaskCreatePinnedToCore(networkTask, "net", 8192, nullptr, 1, nullptr, 0);
  xTaskCreatePinnedToCore(displayTask, "oled", 6144, nullptr, 1, nullptr, 0);
}

void loop() {
  uint32_t now = millis();

  processCommands();
  pollEstop(now);
  if (BTN_ENABLE) pollButtons(now);

  if (now - lastCurrentMs >= CURRENT_PERIOD_MS) {
    lastCurrentMs = now;
    sampleCurrents(now);
  }

  if (now - lastDhtMs >= DHT_PERIOD_MS) {
    lastDhtMs = now;
    readTemperature();
  }

  if (now - lastVibMs >= 1000) {
    checkVibration(now);
  }

  updateIndicators(now);
  updateSnapshot();
  delay(2);
}
