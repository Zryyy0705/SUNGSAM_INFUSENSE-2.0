"""Penyimpanan SQLite (spes 13.2)."""
import hashlib, json, os, sqlite3, threading, time
from . import config

_lock = threading.Lock()
_conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, role TEXT, name TEXT, pw_hash TEXT, salt TEXT, bed INTEGER);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS telemetry(id INTEGER PRIMARY KEY, bed INTEGER, rx REAL, ts INTEGER, sisa REAL, laju REAL,
  target REAL, diagnosis TEXT, severity TEXT, valid INTEGER, raw TEXT);
CREATE INDEX IF NOT EXISTS ix_tel ON telemetry(bed, rx);
CREATE TABLE IF NOT EXISTS alarm_episode(id INTEGER PRIMARY KEY, bed INTEGER, kind TEXT, category TEXT, diagnosis TEXT,
  severity TEXT, source TEXT, started REAL, ended REAL, acked_seen_at REAL, ack_by TEXT, ack_at REAL,
  escalated INTEGER DEFAULT 0, note TEXT, stale_ack INTEGER DEFAULT 0, klem_before TEXT, klem_after TEXT);
CREATE TABLE IF NOT EXISTS target_change(id INTEGER PRIMARY KEY, bed INTEGER, old REAL, new REAL, user TEXT, t REAL, result TEXT);
CREATE TABLE IF NOT EXISTS bag_change(id INTEGER PRIMARY KEY, bed INTEGER, t REAL, user TEXT, fluid_before REAL, fluid_after REAL, result TEXT);
CREATE TABLE IF NOT EXISTS device_event(id INTEGER PRIMARY KEY, bed INTEGER, event TEXT, t REAL, detail TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, t REAL, user TEXT, action TEXT, detail TEXT);
"""


def hash_pw(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()


def init():
    with _lock:
        _conn.executescript(SCHEMA)
        for k, v in config.DEFAULT_SETTINGS.items():
            _conn.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (k, json.dumps(v)))
        for uid, pw, name in config.SEED_WARD:
            salt = os.urandom(8).hex()
            _conn.execute("INSERT OR IGNORE INTO users VALUES(?,?,?,?,?,NULL)", (uid, "ward", name, hash_pw(pw, salt), salt))
        for uid, bed, name in config.SEED_BEDSIDE:
            _conn.execute("INSERT OR IGNORE INTO users VALUES(?,?,?,NULL,NULL,?)", (uid, "bedside", name, bed))
        _conn.commit()


def q(sql, args=(), one=False):
    with _lock:
        cur = _conn.execute(sql, args)
        rows = [dict(r) for r in cur.fetchall()]
    return (rows[0] if rows else None) if one else rows


def x(sql, args=()):
    with _lock:
        cur = _conn.execute(sql, args)
        _conn.commit()
        return cur.lastrowid


def get_settings():
    return {r["k"]: json.loads(r["v"]) for r in q("SELECT * FROM settings")}


def set_setting(k, v):
    x("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, json.dumps(v)))


def audit(user, action, detail=""):
    x("INSERT INTO audit(t,user,action,detail) VALUES(?,?,?,?)", (time.time(), user, action, detail))
