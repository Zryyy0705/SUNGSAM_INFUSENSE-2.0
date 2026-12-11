#include <Arduino.h>
#include "button.h"
#include "config.h"

namespace button {

static bool stablePressed = false;
static bool lastRaw = false;
static uint32_t lastChangeMs = 0;
static uint32_t pressedAtMs = 0;
static bool longFired = false;

void begin() { pinMode(PIN_BUTTON, INPUT_PULLUP); }

ButtonEvent poll(uint32_t nowMs) {
  const bool raw = digitalRead(PIN_BUTTON) == LOW;  // aktif LOW
  if (raw != lastRaw) {
    lastRaw = raw;
    lastChangeMs = nowMs;
  }
  if (nowMs - lastChangeMs < BUTTON_DEBOUNCE_MS) return ButtonEvent::None;

  if (raw && !stablePressed) {  // baru ditekan
    stablePressed = true;
    pressedAtMs = nowMs;
    longFired = false;
    return ButtonEvent::None;
  }
  if (raw && stablePressed && !longFired && nowMs - pressedAtMs >= BUTTON_LONG_MS) {
    longFired = true;  // tahan lama: langsung dieksekusi tanpa menunggu dilepas
    return ButtonEvent::LongPress;
  }
  if (!raw && stablePressed) {  // dilepas
    stablePressed = false;
    if (!longFired) return ButtonEvent::ShortPress;
  }
  return ButtonEvent::None;
}

}  // namespace button
