# InfuSense 2.0: Monitor Infus Gravitasi Berbasis Edge AI

Proyek Samsung Innovation Campus Batch 8, Stage 3 (AI/ML + IoT), Tim SUNGSAM:
Fahrian, Achmad Fadhil, Azka Muhammad Aqwam, Miftah Fauzaan Maryono.

InfuSense 2.0 memantau infus gravitasi tanpa menyentuh cairan. Sensor tetes inframerah membaca tetesan
di drip chamber dan load cell menimbang botol. ESP32 menghitung 7 fitur setiap jendela 10 detik, lalu
model Logistic Regression **di ESP32** mengklasifikasikan 5 kondisi:

| Kelas | Diagnosis | Tingkat alarm |
|---|---|---|
| 0 | Normal | NORMAL |
| 1 | Lambat / oklusi | BAHAYA |
| 2 | Terlalu cepat | BAHAYA |
| 3 | Tersendat | WASPADA |
| 4 | Hampir habis | WASPADA |

Keputusan alarm dibuat di alat (LED, buzzer, OLED), sehingga alarm tetap bekerja walau Wi-Fi, broker,
atau laptop mati. Dashboard menerima hasilnya lewat MQTT.

## Struktur repositori

```
include/              config.h (pin, waktu, ambang), types.h (kontrak data), secrets.h.example
src/main.cpp          alur utama: fitur -> model -> AlarmManager -> output + MQTT, konsol Serial/MQTT
src/sensing/          sensor tetes IR (GPIO34) + HX711 -> 7 fitur per jendela 10 s
src/model/            classifier + model.h (Logistic Regression hasil notebook)
src/alarm/            AlarmManager (eskalasi, ack, pemulihan), dites dengan unit test
src/outputs/          LED, buzzer, OLED, tombol
src/net/              Wi-Fi + MQTT (task core 0), payload JSON, konsol jarak jauh
src/sim/              sumber data simulasi (env esp32dev_sim)
test/test_alarm/      unit test logika alarm dan payload (pio test -e native)
tools/logger.py       perekam dataset: Serial -> data/dataset.csv + sessions.csv
tools/clean_dataset.py pembersihan dataset -> data/dataset_clean.csv
data/                 dataset mentah, dataset bersih, catatan sesi, log raw Serial
ml/train_model.ipynb  training dan evaluasi 9 model (Leave-One-Session-Out) + ekspor model.h
ml/results/           metrik semua model, per kelas, per sesi, uji kebocoran, gambar
ml/export/            model.h dan model_info.json
dashboard/            dashboard Streamlit
dashboard-fastapi/    dashboard FastAPI + HTML/JS (tampilan Stage 2, fitur sama)
docs/FIRMWARE.md      rancangan firmware, peta pin, MQTT, logika alarm
```

## Perangkat keras dan pin

| Komponen | Pin ESP32 | Catatan |
|---|---|---|
| PT334-6B (penerima IR) | GPIO34 (kolektor), emitor ke GND | pull-up R1 2,2 kΩ ke 3V3 |
| Modul IR (pemancar) | VCC 3V3, GND | pin OUT tidak dipakai |
| HX711 + load cell 1 kg | DT GPIO16, SCK GPIO17, VCC 3V3 | kalibrasi tersimpan di NVS |
| OLED SSD1306 I2C | SDA GPIO22, SCL GPIO21 | ditukar dari default ESP32 |
| LED hijau / kuning / merah | GPIO18 / 19 / 23 | resistor 220–330 Ω ke GND |
| Buzzer aktif | GPIO14 | `BUZZER_PASSIVE=0` |
| Tombol ack / kantong baru | GPIO33 ke GND | tekan singkat = ack, tahan 3 s = kantong baru |
| Relay KY-019 | GPIO13 | dilepas pada prototipe; status relay tetap dikirim di payload |

GPIO25, GPIO26, dan GPIO27 pada papan prototipe rusak dan tidak dipakai. Alat ditenagai powerbank
lewat USB; laptop tidak perlu tersambung saat operasi.

## Firmware (VS Code + PlatformIO)

1. Buka folder repositori ini di VS Code dengan extension PlatformIO.
2. Salin `include/secrets.h.example` menjadi `include/secrets.h`, isi SSID dan password hotspot 2,4 GHz.
   File ini tidak masuk repositori.
3. Environment: `esp32dev` (alat nyata, default) atau `esp32dev_sim` (data simulasi tanpa rig).
4. Upload, lalu buka Serial Monitor 115200. Baris boot harus menampilkan `model ada`.
5. Kalibrasi load cell sekali: gantung tanpa beban, ketik `t`; gantung beban yang sudah ditimbang, ketik
   `c<gram>` (contoh `c550`).

Unit test di laptop: `pio test -e native`.

### Perintah konsol (Serial, atau MQTT `{"cli":"..."}`)

| Perintah | Efek |
|---|---|
| `0`–`4` | Paksa kelas untuk uji output; `m` kembali ke model |
| `k` / `n` | Ack / kantong baru |
| `r` | RAW on/off: ADC tetes, baseline, tetes/s, berat tiap 1 s |
| `s` / `h` | Status / bantuan |
| `t` / `c<gram>` | Tare / kalibrasi load cell (mengubah kalibrasi tersimpan) |
| `w` | Simulasi putus Wi-Fi |

## Dataset dan model

