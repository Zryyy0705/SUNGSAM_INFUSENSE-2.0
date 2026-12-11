"""Mode simulasi Stage 3: memutar ulang dataset rekaman sensor asli (data/dataset_clean.csv).

Diagnosis dihitung dengan bobot model yang SAMA dengan firmware (ml/export/model.h), lalu dipetakan ke
severity dengan tabel firmware. Eskalasi & relay meniru AlarmManager secara sederhana, hanya untuk tampilan.
Payload dimasukkan ke store seperti pesan MQTT dari alat (mode="SIM").
"""
import csv, json, logging, re, threading, time
from . import config, db
from .state import store, DIAG, FEATURES

log = logging.getLogger("infusense.sim")
CLASSES = ["Normal", "LambatOklusi", "TerlaluCepat", "Tersendat", "HampirHabis"]
CLASS_TO_DIAG = ["NORMAL", "LAMBAT_OKLUSI", "TERLALU_CEPAT", "TERSENDAT", "HAMPIR_HABIS"]
ESK = {"BAHAYA": 60, "WASPADA": 120}


class ExportedModel:
    def __init__(self, path):
        src = open(path).read()
        rows = re.findall(r"\{([^{}]*)\}", re.search(r"W\[\d+\]\[\d+\]\s*=\s*\{(.*?)\};", src, re.S).group(1))
        num = lambda s: [float(x.strip().rstrip("f")) for x in s.split(",") if x.strip()]
        self.W = [num(r) for r in rows]
        self.B = num(re.search(r"B\[\d+\]\s*=\s*\{([^}]*)\}", src).group(1))
        m = re.search(r"if \(f\[(\d+)\] > ([\d.]+)f\)", src)
        self.clip = (int(m.group(1)), float(m.group(2))) if m else None

    def predict(self, x):
        f = list(x)
        if self.clip and f[self.clip[0]] > self.clip[1]:
            f[self.clip[0]] = self.clip[1]
        s = [b + sum(w * v for w, v in zip(r, f)) for r, b in zip(self.W, self.B)]
        return max(range(len(s)), key=s.__getitem__)


class Simulator:
    def __init__(self):
        self.ok, self.err = False, ""
        try:
            self.model = ExportedModel(config.SIM_MODEL_H)
            with open(config.SIM_DATASET, newline="", encoding="utf-8") as f:
                self.rows = list(csv.DictReader(f))
            self.ok = bool(self.rows)
        except Exception as e:
            self.err = f"{e}"
            self.rows = []
        self.idx = 0
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.diag, self.since, self.acked, self.escalated, self.t, self.fluid = "NORMAL", 0, False, False, 0, 0.0
        self.target = config.FW["TARGET_DEFAULT_ML_H"]

    def command(self, cmd):
        with self.lock:
            if cmd.get("ack") and self.diag != "NORMAL":
                self.acked = True
            if cmd.get("kantong_baru"):
                self.fluid = 0.0
                self.diag, self.since, self.acked, self.escalated = "NORMAL", self.t, False, False
            if "target_ml_jam" in cmd:
                self.target = cmd["target_ml_jam"]

    def step(self):
        with self.lock:
            r = self.rows[self.idx % len(self.rows)]
            self.idx += 1
            x = [float(r[k]) for k in FEATURES]
            ir_ok, hx_ok = r.get("ir_ok", "1") == "1", r.get("hx711_ok", "1") == "1"
            cls = self.model.predict(x)
            diag = CLASS_TO_DIAG[cls] if (ir_ok and hx_ok) else "SENSOR_BERMASALAH"
            sev = DIAG[diag][0]
            self.t += config.FW["WINDOW_S"]
            if diag != self.diag:
                self.diag, self.since, self.acked, self.escalated = diag, self.t, False, False
            umur = self.t - self.since if sev != "NORMAL" else 0
            esc = sev != "NORMAL" and not self.acked and not self.escalated and umur >= ESK[sev]
            if esc:
                self.escalated = True
            flow, sisa = float(r["flow_drip"]), float(r["weight_remaining"])
            laju = flow * 60
            self.fluid += flow * config.FW["WINDOW_S"] / 60
            p = {"bed": 1, "ts": self.t, "mode": "SIM", "sisa_ml": round(sisa, 2), "laju_ml_jam": round(laju, 2),
                 "target_ml_jam": self.target, "t_habis_menit": round(sisa / laju * 60) if laju > 0.5 else None,
                 "fluid_total_ml": round(self.fluid, 2), "diagnosis": diag, "severity": sev, "acked": self.acked,
                 "alarm_umur_s": umur, "confidence": None,
                 "relay": not self.acked and (sev == "BAHAYA" or diag == "HAMPIR_HABIS" or self.escalated),
                 "ir_ok": ir_ok, "hx711_ok": hx_ok, "fitur": {k: float(r[k]) for k in FEATURES},
                 "sim": {"sesi": r["session_id"], "label_asli": r["label"], "prediksi_model": CLASSES[cls]}}
        store.on_data(1, json.dumps(p), "sim")
        if esc:
            store.on_eskalasi(json.dumps({"bed": 1, "diagnosis": diag, "severity": sev, "alarm_umur_s": umur}), "sim")


sim = Simulator()


def loop(stop: threading.Event):
    store.sim_command = sim.command
    while not stop.is_set():
        s = db.get_settings()
        if int(s.get("mode_simulasi", 0)) and sim.ok:
            try:
                sim.step()
            except Exception:
                log.exception("simulasi gagal")
            stop.wait(max(0.2, float(s.get("sim_interval_s", 2))))
        else:
            stop.wait(0.5)


def start():
    stop = threading.Event()
    threading.Thread(target=loop, args=(stop,), daemon=True).start()
    return stop
