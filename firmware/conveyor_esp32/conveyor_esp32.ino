#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <Preferences.h>
#include <Wire.h>
#include <hd44780.h>
#include <hd44780ioClass/hd44780_I2Cexp.h>
#include "config.h"

enum State : uint8_t { ST_STOPPED, ST_RUNNING, ST_FAULT };
enum Fault : uint8_t { F_NONE, F_OVERTEMP, F_OVERCURRENT, F_VIBRATION, F_ESTOP, F_SENSOR };
enum CmdType : uint8_t { CMD_START, CMD_STOP, CMD_SPEED, CMD_RESET, CMD_LIMITS, CMD_CALIBRATE };

const char *const STATE_NAMES[] = {"STOPPED", "RUNNING", "FAULT"};
const char *const FAULT_NAMES[] = {"NONE", "OVERTEMP", "OVERCURRENT", "VIBRATION", "ESTOP", "SENSOR"};

struct Limits {
  float temp;
  float current;
  float vib;
};

struct Cmd {
  CmdType type;
  float a;
  float b;
  float c;
};

struct EventMsg {
  char level[8];
  char type[16];
  char text[72];
};

struct Snapshot {
  State state;
  Fault fault;
  int speed;
  bool tempValid;
  float temp;
  float hum;
  float current;
  float vib;
  uint32_t count;
  bool estop;
  Limits limits;
};

DHT dht(PIN_DHT, DHT22);
Preferences prefs;
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
hd44780_I2Cexp lcd;
char lcdShown[LCD_ROWS][LCD_COLS + 1];
volatile uint8_t netLevel = 0;

QueueHandle_t cmdQueue;
QueueHandle_t eventQueue;
portMUX_TYPE snapMux = portMUX_INITIALIZER_UNLOCKED;
Snapshot snap;

volatile uint32_t irCount = 0;
volatile uint32_t irLastUs = 0;
volatile uint32_t vibPulses = 0;
volatile uint32_t vibLastUs = 0;

State state = ST_STOPPED;
Fault fault = F_NONE;
int speedPct = DEFAULT_SPEED_PCT;
Limits limits = {DEFAULT_LIMIT_TEMP_C, DEFAULT_LIMIT_CURRENT_A, DEFAULT_LIMIT_VIB_PER_S};

float tempC = 0;
float humidity = 0;
bool tempValid = false;
float currentA = 0;
float vibRate = 0;
float currentOffsetMv = 2500.0f;

uint32_t runStartMs = 0;
uint32_t faultStartMs = 0;
uint32_t overCurrentSinceMs = 0;
uint32_t lastCurrentMs = 0;
uint32_t lastDhtMs = 0;
uint32_t lastVibMs = 0;
uint32_t lastVibPulses = 0;
uint8_t vibStrikes = 0;
uint8_t dhtFails = 0;

bool estopPressed = false;
bool estopRaw = false;
uint32_t estopChangeMs = 0;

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

void applyMotor() {
  if (state == ST_RUNNING) {
    digitalWrite(PIN_AIN1, HIGH);
    digitalWrite(PIN_AIN2, LOW);
    digitalWrite(PIN_STBY, HIGH);
    ledcWrite(PIN_PWMA, map(speedPct, 0, 100, 0, 255));
  } else {
    ledcWrite(PIN_PWMA, 0);
    digitalWrite(PIN_AIN1, LOW);
    digitalWrite(PIN_AIN2, LOW);
    digitalWrite(PIN_STBY, LOW);
  }
}

void trip(Fault f, const char *text) {
  state = ST_FAULT;
  fault = f;
  faultStartMs = millis();
  overCurrentSinceMs = 0;
  vibStrikes = 0;
  applyMotor();
  pushEvent("fault", FAULT_NAMES[f], text);
  Serial.printf("FAULT %s: %s\n", FAULT_NAMES[f], text);
}

void startMotor() {
  if (state == ST_FAULT) {
    pushEvent("warning", "REJECTED", "Start rejected: fault is latched, reset first");
    return;
  }
  if (estopPressed) {
    pushEvent("warning", "REJECTED", "Start rejected: emergency stop is pressed");
    return;
  }
  if (tempValid && tempC >= limits.temp) {
    pushEvent("warning", "REJECTED", "Start rejected: temperature above limit");
    return;
  }
  if (state == ST_RUNNING) return;
  state = ST_RUNNING;
  runStartMs = millis();
  overCurrentSinceMs = 0;
  vibStrikes = 0;
  applyMotor();
  pushEvent("info", "START", "Conveyor started");
}

void stopMotor() {
  if (state != ST_RUNNING) return;
  state = ST_STOPPED;
  applyMotor();
  pushEvent("info", "STOP", "Conveyor stopped");
}

