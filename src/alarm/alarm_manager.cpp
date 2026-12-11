#include "alarm_manager.h"
#include "config.h"

void AlarmManager::begin(uint32_t nowMs, float targetMlH) {
  s_ = AlarmState{};
  s_.targetMlH = targetMlH;
  initStartMs_ = nowMs;
  lastTickMs_ = nowMs;
  pendingCount_ = 0;
  escalationPending_ = false;
  kantongBaruPending_ = false;
}

DiagnosisChange AlarmManager::onWindow(const FeatureWindow& f, const Prediction& p, uint32_t nowMs) {
  DiagnosisChange ch;
  if (s_.initializing) {
    if (nowMs - initStartMs_ < INIT_MS) return ch;  // abaikan prediksi selama "Menyiapkan..."
    s_.initializing = false;
  }

  // Satu-satunya aturan di luar model: input tidak valid -> cek sensor.
  const bool sensorFault = !f.ir_ok || !f.hx711_ok;
  const Diagnosis cand = sensorFault ? Diagnosis::SENSOR_BERMASALAH : diagnosisFromClass(p.cls);
  const Severity candSev = severityOf(cand);
  s_.confidence = sensorFault ? NAN : p.conf;

  if (cand == s_.diagnosis) {
    pendingCount_ = 0;
    return ch;
  }

  bool applyNow = false;
  if (candSev >= s_.severity) {
    applyNow = true;  // memburuk, atau ganti masalah di tingkat yang sama: langsung
  } else {
    // Membaik: tunggu RECOVER_WINDOWS jendela berturut-turut dengan kelas yang sama
    if (cand == pendingDiag_) {
      pendingCount_++;
    } else {
      pendingDiag_ = cand;
      pendingCount_ = 1;
    }
    applyNow = pendingCount_ >= RECOVER_WINDOWS;
  }

  if (applyNow) {
    ch.changed = true;
    ch.from = s_.diagnosis;
    ch.to = cand;
    apply(cand);
    pendingCount_ = 0;
  }
  return ch;
}

void AlarmManager::apply(Diagnosis d) {
  const Severity oldSev = s_.severity;
  s_.diagnosis = d;
  s_.severity = severityOf(d);
  if (s_.severity > oldSev) {
    s_.acked = false;  // ack batal saat memburuk (Stage 2)
  }
  if (s_.severity == Severity::NORMAL) {
    s_.acked = false;
    s_.alarmUmurS = 0;
    s_.escalated = false;
  }
  updateRelay();
}

bool AlarmManager::onCommand(const Command& c, uint32_t nowMs) {
  switch (c.type) {
    case CommandType::Ack:
      if (s_.severity == Severity::NORMAL) return true;  // tidak ada yang perlu di-ack
      s_.acked = true;
      ackedAtMs_ = nowMs;
      updateRelay();
      return true;

    case CommandType::KantongBaru: {
      const float target = s_.targetMlH;
      begin(nowMs, target);
      kantongBaruPending_ = true;
      return true;
    }

    case CommandType::SetTarget:
      if (!(c.value >= TARGET_MIN_ML_H && c.value <= TARGET_MAX_ML_H)) return false;
      s_.targetMlH = c.value;
      return true;
  }
  return false;
}

void AlarmManager::tick(uint32_t nowMs) {
  const float dt = (nowMs - lastTickMs_) / 1000.0f;
  lastTickMs_ = nowMs;

  if (s_.initializing && nowMs - initStartMs_ >= INIT_MS) s_.initializing = false;

  // Ack hanya membungkam selama ACK_SILENCE_MS; kalau masalah masih ada, alarm aktif lagi.
  if (s_.acked && s_.severity != Severity::NORMAL && nowMs - ackedAtMs_ >= ACK_SILENCE_MS) {
    s_.acked = false;
  }

  if (s_.severity != Severity::NORMAL && !s_.acked) {
    s_.alarmUmurS += dt;
    const uint32_t limit = (s_.severity == Severity::BAHAYA) ? ESK_BAHAYA_S : ESK_WASPADA_S;
    if (s_.alarmUmurS >= limit && !s_.escalated) {
      s_.escalated = true;
      escalationPending_ = true;
    }
  } else {
    // Sama dengan Stage 2: umur & status eskalasi direset saat di-ack atau kembali normal.
    s_.alarmUmurS = 0;
    s_.escalated = false;
  }
  updateRelay();
}

void AlarmManager::updateRelay() {
  // Relay = panggil perawat: BAHAYA, HAMPIR_HABIS (ganti botol), atau sudah eskalasi. Mati setelah ack.
  s_.relay = !s_.acked && (s_.severity == Severity::BAHAYA ||
                           s_.diagnosis == Diagnosis::HAMPIR_HABIS || s_.escalated);
}

bool AlarmManager::takeEscalation() {
  const bool e = escalationPending_;
  escalationPending_ = false;
  return e;
}

bool AlarmManager::takeKantongBaru() {
  const bool k = kantongBaruPending_;
  kantongBaruPending_ = false;
  return k;
}
