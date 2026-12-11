// Unit test logika alarm, pola output, dan payload. Jalan di laptop: pio test -e native
#include <unity.h>
#include <string.h>
#include "config.h"
#include "alarm/alarm_manager.h"
#include "outputs/output_plan.h"
#ifndef SKIP_PAYLOAD_TESTS
#include "net/payload.h"
#endif

static FeatureWindow okWindow() { return FeatureWindow{}; }
static Prediction pred(InfusClass c) { Prediction p; p.cls = c; return p; }

// AlarmManager yang sudah lewat masa "Menyiapkan" (t = INIT_MS)
static AlarmManager ready(uint32_t& t) {
  AlarmManager m;
  m.begin(0, DEFAULT_TARGET_ML_H);
  t = INIT_MS;
  m.tick(t);
  m.onWindow(okWindow(), pred(InfusClass::Normal), t);
  return m;
}

static void window(AlarmManager& m, uint32_t& t, InfusClass c) {
  t += WINDOW_MS;
  m.tick(t);
  m.onWindow(okWindow(), pred(c), t);
}

static void advance(AlarmManager& m, uint32_t& t, uint32_t ms) {
  for (uint32_t i = 0; i < ms; i += 100) { t += 100; m.tick(t); }
}

void test_init_ignores_predictions() {
  AlarmManager m;
  m.begin(0, 60);
  m.onWindow(okWindow(), pred(InfusClass::LambatOklusi), 10000);
  TEST_ASSERT_TRUE(m.state().initializing);
  TEST_ASSERT_EQUAL(Diagnosis::NORMAL, m.state().diagnosis);
}

void test_worsen_is_immediate_recover_needs_two_windows() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::LambatOklusi);
  TEST_ASSERT_EQUAL(Severity::BAHAYA, m.state().severity);
  window(m, t, InfusClass::Normal);
  TEST_ASSERT_EQUAL(Severity::BAHAYA, m.state().severity);  // 1 jendela belum cukup
  window(m, t, InfusClass::Normal);
  TEST_ASSERT_EQUAL(Severity::NORMAL, m.state().severity);
}

void test_noisy_recovery_does_not_flip() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::TerlaluCepat);
  window(m, t, InfusClass::Normal);
  window(m, t, InfusClass::Tersendat);  // beda kelas -> hitungan mulai ulang
  TEST_ASSERT_EQUAL(Diagnosis::TERLALU_CEPAT, m.state().diagnosis);
  window(m, t, InfusClass::Tersendat);
  TEST_ASSERT_EQUAL(Diagnosis::TERSENDAT, m.state().diagnosis);
}

void test_severity_mapping_and_relay() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::Tersendat);
  TEST_ASSERT_EQUAL(Severity::WASPADA, m.state().severity);
  TEST_ASSERT_FALSE(m.state().relay);
  window(m, t, InfusClass::HampirHabis);  // tingkat sama, ganti langsung
  TEST_ASSERT_EQUAL(Diagnosis::HAMPIR_HABIS, m.state().diagnosis);
  TEST_ASSERT_TRUE(m.state().relay);       // perawat perlu ganti botol
  window(m, t, InfusClass::TerlaluCepat);
  TEST_ASSERT_EQUAL(Severity::BAHAYA, m.state().severity);
  TEST_ASSERT_TRUE(m.state().relay);
}

void test_sensor_fault_overrides_model() {
  uint32_t t; AlarmManager m = ready(t);
  FeatureWindow f; f.hx711_ok = false;
  t += WINDOW_MS;
  m.onWindow(f, pred(InfusClass::Normal), t);
  TEST_ASSERT_EQUAL(Diagnosis::SENSOR_BERMASALAH, m.state().diagnosis);
  TEST_ASSERT_EQUAL(Severity::WASPADA, m.state().severity);
}

void test_escalation_bahaya_60s() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::LambatOklusi);
  advance(m, t, 59000);
  TEST_ASSERT_FALSE(m.takeEscalation());
  advance(m, t, 1500);
  TEST_ASSERT_TRUE(m.takeEscalation());
  TEST_ASSERT_FALSE(m.takeEscalation());  // sekali per episode
  advance(m, t, 60000);
  TEST_ASSERT_FALSE(m.takeEscalation());
}

void test_escalation_waspada_120s() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::Tersendat);
  advance(m, t, 100000);
  TEST_ASSERT_FALSE(m.takeEscalation());
  TEST_ASSERT_FALSE(m.state().relay);
  advance(m, t, 21000);
  TEST_ASSERT_TRUE(m.takeEscalation());
  TEST_ASSERT_TRUE(m.state().relay);  // eskalasi menyalakan relay
}

void test_ack_silences_and_resets_umur() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::LambatOklusi);
  advance(m, t, 30000);
  m.onCommand(Command{CommandType::Ack, 0}, t);
  m.tick(t);
  TEST_ASSERT_TRUE(m.state().acked);
  TEST_ASSERT_FALSE(m.state().relay);
  TEST_ASSERT_EQUAL_FLOAT(0, m.state().alarmUmurS);
  OutputPlan o = planOutputs(m.state(), t);
  TEST_ASSERT_FALSE(o.buzzer);
  TEST_ASSERT_TRUE(o.red);  // LED tetap
}

void test_ack_expires_after_120s() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::LambatOklusi);
  m.onCommand(Command{CommandType::Ack, 0}, t);
  advance(m, t, ACK_SILENCE_MS - 1000);
  TEST_ASSERT_TRUE(m.state().acked);
  advance(m, t, 1000);
  TEST_ASSERT_FALSE(m.state().acked);  // masalah masih ada -> alarm bunyi lagi
}

