"""Inti dashboard InfuSense Stage 3: kontrak MQTT firmware, penyimpanan state, log, dan mode simulasi.

Dashboard TIDAK membuat keputusan alarm sendiri. Diagnosis, severity, acked, relay, dan umur alarm
diambil dari payload ESP32 (model ML + AlarmManager di perangkat). Modul ini hanya menerima,
menyimpan, mencatat, dan mengirim perintah.

Mode simulasi memutar ulang data/dataset_clean.csv per jendela 10 s. Prediksinya dihitung dengan
model yang SAMA dengan firmware (bobot dibaca dari ml/export/model.h).
"""
from __future__ import annotations

import collections
import csv
import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # folder infusense-firmware
DASH_DIR = Path(__file__).resolve().parent
MODEL_H = ROOT / "ml" / "export" / "model.h"
DATASET = ROOT / "data" / "dataset_clean.csv"
LOG_DIR = DASH_DIR / "logs"

# ---------------- kontrak firmware (include/config.h, src/net/net.cpp) ----------------
BROKER = os.getenv("INFUSENSE_BROKER", "broker.hivemq.com")
PORT = int(os.getenv("INFUSENSE_PORT", "1883"))
PREFIX = os.getenv("INFUSENSE_PREFIX", "infusense-sungsam")
BED_ID = 1
T_DATA = f"{PREFIX}/infus/bed/{BED_ID}/data"
T_STATUS = f"{PREFIX}/infus/bed/{BED_ID}/status"
T_CMD = f"{PREFIX}/infus/bed/{BED_ID}/cmd"
T_ESK = f"{PREFIX}/infus/eskalasi"
T_DEBUG = f"{PREFIX}/infus/bed/{BED_ID}/debug"   # konsol jarak jauh (balasan perintah cli)
RAW_RE = re.compile(r"RAW adc=(-?\d+)\.\.(-?\d+) base=(-?[\d.]+) thr=\+(\d+) tetes/s=(\d+) \| hx_raw=(-?\d+) berat=(-?[\d.]+)g hx=(\S+)")

WINDOW_S = 10            # firmware mengirim satu pesan data per jendela 10 s
OFFLINE_AFTER_S = 35     # tidak ada data > 3 jendela = dianggap offline
TARGET_MIN, TARGET_MAX = 10, 500   # batas perintah target_ml_jam di firmware

FEATURES = ["drip_interval_mean", "drip_interval_cv", "drip_count", "flow_drip",
            "weight_slope", "flow_ratio", "weight_remaining"]
FEATURE_LABEL = {
    "drip_interval_mean": ("Rata-rata jeda tetes", "s"),
    "drip_interval_cv": ("Variasi jeda tetes (CV)", ""),
    "drip_count": ("Jumlah tetes / 10 s", ""),
    "flow_drip": ("Aliran dari tetes", "ml/menit"),
    "weight_slope": ("Perubahan berat", "g/menit"),
    "flow_ratio": ("Rasio tetes : berat", ""),
    "weight_remaining": ("Berat tersisa", "g"),
}

# Kelas model (urutan = types.h) dan diagnosis firmware (src/alarm/diagnosis.h)
CLASSES = ["Normal", "LambatOklusi", "TerlaluCepat", "Tersendat", "HampirHabis"]
CLASS_TO_DIAG = ["NORMAL", "LAMBAT_OKLUSI", "TERLALU_CEPAT", "TERSENDAT", "HAMPIR_HABIS"]
DIAG = {  # diagnosis -> (severity, label layar, penjelasan untuk perawat)
    "NORMAL": ("NORMAL", "Normal", "Tetesan dan penurunan berat sesuai pola infus normal."),
    "LAMBAT_OKLUSI": ("BAHAYA", "Lambat / Oklusi",
                      "Tetesan sangat jarang atau berhenti padahal cairan masih ada. Cek selang tertekuk, "
                      "klem, atau jarum tersumbat."),
    "TERLALU_CEPAT": ("BAHAYA", "Terlalu Cepat",
                      "Laju tetesan jauh di atas normal (risiko kelebihan cairan). Cek roller clamp."),
    "TERSENDAT": ("WASPADA", "Tersendat",
                  "Aliran tidak teratur: kadang lancar, kadang berhenti. Cek posisi lengan pasien dan selang."),
    "HAMPIR_HABIS": ("WASPADA", "Hampir Habis", "Sisa cairan sedikit. Siapkan kantong/botol pengganti."),
    "SENSOR_BERMASALAH": ("WASPADA", "Cek Sensor",
                          "Sensor tetes atau sensor berat tidak memberi data valid. Cek pemasangan sensor."),
}
SEV_RANK = {"NORMAL": 0, "WASPADA": 1, "BAHAYA": 2}


