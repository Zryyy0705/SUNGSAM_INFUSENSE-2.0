# InfuSense 2.0 — Firmware ESP32

Dokumentasi lengkap (rancangan, peta pin, catatan `DISPLAY_DRIVER`/buzzer/relay, MQTT, uji): [docs/FIRMWARE.md](docs/FIRMWARE.md).

Firmware output (LED, buzzer, relay, OLED) + MQTT sesuai dokumen *Rancangan Firmware Output & MQTT* (sudah di-ACC 4 Des 2026).
Model ML yang memutuskan kelas; firmware menerjemahkan kelas ke alarm, dan alarm tetap jalan walau Wi-Fi/broker/laptop mati.

## Cara pakai (VS Code + PlatformIO)

1. Buka folder ini di VS Code (extension PlatformIO).
2. Salin `include/secrets.h.example` menjadi `include/secrets.h`, isi SSID dan password hotspot. File ini tidak masuk repo.
3. Cek tiga flag di `platformio.ini` (`[esp32_base]`) sesuai komponen kit:
   - `DISPLAY_DRIVER`: 0 tanpa layar, 3 OLED SSD1306 I2C (dipakai). Dukungan TFT sudah dihapus.
   - `BUZZER_PASSIVE`: 0 (buzzer kit ternyata tipe aktif: cukup HIGH/LOW; dites 11 Des dengan 3V3 langsung)
   - `RELAY_ACTIVE_LOW`: 0 untuk modul KY-019 (S, +, -) yang aktif-HIGH. Ganti 1 kalau relay terbalik
4. Pilih environment:
   - `esp32dev` (default): operasi nyata, membaca sensor tetes (GPIO34) dan HX711 (GPIO16/17).
   - `esp32dev_sim`: mode simulasi untuk breadboard, data & kelas dummy, tanpa rig.
5. Upload, lalu buka Serial Monitor 115200.

Unit test logika alarm/payload di laptop: `pio test -e native`.

## Wiring breadboard (panduan 7.2)

| Komponen | Pin |
|---|---|
| LED hijau / kuning / merah (+ resistor 220–330 Ω ke GND) | GPIO18 / 19 / 23 (GPIO25-27 rusak, jangan dipakai) |
| Buzzer | GPIO14 |
| Relay IN (VCC relay ke 5V/VIN, GND bersama) | GPIO13 |
| Tombol (satu kaki ke GPIO, satu ke GND) | GPIO33 |
| OLED I2C: SDA / SCL | 22 / 21 |
| PT334-6B kolektor (pull-up 10 kΩ ke 3V3) | GPIO34 |
| HX711 DT / SCK | GPIO16 / GPIO17 |

GPIO32 dan GPIO35 dicadangkan untuk servo dan sensor gelembung (Stage 4). Beban relay hanya 5 V (lampu/buzzer kedua), tanpa listrik PLN.

## Perintah Serial

| Ketik | Efek |
|---|---|
| `0`–`4` | Paksa kelas: 0 Normal, 1 Lambat/Oklusi, 2 Terlalu Cepat, 3 Tersendat, 4 Hampir Habis |
| `m` | Kembali ke model / putaran simulasi otomatis |
| `f` | Toggle gangguan sensor (simulasi) |
| `k` | Ack (sama dengan tekan singkat tombol) |
| `n` | Kantong baru (sama dengan tahan tombol 3 s) |
| `w` | Toggle putus Wi-Fi (uji offline) |
| `t` | Tare load cell (LIVE): gantung unit tanpa botol dulu |
| `c512` | Kalibrasi dengan beban 512 g (LIVE). Tare & skala disimpan di NVS |
| `r` | Toggle cetak ADC tetes & HX711 tiap 1 s (LIVE), untuk menyetel `DRIP_THRESHOLD` |
| `s` / `h` | Status / bantuan |

Kelas berlaku di jendela 10 s berikutnya. Serial mencetak `DATA {json}` tiap jendela dan `EVT ...` untuk kejadian, sama dengan Stage 2.

