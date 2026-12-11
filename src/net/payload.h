#pragma once
// JSON MQTT format Stage 2 (rancangan Bagian 4.3-4.5). Murni C++ + ArduinoJson, bisa dites di laptop.

#include <stddef.h>
#include "types.h"
#include "../alarm/alarm_manager.h"

// Snapshot satu jendela untuk dikirim / ditampilkan.
struct Telemetry {
  uint32_t tsS = 0;        // "ts" = detik sejak boot (sama dengan Stage 2)
  bool sim = false;        // "mode": SIM / LIVE
  FeatureWindow f;
  AlarmState a;
  float fluidTotalMl = 0;  // "fluid_total_ml" = total tetes / 20
};

// Turunan yang dipakai payload & layar
inline float sisaMl(const Telemetry& t) { return t.f.weight_remaining; }       // rho ~ 1 g/ml
inline float lajuMlJam(const Telemetry& t) { return t.f.flow_drip * 60.0f; }
// NAN kalau tidak bisa dihitung (aliran ~0)
float tHabisMenit(const Telemetry& t);

// Topik {prefix}/infus/bed/{N}/data
size_t buildDataPayload(const Telemetry& t, char* out, size_t outLen);
// Topik {prefix}/infus/eskalasi
size_t buildEskalasiPayload(uint8_t bed, const AlarmState& a, char* out, size_t outLen);

// Topik {prefix}/infus/bed/{N}/cmd: {"ack":true} | {"kantong_baru":true} | {"target_ml_jam":N}
// Mengisi out (maks 3), return jumlah perintah; 0 kalau JSON rusak / tidak dikenal.
int parseCommandPayload(const char* json, size_t len, Command out[3]);
