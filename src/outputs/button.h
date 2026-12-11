#pragma once
// Tombol GPIO33: tekan singkat = Ack, tahan 3 s = Kantong Baru.
#include <stdint.h>

enum class ButtonEvent : uint8_t { None, ShortPress, LongPress };

namespace button {
void begin();
ButtonEvent poll(uint32_t nowMs);  // panggil tiap loop
}
