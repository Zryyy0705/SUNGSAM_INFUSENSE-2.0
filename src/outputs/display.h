#pragma once
// Layar di sisi bed (rancangan 2.5). Driver dipilih lewat DISPLAY_DRIVER di platformio.ini.
#include "../net/payload.h"

namespace display {
void begin();
void splash(bool sim);
// Gambar ulang hanya bagian yang berubah. Panggil ~1x per detik.
void update(const Telemetry& t, bool hasWindow, bool wifi, bool mqtt);
}  // namespace display
