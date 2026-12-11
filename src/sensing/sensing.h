#pragma once
// SLOT FAHRIAN: pembacaan sensor tetes IR (GPIO34) + HX711 (GPIO16/17) dan ekstraksi fitur.
// Kontrak: kirim satu FeatureWindow ke queue tiap 10 s (xQueueSend(q, &fw, 0)).
// Jalankan sampling di task sendiri (core 1, prioritas tinggi) supaya tidak tertahan Wi-Fi/MQTT.

#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

namespace sensing {
void begin(QueueHandle_t featureQueue);
void onKantongBaru();

// Perintah Serial (mode LIVE)
void requestTare();                 // 't': gantung unit TANPA botol, lalu tare
void requestCalibrate(float grams); // 'c<gram>': gantung beban yang beratnya diketahui
void toggleRaw();                   // 'r': cetak ADC & HX711 tiap 1 s untuk menyetel ambang  // dipanggil saat botol diganti (mis. reset hitungan tetes kumulatif)
}  // namespace sensing