- **Pengambilan data:** `python tools/logger.py --port COM5 --recorder Nama`, satu sesi 180 s per
  kondisi. 16 sesi direkam pada 10–11 Desember 2026.
- **Pembersihan:** `python tools/clean_dataset.py` menghasilkan `data/dataset_clean.csv`: 266 baris,
  15 sesi, 5 kelas (sesi gagal dibuang, kalibrasi berat dikoreksi, slope dihitung ulang bila perlu).
  Seluruh data berasal dari rekaman sensor; tidak ada data sintetis.
- **Training:** `ml/train_model.ipynb` membandingkan 9 algoritma dengan evaluasi Leave-One-Session-Out.

| Model (LOSO) | Accuracy | F1 macro |
|---|---|---|
| MLP (terbaik di Python) | 0,868 | 0,869 |
| **Logistic Regression (dipakai di ESP32)** | **0,857** | **0,848** |

Logistic Regression dipilih karena dapat diekspor ke ESP32 (`ml/export/model.h`, 1,7 KB, hasil
identik dengan scikit-learn pada 266 dari 266 baris). Fitur `weight_remaining` di-clip 200 g di dalam
`predict()` untuk mencegah kebocoran urutan rekaman. Kelas terlemah adalah Tersendat (F1 0,59);
penjelasan lengkap ada di laporan.

## Dashboard

Repositori ini memuat dua dashboard dengan fitur yang sama. Keduanya membaca topik MQTT yang sama dan boleh
berjalan bersamaan.

- **`dashboard/` (Streamlit).** Dashboard Python sesuai perangkat yang dianjurkan panduan Stage 3. Cocok untuk
  analisis dan pengujian: konsol alat, grafik, log CSV, dan mode simulasi yang memakai dataset serta model dari
  folder `data/` dan `ml/` di repositori yang sama.
- **`dashboard-fastapi/` (FastAPI + HTML/JS).** Pengembangan dashboard Stage 2 tim, disesuaikan ke alat Stage 3.
  Berbentuk aplikasi web penuh: login dua peran, database SQLite untuk riwayat dan audit, serta tampilan yang
  dirancang untuk perawat. Dashboard ini dipakai pada video demo.

Dua bentuk dipertahankan agar syarat Streamlit pada panduan terpenuhi sekaligus tetap menyediakan antarmuka
yang lebih dekat dengan pemakaian di ruang rawat. Jika keduanya dibuka, tekan RAW dan aktifkan suara alarm
hanya di salah satu, karena sakelar RAW berada di ESP32 dan berlaku untuk keduanya.

| Dashboard | Jalankan (dari foldernya) | Alamat |
|---|---|---|
| Streamlit | `.venv\Scripts\python -m streamlit run app.py` | http://localhost:8501 |
| FastAPI + HTML/JS | `.venv\Scripts\python -m uvicorn app.main:app --port 8000` | http://localhost:8000 |

Pertama kali, buat lingkungan di folder masing-masing: `python -m venv .venv` lalu
`.venv\Scripts\python -m pip install -r requirements.txt`.

Akun demo: perawat bed `NRS-001` + `BED-01`, perawat ruangan `ADM-01` / `infusense123`.

Fitur: status bed dan 7 fitur model, grafik historis, alarm dan riwayat, setup dan target, ack dan
kantong baru, konsol alat (RAW jarak jauh untuk mengecek posisi sensor), notifikasi pos perawat dengan
suara, log CSV, serta mode simulasi yang memutar ulang dataset dengan bobot model yang sama dengan
firmware. Dashboard hanya menampilkan keputusan alat; tidak membuat alarm sendiri.

## MQTT

Broker `broker.hivemq.com:1883`, QoS 0, prefix `infusense-sungsam`.

| Topik | Arah | Isi |
|---|---|---|
| `infus/bed/1/data` | alat → dashboard | JSON tiap 10 s: sisa ml, laju, diagnosis, severity, ack, relay, status sensor, 7 fitur |
| `infus/bed/1/status` | alat → dashboard, retained | `online` / `offline` (LWT) |
| `infus/eskalasi` | alat → dashboard | diagnosis, severity, umur alarm |
| `infus/bed/1/cmd` | dashboard → alat | `{"ack":true}`, `{"kantong_baru":true}`, `{"target_ml_jam":N}`, `{"cli":"r"}` |
| `infus/bed/1/debug` | alat → dashboard | baris konsol: RAW, STATUS, EVT, balasan perintah |

Broker publik tanpa autentikasi dipakai untuk prototipe. Siapa pun yang mengetahui nama topik dapat
mengirim perintah, termasuk tare; untuk pemakaian nyata diperlukan broker privat dengan autentikasi.

## Logika alarm

- NORMAL: LED hijau. WASPADA: LED kuning, buzzer berdenyut. BAHAYA: LED merah, buzzer kontinu.
- Kondisi memburuk diterapkan pada jendela berikutnya; kondisi membaik butuh 2 jendela berturut-turut.
- Ack membungkam buzzer paling lama 120 s; alarm aktif lagi bila masalah masih ada.
- Eskalasi bila tidak di-ack: BAHAYA 60 s, WASPADA 120 s.
- 30 s pertama setelah boot atau kantong baru: inisialisasi, alarm belum aktif.
- Sensor tidak valid (IR atau HX711): diagnosis Cek Sensor (WASPADA).

Laporan lengkap, termasuk evaluasi, pengujian, dan keterbatasan, diserahkan terpisah dalam format .docx.
