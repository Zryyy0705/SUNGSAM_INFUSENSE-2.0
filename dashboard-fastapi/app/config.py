"""Konfigurasi dashboard InfuSense (Stage 3, alat fisik). Nilai bisa ditimpa lewat environment variable."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

MQTT_BROKER = os.getenv("INFUSENSE_BROKER", "broker.hivemq.com")
MQTT_PORT = int(os.getenv("INFUSENSE_PORT", "1883"))
# Sama dengan firmware include/config.h (TOPIC_PREFIX). Jangan ditampilkan di UI.
TOPIC_PREFIX = os.getenv("INFUSENSE_PREFIX", "infusense-sungsam")
MQTT_CLIENT_ID = os.getenv("INFUSENSE_CLIENT_ID", f"infusense-sungsam-dashboard-{os.getpid()}")

DB_PATH = os.getenv("INFUSENSE_DB", str(BASE_DIR / "infusense.db"))
# Log konsol alat (topik debug): satu file CSV per hari
LOG_DIR = Path(os.getenv("INFUSENSE_LOG_DIR", str(BASE_DIR / "logs")))

# Stage 3: satu alat fisik (BED_ID 1 di firmware)
BEDS = (1,)

# Konstanta firmware Stage 3 (include/config.h) - hanya untuk info & tampilan
FW = {
    "WINDOW_S": 10,               # satu pesan data per jendela 10 s
    "INIT_S": 30,                 # "Menyiapkan..." setelah boot / kantong baru
    "ESK_BAHAYA_S": 60, "ESK_WASPADA_S": 120,
    "ACK_SILENCE_S": 120,
    "TARGET_DEFAULT_ML_H": 60, "TARGET_MIN_ML_H": 10, "TARGET_MAX_ML_H": 500,
    "DROP_FACTOR_PER_ML": 20,
    "MODEL": "Logistic Regression di ESP32 (7 fitur, berat di-clip 200 g)",
}

# Path data & model untuk mode simulasi (folder firmware Stage 3)
FW_REPO = Path(os.getenv("INFUSENSE_FW_REPO",
                         str(BASE_DIR.parent / "infusense-firmware" / "infusense-firmware")))
SIM_DATASET = FW_REPO / "data" / "dataset_clean.csv"
SIM_MODEL_H = FW_REPO / "ml" / "export" / "model.h"

# Default pengaturan global (bisa diubah di halaman Pengaturan, disimpan di SQLite)
DEFAULT_SETTINGS = {
    "timeout_telemetri_s": 35,     # > 3 jendela tanpa data = offline
    "timeout_konfirmasi_s": 25,    # konfirmasi command lewat data berikutnya (tiap 10 s)
    "kapasitas_1": 600,
    "idle_logout_min": 30,
    "label_simulasi": 1,
    "mode_simulasi": 0,            # 0 = live MQTT, 1 = replay dataset
    "sim_interval_s": 2,
    "ruang": "Ruang Rawat Inap 1",  # nama ruang di notifikasi pos perawat
}

# Akun demo (password disimpan sebagai hash di DB saat seed)
SEED_WARD = [("ADM-01", "infusense123", "Perawat Ruangan")]
SEED_BEDSIDE = [("NRS-001", 1, "Perawat Bed 1")]

# Metadata infus (bukan dari firmware)
PATIENTS = {
    1: {"pasien": "PSN-PROTO-01", "cairan": "Air (prototipe)"},
}
