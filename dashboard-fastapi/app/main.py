"""InfuSense Dashboard — FastAPI. Jalankan: uvicorn app.main:app --reload"""
import asyncio, hmac, json, logging, secrets, time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, HTTPException, Depends
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import config, db, mqtt_client, sim
from .state import store, DIAG, DIAG_LABEL, FEATURES

logging.basicConfig(level=logging.INFO)
SESSIONS = {}   # token -> {user, role, name, bed, last}
_wake = None
_loop = None


def _changed():
    if _loop and _wake:
        _loop.call_soon_threadsafe(_wake.set)


@asynccontextmanager
async def lifespan(app):
    global _wake, _loop
    db.init()
    _loop = asyncio.get_running_loop(); _wake = asyncio.Event()
    store.changed = _changed
    client = mqtt_client.start()
    sim_stop = sim.start()
    task = asyncio.create_task(_ticker())
    yield
    task.cancel(); sim_stop.set(); client.loop_stop(); client.disconnect()


app = FastAPI(title="InfuSense Dashboard", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(config.BASE_DIR / "static")), name="static")


async def _ticker():
    while True:
        await asyncio.sleep(1)
        if store.tick():
            _wake.set()


# ---------------- auth ----------------
def session(request: Request):
    tok = request.cookies.get("infusense_session")
    s = SESSIONS.get(tok)
    idle = float(db.get_settings().get("idle_logout_min", 30)) * 60
    if not s or time.time() - s["last"] > idle:
        SESSIONS.pop(tok, None)
        raise HTTPException(401, "Sesi berakhir, silakan login ulang.")
    s["last"] = time.time()
    return s


def ward_only(s=Depends(session)):
    if s["role"] != "ward":
        raise HTTPException(403, "Hanya Perawat Ruangan.")
    return s


def check_bed(s, n):
    if n not in config.BEDS:
        raise HTTPException(404, "Bed tidak ada.")
    if s["role"] == "bedside" and s["bed"] != n:
        raise HTTPException(403, "Akses dibatasi ke bed Anda.")


@app.post("/api/login")
async def login(body: dict):
    role, uid = body.get("role"), (body.get("id") or "").strip().upper()
    generic = HTTPException(401, "ID atau kode bed tidak cocok." if role == "bedside" else "ID atau password tidak cocok.")
    u = db.q("SELECT * FROM users WHERE id=? AND role=?", (uid, role), one=True)
    if not u:
        db.audit(uid, "login_gagal", role or ""); raise generic
    if role == "bedside":
        code = (body.get("bed_code") or "").strip().upper()
        if code != f"BED-{u['bed']:02d}":
            db.audit(uid, "login_gagal", "bed"); raise generic
    elif role == "ward":
        if not hmac.compare_digest(db.hash_pw(body.get("password") or "", u["salt"]), u["pw_hash"]):
            db.audit(uid, "login_gagal", "pw"); raise generic
    else:
        raise generic
    tok = secrets.token_urlsafe(24)
    SESSIONS[tok] = {"user": uid, "role": role, "name": u["name"], "bed": u["bed"], "last": time.time()}
    db.audit(uid, "login", role)
    r = JSONResponse({"role": role, "bed": u["bed"], "name": u["name"], "user": uid})
    r.set_cookie("infusense_session", tok, httponly=True, samesite="lax")
    return r


@app.post("/api/logout")
async def logout(request: Request):
    tok = request.cookies.get("infusense_session")
    s = SESSIONS.pop(tok, None)
    if s:
        db.audit(s["user"], "logout")
    r = JSONResponse({"ok": True}); r.delete_cookie("infusense_session")
    return r


@app.get("/api/me")
async def me(s=Depends(session)):
    return {k: s[k] for k in ("user", "role", "name", "bed")}


@app.get("/api/meta")
async def meta():
    return {"diag": {k: {"severity": v[0], "reason": v[1], "label": DIAG_LABEL[k]} for k, v in DIAG.items()},
            "fw": config.FW, "beds": list(config.BEDS)}


# ---------------- snapshot & websocket ----------------
def _snapshot_for(s):
    snap = store.snapshot([s["bed"]] if s["role"] == "bedside" else None)
    if s["role"] == "ward":
        snap["alarms"] = _recent_unhandled()
    return snap


def _recent_unhandled(limit=5):
    rows = db.q("SELECT * FROM alarm_episode WHERE ended IS NULL ORDER BY started DESC")
    rows = [r for r in rows if r["kind"] == "koneksi" or not r["acked_seen_at"]]
    return rows[:limit]


