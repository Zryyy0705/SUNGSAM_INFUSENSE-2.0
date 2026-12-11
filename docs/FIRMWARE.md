# InfuSense 2.0 — Dokumentasi Firmware Output & MQTT

Ringkasan rancangan yang sudah di-ACC (4 Des 2026) plus catatan konfigurasi firmware.
Versi lengkap dengan sumber: https://claude.ai/artifact/BQqDnS8tJdgVYsJVXir2SX

## 1. Prinsip

- Model ML di ESP32 yang memutuskan kelas. Firmware hanya menerjemahkan kelas ke alarm (LED, buzzer, relay, layar) dan mengirim data lewat MQTT.
- Alarm tetap jalan walau Wi-Fi, broker, atau laptop mati.
- Format MQTT, payload, perintah, dan perilaku alarm mengikuti Stage 2. Yang berubah hanya business logic (diagnosis rule-based diganti kelas model) dan hal yang wajib karena hardware Stage 3 berbeda.

| Aspek | Status vs Stage 2 |
|---|---|
| Broker HiveMQ publik, QoS 0, LWT, backoff 1–30 s | Tetap |
| Topik `data`, `status`, `eskalasi`, `cmd` | Tetap (prefix baru `infusense-sungsam`) |
| Perintah `ack`, `kantong_baru`, `target_ml_jam` | Tetap |
| Severity NORMAL / WASPADA / BAHAYA, ack batal saat memburuk | Tetap |
| Serial `DATA` + `EVT` | Tetap |
| Isi `diagnosis` | Berubah: dari kelas model |
| `confidence`, `fitur`, `relay` | Baru |
| Interval publish | Berubah: 2 s → 10 s (satu jendela fitur) |
| `kappa`, `gerak`, `tilt_deg`, `udara_ml`, `klem` | Dihapus (sensornya tidak ada) |
| Eskalasi | Berubah: BAHAYA 60 s, WASPADA 120 s (dulu 120 s semua) |

## 2. Perilaku output

| `diagnosis` | Sumber | Severity | LED | Buzzer | Relay | Layar |
|---|---|---|---|---|---|---|
| `NORMAL` | Model | NORMAL | Hijau | Mati | Mati | NORMAL, latar hijau |
| `TERSENDAT` | Model | WASPADA | Kuning | Berdenyut lambat | Mati | TERSENDAT, latar kuning |
| `HAMPIR_HABIS` | Model | WASPADA | Kuning | Berdenyut lambat | Nyala (ganti botol) | HAMPIR HABIS + sisa ml |
| `LAMBAT_OKLUSI` | Model | BAHAYA | Merah | Kontinu | Nyala | LAMBAT/OKLUSI, latar merah |
| `TERLALU_CEPAT` | Model | BAHAYA | Merah | Kontinu | Nyala | TERLALU CEPAT, latar merah |
| `SENSOR_BERMASALAH` | Cek lokal (IR/HX711 tidak valid) | WASPADA | Kuning | Berdenyut lambat | Mati | CEK SENSOR |

- **Memburuk:** langsung di jendela pertama (≤ 10 s). **Membaik:** setelah 2 jendela berturut-turut (20 s).
- **30 s pertama** setelah boot atau kantong baru: layar "Menyiapkan", LED hijau kedip, alarm belum aktif.
- **Relay** (panggil perawat) juga nyala setelah eskalasi. Beban relay hanya 5 V, tanpa listrik PLN.
- **Tombol GPIO33:** tekan singkat = Ack, tahan 3 s = Kantong Baru.
- **Ack:** buzzer dan relay diam paling lama 120 s (batas audio pause IEC 60601-2-24), lalu bunyi lagi kalau masalah masih ada. Ack batal kalau severity memburuk.
- **Eskalasi:** satu pesan per episode alarm kalau tidak di-ack selama 60 s (BAHAYA) atau 120 s (WASPADA).

Dasar severity: IEC 60601-2-24 menetapkan oklusi dan overinfusion sebagai alarm high priority, menjelang habis low priority. Studi respons alarm menunjukkan alarm penting umumnya ditangani ≤ 1 menit.

## 3. Peta pin

