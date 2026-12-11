#pragma once
// Semua angka yang bisa disetel ada di sini. Pin mengikuti Panduan Stage 3 bagian 7.2.

#include <stdint.h>

// ---------- Identitas & MQTT (format Stage 2, prefix Stage 3) ----------
#define BED_ID            1
#define TOPIC_PREFIX      "infusense-sungsam"
#define MQTT_HOST         "broker.hivemq.com"
#define MQTT_PORT         1883
#define MQTT_BUFFER_BYTES 1024

// ---------- Pin (panduan 7.2) ----------
// Sensor (milik Fahrian, jangan dipakai modul output): GPIO34 IR, GPIO16 HX711 DT, GPIO17 HX711 SCK
#define PIN_LED_GREEN   18   // dipindah dari 25 (11 Des): GPIO25-27 rusak, jangan dipakai
#define PIN_LED_YELLOW  19   // dipindah dari 26
#define PIN_LED_RED     23   // dipindah dari 27
#define PIN_BUZZER      14
#define PIN_RELAY       13
#define PIN_BUTTON      33   // pull-up internal, tombol ke GND

// OLED I2C (DISPLAY_DRIVER=3). Sengaja ditukar dari default ESP32.
#define PIN_I2C_SDA   22
#define PIN_I2C_SCL   21

// ---------- Sensor (sensing.cpp) ----------
#define PIN_DRIP      34   // kolektor PT334-6B, pull-up 10k ke 3V3 (ADC1)
#define PIN_HX_DT     16
#define PIN_HX_SCK    17
constexpr int      DRIP_POLARITY        = 1;     // +1: tetes menaikkan tegangan (cahaya terhalang). -1 kalau terbalik
constexpr int      DRIP_THRESHOLD       = 400;    // ambang lonjakan ADC di atas baseline (0..4095). Setel pakai perintah 'r'
constexpr uint32_t DRIP_MIN_INTERVAL_MS = 150;   // jeda minimum antartetes (anti tetes ganda), maks 400 tpm
constexpr uint32_t DRIP_STUCK_MS        = 500;   // lonjakan lebih lama dari ini = perubahan cahaya, bukan tetes
constexpr int      ADC_SAT_LOW          = 30;    // baseline di luar rentang ini = ir_ok false
constexpr int      ADC_SAT_HIGH         = 4050;
constexpr uint16_t WEIGHT_REG_S         = 180;   // weight_slope = regresi berat 3 menit terakhir
constexpr uint32_t HX_TIMEOUT_MS        = 1000;  // HX711 tidak ready selama ini = hx711_ok false
constexpr float    DEFAULT_HX_SCALE     = 420.0f; // placeholder sampai kalibrasi ('c<gram>'), disimpan di NVS

// ---------- Waktu ----------
constexpr uint32_t WINDOW_MS            = 10000;  // satu jendela fitur = 10 s
constexpr uint32_t INIT_MS              = 30000;  // "Menyiapkan..." setelah boot / kantong baru
constexpr uint8_t  RECOVER_WINDOWS      = 2;      // turun severity butuh 2 jendela berturut-turut
constexpr uint32_t ESK_BAHAYA_S         = 60;     // eskalasi BAHAYA (keputusan tim 4 Des)
constexpr uint32_t ESK_WASPADA_S        = 120;    // eskalasi WASPADA
constexpr uint32_t ACK_SILENCE_MS       = 120000; // buzzer bunyi lagi 120 s setelah ack (IEC 60601-2-24)
constexpr uint32_t BUTTON_DEBOUNCE_MS   = 50;
constexpr uint32_t BUTTON_LONG_MS       = 3000;   // tekan lama = kantong baru
constexpr uint32_t DISPLAY_REFRESH_MS   = 1000;
constexpr uint32_t PUBLISH_PERIOD_MS    = WINDOW_MS; // satu pesan data per jendela

// Pola buzzer WASPADA ("berdenyut lambat" seperti Stage 2)
constexpr uint32_t BEEP_WASPADA_ON_MS   = 300;
constexpr uint32_t BEEP_WASPADA_PERIOD  = 2000;
constexpr uint16_t BUZZER_TONE_HZ       = 2700;   // hanya untuk buzzer pasif

// ---------- Infus ----------
constexpr float DROP_FACTOR_PER_ML   = 20.0f;  // set infus 20 tetes/ml
constexpr float DEFAULT_TARGET_ML_H  = 60.0f;
constexpr float TARGET_MIN_ML_H      = 10.0f;  // rentang cmd target_ml_jam sama dengan Stage 2
constexpr float TARGET_MAX_ML_H      = 500.0f;

// ---------- Reconnect (sama dengan Stage 2) ----------
constexpr uint32_t BACKOFF_START_MS = 1000;
constexpr uint32_t BACKOFF_MAX_MS   = 30000;