## Ambil data training

1. Upload env `esp32dev`. Buka Serial Monitor, ketik `r`: pastikan `adc` naik sesaat tiap tetes dan `hx=ok`.
   Kalau lonjakan tetes kecil, turunkan `DRIP_THRESHOLD` di `include/config.h` (atau ganti pull-up 22–47 kΩ).
2. Kalibrasi: gantung unit tanpa botol, ketik `t`. Gantung beban yang sudah ditimbang, ketik `c<gram>`.
3. Tutup Serial Monitor (port harus bebas), lalu jalankan logger:
   `pip install pyserial` lalu `python tools/logger.py --port COM5 --recorder Nama`.
4. Per sesi: pilih label 0–4, isi catatan, buat kondisinya, tunggu 30 s, Enter, rekam 3 menit.
   Hasil di `data/dataset.csv` (satu baris per jendela 10 s) dan `data/sessions.csv`.

## MQTT (format Stage 2, prefix `infusense-sungsam`)

| Topik | Arah | Isi |
|---|---|---|
| `infusense-sungsam/infus/bed/1/data` | ESP32 → server | JSON tiap 10 s (field Stage 2 + `confidence`, `relay`, `fitur`) |
| `infusense-sungsam/infus/bed/1/status` | ESP32 → server, retained | `online` / `offline` (LWT) |
| `infusense-sungsam/infus/eskalasi` | ESP32 → server | `bed`, `diagnosis`, `severity`, `alarm_umur_s` |
| `infusense-sungsam/infus/bed/1/cmd` | dashboard → ESP32 | `{"ack":true}`, `{"kantong_baru":true}`, `{"target_ml_jam":N}` |

Broker `broker.hivemq.com:1883`, QoS 0. Cek dari laptop dengan MQTT Explorer, subscribe `infusense-sungsam/#`.

## Logika alarm (ringkas)

- NORMAL: hijau. WASPADA (Tersendat, Hampir Habis, cek sensor): kuning + buzzer berdenyut. BAHAYA (Lambat/Oklusi, Terlalu Cepat): merah + buzzer kontinu.
- Memburuk langsung (≤ 10 s); membaik setelah 2 jendela berturut-turut.
- Relay (panggil perawat): BAHAYA, Hampir Habis, atau setelah eskalasi. Mati saat di-ack.
- Ack: buzzer & relay diam, paling lama 120 s; batal kalau memburuk.
- Eskalasi (sekali per episode): BAHAYA 60 s, WASPADA 120 s tanpa ack.
- 30 s pertama setelah boot / kantong baru: "Menyiapkan", alarm belum aktif.

## Titik sambung untuk tim

- **Sensor:** `src/sensing/sensing.cpp` sudah membaca tetes & HX711 dan mengirim `FeatureWindow` tiap 10 s. Parameter di `include/config.h` bagian Sensor.
- **Fahrian/Miftah, model:** taruh file hasil micromlgen di `src/model/model.h`. Otomatis dipakai. Kalau nama class-nya bukan `Eloquent::ML::Port::RandomForest`, tambahkan `-DMODEL_CLASS=...` di build_flags. Urutan kelas dan fitur harus sama dengan `include/types.h`.
- **Miftah/Azka, server & dashboard:** format payload di tabel di atas; contoh lengkap ada di dokumen rancangan Bagian 4.3.

## Struktur

```
include/   config.h (pin, waktu), types.h (kontrak data), secrets.h.example
src/main.cpp            alur utama + Serial console
src/alarm/              AlarmManager (logika alarm, murni C++, dites)
src/outputs/            LED/buzzer/relay, tombol, layar
src/net/                Wi-Fi + MQTT (task core 0), payload JSON
src/model/              slot model micromlgen
src/sensing/            sensor tetes IR + HX711 -> 7 fitur
tools/logger.py         logger dataset (Serial -> CSV)
src/sim/                sumber data simulasi
test/test_alarm/        unit test
```
