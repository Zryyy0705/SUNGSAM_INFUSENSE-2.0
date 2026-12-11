#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <stdarg.h>
#include "net.h"
#include "payload.h"
#include "config.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Buat include/secrets.h dari include/secrets.h.example (isi SSID & password Wi-Fi)"
#endif

#define STR_(x) #x
#define STR(x) STR_(x)
#define TOPIC_BED     TOPIC_PREFIX "/infus/bed/" STR(BED_ID)
#define TOPIC_DATA    TOPIC_BED "/data"
#define TOPIC_STATUS  TOPIC_BED "/status"
#define TOPIC_CMD     TOPIC_BED "/cmd"
#define TOPIC_ESK     TOPIC_PREFIX "/infus/eskalasi"
#define TOPIC_DEBUG   TOPIC_BED "/debug"

namespace net {

enum class Topic : uint8_t { Data, Eskalasi };
struct OutMsg {
  Topic topic;
  uint16_t len;
  char buf[MQTT_BUFFER_BYTES];
};

static WiFiClient wifiClient;
static PubSubClient mqtt(wifiClient);
static QueueHandle_t cmdQ;
static QueueHandle_t outQ;
static volatile bool wifiOk = false;
static volatile bool mqttOk = false;
static volatile bool forcedOff = false;

constexpr size_t LOG_LINE = 240;
constexpr size_t CLI_LEN = 32;
struct LogMsg { char s[LOG_LINE]; };
struct CliMsg { char s[CLI_LEN]; };
static QueueHandle_t logQ;
static QueueHandle_t cliQ;

constexpr uint32_t WIFI_RETRY_MS = 15000;

static void onMessage(char* topic, uint8_t* payload, unsigned int len) {
  // Perintah konsol jarak jauh: {"cli":"r"}, {"cli":"s"}, {"cli":"c550"}, dst.
  {
    JsonDocument doc;
    if (!deserializeJson(doc, (const char*)payload, len) && doc["cli"].is<const char*>()) {
      CliMsg m{};
      strncpy(m.s, doc["cli"].as<const char*>(), CLI_LEN - 1);
      if (xQueueSend(cliQ, &m, 0) != pdTRUE) Serial.println("ERR antrean cli penuh");
      return;
    }
  }
  Command cmds[3];
  const int n = parseCommandPayload((const char*)payload, len, cmds);
  if (n == 0) Serial.printf("EVT %lu cmd_tidak_valid\n", (unsigned long)(millis() / 1000));
  for (int i = 0; i < n; i++) xQueueSend(cmdQ, &cmds[i], 0);
}

static bool connectMqtt() {
  const String clientId = String(TOPIC_PREFIX) + "-bed-" + BED_ID + "-" + String((uint32_t)ESP.getEfuseMac(), HEX);
  // LWT: broker menulis "offline" (retained) kalau alat putus mendadak. Sama dengan Stage 2.
  if (!mqtt.connect(clientId.c_str(), TOPIC_STATUS, 0, true, "offline")) return false;
  mqtt.publish(TOPIC_STATUS, "online", true);
  mqtt.subscribe(TOPIC_CMD);
  return true;
}

static void netTask(void*) {
  uint32_t lastWifiTry = 0;
  uint32_t lastMqttTry = 0;
  uint32_t backoff = BACKOFF_START_MS;
  bool wasForced = false;
  OutMsg msg;

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWifiTry = millis();

  for (;;) {
    const uint32_t now = millis();

    if (forcedOff) {
      if (!wasForced) {
        mqtt.disconnect();
        WiFi.disconnect(true);
        wasForced = true;
      }
    } else if (wasForced) {
      wasForced = false;
      WiFi.mode(WIFI_STA);
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
      lastWifiTry = now;
    }

    wifiOk = !forcedOff && WiFi.status() == WL_CONNECTED;
    if (!forcedOff && !wifiOk && now - lastWifiTry >= WIFI_RETRY_MS) {
      WiFi.disconnect();
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
      lastWifiTry = now;
    }

    if (wifiOk) {
      if (!mqtt.connected() && now - lastMqttTry >= backoff) {
        lastMqttTry = now;
        if (connectMqtt()) {
          backoff = BACKOFF_START_MS;
          Serial.println("MQTT connected");
        } else {
          backoff = min(backoff * 2, BACKOFF_MAX_MS);  // 1, 2, 4 ... 30 s (Stage 2)
          Serial.printf("MQTT gagal (state %d), coba lagi %lu ms\n", mqtt.state(), (unsigned long)backoff);
        }
      }
      mqtt.loop();
    }
    mqttOk = wifiOk && mqtt.connected();

    // Kirim antrian. Saat offline pesan dibuang (QoS 0, tanpa buffer, sama dengan Stage 2).
    while (xQueueReceive(outQ, &msg, 0) == pdTRUE) {
      if (!mqttOk) continue;
      const char* t = msg.topic == Topic::Data ? TOPIC_DATA : TOPIC_ESK;
      mqtt.publish(t, (const uint8_t*)msg.buf, msg.len, false);
    }
    LogMsg lm;
    while (xQueueReceive(logQ, &lm, 0) == pdTRUE) {
      if (mqttOk) mqtt.publish(TOPIC_DEBUG, lm.s, false);
    }

    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

static bool enqueue(Topic t, const char* json, size_t len) {
  if (len == 0 || len >= MQTT_BUFFER_BYTES) return false;
  static OutMsg m;  // hanya dipanggil dari loop() (satu task), jadi aman static
  m.topic = t;
  m.len = (uint16_t)len;
  memcpy(m.buf, json, len);
  return xQueueSend(outQ, &m, 0) == pdTRUE;
}

void begin(QueueHandle_t commandQueue) {
  cmdQ = commandQueue;
  outQ = xQueueCreate(4, sizeof(OutMsg));
  logQ = xQueueCreate(8, sizeof(LogMsg));
  cliQ = xQueueCreate(4, sizeof(CliMsg));
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(MQTT_BUFFER_BYTES + 128);
  mqtt.setCallback(onMessage);
  mqtt.setSocketTimeout(5);
  xTaskCreatePinnedToCore(netTask, "net", 8192, nullptr, 1, nullptr, 0);
}

bool publishData(const char* json, size_t len) { return enqueue(Topic::Data, json, len); }
bool publishEskalasi(const char* json, size_t len) { return enqueue(Topic::Eskalasi, json, len); }
bool wifiUp() { return wifiOk; }

void conlog(const char* fmt, ...) {
  LogMsg m;
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(m.s, sizeof(m.s), fmt, ap);
  va_end(ap);
  Serial.println(m.s);
  if (logQ && mqttOk) xQueueSend(logQ, &m, 0);  // jangan menunggu: sensing & loop tidak boleh tertahan
}

bool takeCli(char* out, size_t outLen) {
  CliMsg m;
  if (!cliQ || xQueueReceive(cliQ, &m, 0) != pdTRUE) return false;
  strncpy(out, m.s, outLen - 1);
  out[outLen - 1] = 0;
  return true;
}
bool mqttUp() { return mqttOk; }
void setForcedOffline(bool off) { forcedOff = off; }
bool forcedOffline() { return forcedOff; }

}  // namespace net
