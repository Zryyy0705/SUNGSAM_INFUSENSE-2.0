#include <Arduino.h>
#include "outputs.h"
#include "config.h"

namespace outputs {

static bool buzzerOn = false;

static void writeRelay(bool on) {
#if RELAY_ACTIVE_LOW
  digitalWrite(PIN_RELAY, on ? LOW : HIGH);
#else
  digitalWrite(PIN_RELAY, on ? HIGH : LOW);
#endif
}

static void writeBuzzer(bool on) {
  if (on == buzzerOn) return;
  buzzerOn = on;
#if BUZZER_PASSIVE
  if (on) tone(PIN_BUZZER, BUZZER_TONE_HZ);
  else noTone(PIN_BUZZER);
#else
  digitalWrite(PIN_BUZZER, on ? HIGH : LOW);
#endif
}

void begin() {
  // Relay dimatikan dulu sebelum pin jadi output, supaya tidak "klik" saat boot.
  writeRelay(false);
  pinMode(PIN_RELAY, OUTPUT);
  writeRelay(false);
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_LED_YELLOW, OUTPUT);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  digitalWrite(PIN_BUZZER, LOW);
}

void selfTest() {
  const uint8_t leds[] = {PIN_LED_GREEN, PIN_LED_YELLOW, PIN_LED_RED};
  for (uint8_t pin : leds) {
    digitalWrite(pin, HIGH);
    delay(250);
    digitalWrite(pin, LOW);
  }
  writeBuzzer(true);
  delay(120);
  writeBuzzer(false);
}

void apply(const OutputPlan& p) {
  digitalWrite(PIN_LED_GREEN, p.green ? HIGH : LOW);
  digitalWrite(PIN_LED_YELLOW, p.yellow ? HIGH : LOW);
  digitalWrite(PIN_LED_RED, p.red ? HIGH : LOW);
  writeBuzzer(p.buzzer);
  writeRelay(p.relay);
}

}  // namespace outputs
