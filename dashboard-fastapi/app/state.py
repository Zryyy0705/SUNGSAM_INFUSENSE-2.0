"""State bed, validasi payload, status UI, episode alarm, dan konfirmasi command (spes Bab 9, 11, 12)."""
import csv, json, re, threading, time
from collections import deque
from datetime import datetime
from . import config, db

DIAG = {
    # ---- Stage 3: hasil model ML di ESP32 (src/alarm/diagnosis.h) ----
    "NORMAL": ("NORMAL", "Tetesan dan penurunan berat sesuai pola infus normal."),
    "LAMBAT_OKLUSI": ("BAHAYA", "Tetesan sangat jarang/berhenti padahal cairan masih ada. Cek selang tertekuk, klem, atau jarum."),
    "TERLALU_CEPAT": ("BAHAYA", "Laju tetesan jauh di atas normal (risiko kelebihan cairan). Cek roller clamp."),
    "TERSENDAT": ("WASPADA", "Aliran tidak teratur: kadang lancar, kadang berhenti. Cek posisi lengan dan selang."),
    "SENSOR_BERMASALAH": ("WASPADA", "Sensor tetes atau load cell tidak memberi data valid. Cek pemasangan sensor."),
    # ---- Stage 2 (Wokwi), tidak dikirim lagi oleh firmware Stage 3 ----
    "GERAK_PAUSE": ("NORMAL", "Gerakan terdeteksi; pembacaan laju ditahan sementara."),
    "HAMPIR_HABIS": ("WASPADA", "Sisa cairan sedikit. Siapkan kantong/botol pengganti."),
    "HAMBATAN_NAIK": ("WASPADA", "Hambatan aliran naik (κ ≥ 1,5) tanpa gerakan baru / aliran sangat rendah."),
    "POSISI_BERUBAH": ("WASPADA", "Hambatan naik setelah ada gerakan; posisi/ketinggian mungkin berubah."),
    "DEVIASI_RESEP": ("WASPADA", "Laju menyimpang dari target melebihi toleransi 13%."),
    "TERSUMBAT": ("WASPADA", "Aliran sangat rendah padahal cairan masih ada."),
    "UDARA": ("BAHAYA", "Udara terdeteksi — simulasi sensor gelembung."),
    "HABIS": ("BAHAYA", "Cairan habis (sisa ≤ 10 mL)."),
    "TIANG_JATUH": ("BAHAYA", "Kemiringan > 45° selama ≥ 2 detik."),
    "SENSOR_BERAT_BERMASALAH": ("BAHAYA", "Sensor berat bermasalah: pembacaan di luar rentang atau macet saat ada gerak."),
}
DIAG_LABEL = {
    "LAMBAT_OKLUSI": "Lambat / oklusi", "TERLALU_CEPAT": "Terlalu cepat", "TERSENDAT": "Tersendat",
    "SENSOR_BERMASALAH": "Cek sensor",
    "NORMAL": "Normal", "GERAK_PAUSE": "Gerak (laju ditahan)", "HAMPIR_HABIS": "Hampir habis",
    "HAMBATAN_NAIK": "Hambatan naik", "POSISI_BERUBAH": "Posisi berubah", "DEVIASI_RESEP": "Deviasi resep",
    "TERSUMBAT": "Tersumbat", "UDARA": "Udara (simulasi)", "HABIS": "Cairan habis",
    "TIANG_JATUH": "Tiang jatuh", "SENSOR_BERAT_BERMASALAH": "Sensor berat bermasalah",
}
SEVERITIES = {"NORMAL", "WASPADA", "BAHAYA"}

NUM = "num"; NUMN = "num?"; INT = "int"; BOOL = "bool"; STR = "str"
# Kontrak payload firmware Stage 3 (src/net/payload.cpp)
FIELDS = {
    "bed": INT, "ts": INT, "mode": STR, "sisa_ml": NUM, "laju_ml_jam": NUM, "target_ml_jam": NUM,
    "t_habis_menit": NUMN, "fluid_total_ml": NUM, "diagnosis": STR, "severity": STR, "acked": BOOL,
    "alarm_umur_s": INT, "relay": BOOL, "ir_ok": BOOL, "hx711_ok": BOOL, "fitur": "obj",
}
# Baris RAW konsol firmware (src/sensing/sensing.cpp), dikirim lewat topik .../bed/N/debug
RAW_RE = re.compile(r"RAW adc=(-?\d+)\.\.(-?\d+) base=(-?[\d.]+) thr=\+(\d+) tetes/s=(\d+) \| "
                    r"hx_raw=(-?\d+) berat=(-?[\d.]+)g hx=(\S+)")
