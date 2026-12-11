// Sensor tetes IR (PT334-6B di GPIO34) + load cell HX711 (GPIO16/17) -> FeatureWindow tiap 10 s.
//
// Satu task di core 1, berjalan tiap 1 ms:
//   - Tetes: ADC dibandingkan dengan baseline yang bergerak lambat. Tetesan menghalangi cahaya IR,
//     tegangan kolektor naik sesaat. Lonjakan > DRIP_THRESHOLD = satu tetes, dengan histeresis
//     dan jeda minimum DRIP_MIN_INTERVAL_MS supaya tetes ganda tidak terhitung dua kali.
//   - Berat: HX711 dibaca saat ready (~10 Hz), dirata-rata per detik, disimpan 180 s terakhir
//     untuk regresi weight_slope.
//   - Tiap WINDOW_MS: hitung 7 fitur dan kirim ke queue.
// Tare & faktor kalibrasi disimpan di NVS (Preferences), jadi tidak hilang saat ESP32 restart.

#include <Arduino.h>
#include <HX711.h>
#include <Preferences.h>
#include <math.h>
#include "sensing.h"
#include "types.h"
#include "config.h"
#include "../net/net.h"

namespace sensing {

static QueueHandle_t q;
static HX711 hx;
static Preferences prefs;

// ---- kalibrasi ----
static long hxOffset = 0;
static float hxScale = DEFAULT_HX_SCALE;
static volatile bool tareReq = false;
static volatile float calReqG = 0;  // > 0 = minta kalibrasi
static volatile bool rawOn = false;
static volatile bool kantongBaruReq = false;

// ---- tetes ----
constexpr uint8_t MAX_DROPS = 128;
static uint32_t drops[MAX_DROPS];  // waktu tetes dalam jendela berjalan
static uint8_t nDrops = 0;
static uint32_t lastDropMs = 0;     // tetes terakhir (bisa dari jendela sebelumnya)
static bool haveLastDrop = false;
static float base = -1;
static bool inDrop = false;
static uint32_t dropStartMs = 0;

// ---- berat ----
static float wRing[WEIGHT_REG_S];   // rata-rata berat per detik (g)
static uint16_t wHead = 0, wCount = 0;
static double secSum = 0;
static uint16_t secN = 0;
static float lastWeightG = 0;
static long lastRaw = 0;
static uint32_t lastHxMs = 0;     // pembacaan HX711 valid terakhir

// ---- akumulasi rata-rata raw untuk tare/kalibrasi ----
static double accRaw = 0;
static uint8_t accN = 0;
constexpr uint8_t ACC_SAMPLES = 20;  // ~2 s

static float toGram(long raw) { return (raw - hxOffset) / hxScale; }

static void loadCal() {
  prefs.begin("infusense", true);
  hxOffset = prefs.getLong("hx_off", 0);
  hxScale = prefs.getFloat("hx_scale", DEFAULT_HX_SCALE);
  prefs.end();
  if (hxScale == 0 || isnan(hxScale)) hxScale = DEFAULT_HX_SCALE;
}

static void saveCal() {
  prefs.begin("infusense", false);
  prefs.putLong("hx_off", hxOffset);
  prefs.putFloat("hx_scale", hxScale);
  prefs.end();
}

static void resetWeightHistory() {
  wHead = wCount = 0;
  secSum = 0;
  secN = 0;
}

// Regresi linear berat (g) terhadap waktu -> g/menit. Butuh minimal 20 s data.
static float weightSlopeGPerMin() {
  if (wCount < 20) return 0;
  double sx = 0, sy = 0, sxx = 0, sxy = 0;
  for (uint16_t i = 0; i < wCount; i++) {
    const uint16_t idx = (wHead + WEIGHT_REG_S - wCount + i) % WEIGHT_REG_S;
    const double x = i, y = wRing[idx];
    sx += x; sy += y; sxx += x * x; sxy += x * y;
  }
  const double n = wCount;
  const double den = n * sxx - sx * sx;
  if (den == 0) return 0;
  return (float)((n * sxy - sx * sy) / den * 60.0);  // per detik -> per menit
}

// Tetes terakhir sebelum jendela ini dimulai (0 kalau belum ada).
static uint32_t windowPrevDrop = 0;
static uint32_t prevDropBeforeWindow() { return windowPrevDrop; }

static FeatureWindow buildWindow(uint32_t seq, uint32_t now, bool irOk) {
  FeatureWindow f;
  f.seq = seq;

  // Interval antartetes: sertakan tetes terakhir jendela sebelumnya supaya tidak hilang satu interval.
  float sum = 0, sum2 = 0;
  uint8_t nInt = 0;
  uint32_t prev = prevDropBeforeWindow();
  for (uint8_t i = 0; i < nDrops; i++) {
    if (prev != 0) {
      const float dt = (drops[i] - prev) / 1000.0f;
      sum += dt; sum2 += dt * dt; nInt++;
    }
    prev = drops[i];
  }
  if (nInt >= 1) {
    f.drip_interval_mean = sum / nInt;
  } else {
    // Tidak ada interval utuh: pakai waktu sejak tetes terakhir (maks 60 s) supaya aliran berhenti tetap terlihat.
    f.drip_interval_mean = haveLastDrop ? fminf((now - lastDropMs) / 1000.0f, 60.0f) : 60.0f;
  }
  if (nInt >= 2) {
    const float mean = sum / nInt;
    const float var = fmaxf(0.0f, sum2 / nInt - mean * mean);
    f.drip_interval_cv = mean > 0 ? sqrtf(var) / mean : 0;
  }
  f.drip_count = nDrops;
  f.flow_drip = nDrops * 60000.0f / (DROP_FACTOR_PER_ML * WINDOW_MS);  // ml/menit

  f.weight_slope = weightSlopeGPerMin();          // g/menit, negatif saat cairan keluar
  const float flowWeight = -f.weight_slope;       // ml/menit (rho ~ 1 g/ml)
  f.flow_ratio = flowWeight > 0.05f ? f.flow_drip / flowWeight : 0;
  f.weight_remaining = lastWeightG;

  f.ir_ok = irOk;
  f.hx711_ok = (now - lastHxMs) < HX_TIMEOUT_MS;
  return f;
}

static void task(void*) {
  TickType_t wake = xTaskGetTickCount();
  uint32_t windowStart = millis();
  uint32_t secStart = windowStart;
  uint32_t seq = 0;
  int adcMin = 4095, adcMax = 0;
  uint16_t dropsSec = 0;

  for (;;) {
    vTaskDelayUntil(&wake, 1);  // 1 ms
    const uint32_t now = millis();

    if (kantongBaruReq) {
      kantongBaruReq = false;
      resetWeightHistory();
    }

    // ---------------- tetes ----------------
    const int x = analogRead(PIN_DRIP);
    if (x < adcMin) adcMin = x;
    if (x > adcMax) adcMax = x;
    if (base < 0) base = x;
    const float s = DRIP_POLARITY * (x - base);
    if (!inDrop) {
      base += (x - base) * 0.002f;  // tau ~0,5 s, hanya saat tidak ada tetes
      if (s > DRIP_THRESHOLD && (!haveLastDrop || now - lastDropMs >= DRIP_MIN_INTERVAL_MS)) {
        inDrop = true;
        dropStartMs = now;
        if (nDrops < MAX_DROPS) drops[nDrops++] = now;
        lastDropMs = now;
        haveLastDrop = true;
        dropsSec++;
      }
    } else if (s < DRIP_THRESHOLD / 2) {
      inDrop = false;
    } else if (now - dropStartMs > DRIP_STUCK_MS) {
      inDrop = false;  // level cahaya berubah permanen: ikuti baseline baru
      base = x;
    }

    // ---------------- berat ----------------
    if (hx.is_ready()) {
      const long raw = hx.read();
      lastRaw = raw;
      // DT tertahan LOW (HX711 tanpa daya / putus) terbaca 0, DT tertahan HIGH terbaca -1: bukan data valid.
      if (raw != 0 && raw != -1) {
        lastHxMs = now;
        secSum += toGram(raw);
        secN++;
      }
      if (tareReq || calReqG > 0) {
        accRaw += raw;
        if (++accN >= ACC_SAMPLES) {
          const long avg = (long)(accRaw / accN);
          if (tareReq) {
            hxOffset = avg;
            tareReq = false;
            saveCal();
            resetWeightHistory();  // satuan berubah: buang riwayat lama supaya weight_slope tidak melonjak
            net::conlog("OK tare: offset=%ld (disimpan)", hxOffset);
          } else {
            const float g = calReqG;
            calReqG = 0;
            if (avg != hxOffset) {
              hxScale = (avg - hxOffset) / g;
              saveCal();
              resetWeightHistory();
              net::conlog("OK kalibrasi %.1f g: scale=%.3f (disimpan)", g, hxScale);
            } else {
              net::conlog("ERR kalibrasi gagal: pembacaan sama dengan tare");
            }
          }
          accRaw = 0;
          accN = 0;
        }
      }
    }

    // ---------------- tiap 1 s ----------------
    if (now - secStart >= 1000) {
      secStart += 1000;
      if (secN > 0) {
        lastWeightG = secSum / secN;
        wRing[wHead] = lastWeightG;
        wHead = (wHead + 1) % WEIGHT_REG_S;
        if (wCount < WEIGHT_REG_S) wCount++;
      }
      secSum = 0;
      secN = 0;
      if (rawOn) {
        net::conlog("RAW adc=%d..%d base=%.0f thr=+%d tetes/s=%u | hx_raw=%ld berat=%.1fg hx=%s",
                      adcMin, adcMax, base, DRIP_THRESHOLD, dropsSec, lastRaw, lastWeightG,
                      (now - lastHxMs) < HX_TIMEOUT_MS ? "ok" : "TIDAK MERESPONS");
      }
      adcMin = 4095;
      adcMax = 0;
      dropsSec = 0;
    }

    // ---------------- tiap jendela ----------------
    if (now - windowStart >= WINDOW_MS) {
      windowStart += WINDOW_MS;
      const bool irOk = base >= ADC_SAT_LOW && base <= ADC_SAT_HIGH;
      FeatureWindow f = buildWindow(seq++, now, irOk);
      xQueueSend(q, &f, 0);
      windowPrevDrop = haveLastDrop ? lastDropMs : 0;
      nDrops = 0;
    }
  }
}

void begin(QueueHandle_t featureQueue) {
  q = featureQueue;
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_DRIP, ADC_11db);  // rentang 0..~3,3 V
  hx.begin(PIN_HX_DT, PIN_HX_SCK);
  loadCal();
  Serial.printf("sensing: tetes GPIO%d, HX711 DT=%d SCK=%d, offset=%ld scale=%.3f%s\n", PIN_DRIP, PIN_HX_DT,
                PIN_HX_SCK, hxOffset, hxScale, hxScale == DEFAULT_HX_SCALE ? " (BELUM KALIBRASI)" : "");
  xTaskCreatePinnedToCore(task, "sensing", 6144, nullptr, 3, nullptr, 1);
}

void onKantongBaru() { kantongBaruReq = true; }

void requestTare() {
  net::conlog("tare: pastikan unit tergantung TANPA botol, mengukur ~2 s...");
  tareReq = true;
}

void requestCalibrate(float grams) {
  if (!(grams > 0)) {
    net::conlog("ERR format: c<gram>, mis. c512");
    return;
  }
  net::conlog("kalibrasi: beban %.1f g, mengukur ~2 s...", grams);
  calReqG = grams;
}

void toggleRaw() {
  rawOn = !rawOn;
  net::conlog("OK cetak RAW = %d", (int)rawOn);
}

}  // namespace sensing
