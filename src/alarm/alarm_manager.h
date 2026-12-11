#pragma once
// Logika alarm (rancangan Bagian 2 & 4.5). Murni C++, tanpa Arduino, supaya bisa di-unit-test di laptop.
// Semua fungsi menerima waktu (ms) dari luar.

#include "types.h"
#include "diagnosis.h"

struct AlarmState {
  Diagnosis diagnosis = Diagnosis::NORMAL;
  Severity severity = Severity::NORMAL;
  float confidence = NAN;
  bool acked = false;
  float alarmUmurS = 0;     // "alarm_umur_s", sama dengan Stage 2
  bool escalated = false;   // eskalasi sudah dikirim untuk episode ini
  bool relay = false;
  bool initializing = true; // 30 s pertama setelah boot / kantong baru
  float targetMlH = 0;
};

struct DiagnosisChange {
  bool changed = false;
  Diagnosis from = Diagnosis::NORMAL;
  Diagnosis to = Diagnosis::NORMAL;
};

class AlarmManager {
 public:
  void begin(uint32_t nowMs, float targetMlH);

  // Dipanggil sekali per jendela 10 s dengan hasil model.
  DiagnosisChange onWindow(const FeatureWindow& f, const Prediction& p, uint32_t nowMs);

  // Ack / kantong baru / target. Return false kalau perintah tidak valid.
  bool onCommand(const Command& c, uint32_t nowMs);

  // Dipanggil sering (tiap loop): umur alarm, eskalasi, ack habis.
  void tick(uint32_t nowMs);

  // True sekali saat eskalasi baru terjadi (untuk publish ke topik eskalasi).
  bool takeEscalation();
  // True sekali setelah kantong baru (app mereset fluid_total_ml).
  bool takeKantongBaru();

  const AlarmState& state() const { return s_; }

 private:
  void apply(Diagnosis d);
  void updateRelay();

  AlarmState s_;
  uint32_t initStartMs_ = 0;
  uint32_t lastTickMs_ = 0;
  uint32_t ackedAtMs_ = 0;
  Diagnosis pendingDiag_ = Diagnosis::NORMAL;
  uint8_t pendingCount_ = 0;
  bool escalationPending_ = false;
  bool kantongBaruPending_ = false;
};
