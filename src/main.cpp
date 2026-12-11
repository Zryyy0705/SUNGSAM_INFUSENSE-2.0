// InfuSense 2.0 - firmware ESP32
// Alur: FeatureWindow (sensor/simulasi) -> classifier (model ML) -> AlarmManager -> output + MQTT.
// Keputusan alarm ada di ESP32, jadi alat tetap bekerja walau Wi-Fi/broker/laptop mati.

#include <Arduino.h>
#include "config.h"
#include "types.h"
#include "alarm/alarm_manager.h"
#include "model/classifier.h"
#include "net/net.h"
#include "net/payload.h"
#include "outputs/button.h"
#include "outputs/display.h"
#include "outputs/outputs.h"
#include "sensing/sensing.h"
#include "sim/sim_source.h"

#ifndef SIM_MODE
#define SIM_MODE 0
#endif

static QueueHandle_t featureQ;
static QueueHandle_t cmdQ;
static AlarmManager alarmMgr;
static Telemetry tele;
static bool hasWindow = false;
static uint32_t lastDisplayMs = 0;
static char jsonBuf[MQTT_BUFFER_BYTES];

static unsigned long nowS() { return millis() / 1000; }

static void handleCommand(const Command& c, const char* source) {
  const uint32_t now = millis();
  const bool ok = alarmMgr.onCommand(c, now);
  switch (c.type) {
    case CommandType::Ack:
      net::conlog("EVT %lu ack (%s)", nowS(), source);
      break;
    case CommandType::KantongBaru:
      net::conlog("EVT %lu kantong_baru (%s)", nowS(), source);
      break;
    case CommandType::SetTarget:
      if (ok) net::conlog("EVT %lu target_ml_jam %.0f (%s)", nowS(), c.value, source);
      else net::conlog("EVT %lu target_ml_jam_tidak_valid %.1f (%s)", nowS(), c.value, source);
      break;
  }
}

static void printStatus() {
  const AlarmState& a = alarmMgr.state();
  char extra[48] = "";
#if SIM_MODE
  snprintf(extra, sizeof(extra), " auto=%d sensor_fault=%d", sim::autoCycle(), sim::sensorFault());
#endif
  net::conlog("STATUS mode=%s diagnosis=%s severity=%s acked=%d umur=%.0fs relay=%d init=%d "
              "wifi=%d mqtt=%d model=%d paksa=%d%s heap=%u",
              SIM_MODE ? "SIM" : "LIVE", diagnosisName(a.diagnosis), severityName(a.severity), a.acked,
              a.alarmUmurS, a.relay, a.initializing, net::wifiUp(), net::mqttUp(), classifier::hasModel(),
              classifier::forced(), extra, ESP.getFreeHeap());
}

static void printHelp() {
  Serial.println(F("Perintah Serial:\n"
                   "  0..4  paksa kelas (0 Normal, 1 Lambat/Oklusi, 2 Terlalu Cepat, 3 Tersendat, 4 Hampir Habis)\n"
                   "  m     kembali ke model/simulasi otomatis\n"
                   "  f     toggle gangguan sensor (SIM)\n"
                   "  k     ack      n  kantong baru\n"
                   "  w     toggle putus Wi-Fi (uji offline)\n"
                   "  t     tare load cell (LIVE, tanpa botol)   c<gram> kalibrasi, mis. c512\n"
                   "  r     toggle cetak ADC tetes & HX711 tiap 1 s (LIVE)\n"
                   "  s     status   h  bantuan\n"
                   "Jarak jauh: kirim {\"cli\":\"r\"} ke topik .../cmd, balasan di topik .../debug"));
}

// Satu perintah konsol. Dipakai Serial dan MQTT {"cli":"..."} (konsol jarak jauh).
static void runCli(char ch, float arg) {
  if (ch >= '0' && ch <= '4') {
#if SIM_MODE
    sim::setClass((InfusClass)(ch - '0'));  // fitur simulasi ikut menyesuaikan kelas
#endif
    classifier::force(ch - '0');
    net::conlog("OK kelas dipaksa %c (berlaku di jendela berikutnya)", ch);
  } else if (ch == 'm') {
    classifier::force(-1);
#if SIM_MODE
    sim::setAutoCycle(true);
#endif
    net::conlog("OK paksaan kelas dimatikan");
  } else if (ch == 'f') {
#if SIM_MODE
    sim::toggleSensorFault();
    net::conlog("OK gangguan sensor = %d", sim::sensorFault());
#endif
  } else if (ch == 'k') {
    handleCommand(Command{CommandType::Ack, 0}, "konsol");
  } else if (ch == 'n') {
    handleCommand(Command{CommandType::KantongBaru, 0}, "konsol");
#if !SIM_MODE
  } else if (ch == 't') {
    sensing::requestTare();
  } else if (ch == 'c') {
    sensing::requestCalibrate(arg);
  } else if (ch == 'r') {
    sensing::toggleRaw();
#endif
  } else if (ch == 'w') {
    net::setForcedOffline(!net::forcedOffline());
    net::conlog("OK paksa offline = %d", net::forcedOffline());
  } else if (ch == 's') {
    printStatus();
  } else if (ch == 'h' || ch == '?') {
    printHelp();
  }
}

