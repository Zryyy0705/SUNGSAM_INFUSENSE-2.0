"""InfuSense 2.0 - logger dataset.

Membaca Serial ESP32 (firmware mode LIVE), mengambil baris "DATA {json}" tiap 10 s,
lalu menulis satu baris CSV per jendela dengan session_id dan label yang kamu isi di laptop.
Label = kondisi yang SENGAJA dibuat saat rekaman (posisi clamp, selang ditekuk, dll),
bukan "diagnosis" dari firmware.

Pakai:
    pip install pyserial
    python tools/logger.py --port COM5 --recorder Fahrian
    (Linux/Mac: --port /dev/ttyUSB0)

Selama menunggu sesi berikutnya, ketik perintah yang diawali '!' untuk diteruskan ke ESP32,
mis. '!r' (cetak RAW), '!t' (tare), '!c512' (kalibrasi 512 g), '!s' (status).

Output (folder data/):
    dataset.csv     satu baris per jendela 10 s (dipakai training)
    sessions.csv    satu baris per sesi (lembar log sesi)
    raw_<tanggal>.log  semua baris Serial apa adanya (cadangan)
"""

import argparse
import csv
import json
import os
import sys
import threading
import time
from datetime import datetime

try:
    import serial
except ImportError:
    sys.exit("pyserial belum terpasang: pip install pyserial")

# Urutan sama dengan include/types.h (InfusClass). JANGAN diubah.
LABELS = ["Normal", "LambatOklusi", "TerlaluCepat", "Tersendat", "HampirHabis"]
FEATURES = ["drip_interval_mean", "drip_interval_cv", "drip_count", "flow_drip",
            "weight_slope", "flow_ratio", "weight_remaining"]
DATA_COLS = (["pc_time", "session_id", "label", "label_id", "recorder", "window_idx", "device_ts"]
             + FEATURES + ["ir_ok", "hx711_ok", "fw_diagnosis", "notes"])
SESS_COLS = ["session_id", "label", "label_id", "recorder", "start", "end", "n_windows",
             "n_sensor_bad", "bottle_height_cm", "clamp_setting", "notes"]


class Reader(threading.Thread):
    """Membaca Serial terus-menerus; baris DATA dimasukkan ke list kalau sedang merekam."""

    def __init__(self, ser, rawlog):
        super().__init__(daemon=True)
        self.ser, self.rawlog = ser, rawlog
        self.lock = threading.Lock()
        self.recording = False
        self.windows = []
        self.echo = True
        self.stop = False

    def run(self):
        buf = b""
        while not self.stop:
            try:
                chunk = self.ser.read(256)
            except serial.SerialException as e:
                print(f"\n[ERR] Serial putus: {e}")
                return
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode(errors="replace").strip()
                if not text:
                    continue
                self.rawlog.write(f"{datetime.now().isoformat(timespec='seconds')} {text}\n")
                self.rawlog.flush()
                if text.startswith("DATA "):
                    with self.lock:
                        if self.recording:
                            try:
                                w = json.loads(text[5:])
                                w["_pc_time"] = datetime.now().isoformat(timespec="seconds")
                                self.windows.append(w)
                            except json.JSONDecodeError:
                                print("\n[WARN] JSON rusak, dilewati")
                            continue
                if self.echo and not text.startswith("DATA "):
                    print(f"  ESP32> {text}")


def ensure_csv(path, cols):
    new = not os.path.exists(path)
    f = open(path, "a", newline="", encoding="utf-8")
    w = csv.writer(f)
    if new:
        w.writerow(cols)
        f.flush()
    return f, w


def next_session_id(sess_path):
    n = 0
    if os.path.exists(sess_path):
        with open(sess_path, encoding="utf-8") as f:
            n = sum(1 for _ in f) - 1
    return f"S{n + 1:03d}"