| Komponen | Pin ESP32 | Catatan |
|---|---|---|
| PT334-6B (sensor tetes) | GPIO34 (ADC1) | Milik modul sensor (Fahrian) |
| HX711 DT / SCK | GPIO16 / GPIO17 | Milik modul sensor. Pada board WROVER, 16/17 dipakai PSRAM |
| LED hijau / kuning / merah | GPIO18 / 19 / 23 (dipindah dari 25/26/27, pin rusak 11 Des) | Resistor 220–330 Ω ke GND |
| Buzzer | GPIO14 | Bisa "cit" sebentar saat boot, wajar |
| Relay IN | GPIO13 | VCC relay ke 5V/VIN, GND bersama |
| Tombol | GPIO33 | Pull-up internal, tombol ke GND |
| (dulu TFT SPI) | GPIO18 / 23 / 19 | Dukungan TFT dihapus 10 Des; pin sekarang dipakai LED |
| TFT CS / DC / RST | GPIO5 / 4 / 32 | Backlight ke 3.3V |
| **OLED I2C SDA / SCL** | **GPIO22 / GPIO21** | Untuk `DISPLAY_DRIVER=3` (diubah 10 Des: SDA dan SCL ditukar) |

Hindari GPIO 6–11 (flash), 0/2/12/15 (strapping), 35–39 (input saja).
Semua pin bisa diubah di `include/config.h`.

## 4. Catatan konfigurasi (`platformio.ini`, bagian `[esp32_base]`)

### `DISPLAY_DRIVER`

| Nilai | Layar | Koneksi | Library |
|---|---|---|---|
| `0` | Tanpa layar | – | – |
| `1` | TFT ST7735 1.8" (160×128) | SPI | Adafruit ST7735 |
| `2` | TFT ILI9341 2.4"/2.8" (320×240) | SPI | Adafruit ILI9341 |
| `3` | OLED SSD1306 0.96" (128×64) | I2C, alamat 0x3C, SDA 22 / SCL 21 | Adafruit SSD1306 |

Catatan:
- Default di file adalah `1`. **Kalau pakai OLED, ganti ke `-DDISPLAY_DRIVER=3`.**
- ST7735: kalau warna terbalik atau gambar bergeser, ganti `INITR_BLACKTAB` di `src/outputs/display.cpp` ke `INITR_GREENTAB` atau `INITR_144GREENTAB`.
- OLED: kalau Serial mencetak `WARN OLED tidak terdeteksi`, cek kabel SDA/SCL dan alamat (beberapa modul memakai 0x3D).
- OLED monokrom: warna severity diganti bingkai dan teks; tampilan lebih ringkas.

### `BUZZER_PASSIVE`

- `0` = buzzer aktif (bunyi cukup diberi HIGH). Default.
- `1` = buzzer pasif (perlu nada PWM 2,7 kHz). Pakai ini kalau buzzer diam saat diberi HIGH.

### `RELAY_ACTIVE_LOW`

- `1` = modul relay aktif-LOW (paling umum di modul kit). Default.
- `0` = aktif-HIGH. Ganti kalau relay nyala terus saat seharusnya mati.

### Environment

- `esp32dev_sim` (default): mode simulasi untuk breadboard, data dan kelas dummy. Data simulasi tidak boleh dipakai di laporan.
- `esp32dev`: operasi nyata, data dari modul sensor.
- `native`: unit test di laptop (`pio test -e native`).

## 5. MQTT

| Topik | Arah | Isi |
|---|---|---|
| `infusense-sungsam/infus/bed/1/data` | ESP32 → server, tiap 10 s | JSON telemetri |
| `infusense-sungsam/infus/bed/1/status` | ESP32 → server, retained | `online` / `offline` (LWT) |
| `infusense-sungsam/infus/eskalasi` | ESP32 → server | `bed`, `diagnosis`, `severity`, `alarm_umur_s` |
| `infusense-sungsam/infus/bed/1/cmd` | Dashboard → ESP32 | `{"ack":true}`, `{"kantong_baru":true}`, `{"target_ml_jam":10–500}`, `{"cli":"r"}` (konsol jarak jauh, sama dengan perintah Serial) |
| `infusense-sungsam/infus/bed/1/debug` | ESP32 → dashboard | Baris konsol: balasan perintah `cli`, `RAW ...` tiap 1 s saat RAW aktif, `STATUS ...`, `EVT ...` |

Broker `broker.hivemq.com:1883`, QoS 0. Prefix tidak cukup "infusense" saja karena broker publik dipakai bersama, nama umum gampang bentrok.