@app.get("/api/snapshot")
async def snapshot(s=Depends(session)):
    return _snapshot_for(s)


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    tok = websocket.cookies.get("infusense_session")
    s = SESSIONS.get(tok)
    if not s:
        await websocket.close(code=4401); return
    await websocket.accept()
    try:
        while True:
            if tok not in SESSIONS:
                await websocket.close(code=4401); return
            await websocket.send_text(json.dumps(_snapshot_for(s), default=str))
            try:
                await asyncio.wait_for(_wake.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass
            await asyncio.sleep(0.05)
            _wake.clear()
    except (WebSocketDisconnect, RuntimeError):
        return


# ---------------- command ----------------
@app.post("/api/bed/{n}/target")
async def set_target(n: int, body: dict, s=Depends(session)):
    check_bed(s, n)
    if s["role"] != "bedside":
        raise HTTPException(403, "Target hanya dapat diubah dari Mode Bedside.")
    try:
        v = float(body.get("value"))
    except (TypeError, ValueError):
        raise HTTPException(422, "Target harus angka (mL/jam).")
    if not 10 <= v <= 500:
        raise HTTPException(422, "Target harus 10–500 mL/jam.")
    ok, msg = store.send(n, "target", s["user"], round(v, 1))
    return {"ok": ok, "msg": msg}


@app.post("/api/bed/{n}/ack")
async def ack(n: int, s=Depends(session)):
    check_bed(s, n)
    b = store.beds[n]; p = b.data or {}
    if p.get("severity") == "NORMAL":
        raise HTTPException(409, "Tidak ada alarm aktif untuk di-acknowledge.")
    ok, msg = store.send(n, "ack", s["user"])
    return {"ok": ok, "msg": msg}


@app.post("/api/bed/{n}/bag")
async def bag(n: int, s=Depends(session)):
    check_bed(s, n)
    if s["role"] != "bedside":   # AC-38
        db.audit(s["user"], "bag_ditolak", f"bed {n}")
        raise HTTPException(403, "Ganti kantong baru hanya untuk Perawat Bed.")
    ok, msg = store.send(n, "bag", s["user"])
    return {"ok": ok, "msg": msg}


@app.post("/api/bed/{n}/note")
async def note(n: int, body: dict, s=Depends(session)):
    check_bed(s, n)
    eid = body.get("episode_id"); txt = (body.get("note") or "")[:500]
    row = db.q("SELECT bed FROM alarm_episode WHERE id=?", (eid,), one=True)
    if not row or row["bed"] != n:
        raise HTTPException(404, "Episode tidak ditemukan.")
    db.x("UPDATE alarm_episode SET note=? WHERE id=?", (f"{txt} — {s['user']}", eid))
    return {"ok": True}


# ---------------- konsol alat (jarak jauh lewat MQTT) ----------------
@app.get("/api/bed/{n}/console")
async def console(n: int, s=Depends(ward_only)):
    check_bed(s, n)
    lines, raw = store.console_view(40)
    return {"lines": [{"t": t, "line": l} for t, l in lines], "raw": raw,
            "live": not int(db.get_settings().get("mode_simulasi", 0)), "broker": store.broker_connected}


@app.post("/api/bed/{n}/cli")
async def cli(n: int, body: dict, s=Depends(ward_only)):
    check_bed(s, n)
    cmd = str(body.get("cmd") or "").strip()
    if not cmd:
        raise HTTPException(422, "Perintah kosong.")
    if len(cmd) > 31 or not all(32 <= ord(ch) < 127 for ch in cmd):
        raise HTTPException(422, "Perintah maks. 31 karakter ASCII (mis. r, s, 0-4, m, t, c550).")
    ok, msg = store.send_cli(n, cmd, s["user"])
    if not ok:
        raise HTTPException(409, msg)
    return {"ok": True, "msg": msg}


# ---------------- nama ruang (notifikasi pos perawat) ----------------
@app.post("/api/ruang")
async def set_ruang(body: dict, s=Depends(session)):
    r = " ".join(str(body.get("ruang") or "").split())[:60]
    if not r:
        raise HTTPException(422, "Nama ruang tidak boleh kosong.")
    db.set_setting("ruang", r)
    db.audit(s["user"], "ruang", r)
    store._notify()
    return {"ok": True, "ruang": r}


# ---------------- fitur model ----------------
@app.get("/api/bed/{n}/features")
async def features(n: int, limit: int = 180, s=Depends(session)):
    check_bed(s, n)
    with store.lock:
        rows = list(store.history)[-max(1, min(limit, 3000)):]
    return {"rows": rows, "features": FEATURES, "model": config.FW["MODEL"],
            "sim": {"ok": sim.sim.ok, "err": sim.sim.err, "idx": sim.sim.idx, "total": len(sim.sim.rows)}}


# ---------------- riwayat & tren ----------------
@app.get("/api/bed/{n}/trend")
async def trend(n: int, hours: float = 1, s=Depends(session)):
    check_bed(s, n)
    return _trend(n, hours)


def _trend(n, hours):
    since = time.time() - hours * 3600
    rows = db.q("SELECT rx, sisa, laju, target, valid FROM telemetry WHERE bed=? AND rx>=? ORDER BY rx", (n, since))
    gap = float(db.get_settings()["timeout_telemetri_s"])
    step = max(1, len(rows) // 400)
    out, last = [], None
    for i, r in enumerate(rows):
        if last is not None and r["rx"] - last > gap:
            out.append({"rx": last + 0.001, "gap": True})
        last = r["rx"]
        if i % step == 0 or i == len(rows) - 1:
            out.append(r)
    first = db.q("SELECT MIN(rx) m FROM telemetry WHERE bed=?", (n,), one=True)
    return {"points": out, "since": since, "first": first["m"] if first else None}


@app.get("/api/bed/{n}/logs")
async def logs(n: int, s=Depends(session)):
    check_bed(s, n)
    return {
        "alarms": db.q("SELECT * FROM alarm_episode WHERE bed=? ORDER BY started DESC LIMIT 50", (n,)),
        "targets": db.q("SELECT * FROM target_change WHERE bed=? ORDER BY t DESC LIMIT 20", (n,)),
        "bags": db.q("SELECT * FROM bag_change WHERE bed=? ORDER BY t DESC LIMIT 20", (n,)),
        "events": db.q("SELECT * FROM device_event WHERE bed=? ORDER BY t DESC LIMIT 20", (n,)),
    }


@app.get("/api/alarms")
async def alarms(hours: float = 24, bed: int = 0, kind: str = "", status: str = "", s=Depends(ward_only)):
    sql = "SELECT * FROM alarm_episode WHERE started>=?"; args = [time.time() - hours * 3600]
    if bed:
        sql += " AND bed=?"; args.append(bed)
    if kind:
        sql += " AND kind=?"; args.append(kind)
    if status == "aktif":
        sql += " AND ended IS NULL"
    elif status == "pulih":
        sql += " AND ended IS NOT NULL"
    first = db.q("SELECT MIN(t) m FROM audit", one=True)
    return {"rows": db.q(sql + " ORDER BY started DESC LIMIT 500", tuple(args)), "since": first["m"] if first else None}


@app.get("/api/analytics")
async def analytics(hours: float = 1, s=Depends(ward_only)):
    since = time.time() - hours * 3600
    return {
        "trends": {n: _trend(n, hours) for n in config.BEDS},
        "by_diag": db.q("SELECT diagnosis, COUNT(*) c FROM alarm_episode WHERE kind='infus' AND started>=? GROUP BY diagnosis ORDER BY c DESC", (since,)),
        "by_bed": db.q("SELECT bed, COUNT(*) c FROM alarm_episode WHERE kind='infus' AND started>=? GROUP BY bed", (since,)),
    }


# ---------------- pengelolaan sistem ----------------
@app.get("/api/devices")
async def devices(s=Depends(ward_only)):
    snap = store.snapshot()
    P = config.TOPIC_PREFIX
    rows = []
    for v in snap["beds"]:
        n = v["bed"]
        rows.append({**{k: v[k] for k in ("bed", "device", "last_rx", "last_ts", "reboots", "fw_variant")},
                     "mode": (v["data"] or {}).get("mode"),
                     "topic": f"{{prefix}}/infus/bed/{n}/data|status|cmd", "client_id": f"{{prefix}}-bed-{n}",
                     "nurses": db.q("SELECT id, name FROM users WHERE role='bedside' AND bed=?", (n,))})
    return {"rows": rows, "nurses": db.q("SELECT id, name, bed FROM users WHERE role='bedside'"),
            "diag_log": list(store.diag_log)[:50]}


@app.post("/api/pairing")
async def pairing(body: dict, s=Depends(ward_only)):
    uid, bed = body.get("user_id"), body.get("bed")
    if bed not in config.BEDS or not db.q("SELECT 1 FROM users WHERE id=? AND role='bedside'", (uid,), one=True):
        raise HTTPException(422, "Pairing tidak valid.")
    db.x("UPDATE users SET bed=? WHERE id=?", (bed, uid))
    db.audit(s["user"], "pairing", f"{uid}->bed {bed}")
    return {"ok": True}


@app.get("/api/settings")
async def get_settings(s=Depends(ward_only)):
    return {"settings": db.get_settings(), "fw": config.FW, "diag": {k: v for k, v in DIAG.items()},
            "sim": {"ok": sim.sim.ok, "err": sim.sim.err, "total": len(sim.sim.rows)}}


@app.post("/api/settings")
async def post_settings(body: dict, s=Depends(ward_only)):
    limits = {"timeout_telemetri_s": (15, 300), "timeout_konfirmasi_s": (10, 120), "idle_logout_min": (1, 480),
              "kapasitas_1": (50, 5000), "label_simulasi": (0, 1), "mode_simulasi": (0, 1), "sim_interval_s": (0.2, 10)}
    for k, v in body.items():
        if k == "ruang":
            r = " ".join(str(v or "").split())[:60]
            if not r:
                raise HTTPException(422, "Nama ruang tidak boleh kosong.")
            db.set_setting("ruang", r)
            continue
        if k in limits:
            lo, hi = limits[k]
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise HTTPException(422, f"{k} harus angka")
            if not lo <= v <= hi:
                raise HTTPException(422, f"{k} harus {lo}–{hi}")
            db.set_setting(k, v)
    db.audit(s["user"], "settings", json.dumps(body)[:200])
    return {"ok": True}


# ---------------- SPA ----------------
@app.get("/")
@app.get("/{path:path}")
async def spa(path: str = ""):
    if path.startswith("api/"):
        raise HTTPException(404)
    return FileResponse(config.BASE_DIR / "static" / "index.html")
