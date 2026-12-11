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
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```
Buka http://localhost:8000 .

## Akun demo
- Perawat Bed: `NRS-001` + kode bed `BED-01` (detail bed, setup & target, kantong baru, ack)
- Perawat Ruangan: `ADM-01` / `infusense123` (bangsal, monitoring, alarm, analitik, perangkat, pengaturan)

## Yang berubah dari Stage 2
- Topik `infusense-sungsam/infus/bed/1/{data,status,cmd}` dan `infusense-sungsam/infus/eskalasi` (sama dengan firmware).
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

Hapus `infusense.db` untuk reset riwayat dan akun.
Override via env: INFUSENSE_BROKER, INFUSENSE_PORT, INFUSENSE_PREFIX, INFUSENSE_DB, INFUSENSE_FW_REPO.