def diag_info(d: str):
    return DIAG.get(d, ("NORMAL", d or "-", "Diagnosis tidak dikenal oleh dashboard."))


# ---------------- model (sama dengan firmware) ----------------
class ExportedModel:
    """Membaca bobot LogisticRegression dari model.h hasil notebook, lalu memprediksi persis seperti ESP32."""

    def __init__(self, path: Path = MODEL_H):
        src = path.read_text()
        w_block = re.search(r"W\[\d+\]\[\d+\]\s*=\s*\{(.*?)\};", src, re.S).group(1)
        rows = re.findall(r"\{([^{}]*)\}", w_block)
        num = lambda s: [float(x.strip().rstrip("f")) for x in s.split(",") if x.strip()]
        self.W = [num(r) for r in rows]
        self.B = num(re.search(r"B\[\d+\]\s*=\s*\{([^}]*)\}", src).group(1))
        clip = re.search(r"if \(f\[(\d+)\] > ([\d.]+)f\) f\[\1\] = ([\d.]+)f", src)
        self.clip_idx, self.clip_val = (int(clip.group(1)), float(clip.group(2))) if clip else (None, None)
        assert len(self.W) == len(CLASSES) and all(len(r) == len(FEATURES) for r in self.W)

    def scores(self, x):
        f = list(x)
        if self.clip_idx is not None and f[self.clip_idx] > self.clip_val:
            f[self.clip_idx] = self.clip_val
        return [b + sum(w * v for w, v in zip(row, f)) for row, b in zip(self.W, self.B)]

    def predict(self, x) -> int:
        s = self.scores(x)
        return max(range(len(s)), key=s.__getitem__)


# ---------------- state ----------------
@dataclass
class Episode:
    start: float
    diagnosis: str
    severity: str
    end: float | None = None
    acked_at: float | None = None
    escalated_at: float | None = None
    diagnoses: list = field(default_factory=list)


class BedState:
    """State satu sumber data (live atau simulasi)."""

    def __init__(self, source: str):
        self.source = source
        self.last = None             # payload terakhir
        self.last_rx = None          # epoch terima
        self.dev_status = None       # 'online'/'offline' dari topik status (retained)
        self.history = deque(maxlen=5000)
        self.events = deque(maxlen=500)
        self.episodes: list[Episode] = []
        self.rejected = 0

    def online(self, now=None):
        now = now or time.time()
        if self.dev_status == "offline":
            return False
        return self.last_rx is not None and now - self.last_rx <= OFFLINE_AFTER_S

    def open_episode(self):
        return self.episodes[-1] if self.episodes and self.episodes[-1].end is None else None


def validate(p) -> str | None:
    """Kembalikan alasan penolakan, atau None kalau payload valid."""
    if not isinstance(p, dict):
        return "bukan objek JSON"
    for k in ("diagnosis", "severity"):
        if not isinstance(p.get(k), str):
            return f"field {k} tidak ada"
    for k in ("sisa_ml", "laju_ml_jam", "target_ml_jam"):
        if not isinstance(p.get(k), (int, float)) or isinstance(p.get(k), bool):
            return f"field {k} bukan angka"
    if p.get("bed") not in (None, BED_ID):
        return f"bed {p.get('bed')} bukan bed {BED_ID}"
    if p["severity"] not in SEV_RANK:
        return f"severity {p['severity']} tidak dikenal"
    return None