Contoh payload `data` (angka dummy, `ts` = detik sejak boot):

```json
{
  "bed": 1, "ts": 3610, "mode": "LIVE",
  "sisa_ml": 482.1, "laju_ml_jam": 60.0, "target_ml_jam": 62,
  "t_habis_menit": 482, "fluid_total_ml": 17.9,
  "diagnosis": "NORMAL", "severity": "NORMAL", "confidence": 0.92,
  "acked": false, "alarm_umur_s": 0, "relay": false,
  "fitur": {
    "drip_interval_mean": 3.02, "drip_interval_cv": 0.05, "drip_count": 3,
    "flow_drip": 1.0, "weight_slope": -1.01, "flow_ratio": 0.99, "weight_remaining": 482.1
  }
}
```

`confidence` bernilai `null` kalau kelas dummy atau model tidak memberi probabilitas. `target_ml_jam` hanya untuk tampilan; kelas tetap diputuskan model.

## 6. Struktur kode dan titik sambung tim

```
include/config.h        pin, waktu, eskalasi, prefix
include/types.h         kontrak data: InfusClass, FeatureWindow, Prediction
src/alarm/              AlarmManager (logika alarm, murni C++, ada unit test)
src/outputs/            LED/buzzer/relay, tombol, layar
src/net/                Wi-Fi + MQTT (task core 0), payload JSON
src/model/              slot model micromlgen
src/sensing/            slot sensor (placeholder, isinya "CEK SENSOR")
src/sim/                sumber data simulasi
```

- **Urutan kelas (wajib sama di training):** 0 Normal, 1 Lambat/Oklusi, 2 Terlalu Cepat, 3 Tersendat, 4 Hampir Habis. Jangan pakai `LabelEncoder` (urut alfabet).
- **Urutan fitur:** sama dengan kolom CSV panduan 10.3.
- **Sensor (Fahrian):** ganti `src/sensing/sensing.cpp`, kirim satu `FeatureWindow` ke queue tiap 10 s dari task di core 1. Isi `ir_ok` / `hx711_ok` = false kalau sensor bermasalah.
- **Model:** taruh hasil micromlgen di `src/model/model.h`. Kalau nama class bukan `Eloquent::ML::Port::RandomForest`, tambahkan `-DMODEL_CLASS=...`.

## 7. Perintah Serial (115200)

| Ketik | Efek |
|---|---|
| `0`–`4` | Paksa kelas (berlaku di jendela berikutnya) |
| `m` | Kembali ke model / simulasi otomatis |
| `f` | Toggle gangguan sensor (simulasi) |
| `k` / `n` | Ack / kantong baru |
| `w` | Toggle putus Wi-Fi (uji offline) |
| `s` / `h` | Status / bantuan |

## 8. Uji di breadboard

| # | Uji | Cara | Lulus jika |
|---|---|---|---|
| T1 | Boot | Nyalakan ESP32 | LED berurutan, 1 beep, splash, `status` = online |
| T2 | Output per diagnosis | Ketik `0`–`4`, `f` | Sesuai tabel bagian 2 |
| T3 | Naik/turun | Normal → `1` → `0` | Naik ≤ 10 s, turun setelah 2 jendela |
| T4 | Ack tombol | Tekan singkat saat WASPADA | Buzzer diam, relay mati, `acked` = true |
| T5 | Ack batal | Ack di WASPADA, lalu `1` | `acked` = false, buzzer bunyi lagi |
| T6 | Kantong baru | Tahan tombol 3 s | `acked`, `alarm_umur_s`, `fluid_total_ml` reset, "Menyiapkan" 30 s |
| T7 | Perintah `cmd` | Publish dari MQTT Explorer | Perubahan terlihat di `data` berikutnya |
| T8 | Eskalasi | Biarkan alarm tanpa ack | Satu pesan `eskalasi`, relay nyala |
| T9 | Skema payload | Cek JSON `data` | Field sesuai bagian 5 |
| T10 | Offline | Ketik `w` atau matikan hotspot | Alarm tetap jalan, layar OFFLINE, LWT `offline`, tersambung lagi ≤ 30 s |

Status pengujian: 13 unit test logika alarm lulus di laptop. Build ESP32 dan uji di hardware dilakukan di VS Code tim.
