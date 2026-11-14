#pragma once

#define WIFI_SSID "YOUR_WIFI_NAME"
#define WIFI_PASS "YOUR_WIFI_PASSWORD"

#define MQTT_HOST "192.168.1.50"
#define MQTT_PORT 1883
#define MQTT_USER ""
#define MQTT_PASS ""
#define DEVICE_ID "conveyor-01"

#define TOPIC_TELEMETRY "conveyor/telemetry"
#define TOPIC_EVENT "conveyor/event"
#define TOPIC_STATUS "conveyor/status"
#define TOPIC_CMD "conveyor/cmd"

#define PIN_PWMA 25
#define PIN_AIN1 26
#define PIN_AIN2 27
#define PIN_STBY 17

#define PIN_DHT 4
#define PIN_CURRENT 35
#define PIN_IR 32
#define PIN_VIB 33
#define PIN_ESTOP 13

#define PIN_SDA 21
#define PIN_SCL 22
#define LCD_COLS 16
#define LCD_ROWS 2
#define LCD_PERIOD_MS 250
#define LCD_PAGE_MS 2500
#define LCD_SPLASH_MS 1500
#define LCD_RETRY_MS 5000
#define LCD_I2C_HZ 100000
#define LCD_I2C_TIMEOUT_MS 50

#define PIN_BUZZER 18
#define PIN_LED_GREEN 19
#define PIN_LED_RED 23

#define PWM_FREQ_HZ 20000
#define PWM_BITS 8
#define MIN_SPEED_PCT 20
#define DEFAULT_SPEED_PCT 60

#define ACS_MV_PER_A 185.0f
#define ADC_DIVIDER_RATIO 1.5f
#define CURRENT_SAMPLES 100
#define CURRENT_PERIOD_MS 200

#define DEFAULT_LIMIT_TEMP_C 45.0f
#define DEFAULT_LIMIT_CURRENT_A 1.5f
#define DEFAULT_LIMIT_VIB_PER_S 8.0f

#define TEMP_RESET_MARGIN_C 3.0f
#define STARTUP_GRACE_MS 1500
#define CURRENT_TRIP_MS 500
#define CURRENT_HARD_FACTOR 1.5f
#define VIB_TRIP_SAMPLES 3
#define DHT_FAIL_LIMIT 5

#define IR_DEBOUNCE_US 60000
#define VIB_DEBOUNCE_US 2000
#define ESTOP_DEBOUNCE_MS 30

#define TELEMETRY_PERIOD_MS 1000
#define DHT_PERIOD_MS 2000
#define WIFI_RETRY_MS 8000
#define MQTT_RETRY_MS 3000
#define BUZZER_MAX_MS 15000
