#pragma once
// Mode simulasi untuk uji di breadboard tanpa rig. Data dummy, TIDAK untuk laporan (panduan 10.6).
// Menghasilkan FeatureWindow tiap 10 s dengan angka yang masuk akal per kelas.

#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include "types.h"

namespace sim {
void begin(QueueHandle_t featureQueue);
void setAutoCycle(bool on);      // putar 5 kelas, masing-masing 60 s
bool autoCycle();
void setClass(InfusClass c);     // kelas manual (mematikan auto)
void toggleSensorFault();
bool sensorFault();
void refill();                   // isi ulang botol 500 ml (kantong baru)
}  // namespace sim
