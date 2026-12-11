# InfuSense Dashboard Stage 3 (FastAPI + HTML/JS)

Versi Stage 3 dari dashboard Stage 2, disesuaikan untuk alat fisik InfuSense 2.0 (1 bed, ESP32 + sensor
tetes IR + load cell, model ML di ESP32). Folder `SUNGSAM\dashboard` (Stage 2, Wokwi) tidak diubah.

Dashboard ini **pelengkap** dashboard Streamlit wajib (`infusense-firmware\infusense-firmware\dashboard`).
Keduanya membaca topik MQTT yang sama dan boleh dijalankan bersamaan.

Diagnosis, severity, ack, relay, dan umur alarm diambil apa adanya dari payload ESP32; dashboard tidak
membuat keputusan alarm sendiri.

## Menjalankan (Windows, PowerShell)
```
cd "C:\Users\fahri\OneDrive\InstitutTeknologiBandung\Kegiatan\SUNGSAM\dashboard-stage3"
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
Buka http://localhost:8000 .

## Akun demo
- Perawat Bed: `NRS-001` + kode bed `BED-01` (detail bed, setup & target, kantong baru, ack)
- Perawat Ruangan: `ADM-01` / `infusense123` (bangsal, monitoring, alarm, analitik, perangkat, pengaturan)

## Yang berubah dari Stage 2
- Topik `infusense-sungsam/infus/bed/1/{data,status,cmd,debug}` dan `infusense-sungsam/infus/eskalasi` (sama dengan firmware).
- 1 bed. Konstanta Wokwi (TIME_SCALE, publish 2 s, klem, gerak, tilt, gelembung) dihapus.
- 6 diagnosis Stage 3: Normal, Lambat/Oklusi, Terlalu Cepat (BAHAYA), Tersendat, Hampir Habis, Cek Sensor (WASPADA).
  Label diagnosis Stage 2 masih ada di kode tetapi tidak dikirim lagi oleh firmware.
- Validasi payload Stage 3: `relay`, `ir_ok`, `hx711_ok`, `fitur` (7 fitur model).
- Detail bed menampilkan kondisi alat dan 7 fitur yang dibaca model; tab Tren menambah grafik tetes per jendela
  dan timeline diagnosis.
- Timeout offline 35 s (alat mengirim tiap 10 s); konfirmasi perintah 25 s.
- Kantong baru dikonfirmasi saat `fluid_total_ml` di-reset alat.
- **Mode simulasi** (Pengaturan → Sumber data): memutar ulang `infusense-firmware\infusense-firmware\data\dataset_clean.csv`
  dengan bobot model dari `ml\export\model.h` (sama dengan firmware). Saat simulasi aktif, data MQTT live diabaikan
  dan perintah (ack, target, kantong baru) diterapkan ke simulator. Lokasi folder firmware bisa diganti dengan
  environment variable `INFUSENSE_FW_REPO`.

## Fitur yang disamakan dengan dashboard Streamlit
- **Konsol Alat** (menu Perawat Ruangan → Konsol Alat). Langganan `.../bed/1/debug`, tombol r / s / h / m / k
  dan kotak perintah bebas (dikirim sebagai `{"cli":"<cmd>"}` ke `.../bed/1/cmd`, QoS 0, tidak retained).
  Menampilkan metrik baris RAW (baseline, lonjakan, tetes/s, berat, HX711), peringatan baseline < 100 atau > 3900,
  grafik adc_max / baseline / ambang 3 menit terakhir, dan 40 baris log terakhir. Perintah `t` dan `c<gram>`
  mengubah kalibrasi load cell. Tidak aktif saat mode simulasi.
- **Log konsol CSV**: setiap baris debug dan perintah tersimpan di `logs\console_live_YYYYMMDD.csv`
  (kolom `waktu,epoch,baris`). Gagal menulis tidak menghentikan dashboard.
- **Notifikasi pos perawat**: kotak notifikasi di kanan atas saat diagnosis alat BAHAYA/WASPADA, saat alat offline,
  dan saat kembali normal. Teks: "🔔 <Ruang> · Bed 1: <diagnosis> (<severity>) sejak HH:MM:SS. Segera periksa pasien."
- **Suara alarm** (tombol "Suara alarm" di bar atas): BAHAYA 3 bip tiap 4 s, WASPADA 1 bip tiap 12 s; berhenti
  saat sudah di-ack, normal, atau offline. Pilihan disimpan di browser. Browser butuh satu klik di halaman setelah
  reload sebelum suara bisa diputar.
- **Nama ruang**: diatur di Pengaturan (Perawat Ruangan) atau halaman Setup (Perawat Bed), dipakai di notifikasi
  dan bar atas.
- **Ack**: tombol "Acknowledge alarm" langsung di kartu status bed (muncul saat alarm aktif dan belum di-ack),
  selain di tab Alarm & Tindakan. Mengirim `{"ack":true}`.

Hapus `infusense.db` untuk reset riwayat dan akun.
Override via env: INFUSENSE_BROKER, INFUSENSE_PORT, INFUSENSE_PREFIX, INFUSENSE_DB, INFUSENSE_FW_REPO,
INFUSENSE_LOG_DIR (default `logs\`).