FEATURES = ["drip_interval_mean", "drip_interval_cv", "drip_count", "flow_drip",
            "weight_slope", "flow_ratio", "weight_remaining"]


def _typed(v, t):
    if t == BOOL:
        return isinstance(v, bool)
    if t == STR:
        return isinstance(v, str)
    if t == "obj":
        return isinstance(v, dict)
    if t == INT:
        return isinstance(v, int) and not isinstance(v, bool)
    if t == NUMN and v is None:
        return True
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class Bed:
    def __init__(self, n):
        self.n = n
        self.data = None            # payload terakhir (dict)
        self.last_rx = None         # waktu terima (epoch)
        self.dev_status = None      # 'online' / 'offline' dari /status
        self.invalid = {}           # field -> alasan
        self.last_ts = None
        self.reboots = 0
        self.reboot_warn = None     # nilai target tersimpan untuk ditawarkan kirim ulang
        self.last_confirmed_target = None
        self.episode = None         # dict episode infus terbuka
        self.conn_episode = None    # id episode koneksi terbuka
        self.was_offline = True
        self.pending = {}           # 'target'|'ack'|'bag' -> dict
        self.results = {}           # hasil terakhir per jenis command
        self.escalated_live = False


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        self.beds = {n: Bed(n) for n in config.BEDS}
        self.broker_connected = False
        self.broker_last = None
        self.diag_log = deque(maxlen=200)   # log diagnostik (pesan ditolak / bed tidak dikenal)
        self.publish = None                 # diisi oleh mqtt_client: fn(topic, payload)
        self.changed = None                 # callback notifikasi ke websocket
        self.sim_command = None             # diisi oleh sim.py
        self.history = deque(maxlen=3000)   # fitur model untuk grafik (memori)
        self.console = deque(maxlen=400)    # (waktu, baris) dari topik debug (konsol alat)
        self.raw = deque(maxlen=180)        # baris RAW terurai, 1 per detik (~3 menit)

    # ---------------- util ----------------
    def settings(self):
        return db.get_settings()

    def kapasitas(self, n, s=None):
        s = s or self.settings()
        return float(s.get(f"kapasitas_{n}", 500))

    def _diag(self, msg, topic=""):
        self.diag_log.appendleft({"t": time.time(), "topic": topic.replace(config.TOPIC_PREFIX, "{prefix}"), "msg": msg})

    def _notify(self):
        if self.changed:
            self.changed()

    # ---------------- inbound ----------------
    def on_status(self, n, payload, topic):
        if n not in self.beds:
            self._diag(f"Status dari bed tidak dikenal: {n}", topic); return
        val = payload.strip()
        if val not in ("online", "offline"):
            self._diag(f"Nilai status tidak valid: {val[:30]}", topic); return
        with self.lock:
            b = self.beds[n]
            if b.dev_status != val:
                db.x("INSERT INTO device_event(bed,event,t,detail) VALUES(?,?,?,?)", (n, val, time.time(), "/status"))
            b.dev_status = val
        self._notify()

    def on_data(self, n_topic, raw, topic):
        now = time.time()
        sim_on = bool(int(self.settings().get("mode_simulasi", 0)))
        if sim_on != (topic == "sim"):
            return   # mode simulasi: data MQTT live diabaikan; mode live: sisa data simulasi diabaikan
        self.broker_last = now
        try:
            p = json.loads(raw)
            if not isinstance(p, dict):
                raise ValueError("bukan objek JSON")
        except Exception as e:
            self._diag(f"Payload gagal di-parse: {e}", topic); return
        bed = p.get("bed")
        if n_topic not in self.beds or bed != n_topic:
            self._diag(f"Bed tidak dikenal / tidak cocok topic (topic={n_topic}, bed={bed})", topic); return

        s = self.settings()
        invalid = {}
        for f, t in FIELDS.items():
            if f not in p:
                invalid[f] = "field hilang"
            elif not _typed(p[f], t):
                invalid[f] = "tipe salah"
        cap = self.kapasitas(n_topic, s)
        # sisa_ml = berat di load cell (termasuk botol ~15 g), boleh sedikit negatif saat botol diangkat
        rng = [("sisa_ml", lambda v: -50 <= v <= cap + 200, f"di luar rentang wajar (0–{cap:.0f} mL)"),
               ("laju_ml_jam", lambda v: v >= 0, "negatif"),
               ("target_ml_jam", lambda v: 10 <= v <= 500, "di luar 10–500"),
               ("alarm_umur_s", lambda v: v >= 0, "negatif"),
               ("mode", lambda v: v in ("LIVE", "SIM"), "nilai tidak dikenal")]
        for f, ok, why in rng:
            if f not in invalid:
                try:
                    if not ok(p[f]):
                        invalid[f] = why
                except Exception:
                    invalid[f] = "tipe salah"
        if invalid:
            self._diag(f"Bed {n_topic}: field tidak valid {invalid}", topic)

        with self.lock:
            b = self.beds[n_topic]
            # reboot: ts mundur
            ts = p.get("ts") if "ts" not in invalid else None
            if ts is not None and b.last_ts is not None and ts < b.last_ts:
                b.reboots += 1
                db.x("INSERT INTO device_event(bed,event,t,detail) VALUES(?,?,?,?)", (n_topic, "reboot", now, f"ts {b.last_ts}→{ts}"))
                if b.last_confirmed_target and abs(b.last_confirmed_target - config.FW["TARGET_DEFAULT_ML_H"]) > 0.01:
                    b.reboot_warn = b.last_confirmed_target
            if ts is not None:
                b.last_ts = ts
            prev = b.data
            b.data = p
            b.invalid = invalid
            b.last_rx = now
            if b.dev_status == "offline":
                b.dev_status = "online"
            valid = 0 if invalid or p.get("diagnosis") in ("SENSOR_BERMASALAH", "SENSOR_BERAT_BERMASALAH") else 1
            self.history.append({"rx": now, **{k: p.get(k) for k in ("sisa_ml", "laju_ml_jam", "target_ml_jam",
                                 "diagnosis", "severity")}, **{k: (p.get("fitur") or {}).get(k) for k in FEATURES}})
            db.x("INSERT INTO telemetry(bed,rx,ts,sisa,laju,target,diagnosis,severity,valid,raw) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (n_topic, now, ts, _num(p.get("sisa_ml")), _num(p.get("laju_ml_jam")), _num(p.get("target_ml_jam")),
                  str(p.get("diagnosis"))[:40], str(p.get("severity"))[:20], valid, raw[:1000]))
            self._episodes(b, prev, p, now)
            self._confirm(b, p, now, s)
        self._notify()

    def on_debug(self, n, line, topic=""):
        """Baris konsol alat (balasan perintah cli, RAW tiap 1 s, STATUS, EVT). Disimpan ke CSV + memori."""
        if n not in self.beds:
            self._diag(f"Debug dari bed tidak dikenal: {n}", topic); return
        now = time.time()
        line = line.strip()
        self._log_console(line, now)
        with self.lock:
            self.console.append((now, line))
            m = RAW_RE.match(line)
            if m:
                a0, a1, base, thr, dps, hxr, w, hx = m.groups()
                self.raw.append({"t": now, "adc_min": int(a0), "adc_max": int(a1), "base": float(base),
                                 "thr": int(thr), "tetes_s": int(dps), "hx_raw": int(hxr), "berat_g": float(w),
                                 "hx_ok": hx == "ok"})

    def note_console(self, line):
        """Baris yang dikirim dashboard (mis. '>>> r') ikut tercatat di konsol & CSV."""
        now = time.time()
        self._log_console(line, now)
        with self.lock:
            self.console.append((now, line))

    def _log_console(self, line, now):
        try:
            config.LOG_DIR.mkdir(parents=True, exist_ok=True)
            path = config.LOG_DIR / f"console_live_{datetime.now():%Y%m%d}.csv"
            new = not path.exists()
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["waktu", "epoch", "baris"])
                w.writerow([datetime.fromtimestamp(now).isoformat(timespec="milliseconds"), f"{now:.3f}", line])
        except OSError:
            pass  # log gagal tidak boleh menghentikan dashboard

    def console_view(self, limit=40):
        with self.lock:
            return list(self.console)[-limit:], list(self.raw)

    def send_cli(self, n, cmd, user):
        """Perintah konsol jarak jauh: {"cli": cmd} ke topik cmd, dijalankan ESP32 seperti perintah Serial."""
        s = self.settings()
        if int(s.get("mode_simulasi", 0)):
            return False, "Konsol hanya untuk mode Live (alat asli)."
        if not self.publish or not self.broker_connected:
            return False, "Broker terputus."
        self.publish(f"{config.TOPIC_PREFIX}/infus/bed/{n}/cmd", json.dumps({"cli": cmd}))
        self.note_console(f">>> {cmd}")
        db.audit(user, "cmd_cli", f"bed {n} {cmd}")
        return True, "Terkirim. Balasan muncul di log konsol."

    def on_eskalasi(self, raw, topic):
        try:
            p = json.loads(raw); n = p.get("bed")
        except Exception:
            self._diag("Eskalasi gagal di-parse", topic); return
        if n not in self.beds:
            self._diag(f"Eskalasi dari bed tidak dikenal: {n}", topic); return
        with self.lock:
            b = self.beds[n]
            if b.episode and not b.episode["escalated"]:
                b.episode["escalated"] = 1
                db.x("UPDATE alarm_episode SET escalated=1 WHERE id=?", (b.episode["id"],))
        self._notify()

    # ---------------- episode alarm (11.5) ----------------
    def _episodes(self, b, prev, p, now):
        sev = p.get("severity"); diag = p.get("diagnosis")
        if not isinstance(sev, str) or not isinstance(diag, str):
            return
        ep = b.episode
        if sev == "NORMAL":
            if ep:
                db.x("UPDATE alarm_episode SET ended=? WHERE id=?", (now, ep["id"])); b.episode = None
            return
        if ep and ep["diagnosis"] != diag:   # segmen baru dalam episode
            db.x("UPDATE alarm_episode SET ended=? WHERE id=?", (now, ep["id"])); ep = b.episode = None
        if not ep:
            src = "Simulasi (replay dataset)" if p.get("mode") == "SIM" else "Model ESP32"
            cat = "Gangguan data/sensor" if diag in ("SENSOR_BERMASALAH", "SENSOR_BERAT_BERMASALAH") else "Infus"
            stale = 1 if p.get("acked") is True else 0
            eid = db.x("INSERT INTO alarm_episode(bed,kind,category,diagnosis,severity,source,started,stale_ack) VALUES(?,?,?,?,?,?,?,?)",
                       (b.n, "infus", cat, diag, sev, src, now, stale))
            b.episode = {"id": eid, "diagnosis": diag, "severity": sev, "started": now, "escalated": 0,
                         "acked_seen_at": None, "ack_by": None, "note": "", "stale_ack": stale, "category": cat, "source": src}
            ep = b.episode
        if p.get("acked") is True and not ep["acked_seen_at"] and not ep["stale_ack"]:
            ep["acked_seen_at"] = now
            db.x("UPDATE alarm_episode SET acked_seen_at=? WHERE id=?", (now, ep["id"]))
        if p.get("acked") is False and ep.get("stale_ack"):
            ep["stale_ack"] = 0
            db.x("UPDATE alarm_episode SET stale_ack=0 WHERE id=?", (ep["id"],))
        if p.get("acked") is False and ep.get("acked_seen_at"):   # severity naik -> ack batal (AC-26)
            ep["acked_seen_at"] = None

    # ---------------- konfirmasi command (12.2, 11.5, 12.3) ----------------
    def _confirm(self, b, p, now, s):
        pend = b.pending
        t = pend.get("target")
        if t and isinstance(p.get("target_ml_jam"), (int, float)) and abs(p["target_ml_jam"] - t["value"]) < 0.01:
            self._finish(b, "target", "Terkonfirmasi")
            b.last_confirmed_target = t["value"]; b.reboot_warn = None
        a = pend.get("ack")
        if a and p.get("acked") is True:
            self._finish(b, "ack", "Terkonfirmasi")
        g = pend.get("bag")
        if g:
            # firmware me-reset fluid_total_ml ke 0 saat kantong baru (src/main.cpp)
            f = p.get("fluid_total_ml")
            if isinstance(f, (int, float)) and f < (g.get("fluid_before") or 0) - 0.01 or f == 0:
                g["fluid_after"] = f
                self._finish(b, "bag", "Terkonfirmasi")

    def _finish(self, b, kind, result):
        g = b.pending.pop(kind, None)
        if not g:
            return
        b.results[kind] = {"result": result, "t": time.time(), "value": g.get("value")}
        if kind == "target":
            db.x("UPDATE target_change SET result=? WHERE id=?", (result, g["row"]))
        elif kind == "bag":
            db.x("UPDATE bag_change SET result=?, fluid_after=? WHERE id=?", (result, g.get("fluid_after"), g["row"]))
        db.audit(g.get("user", "?"), f"{kind}_{'ok' if result == 'Terkonfirmasi' else 'timeout'}", f"bed {b.n}")

    def tick(self):
        """Dipanggil periodik: timeout konfirmasi & alarm koneksi."""
        now = time.time(); s = self.settings()
        changed = False
        with self.lock:
            for b in self.beds.values():
                for kind, g in list(b.pending.items()):
                    if now - g["sent"] > float(s["timeout_konfirmasi_s"]):
                        self._finish(b, kind, "Tidak terkonfirmasi"); changed = True
                off = self.is_offline(b, now, s)
                if off and b.last_rx is not None and not b.conn_episode:
                    b.conn_episode = db.x("INSERT INTO alarm_episode(bed,kind,category,diagnosis,severity,source,started) VALUES(?,?,?,?,?,?,?)",
                                          (b.n, "koneksi", "Koneksi", "OFFLINE", "-", "Dashboard", now))
                    db.x("INSERT INTO device_event(bed,event,t,detail) VALUES(?,?,?,?)", (b.n, "offline", now, "timeout telemetri"))
                    changed = True
                if not off and b.conn_episode:
                    db.x("UPDATE alarm_episode SET ended=? WHERE id=?", (now, b.conn_episode)); b.conn_episode = None; changed = True
        return changed

    # ---------------- status UI (11.1) ----------------
    def is_offline(self, b, now, s):
        if b.last_rx is None:
            return True
        return b.dev_status == "offline" or (now - b.last_rx) > float(s["timeout_telemetri_s"])

    def ui_status(self, b, now, s):
        if b.last_rx is None:
            return {"key": "offline", "label": "Offline", "reason": "Belum ada telemetri"}
        if self.is_offline(b, now, s):
            last = "-"
            if b.data and isinstance(b.data.get("diagnosis"), str) and b.data.get("severity") != "NORMAL":
                last = f"Status terakhir sebelum offline: {_sev_label(b.data.get('severity'))} ({b.data.get('diagnosis')})"
            return {"key": "offline", "label": "Offline", "reason": "Data terakhir " + time.strftime("%H:%M:%S", time.localtime(b.last_rx)),
                    "extra": last if last != "-" else None}
        p = b.data
        if b.invalid:
            f, why = next(iter(b.invalid.items()))
            return {"key": "invalid", "label": "Data Tidak Valid", "reason": f"{f}: {why}"}
        diag, sev = p.get("diagnosis"), p.get("severity")
        if diag not in DIAG or sev not in SEVERITIES:
            return {"key": "unknown", "label": "Status Tidak Dikenal", "reason": f"kode {diag} / {sev}"}
        key = {"NORMAL": "normal", "WASPADA": "waspada", "BAHAYA": "kritis"}[sev]
        return {"key": key, "label": {"normal": "Normal", "waspada": "Waspada", "kritis": "Kritis"}[key],
                "reason": DIAG[diag][1], "diag_label": DIAG_LABEL[diag]}

    # ---------------- snapshot ----------------
    def bed_view(self, b, now, s):
        st = self.ui_status(b, now, s)
        p = b.data or {}
        cap = self.kapasitas(b.n, s)
        ep = None
        if b.episode:
            ep = dict(b.episode)
            row = db.q("SELECT ack_by, ack_at, note FROM alarm_episode WHERE id=?", (ep["id"],), one=True) or {}
            ep.update(row)
        return {
            "bed": b.n, **config.PATIENTS[b.n], "status": st, "data": p, "invalid": b.invalid,
            "last_rx": b.last_rx, "age": (now - b.last_rx) if b.last_rx else None,
            "device": "offline" if self.is_offline(b, now, s) else "online",
            "kapasitas": cap, "episode": ep, "pending": {k: {"value": v.get("value"), "sent": v["sent"]} for k, v in b.pending.items()},
            "results": b.results, "reboots": b.reboots, "reboot_warn": b.reboot_warn, "last_ts": b.last_ts,
            "fw_variant": "InfuSense 2.0 (ESP32 + model ML)",
            "sim": bool(int(s.get("mode_simulasi", 0))),
        }

    def snapshot(self, beds=None):
        now = time.time(); s = self.settings()
        with self.lock:
            views = [self.bed_view(self.beds[n], now, s) for n in (beds or config.BEDS)]
        return {"now": now, "broker": {"connected": self.broker_connected, "last": self.broker_last},
                "beds": views, "settings": {"timeout_telemetri_s": s["timeout_telemetri_s"],
                                            "ruang": s.get("ruang") or config.DEFAULT_SETTINGS["ruang"]}}

    # ---------------- outbound command ----------------
    def send(self, n, kind, user, value=None):
        """kind: target|ack|bag. Return (ok, pesan)."""
        now = time.time(); s = self.settings()
        with self.lock:
            b = self.beds[n]
            if self.is_offline(b, now, s):
                return False, "Perangkat offline — command tidak dikirim."
            if not int(s.get("mode_simulasi", 0)) and (not self.publish or not self.broker_connected):
                return False, "Broker terputus."
            if kind in b.pending:
                return False, "Masih menunggu konfirmasi sebelumnya."
            p = b.data or {}
            if kind == "target":
                payload = {"target_ml_jam": value}
                row = db.x("INSERT INTO target_change(bed,old,new,user,t,result) VALUES(?,?,?,?,?,?)",
                           (n, p.get("target_ml_jam"), value, user, now, "Menunggu konfirmasi"))
                b.pending["target"] = {"value": value, "sent": now, "user": user, "row": row}
            elif kind == "ack":
                payload = {"ack": True}
                b.pending["ack"] = {"sent": now, "user": user}
                if b.episode:
                    db.x("UPDATE alarm_episode SET ack_by=?, ack_at=? WHERE id=?", (user, now, b.episode["id"]))
            elif kind == "bag":
                payload = {"kantong_baru": True}
                row = db.x("INSERT INTO bag_change(bed,t,user,fluid_before,result) VALUES(?,?,?,?,?)",
                           (n, now, user, p.get("fluid_total_ml"), "Menunggu konfirmasi"))
                b.pending["bag"] = {"sent": now, "user": user, "row": row, "fluid_before": p.get("fluid_total_ml"), "sisa_before": p.get("sisa_ml")}
            else:
                return False, "Command tidak dikenal"
            b.results.pop(kind, None)
        if int(s.get("mode_simulasi", 0)) and self.sim_command:
            self.sim_command(payload)      # mode simulasi: perintah diterapkan ke simulator
        else:
            self.publish(f"{config.TOPIC_PREFIX}/infus/bed/{n}/cmd", json.dumps(payload))
        db.audit(user, f"cmd_{kind}", f"bed {n} {payload}")
        self._notify()
        return True, "Terkirim — menunggu konfirmasi telemetri."


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _sev_label(s):
    return {"BAHAYA": "Kritis", "WASPADA": "Waspada"}.get(s, s)


store = Store()