class Hub:
    """Pusat data dashboard. Satu instance per proses Streamlit (dipegang st.cache_resource)."""

    def __init__(self, start_mqtt: bool = True, log: bool = True):
        self.lock = threading.RLock()
        self.states = {"live": BedState("live"), "sim": BedState("sim")}
        self.mode = "live"
        self.broker_ok = False
        self.broker_err = ""
        self.log_enabled = log
        self.setup = {"ruang": "Ruang Rawat Inap 1", "pasien": "PSN-PROTO-01", "cairan": "Air (prototipe)", "kapasitas_ml": 600,
                      "target_ml_jam": 60}
        self.model = None
        try:
            self.model = ExportedModel()
        except Exception as e:  # model belum diekspor
            self.model_err = str(e)
        self.sim = Simulator(self)
        self.console = collections.deque(maxlen=400)   # (waktu, baris) dari topik debug
        self.raw = collections.deque(maxlen=180)       # RAW terurai, 1 baris/detik
        self.client = None
        if start_mqtt:
            self._start_mqtt()

    # ---------- MQTT ----------
    def _start_mqtt(self):
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self.broker_err = "paho-mqtt belum terpasang"
            return
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                        client_id=f"{PREFIX}-dash-{os.getpid()}-{int(time.time()) % 10000}")

        def on_connect(cl, ud, flags, rc, props=None):
            ok = not rc.is_failure if hasattr(rc, "is_failure") else rc == 0
            with self.lock:
                self.broker_ok = ok
                self.broker_err = "" if ok else str(rc)
            if ok:
                cl.subscribe([(T_DATA, 0), (T_STATUS, 0), (T_ESK, 0), (T_DEBUG, 0)])

        def on_disconnect(cl, ud, flags, rc, props=None):
            with self.lock:
                self.broker_ok = False
                self.broker_err = f"terputus ({rc})"

        def on_message(cl, ud, msg):
            self.on_mqtt(msg.topic, msg.payload)

        c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
        c.reconnect_delay_set(1, 30)
        try:
            c.connect_async(BROKER, PORT, keepalive=30)
            c.loop_start()
            self.client = c
        except Exception as e:
            self.broker_err = str(e)

    def on_mqtt(self, topic: str, raw: bytes, now: float | None = None):
        now = now or time.time()
        text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        if topic == T_DEBUG:
            self.ingest_debug(text.strip(), now)
        elif topic == T_STATUS:
            self.ingest_status(text.strip(), "live", now)
        elif topic == T_ESK:
            try:
                p = json.loads(text)
            except ValueError:
                return
            if p.get("bed", BED_ID) == BED_ID:
                self.ingest_escalation(p, "live", now)
        elif topic == T_DATA:
            try:
                p = json.loads(text)
            except ValueError:
                with self.lock:
                    self.states["live"].rejected += 1
                return
            self.ingest_data(p, "live", now)

    def publish_cmd(self, cmd: dict) -> tuple[bool, str]:
        """Kirim perintah ke ESP32 (mode live) atau ke simulator (mode simulasi)."""
        if self.mode == "sim":
            self.sim.command(cmd)
            self._event("sim", time.time(), "perintah", f"Perintah {json.dumps(cmd)} ke simulator")
            return True, "Perintah diterapkan ke simulasi."
        if not self.client or not self.broker_ok:
            return False, "Broker MQTT belum tersambung."
        info = self.client.publish(T_CMD, json.dumps(cmd), qos=0, retain=False)
        ok = info.rc == 0
        self._event("live", time.time(), "perintah",
                    f"Perintah {json.dumps(cmd)} {'terkirim' if ok else 'gagal'} ke {T_CMD}")
        return ok, ("Perintah terkirim. Konfirmasi terlihat di data berikutnya (maks. 10 s)."
                    if ok else f"Gagal kirim (rc={info.rc}).")

    def send_cli(self, line: str) -> tuple[bool, str]:
        """Perintah konsol ke ESP32 lewat MQTT, sama seperti mengetik di Serial Monitor."""
        line = (line or "").strip()[:31]
        if not line:
            return False, "Perintah kosong."
        if not self.client or not self.broker_ok:
            return False, "Broker MQTT belum tersambung."
        info = self.client.publish(T_CMD, json.dumps({"cli": line}), qos=0, retain=False)
        with self.lock:
            self.console.append((time.time(), f">>> {line}"))
        return info.rc == 0, ("Terkirim. Balasan muncul di bawah." if info.rc == 0 else f"Gagal kirim (rc={info.rc}).")

    def ingest_debug(self, line: str, now: float):
        self._log_console(line, now)
        with self.lock:
            self.console.append((now, line))
            m = RAW_RE.match(line)
            if m:
                a0, a1, base, thr, dps, hxr, w, hx = m.groups()
                self.raw.append({"waktu": now, "adc_min": int(a0), "adc_max": int(a1), "base": float(base),
                                 "thr": int(thr), "tetes_s": int(dps), "hx_raw": int(hxr), "berat_g": float(w),
                                 "hx_ok": hx == "ok"})

    def _log_console(self, line: str, now: float):
        """Simpan setiap baris konsol (RAW/EVT/STATUS/balasan cli) ke logs/console_live_YYYYMMDD.csv."""
        if not self.log_enabled:
            return
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            path = LOG_DIR / f"console_live_{datetime.now():%Y%m%d}.csv"
            new = not path.exists()
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["waktu", "epoch", "baris"])
                w.writerow([datetime.fromtimestamp(now).isoformat(timespec="milliseconds"), f"{now:.3f}", line])
        except OSError:
            pass  # log gagal tidak boleh menghentikan dashboard

    def console_view(self):
        with self.lock:
            return list(self.console), list(self.raw)

    # ---------- ingest ----------
    def _event(self, src, now, kind, text):
        with self.lock:
            self.states[src].events.appendleft({"waktu": now, "jenis": kind, "keterangan": text})

    def ingest_status(self, status: str, src: str, now: float):
        with self.lock:
            st = self.states[src]
            if status != st.dev_status:
                st.dev_status = status
                self._event(src, now, "koneksi", f"Perangkat {status}")

    def ingest_escalation(self, p: dict, src: str, now: float):
        with self.lock:
            st = self.states[src]
            ep = st.open_episode()
            if ep and ep.escalated_at is None:
                ep.escalated_at = now
            label = diag_info(p.get("diagnosis", ""))[1]
            self._event(src, now, "eskalasi",
                        f"Eskalasi: {label} belum ditangani {p.get('alarm_umur_s', '?')} s")

    def ingest_data(self, p: dict, src: str, now: float):
        reason = validate(p)
        with self.lock:
            st = self.states[src]
            if reason:
                st.rejected += 1
                self._event(src, now, "ditolak", f"Payload ditolak: {reason}")
                return False
            prev = st.last
            st.last, st.last_rx = p, now
            if src == "live" and st.dev_status != "online":
                st.dev_status = "online"
            fit = p.get("fitur") or {}
            row = {"waktu": now, "ts": p.get("ts"), "sisa_ml": p.get("sisa_ml"),
                   "laju_ml_jam": p.get("laju_ml_jam"), "target_ml_jam": p.get("target_ml_jam"),
                   "t_habis_menit": p.get("t_habis_menit"), "diagnosis": p["diagnosis"],
                   "severity": p["severity"], "acked": p.get("acked"), "relay": p.get("relay"),
                   "alarm_umur_s": p.get("alarm_umur_s"), "ir_ok": p.get("ir_ok"),
                   "hx711_ok": p.get("hx711_ok"), "label_asli": p.get("label_asli"),
                   "prediksi_model": p.get("prediksi_model"), "sesi": p.get("sesi"),
                   **{k: fit.get(k) for k in FEATURES}}
            st.history.append(row)
            self._track_episode(st, prev, p, now)
        if self.log_enabled:
            self._log(src, row)
        return True

    def _track_episode(self, st: BedState, prev, p, now):
        d, sev = p["diagnosis"], p["severity"]
        pd_ = prev["diagnosis"] if prev else "NORMAL"
        if prev is None or d != pd_:
            self._event(st.source, now, "diagnosis",
                        f"{diag_info(pd_)[1] if prev else '-'} → {diag_info(d)[1]} ({sev})")
        ep = st.open_episode()
        if sev != "NORMAL":
            if ep is None:
                ep = Episode(start=now, diagnosis=d, severity=sev, diagnoses=[d])
                st.episodes.append(ep)
            else:
                if d not in ep.diagnoses:
                    ep.diagnoses.append(d)
                if SEV_RANK[sev] > SEV_RANK[ep.severity]:
                    ep.severity = sev
                ep.diagnosis = d
            if p.get("acked") and ep.acked_at is None:
                ep.acked_at = now
                self._event(st.source, now, "ack", f"Alarm {diag_info(d)[1]} di-ack")
        elif ep is not None:
            ep.end = now

    def _log(self, src, row):
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            path = LOG_DIR / f"telemetry_{src}_{datetime.now():%Y%m%d}.csv"
            new = not path.exists()
            out = dict(row)
            out["waktu"] = datetime.fromtimestamp(row["waktu"]).isoformat(timespec="seconds")
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(out.keys()))
                if new:
                    w.writeheader()
                w.writerow(out)
        except OSError:
            pass

    # ---------- akses untuk UI ----------
    def view(self):
        """Salinan state sumber aktif (aman dibaca UI)."""
        with self.lock:
            st = self.states[self.mode]
            return {
                "mode": self.mode, "source": st.source, "last": dict(st.last) if st.last else None,
                "last_rx": st.last_rx, "dev_status": st.dev_status, "online": st.online(),
                "history": list(st.history), "events": list(st.events),
                "episodes": [Episode(**vars(e)) for e in st.episodes], "rejected": st.rejected,
                "broker_ok": self.broker_ok, "broker_err": self.broker_err,
                "sim": self.sim.info(), "setup": dict(self.setup),
            }

    def set_mode(self, mode: str):
        with self.lock:
            self.mode = mode
        if mode == "sim":
            self.sim.start()
        else:
            self.sim.pause()

    def reset(self, src: str):
        with self.lock:
            self.states[src] = BedState(src)


