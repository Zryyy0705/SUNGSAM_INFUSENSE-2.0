# Dashboard Streamlit InfuSense 2.0 (Stage 3)

Dashboard pemantauan untuk alat InfuSense 2.0. Data diterima lewat MQTT dari ESP32. Diagnosis,
severity, relay, dan status ack **diambil apa adanya dari alat** (model ML + AlarmManager di ESP32);
dashboard hanya menampilkan, mencatat, dan mengirim perintah.

## Menjalankan (Windows, PowerShell)

```powershell
cd "C:\Users\fahri\OneDrive\InstitutTeknologiBandung\Kegiatan\SUNGSAM\infusense-firmware\infusense-firmware\dashboard"
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Browser terbuka di http://localhost:8501. Kalau OneDrive mengganggu folder `.venv`, buat venv di luar
OneDrive (misalnya `python -m venv C:\venv\infusense-dash`) lalu aktifkan dari sana.

## Akun demo

| Peran | Login | Akses |
|---|---|---|
| Perawat Bed | `NRS-001` + kode bed `BED-01` | Status, grafik, setup & target, ack, kantong baru |
| Perawat Ruangan | `ADM-01` / `infusense123` | Status, grafik, alarm & riwayat, ack, pengaturan & mode simulasi |

## Halaman

- **Status bed**: kartu diagnosis + severity dari model, sisa cairan, laju vs target, perkiraan habis,
  status sensor (`ir_ok`, `hx711_ok`), relay, 7 fitur yang dibaca model, tombol ack & kantong baru.
- **Grafik historis**: sisa cairan, laju vs target, jumlah tetes per jendela, timeline diagnosis, unduh CSV.
- **Alarm & riwayat**: episode alarm (mulai, selesai, ack, eskalasi) dan log kejadian (online/offline,
  perubahan diagnosis, eskalasi, perintah).
- **Setup & target**: data infus bed 1 dan pengiriman target ml/jam ke alat.
- **Pengaturan & mode**: pilih Live (MQTT) atau Simulasi.

## MQTT (sama dengan firmware `include/config.h`)

| Topik | Arah |
|---|---|
| `infusense-sungsam/infus/bed/1/data` | alat → dashboard, tiap 10 s |
| `infusense-sungsam/infus/bed/1/status` | alat → dashboard, retained `online`/`offline` |
| `infusense-sungsam/infus/eskalasi` | alat → dashboard |
| `infusense-sungsam/infus/bed/1/cmd` | dashboard → alat: `{"ack":true}`, `{"kantong_baru":true}`, `{"target_ml_jam":N}` |

Broker `broker.hivemq.com:1883`. Bisa diganti lewat environment variable `INFUSENSE_BROKER`,
`INFUSENSE_PORT`, `INFUSENSE_PREFIX`. Alat dianggap offline bila tidak ada data > 35 s atau status
`offline` diterima.

## Mode simulasi

Memutar ulang `../data/dataset_clean.csv` (rekaman sensor asli) per jendela 10 s. Diagnosis dihitung
ulang dengan bobot model yang sama dengan firmware (`../ml/export/model.h`, Logistic Regression,
berat di-clip 200 g), lalu dipetakan ke severity dengan tabel firmware. Kartu status menampilkan label
rekaman dan prediksi model. Eskalasi dan relay pada simulasi meniru AlarmManager secara sederhana,
hanya untuk tampilan. Mode berlaku untuk semua tab browser yang membuka dashboard yang sama.

## Log

Setiap pesan data disimpan ke `logs/telemetry_live_YYYYMMDD.csv` (mode live) atau
`logs/telemetry_sim_YYYYMMDD.csv` (mode simulasi).

## Struktur

- `app.py` - tampilan Streamlit (login, halaman, grafik)
- `infusense_core.py` - kontrak MQTT, state, episode alarm, log, model dari `model.h`, simulator
- `.streamlit/config.toml` - tema warna InfuSense
