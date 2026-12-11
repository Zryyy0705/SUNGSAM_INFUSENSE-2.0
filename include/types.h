#pragma once
// Kontrak data antar-modul. Disepakati dengan Fahrian (sensing + model) dan Miftah (training).

#include <stdint.h>
#include <math.h>

// Urutan kelas = urutan output model. Training WAJIB memakai mapping eksplisit ini,
// bukan LabelEncoder (yang mengurutkan alfabet).
enum class InfusClass : uint8_t {
  Normal = 0,
  LambatOklusi = 1,
  TerlaluCepat = 2,
  Tersendat = 3,
  HampirHabis = 4,
};
constexpr uint8_t NUM_CLASSES = 5;

// Satu jendela 10 s. Urutan field fitur = urutan input model = kolom CSV panduan 10.3.
struct FeatureWindow {
  uint32_t seq = 0;
  float drip_interval_mean = 0;  // s
  float drip_interval_cv = 0;
  float drip_count = 0;          // tetes dalam jendela
  float flow_drip = 0;           // ml/menit
  float weight_slope = 0;        // g/menit
  float flow_ratio = 0;
  float weight_remaining = 0;    // g
  bool ir_ok = true;             // false = sinyal IR hilang / tidak wajar
  bool hx711_ok = true;          // false = HX711 tidak merespons
};
constexpr uint8_t NUM_FEATURES = 7;

inline void featuresToArray(const FeatureWindow& f, float out[NUM_FEATURES]) {
  out[0] = f.drip_interval_mean;
  out[1] = f.drip_interval_cv;
  out[2] = f.drip_count;
  out[3] = f.flow_drip;
  out[4] = f.weight_slope;
  out[5] = f.flow_ratio;
  out[6] = f.weight_remaining;
}

struct Prediction {
  InfusClass cls = InfusClass::Normal;
  float conf = NAN;  // NAN = model tidak memberi probabilitas -> "confidence": null
};

// Nilai field "diagnosis" di payload.
enum class Diagnosis : uint8_t {
  NORMAL,
  LAMBAT_OKLUSI,
  TERLALU_CEPAT,
  TERSENDAT,
  HAMPIR_HABIS,
  SENSOR_BERMASALAH,
};

// Nilai field "severity" (sama dengan Stage 2). Urutan = tingkat keparahan.
enum class Severity : uint8_t { NORMAL = 0, WASPADA = 1, BAHAYA = 2 };

// Perintah masuk (tombol, Serial, atau MQTT cmd).
enum class CommandType : uint8_t { Ack, KantongBaru, SetTarget };
struct Command {
  CommandType type;
  float value = 0;  // dipakai SetTarget
};
