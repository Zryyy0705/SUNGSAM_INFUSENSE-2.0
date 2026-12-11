#pragma once
// Wi-Fi + MQTT di task sendiri (core 0) supaya connect() yang bisa menahan beberapa detik
// tidak mengganggu sampling sensor dan alarm. Format topik sama dengan Stage 2.

#include <stddef.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

namespace net {
void begin(QueueHandle_t commandQueue);  // perintah dari topik cmd dikirim ke queue ini
bool publishData(const char* json, size_t len);
bool publishEskalasi(const char* json, size_t len);
bool wifiUp();
bool mqttUp();
void setForcedOffline(bool off);  // untuk uji T10 dari Serial ('w')
bool forcedOffline();

// Konsol jarak jauh (11 Des): baris log ke Serial sekaligus ke topik {prefix}/infus/bed/N/debug,
// dan perintah konsol lewat cmd {"cli":"r"} supaya RAW/STATUS bisa dicek tanpa kabel USB.
// conlog aman dipanggil dari task mana pun (pesan disalin ke queue; dibuang kalau penuh/offline).
void conlog(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
// Ambil satu perintah konsol yang masuk lewat MQTT. true kalau ada.
bool takeCli(char* out, size_t outLen);
}  // namespace net