def prompt(text, default=""):
    v = input(f"{text}{f' [{default}]' if default != '' else ''}: ").strip()
    return v if v else default


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--dur", type=int, default=180, help="durasi rekam per sesi (detik), default 180")
    ap.add_argument("--recorder", default="")
    ap.add_argument("--out", default="data")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    data_path = os.path.join(a.out, "dataset.csv")
    sess_path = os.path.join(a.out, "sessions.csv")
    rawlog = open(os.path.join(a.out, f"raw_{datetime.now():%Y%m%d}.log"), "a", encoding="utf-8")

    ser = serial.Serial(a.port, a.baud, timeout=0.2)
    rd = Reader(ser, rawlog)
    rd.start()
    print(f"Tersambung ke {a.port}. Data disimpan di {os.path.abspath(a.out)}")
    print("Ingat: tunggu 3-5 menit setelah botol digantung sebelum merekam (creep load cell).")

    df, dw = ensure_csv(data_path, DATA_COLS)
    sf, sw = ensure_csv(sess_path, SESS_COLS)

    try:
        while True:
            print("\n" + "=" * 60)
            print("Label: " + "  ".join(f"{i}={n}" for i, n in enumerate(LABELS)))
            cmd = prompt("Pilih label 0-4, '!perintah' ke ESP32, atau 'q' keluar")
            if cmd.lower() == "q":
                break
            if cmd.startswith("!"):
                ser.write((cmd[1:] + "\n").encode())
                time.sleep(3)
                continue
            if cmd not in {"0", "1", "2", "3", "4"}:
                print("Pilihan tidak dikenal.")
                continue
            label_id = int(cmd)
            sid = prompt("session_id", next_session_id(sess_path))
            recorder = prompt("Perekam", a.recorder)
            height = prompt("Tinggi botol di atas drip chamber (cm)", "")
            clamp = prompt("Posisi roller clamp / cara membuat kondisi", "")
            notes = prompt("Catatan", "")
            dur = int(prompt("Durasi (s)", str(a.dur)))
            input(f"Atur kondisi '{LABELS[label_id]}', tunggu 30 s, lalu tekan Enter untuk MULAI rekam...")

            with rd.lock:
                rd.windows = []
                rd.recording = True
            rd.echo = False
            start = datetime.now()
            t0 = time.time()
            shown = 0
            print(f"Merekam {sid} ({LABELS[label_id]}) selama {dur} s. Ctrl+C untuk berhenti lebih awal.")
            try:
                while time.time() - t0 < dur:
                    time.sleep(0.5)
                    with rd.lock:
                        new = rd.windows[shown:]
                    for w in new:
                        shown += 1
                        ft = w.get("fitur", {})
                        bad = "" if (w.get("ir_ok", True) and w.get("hx711_ok", True)) else "  <-- SENSOR BERMASALAH"
                        print(f"  [{shown:2d}] tetes={ft.get('drip_count')} "
                              f"flow={ft.get('flow_drip')} ml/mnt cv={ft.get('drip_interval_cv')} "
                              f"slope={ft.get('weight_slope')} g/mnt berat={ft.get('weight_remaining')} g{bad}")
            except KeyboardInterrupt:
                print("\nDihentikan.")
            with rd.lock:
                rd.recording = False
                wins = list(rd.windows)
            rd.echo = True
            end = datetime.now()

            n_bad = 0
            for i, w in enumerate(wins):
                ft = w.get("fitur", {})
                ok_ir, ok_hx = w.get("ir_ok", True), w.get("hx711_ok", True)
                n_bad += 0 if (ok_ir and ok_hx) else 1
                dw.writerow([w.get("_pc_time"), sid, LABELS[label_id], label_id,
                             recorder, i, w.get("ts")] + [ft.get(k) for k in FEATURES]
                            + [int(ok_ir), int(ok_hx), w.get("diagnosis"), notes])
            df.flush()
            sw.writerow([sid, LABELS[label_id], label_id, recorder, start.isoformat(timespec="seconds"),
                         end.isoformat(timespec="seconds"), len(wins), n_bad, height, clamp, notes])
            sf.flush()
            print(f"Tersimpan {len(wins)} jendela ke dataset.csv ({n_bad} dengan sensor bermasalah).")
            if len(wins) == 0:
                print("[WARN] Tidak ada baris DATA. Cek firmware mode LIVE (env esp32dev) dan port.")
    finally:
        rd.stop = True
        df.close()
        sf.close()
        rawlog.close()
        ser.close()


if __name__ == "__main__":
    main()