float readSensorMv(int samples) {
  uint32_t sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogReadMilliVolts(PIN_CURRENT);
    delayMicroseconds(100);
  }
  return (sum / (float)samples) * ADC_DIVIDER_RATIO;
}

float readCurrentA() {
  return fabsf(readSensorMv(CURRENT_SAMPLES) - currentOffsetMv) / ACS_MV_PER_A;
}

void calibrateCurrent() {
  if (state == ST_RUNNING) {
    pushEvent("warning", "REJECTED", "Calibration needs the motor stopped");
    return;
  }
  currentOffsetMv = readSensorMv(500);
  char msg[48];
  snprintf(msg, sizeof(msg), "Current sensor zero set to %.0f mV", currentOffsetMv);
  pushEvent("info", "CALIBRATE", msg);
}

void loadLimits() {
  limits.temp = prefs.getFloat("lim_temp", DEFAULT_LIMIT_TEMP_C);
  limits.current = prefs.getFloat("lim_cur", DEFAULT_LIMIT_CURRENT_A);
  limits.vib = prefs.getFloat("lim_vib", DEFAULT_LIMIT_VIB_PER_S);
}

void saveLimits() {
  prefs.putFloat("lim_temp", limits.temp);
  prefs.putFloat("lim_cur", limits.current);
  prefs.putFloat("lim_vib", limits.vib);
}

void handleLimits(const Cmd &c) {
  bool changed = false;
  if (c.a > 0) {
    if (c.a < 30.0f || c.a > 100.0f) {
      pushEvent("warning", "REJECTED", "Temperature limit must be 30 to 100 C");
      return;
    }
    limits.temp = c.a;
    changed = true;
  }
  if (c.b > 0) {
    if (c.b < 0.2f || c.b > 5.0f) {
      pushEvent("warning", "REJECTED", "Current limit must be 0.2 to 5 A");
      return;
    }
    limits.current = c.b;
    changed = true;
  }
  if (c.c > 0) {
    if (c.c < 1.0f || c.c > 50.0f) {
      pushEvent("warning", "REJECTED", "Vibration limit must be 1 to 50 per s");
      return;
    }
    limits.vib = c.c;
    changed = true;
  }
  if (changed) {
    saveLimits();
    pushEvent("info", "LIMITS", "Safety limits updated");
  }
}

void handleReset() {
  if (estopPressed) {
    pushEvent("warning", "REJECTED", "Reset rejected: release the emergency stop first");
    return;
  }
  if (fault == F_OVERTEMP && tempValid && tempC >= limits.temp - TEMP_RESET_MARGIN_C) {
    pushEvent("warning", "REJECTED", "Reset rejected: motor still too hot");
    return;
  }
  if (state != ST_FAULT) return;
  fault = F_NONE;
  state = ST_STOPPED;
  dhtFails = 0;
  applyMotor();
  pushEvent("info", "RESET", "Fault cleared, conveyor stopped and ready");
}

void processCommands() {
  Cmd c;
  while (xQueueReceive(cmdQueue, &c, 0) == pdTRUE) {
    switch (c.type) {
      case CMD_START:
        startMotor();
        break;
      case CMD_STOP:
        stopMotor();
        break;
      case CMD_SPEED:
        speedPct = constrain((int)c.a, MIN_SPEED_PCT, 100);
        if (state == ST_RUNNING) applyMotor();
        pushEvent("info", "SPEED", "Speed changed");
        break;
      case CMD_RESET:
        handleReset();
        break;
      case CMD_LIMITS:
        handleLimits(c);
        break;
      case CMD_CALIBRATE:
        calibrateCurrent();
        break;
    }
  }
}

void pollEstop(uint32_t now) {
  bool raw = digitalRead(PIN_ESTOP) == LOW;
  if (raw != estopRaw) {
    estopRaw = raw;
    estopChangeMs = now;
  }
  if (now - estopChangeMs >= ESTOP_DEBOUNCE_MS && estopPressed != estopRaw) {
    estopPressed = estopRaw;
    if (estopPressed && fault != F_ESTOP) {
      trip(F_ESTOP, "Emergency stop pressed");
    }
  }
}

void checkOverCurrent(uint32_t now) {
  if (state != ST_RUNNING || now - runStartMs < STARTUP_GRACE_MS) {
    overCurrentSinceMs = 0;
    return;
  }
  if (currentA > limits.current * CURRENT_HARD_FACTOR) {
    trip(F_OVERCURRENT, "Motor current far above limit, stall or jam");
    return;
  }
  if (currentA > limits.current) {
    if (overCurrentSinceMs == 0) overCurrentSinceMs = now;
    if (now - overCurrentSinceMs >= CURRENT_TRIP_MS) {
      trip(F_OVERCURRENT, "Motor current above limit");
    }
  } else {
    overCurrentSinceMs = 0;
  }
}