void test_ack_cancelled_when_worse() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::Tersendat);
  m.onCommand(Command{CommandType::Ack, 0}, t);
  TEST_ASSERT_TRUE(m.state().acked);
  window(m, t, InfusClass::LambatOklusi);
  TEST_ASSERT_FALSE(m.state().acked);
}

void test_kantong_baru_resets() {
  uint32_t t; AlarmManager m = ready(t);
  window(m, t, InfusClass::HampirHabis);
  m.onCommand(Command{CommandType::SetTarget, 80}, t);
  m.onCommand(Command{CommandType::KantongBaru, 0}, t);
  TEST_ASSERT_TRUE(m.takeKantongBaru());
  TEST_ASSERT_TRUE(m.state().initializing);
  TEST_ASSERT_EQUAL(Diagnosis::NORMAL, m.state().diagnosis);
  TEST_ASSERT_EQUAL_FLOAT(80, m.state().targetMlH);  // target tetap
}

void test_target_validation() {
  AlarmManager m; m.begin(0, 60);
  TEST_ASSERT_FALSE(m.onCommand(Command{CommandType::SetTarget, 5}, 0));
  TEST_ASSERT_FALSE(m.onCommand(Command{CommandType::SetTarget, 600}, 0));
  TEST_ASSERT_TRUE(m.onCommand(Command{CommandType::SetTarget, 120}, 0));
  TEST_ASSERT_EQUAL_FLOAT(120, m.state().targetMlH);
}

void test_waspada_buzzer_pulses() {
  AlarmState s; s.initializing = false; s.severity = Severity::WASPADA; s.diagnosis = Diagnosis::TERSENDAT;
  TEST_ASSERT_TRUE(planOutputs(s, 100).buzzer);
  TEST_ASSERT_FALSE(planOutputs(s, 1000).buzzer);
  TEST_ASSERT_TRUE(planOutputs(s, 1000).yellow);
}

#ifndef SKIP_PAYLOAD_TESTS
void test_data_payload_fields() {
  Telemetry t;
  t.tsS = 3610; t.sim = true; t.fluidTotalMl = 17.9f;
  t.f.flow_drip = 1.0f; t.f.weight_remaining = 482.1f; t.f.drip_count = 3;
  t.a.initializing = false; t.a.targetMlH = 62; t.a.confidence = NAN;
  t.a.diagnosis = Diagnosis::TERSENDAT; t.a.severity = Severity::WASPADA;
  char buf[MQTT_BUFFER_BYTES];
  const size_t n = buildDataPayload(t, buf, sizeof(buf));
  TEST_ASSERT_TRUE(n > 0);
  buf[n] = 0;
  const char* must[] = {"\"bed\":1", "\"ts\":3610", "\"mode\":\"SIM\"", "\"sisa_ml\":482.1",
                        "\"laju_ml_jam\":60", "\"target_ml_jam\":62", "\"t_habis_menit\":482",
                        "\"fluid_total_ml\":17.9", "\"diagnosis\":\"TERSENDAT\"", "\"severity\":\"WASPADA\"",
                        "\"acked\":false", "\"alarm_umur_s\":0", "\"confidence\":null", "\"relay\":false",
                        "\"fitur\":{", "\"drip_interval_cv\"", "\"weight_remaining\":482.1"};
  for (const char* m : must) TEST_ASSERT_NOT_NULL_MESSAGE(strstr(buf, m), m);
  // field Stage 2 yang dihapus
  TEST_ASSERT_NULL(strstr(buf, "kappa"));
  TEST_ASSERT_NULL(strstr(buf, "klem"));
}

void test_parse_commands_stage2_format() {
  Command c[3];
  const char* a = "{\"ack\":true}";
  TEST_ASSERT_EQUAL(1, parseCommandPayload(a, strlen(a), c));
  TEST_ASSERT_EQUAL(CommandType::Ack, c[0].type);
  const char* k = "{\"kantong_baru\":true}";
  TEST_ASSERT_EQUAL(1, parseCommandPayload(k, strlen(k), c));
  TEST_ASSERT_EQUAL(CommandType::KantongBaru, c[0].type);
  const char* g = "{\"target_ml_jam\":120}";
  TEST_ASSERT_EQUAL(1, parseCommandPayload(g, strlen(g), c));
  TEST_ASSERT_EQUAL_FLOAT(120, c[0].value);
  const char* bad = "{rusak";
  TEST_ASSERT_EQUAL(0, parseCommandPayload(bad, strlen(bad), c));
}

#endif

void setUp() {}
void tearDown() {}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_init_ignores_predictions);
  RUN_TEST(test_worsen_is_immediate_recover_needs_two_windows);
  RUN_TEST(test_noisy_recovery_does_not_flip);
  RUN_TEST(test_severity_mapping_and_relay);
  RUN_TEST(test_sensor_fault_overrides_model);
  RUN_TEST(test_escalation_bahaya_60s);
  RUN_TEST(test_escalation_waspada_120s);
  RUN_TEST(test_ack_silences_and_resets_umur);
  RUN_TEST(test_ack_expires_after_120s);
  RUN_TEST(test_ack_cancelled_when_worse);
  RUN_TEST(test_kantong_baru_resets);
  RUN_TEST(test_target_validation);
  RUN_TEST(test_waspada_buzzer_pulses);
#ifndef SKIP_PAYLOAD_TESTS
  RUN_TEST(test_data_payload_fields);
  RUN_TEST(test_parse_commands_stage2_format);
#endif
  return UNITY_END();
}
