#include "payload.h"
#include <ArduinoJson.h>
#include "config.h"

static float round2(float v) { return roundf(v * 100.0f) / 100.0f; }

float tHabisMenit(const Telemetry& t) {
  const float laju = lajuMlJam(t);
  if (!(laju > 0.5f) || !(sisaMl(t) >= 0)) return NAN;
  return sisaMl(t) / laju * 60.0f;
}

template <typename T>
static void setOrNull(JsonObject o, const char* key, T v) {
  if (isnan(v)) o[key] = nullptr;
  else o[key] = v;
}

size_t buildDataPayload(const Telemetry& t, char* out, size_t outLen) {
  JsonDocument doc;
  JsonObject o = doc.to<JsonObject>();
  // --- field Stage 2 ---
  o["bed"] = BED_ID;
  o["ts"] = t.tsS;
  o["mode"] = t.sim ? "SIM" : "LIVE";
  o["sisa_ml"] = round2(sisaMl(t));
  o["laju_ml_jam"] = round2(lajuMlJam(t));
  o["target_ml_jam"] = round2(t.a.targetMlH);
  const float th = tHabisMenit(t);
  setOrNull(o, "t_habis_menit", isnan(th) ? th : roundf(th));
  o["fluid_total_ml"] = round2(t.fluidTotalMl);
  o["diagnosis"] = diagnosisName(t.a.diagnosis);
  o["severity"] = severityName(t.a.severity);
  o["acked"] = t.a.acked;
  o["alarm_umur_s"] = (int)t.a.alarmUmurS;
  // --- baru di Stage 3 ---
  setOrNull(o, "confidence", isnan(t.a.confidence) ? t.a.confidence : round2(t.a.confidence));
  o["relay"] = t.a.relay;
  o["ir_ok"] = t.f.ir_ok;
  o["hx711_ok"] = t.f.hx711_ok;
  JsonObject fit = o["fitur"].to<JsonObject>();
  fit["drip_interval_mean"] = round2(t.f.drip_interval_mean);
  fit["drip_interval_cv"] = round2(t.f.drip_interval_cv);
  fit["drip_count"] = round2(t.f.drip_count);
  fit["flow_drip"] = round2(t.f.flow_drip);
  fit["weight_slope"] = round2(t.f.weight_slope);
  fit["flow_ratio"] = round2(t.f.flow_ratio);
  fit["weight_remaining"] = round2(t.f.weight_remaining);
  if (doc.overflowed()) return 0;
  const size_t n = serializeJson(doc, out, outLen);
  return n < outLen ? n : 0;
}

size_t buildEskalasiPayload(uint8_t bed, const AlarmState& a, char* out, size_t outLen) {
  JsonDocument doc;
  doc["bed"] = bed;
  doc["diagnosis"] = diagnosisName(a.diagnosis);
  doc["severity"] = severityName(a.severity);
  doc["alarm_umur_s"] = (int)a.alarmUmurS;
  const size_t n = serializeJson(doc, out, outLen);
  return n < outLen ? n : 0;
}

int parseCommandPayload(const char* json, size_t len, Command out[3]) {
  JsonDocument doc;
  if (deserializeJson(doc, json, len)) return 0;
  if (!doc.is<JsonObject>()) return 0;
  int n = 0;
  if (doc["ack"].is<bool>() && doc["ack"].as<bool>()) {
    out[n++] = Command{CommandType::Ack, 0};
  }
  if (doc["kantong_baru"].is<bool>() && doc["kantong_baru"].as<bool>()) {
    out[n++] = Command{CommandType::KantongBaru, 0};
  }
  JsonVariantConst target = doc["target_ml_jam"];
  if (target.is<float>() || target.is<long>()) {
    out[n++] = Command{CommandType::SetTarget, target.as<float>()};
  }
  return n;
}