# ---------------- simulasi ----------------
class Simulator:
    """Memutar ulang dataset_clean.csv. Prediksi dari model firmware; severity dari tabel firmware.

    Aturan alarm yang ditiru sengaja minimal (hanya agar tampilan setara alat):
    relay = belum di-ack dan (BAHAYA atau HAMPIR_HABIS atau sudah eskalasi), seperti AlarmManager.
    """

    ESK = {"BAHAYA": 60, "WASPADA": 120}

    def __init__(self, hub: Hub):
        self.hub = hub
        self.rows = []
        self.sessions = []
        if DATASET.exists():
            with open(DATASET, newline="", encoding="utf-8") as f:
                self.rows = list(csv.DictReader(f))
            seen = []
            for r in self.rows:
                if r["session_id"] not in seen:
                    seen.append(r["session_id"])
            self.sessions = [(s, next(r["label"] for r in self.rows if r["session_id"] == s)) for s in seen]
        self.session = "SEMUA"
        self.interval_s = 2.0      # 1 jendela 10 s diputar tiap 2 s (5x lebih cepat)
        self.idx = 0
        self.running = False
        self.thread = None
        self.lock = threading.Lock()
        self._reset_alarm()

    def _reset_alarm(self):
        self.diag, self.since, self.acked, self.escalated, self.t = "NORMAL", 0.0, False, False, 0
        self.fluid = 0.0

    def selected_rows(self):
        if self.session == "SEMUA":
            return self.rows
        return [r for r in self.rows if r["session_id"] == self.session]

    def info(self):
        rows = self.selected_rows()
        return {"running": self.running, "session": self.session, "interval_s": self.interval_s,
                "idx": self.idx, "total": len(rows), "sessions": self.sessions,
                "ready": bool(self.rows) and self.hub.model is not None}

    def configure(self, session=None, interval_s=None):
        with self.lock:
            if session is not None and session != self.session:
                self.session, self.idx = session, 0
                self._reset_alarm()
            if interval_s is not None:
                self.interval_s = max(0.2, float(interval_s))

    def start(self):
        if not self.rows or self.hub.model is None:
            return
        self.running = True
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def pause(self):
        self.running = False

    def restart(self):
        with self.lock:
            self.idx = 0
            self._reset_alarm()
        self.hub.reset("sim")

    def command(self, cmd: dict):
        with self.lock:
            if cmd.get("ack") and self.diag != "NORMAL":
                self.acked = True
            if cmd.get("kantong_baru"):
                self._reset_alarm()
            if "target_ml_jam" in cmd:
                self.hub.setup["target_ml_jam"] = cmd["target_ml_jam"]

    def _loop(self):
        while True:
            if self.running:
                self.step()
                time.sleep(self.interval_s)
            else:
                time.sleep(0.2)

    def step(self, now: float | None = None):
        with self.lock:
            rows = self.selected_rows()
            if not rows:
                return None
            if self.idx >= len(rows):
                self.idx = 0
            r = rows[self.idx]
            self.idx += 1
            payload = self.build(r)
        esc = payload.pop("_escalate", False)
        self.hub.ingest_data(payload, "sim", now or time.time())
        if esc:
            self.hub.ingest_escalation(payload, "sim", now or time.time())
        return payload

    def build(self, r: dict) -> dict:
        x = [float(r[k]) for k in FEATURES]
        ir_ok, hx_ok = r.get("ir_ok", "1") == "1", r.get("hx711_ok", "1") == "1"
        cls = self.hub.model.predict(x)
        diag = CLASS_TO_DIAG[cls] if (ir_ok and hx_ok) else "SENSOR_BERMASALAH"
        sev = diag_info(diag)[0]
        self.t += WINDOW_S
        esc_now = False
        if diag != self.diag:
            self.diag, self.since, self.acked, self.escalated = diag, self.t, False, False
        umur = self.t - self.since if sev != "NORMAL" else 0
        if sev != "NORMAL" and not self.acked and not self.escalated and umur >= self.ESK[sev]:
            self.escalated, esc_now = True, True
        relay = not self.acked and (sev == "BAHAYA" or diag == "HAMPIR_HABIS" or self.escalated)
        flow = float(r["flow_drip"])
        sisa = float(r["weight_remaining"])
        laju = flow * 60.0
        self.fluid += flow * WINDOW_S / 60.0
        return {
            "bed": BED_ID, "ts": self.t, "mode": "SIM", "sisa_ml": round(sisa, 2),
            "laju_ml_jam": round(laju, 2), "target_ml_jam": self.hub.setup["target_ml_jam"],
            "t_habis_menit": round(sisa / laju * 60) if laju > 0.5 else None,
            "fluid_total_ml": round(self.fluid, 2), "diagnosis": diag, "severity": sev,
            "acked": self.acked, "alarm_umur_s": umur, "confidence": None, "relay": relay,
            "ir_ok": ir_ok, "hx711_ok": hx_ok, "fitur": {k: float(r[k]) for k in FEATURES},
            "label_asli": r["label"], "prediksi_model": CLASSES[cls], "sesi": r["session_id"],
            "_escalate": esc_now,
        }
