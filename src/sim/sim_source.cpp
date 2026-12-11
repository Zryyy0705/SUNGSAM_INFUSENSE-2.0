#include <Arduino.h>
#include "sim_source.h"
#include "config.h"
#include "../model/classifier.h"

namespace sim {

static QueueHandle_t q;
static volatile bool autoOn = true;
static volatile uint8_t manualCls = (uint8_t)InfusClass::Normal;
static volatile bool fault = false;
static volatile bool refillReq = false;
static float remainingG = 500.0f;

static const InfusClass CYCLE[] = {InfusClass::Normal, InfusClass::Tersendat,
                                   InfusClass::HampirHabis, InfusClass::LambatOklusi,
                                   InfusClass::TerlaluCepat};
constexpr uint32_t CYCLE_STEP_MS = 60000;

static float noise(float amp) { return ((float)random(-1000, 1001) / 1000.0f) * amp; }

// Angka kasar per kelas, mengikuti rentang usulan panduan 10.1 (set 20 tetes/ml).
static FeatureWindow make(InfusClass c, uint32_t seq) {
  float tpm;   // tetes per menit
  float cv;
  switch (c) {
    case InfusClass::LambatOklusi: tpm = 6;  cv = 0.15f; break;
    case InfusClass::TerlaluCepat: tpm = 75; cv = 0.05f; break;
    case InfusClass::Tersendat:    tpm = 12; cv = 0.70f; break;
    default:                       tpm = 21; cv = 0.05f; break;  // Normal & Hampir Habis
  }
  tpm = max(0.5f, tpm + noise(tpm * 0.1f));
  if (c == InfusClass::HampirHabis && remainingG > 45) remainingG = 45;

  FeatureWindow f;
  f.seq = seq;
  f.drip_interval_mean = 60.0f / tpm;
  f.drip_interval_cv = max(0.0f, cv + noise(0.03f));
  f.drip_count = roundf(tpm * WINDOW_MS / 60000.0f);
  f.flow_drip = tpm / DROP_FACTOR_PER_ML;                 // ml/menit
  const float flowWeight = f.flow_drip * (1.0f + noise(0.05f));
  f.weight_slope = -flowWeight;                            // g/menit
  f.flow_ratio = flowWeight > 0 ? f.flow_drip / flowWeight : 0;
  remainingG = max(0.0f, remainingG - flowWeight * WINDOW_MS / 60000.0f);
  f.weight_remaining = remainingG;
  f.ir_ok = !fault;
  f.hx711_ok = true;
  return f;
}

static void simTask(void*) {
  uint32_t seq = 0;
  const uint32_t start = millis();
  for (;;) {
    vTaskDelay(pdMS_TO_TICKS(WINDOW_MS));
    if (refillReq) {
      remainingG = 500.0f;
      refillReq = false;
    }
    InfusClass c = autoOn ? CYCLE[((millis() - start) / CYCLE_STEP_MS) % 5] : (InfusClass)manualCls;
    if (c != InfusClass::HampirHabis && remainingG < 60) remainingG = 500.0f;  // botol baru otomatis
    classifier::setFallback(c);  // tanpa model, "prediksi" = kelas simulasi
    FeatureWindow f = make(c, seq++);
    xQueueSend(q, &f, 0);
  }
}

void begin(QueueHandle_t featureQueue) {
  q = featureQueue;
  randomSeed((uint32_t)ESP.getEfuseMac() ^ micros());
  xTaskCreatePinnedToCore(simTask, "sim", 4096, nullptr, 3, nullptr, 1);
}

void setAutoCycle(bool on) { autoOn = on; }
bool autoCycle() { return autoOn; }
void setClass(InfusClass c) {
  manualCls = (uint8_t)c;
  autoOn = false;
}
void toggleSensorFault() { fault = !fault; }
bool sensorFault() { return fault; }
void refill() { refillReq = true; }

}  // namespace sim