void readTemperature() {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (isnan(t) || isnan(h)) {
    if (dhtFails < 255) dhtFails++;
    if (dhtFails >= DHT_FAIL_LIMIT && state == ST_RUNNING) {
      trip(F_SENSOR, "Temperature sensor not responding");
    }
    return;
  }
  dhtFails = 0;
  tempC = t;
  humidity = h;
  tempValid = true;
  if (state == ST_RUNNING && tempC >= limits.temp) {
    trip(F_OVERTEMP, "Temperature reached the safety limit");
  }
}

void checkVibration(uint32_t now) {
  uint32_t pulses = vibPulses;
  uint32_t delta = pulses - lastVibPulses;
  lastVibPulses = pulses;
  float dt = (now - lastVibMs) / 1000.0f;
  lastVibMs = now;
  vibRate = dt > 0 ? delta / dt : 0;
  if (state != ST_RUNNING || now - runStartMs < STARTUP_GRACE_MS) {
    vibStrikes = 0;
    return;
  }
  if (vibRate > limits.vib) {
    vibStrikes++;
    if (vibStrikes >= VIB_TRIP_SAMPLES) {
      trip(F_VIBRATION, "Abnormal vibration for several seconds");
    }
  } else {
    vibStrikes = 0;
  }
}

void updateIndicators(uint32_t now) {
  bool green = false;
  bool red = false;
  bool buzz = false;
  if (state == ST_RUNNING) {
    green = true;
  } else if (state == ST_STOPPED) {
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
  snap.state = state;
  snap.fault = fault;
  snap.speed = speedPct;
  snap.tempValid = tempValid;
  snap.temp = tempC;
  snap.hum = humidity;
  snap.current = currentA;
  snap.vib = vibRate;
  snap.count = irCount;
  snap.estop = estopPressed;
  snap.limits = limits;
  portEXIT_CRITICAL(&snapMux);
}

void onMessage(char *topic, byte *payload, unsigned int length) {
  JsonDocument doc;
  if (deserializeJson(doc, payload, length)) return;
  const char *name = doc["cmd"] | "";
  Cmd c = {CMD_STOP, 0, 0, 0};
  if (!strcmp(name, "start")) {
    c.type = CMD_START;
  } else if (!strcmp(name, "stop")) {
    c.type = CMD_STOP;
  } else if (!strcmp(name, "speed")) {
    c.type = CMD_SPEED;
    c.a = doc["value"] | (float)DEFAULT_SPEED_PCT;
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
  doc["speed"] = s.speed;
  if (s.tempValid) {
    doc["temp"] = serialized(String(s.temp, 1));
    doc["hum"] = serialized(String(s.hum, 1));
  }
  doc["current"] = serialized(String(s.current, 3));
  doc["vib"] = serialized(String(s.vib, 1));
  doc["count"] = s.count;
  doc["estop"] = s.estop;
  doc["rssi"] = WiFi.RSSI();
  doc["uptime"] = millis() / 1000;
  JsonObject lim = doc["limits"].to<JsonObject>();
  lim["temp"] = s.limits.temp;
  lim["current"] = s.limits.current;
  lim["vib"] = s.limits.vib;
  char buf[512];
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
  mqtt.setBufferSize(512);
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
      if (now - lastPublish >= TELEMETRY_PERIOD_MS) {
        lastPublish = now;
        publishTelemetry();
      }
    }
    netLevel = WiFi.status() == WL_CONNECTED ? (mqtt.connected() ? 2 : 1) : 0;
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

const char *const FAULT_SHORT[] = {"", "OVERTEMP", "OVERCURR", "VIBRATE", "E-STOP", "SENSOR"};
const char *const STATE_SHORT[] = {"STOP", "RUN", "FALT"};

void fitLine(char *out, const char *text) {
  size_t n = strlen(text);
  if (n > LCD_COLS) n = LCD_COLS;
  memcpy(out, text, n);
  memset(out + n, ' ', LCD_COLS - n);
  out[LCD_COLS] = 0;
}

void lcdRow(uint8_t row, const char *text) {
  char line[LCD_COLS + 1];
  fitLine(line, text);
  if (strcmp(line, lcdShown[row]) == 0) return;
  lcd.setCursor(0, row);
  lcd.print(line);
  memcpy(lcdShown[row], line, sizeof(line));
}

void renderLcd(const Snapshot &s, uint32_t now) {
  char a[40];
  char b[40];
  char t[12];
  char h[12];
  if (s.tempValid) {
    snprintf(t, sizeof(t), "%5.1f", s.temp);
    snprintf(h, sizeof(h), "%3.0f", s.hum);
  } else {
    strlcpy(t, " --.-", sizeof(t));
    strlcpy(h, " --", sizeof(h));
  }
  snprintf(b, sizeof(b), "T%sC I%5.2fA", t, s.current);

  if (s.state == ST_FAULT) {
    snprintf(a, sizeof(a), "FAULT %s", FAULT_SHORT[s.fault]);
    if ((now / 1500) % 2 == 0) {
      strlcpy(b, s.fault == F_ESTOP ? "Release E-stop" : "Send RESET", sizeof(b));
    }
  } else {
    uint8_t page = (now / LCD_PAGE_MS) % 3;
    if (page == 0) {
      snprintf(a, sizeof(a), "%-4s %3d%% N%-5lu", STATE_SHORT[s.state], s.speed, (unsigned long)(s.count % 100000UL));
    } else if (page == 1) {
      uint8_t net = netLevel;
      snprintf(a, sizeof(a), "Vib%5.1f/s H%s%%", s.vib, h);
      snprintf(b, sizeof(b), "WiFi:%s MQTT:%s", net >= 1 ? "OK" : "--", net >= 2 ? "OK" : "--");
    } else {
      strlcpy(a, "Safety limits", sizeof(a));
      snprintf(b, sizeof(b), "T%.0f I%.1f V%.0f", s.limits.temp, s.limits.current, s.limits.vib);
    }
  }
  lcdRow(0, a);
  lcdRow(1, b);
}

bool lcdStart() {
  memset(lcdShown, 0, sizeof(lcdShown));
  return lcd.begin(LCD_COLS, LCD_ROWS) == 0;
}

void displayTask(void *) {
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(LCD_I2C_HZ);
  Wire.setTimeOut(LCD_I2C_TIMEOUT_MS);
  bool ready = false;
  uint32_t lastTry = (uint32_t)(0 - LCD_RETRY_MS);
  uint32_t lastDraw = 0;
  for (;;) {
    uint32_t now = millis();
    if (!ready) {
      if (now - lastTry >= LCD_RETRY_MS) {
        lastTry = now;
        ready = lcdStart();
        if (ready) {
          lcdRow(0, "Smart Conveyor");
          lcdRow(1, "Starting...");
          vTaskDelay(pdMS_TO_TICKS(LCD_SPLASH_MS));
        } else {
          Serial.println("LCD not found on I2C");
        }
      }
    } else if (now - lastDraw >= LCD_PERIOD_MS) {
      lastDraw = now;
      Snapshot s;
      portENTER_CRITICAL(&snapMux);
      s = snap;
      portEXIT_CRITICAL(&snapMux);
      renderLcd(s, now);
    }
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

void setup() {
  Serial.begin(115200);

  pinMode(PIN_AIN1, OUTPUT);
  pinMode(PIN_AIN2, OUTPUT);
  pinMode(PIN_STBY, OUTPUT);
  digitalWrite(PIN_STBY, LOW);
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, LOW);
  ledcAttach(PIN_PWMA, PWM_FREQ_HZ, PWM_BITS);
  ledcWrite(PIN_PWMA, 0);

  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_ESTOP, INPUT_PULLUP);
  pinMode(PIN_IR, INPUT_PULLUP);
  pinMode(PIN_VIB, INPUT);
  analogSetPinAttenuation(PIN_CURRENT, ADC_11db);

  prefs.begin("conveyor", false);
  loadLimits();

  dht.begin();

  cmdQueue = xQueueCreate(8, sizeof(Cmd));
  eventQueue = xQueueCreate(16, sizeof(EventMsg));

  attachInterrupt(digitalPinToInterrupt(PIN_IR), onIrPulse, FALLING);
  attachInterrupt(digitalPinToInterrupt(PIN_VIB), onVibPulse, RISING);

  currentOffsetMv = readSensorMv(500);
  estopRaw = digitalRead(PIN_ESTOP) == LOW;
  estopPressed = estopRaw;
  lastVibMs = millis();
  if (estopPressed) trip(F_ESTOP, "Emergency stop pressed at power up");

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);

  updateSnapshot();
  xTaskCreatePinnedToCore(networkTask, "net", 8192, nullptr, 1, nullptr, 0);
  xTaskCreatePinnedToCore(displayTask, "lcd", 4096, nullptr, 1, nullptr, 0);
}

void loop() {
  uint32_t now = millis();

  processCommands();
  pollEstop(now);

  if (now - lastCurrentMs >= CURRENT_PERIOD_MS) {
    lastCurrentMs = now;
    currentA = readCurrentA();
    checkOverCurrent(now);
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
