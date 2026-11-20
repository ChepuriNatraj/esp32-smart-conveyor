#pragma once
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cmath>
#include <cstddef>
#include <string>
using std::isnan;
#define IRAM_ATTR
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define FALLING 2
#define RISING 1
#define ADC_11db 3
#define pdTRUE 1
#define portMUX_INITIALIZER_UNLOCKED 0
#define pdMS_TO_TICKS(x) (x)
typedef int portMUX_TYPE;
typedef void *QueueHandle_t;
typedef uint8_t byte;
#define constrain(a, lo, hi) ((a) < (lo) ? (lo) : ((a) > (hi) ? (hi) : (a)))
void pinMode(int, int);
void digitalWrite(int, int);
int digitalRead(int);
uint32_t millis();
uint32_t micros();
void delay(uint32_t);
void delayMicroseconds(uint32_t);
uint32_t analogReadMilliVolts(int);
void analogSetPinAttenuation(int, int);
bool ledcAttach(int, int, int);
void ledcWrite(int, uint32_t);
void attachInterrupt(int, void (*)(), int);
int digitalPinToInterrupt(int);
size_t strlcpy(char *, const char *, size_t);
QueueHandle_t xQueueCreate(int, int);
int xQueueSend(QueueHandle_t, const void *, int);
int xQueueReceive(QueueHandle_t, void *, int);
void portENTER_CRITICAL(portMUX_TYPE *);
void portEXIT_CRITICAL(portMUX_TYPE *);
void xTaskCreatePinnedToCore(void (*)(void *), const char *, int, void *, int, void *, int);
void vTaskDelay(int);
struct String {
  String(float, int = 2) {}
  String(int) {}
  String(unsigned) {}
};
struct SerialStub {
  void begin(int) {}
  template <class... A> void printf(const char *, A...) {}
  void println(const char *) {}
};
extern SerialStub Serial;
bool enableLoopWDT();