static void serialConsole() {
  while (Serial.available()) {
    const char ch = (char)Serial.read();
    runCli(ch, ch == 'c' ? Serial.parseFloat() : 0);  // c: ketik mis. c512 lalu Enter
  }
}

// Perintah dari MQTT, mis. "r", "s", "c550". Huruf diproses berurutan; c membaca angka sesudahnya.
static void remoteConsole() {
  char line[32];
  while (net::takeCli(line, sizeof(line))) {
    net::conlog("CLI> %s", line);
    for (const char* p = line; *p; p++) {
      if (*p == 'c') {
        char* end;
        const float g = strtof(p + 1, &end);
        runCli('c', g);
        p = end - 1;
      } else {
        runCli(*p, 0);
      }
    }
  }
}

static void onWindow(const FeatureWindow& f, uint32_t now) {
  const Prediction p = classifier::classify(f);
  const DiagnosisChange ch = alarmMgr.onWindow(f, p, now);
  if (ch.changed) {
    net::conlog("EVT %lu diagnosis %s->%s", nowS(), diagnosisName(ch.from), diagnosisName(ch.to));
  }
  tele.fluidTotalMl += f.drip_count / DROP_FACTOR_PER_ML;
  tele.f = f;
  hasWindow = true;
}

static void publishData() {
  tele.tsS = nowS();
  tele.a = alarmMgr.state();
  const size_t n = buildDataPayload(tele, jsonBuf, sizeof(jsonBuf));
  if (n == 0) {
    Serial.println("ERR payload data terlalu besar");
    return;
  }
  Serial.print("DATA ");
  Serial.write((const uint8_t*)jsonBuf, n);
  Serial.println();
  net::publishData(jsonBuf, n);
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.printf("\nInfuSense 2.0 bed %d, mode %s, model %s\n", BED_ID, SIM_MODE ? "SIMULASI" : "LIVE",
                classifier::hasModel() ? "ada" : "belum ada (kelas dummy)");

  outputs::begin();
  button::begin();
  display::begin();
  display::splash(SIM_MODE);
  outputs::selfTest();

  featureQ = xQueueCreate(4, sizeof(FeatureWindow));
  cmdQ = xQueueCreate(8, sizeof(Command));

  alarmMgr.begin(millis(), DEFAULT_TARGET_ML_H);
  tele.sim = SIM_MODE;

#if SIM_MODE
  sim::begin(featureQ);
#else
  sensing::begin(featureQ);
#endif
  net::begin(cmdQ);

  Serial.printf("EVT %lu boot\n", nowS());
  printHelp();
}

void loop() {
  const uint32_t now = millis();

  serialConsole();
  remoteConsole();

  switch (button::poll(now)) {
    case ButtonEvent::ShortPress: handleCommand(Command{CommandType::Ack, 0}, "tombol"); break;
    case ButtonEvent::LongPress:  handleCommand(Command{CommandType::KantongBaru, 0}, "tombol"); break;
    default: break;
  }

  Command c;
  while (xQueueReceive(cmdQ, &c, 0) == pdTRUE) handleCommand(c, "mqtt");

  // Kantong baru: reset volume kumulatif (sama dengan Stage 2)
  if (alarmMgr.takeKantongBaru()) {
    tele.fluidTotalMl = 0;
#if SIM_MODE
    sim::refill();
#else
    sensing::onKantongBaru();
#endif
  }

  FeatureWindow f;
  bool newWindow = false;
  while (xQueueReceive(featureQ, &f, 0) == pdTRUE) {
    onWindow(f, now);
    newWindow = true;
  }

  alarmMgr.tick(now);

  if (alarmMgr.takeEscalation()) {
    const size_t n = buildEskalasiPayload(BED_ID, alarmMgr.state(), jsonBuf, sizeof(jsonBuf));
    net::conlog("EVT %lu eskalasi %s", nowS(), diagnosisName(alarmMgr.state().diagnosis));
    net::publishEskalasi(jsonBuf, n);
  }

  // Satu pesan data per jendela 10 s (satu pesan = satu baris dataset di server).
  if (newWindow) publishData();

  outputs::apply(planOutputs(alarmMgr.state(), now));

  if (now - lastDisplayMs >= DISPLAY_REFRESH_MS) {
    lastDisplayMs = now;
    tele.a = alarmMgr.state();
    display::update(tele, hasWindow, net::wifiUp(), net::mqttUp());
  }

  delay(5);
}
