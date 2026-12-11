"""InfuSense 2.0 - Dashboard Streamlit (SIC Batch 8 Stage 3, Tim SUNGSAM).

Jalankan dari folder dashboard:  streamlit run app.py

Alur data: ESP32 (sensor -> fitur -> model ML -> AlarmManager) -> MQTT broker.hivemq.com -> dashboard.
Semua keputusan (diagnosis, severity, relay, ack) dibuat di ESP32; dashboard menampilkan, mencatat,
dan mengirim perintah (ack, kantong baru, target ml/jam). Mode simulasi memutar ulang dataset
rekaman asli dengan model yang sama (ml/export/model.h).
"""
from __future__ import annotations

import hashlib
import io
import math
import random
import struct
import wave
import time
from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

import infusense_core as core

st.set_page_config(page_title="InfuSense 2.0", page_icon="💧", layout="wide")

# ---------------- akun (sama dengan dashboard Stage 2) ----------------
_h = lambda s: hashlib.sha256(s.encode()).hexdigest()
WARD = {"ADM-01": {"name": "Perawat Ruangan", "pw": _h("infusense123")}}
BEDSIDE = {"NRS-001": {"name": "Perawat Bed 1", "bed": "BED-01"}}

SEV_STYLE = {  # severity -> (kelas css, teks)
    "NORMAL": ("st-normal", "Normal"), "WASPADA": ("st-waspada", "Waspada"),
    "BAHAYA": ("st-kritis", "Bahaya"), "OFFLINE": ("st-offline", "Offline"),
}
SEV_COLOR = {"NORMAL": "#17957C", "WASPADA": "#F59E0B", "BAHAYA": "#D64545"}

CSS = """
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;600;700;800&display=swap" rel="stylesheet">
<style>
:root{--mint:#E2FBD7;--teal:#17957C;--ocean:#0A5E7D;--aqua:#CDECEF;--warn:#F59E0B;--crit:#D64545;
 --muted:#55707D;--line:#D6E9EE;--warn-bg:#FDEFCF;--crit-bg:#FADCDC;--grey-bg:#E9EEF1;--bg:#F0F7FD}
html,body,[class*="css"],.stApp,button,input,textarea,select{font-family:"Plus Jakarta Sans",system-ui,sans-serif!important}
.stApp{background:var(--bg);color:var(--ocean)}
h1,h2,h3{color:var(--ocean)!important;font-weight:800!important;letter-spacing:-.01em}
[data-testid="stSidebar"]{background:#fff;border-right:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:0;font-weight:800;font-size:22px;color:var(--ocean)}
.brand b{color:var(--teal)}
.eyebrow{font-size:12px;letter-spacing:.18em;text-transform:uppercase;font-weight:700;color:var(--ocean)}
.muted{color:var(--muted);font-size:13px}
.card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:18px 22px;
 box-shadow:0 1px 2px rgba(10,94,125,.06),0 6px 20px rgba(10,94,125,.06)}
.status{border-radius:22px;padding:22px 26px;display:flex;flex-direction:column;gap:6px}
.status .diag{font-size:34px;font-weight:800;line-height:1.05}
.status .why{font-size:14.5px;line-height:1.45}
.st-normal{background:var(--mint);color:#0d6b58}.st-waspada{background:var(--warn-bg);color:#7a4a00}
.st-kritis{background:var(--crit-bg);color:#9b1c1c}.st-offline{background:var(--grey-bg);color:#4f5e66}
.pill{display:inline-flex;align-items:center;gap:7px;border-radius:999px;padding:5px 13px;font-weight:700;font-size:13px}
.chip{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:4px 11px;font-size:12px;
 font-weight:700;background:#fff;border:1px solid var(--line);color:var(--ocean);margin:0 6px 6px 0}
.chip.ok{background:var(--mint);border-color:transparent;color:#0d6b58}
.chip.warn{background:var(--warn-bg);border-color:transparent;color:#7a4a00}
.chip.crit{background:var(--crit-bg);border-color:transparent;color:#9b1c1c}
.chip.sim{background:var(--ocean);color:#fff;border-color:var(--ocean)}
.banner{border-radius:14px;padding:12px 18px;font-weight:600;font-size:14px;margin-bottom:6px}
.banner.crit{background:var(--crit-bg);color:#8c1d1d}.banner.warn{background:var(--warn-bg);color:#6b4100}
.banner.info{background:var(--aqua);color:var(--ocean)}.banner.grey{background:var(--grey-bg);color:#45545c}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block;margin-right:6px;background:#8A9AA3}
.dot.ok{background:var(--teal)}.dot.bad{background:var(--crit)}
.kv{display:flex;justify-content:space-between;border-bottom:1px dashed var(--line);padding:6px 0;font-size:14px}
.kv b{font-variant-numeric:tabular-nums}
[data-testid="stMetric"]{background:#fff;border:1px solid var(--line);border-radius:18px;padding:14px 18px}
[data-testid="stMetricLabel"]{color:var(--muted)}
.stButton>button{border-radius:999px;font-weight:700}
.stButton>button[kind="primary"]{background:var(--teal);border-color:var(--teal)}
[data-testid="stAudio"]{position:absolute!important;width:1px!important;height:1px!important;opacity:0!important;overflow:hidden!important}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


@st.cache_resource
def get_hub() -> core.Hub:
    return core.Hub()


hub = get_hub()


# ---------------- util tampilan ----------------
def fmt_time(t):
    return datetime.fromtimestamp(t).strftime("%H:%M:%S") if t else "-"


def fmt_ago(t):
    if not t:
        return "belum ada data"
    s = int(time.time() - t)
    return f"{s} s lalu" if s < 120 else f"{s // 60} menit lalu"


def num(v, fmt="{:.1f}", none="-"):
    return none if v is None else fmt.format(v)


def chip(text, cls=""):
    return f'<span class="chip {cls}">{text}</span>'


# ---------------- login ----------------
def login_page():
    st.markdown('<div class="brand">💧&nbsp;Infu<b>Sense</b>&nbsp;2.0</div>', unsafe_allow_html=True)
    st.markdown('<p class="eyebrow">Monitoring infus berbasis AI · SIC Batch 8 · Tim SUNGSAM</p>',
                unsafe_allow_html=True)
    c, _ = st.columns([1, 1.4])
    with c:
        st.markdown('<div class="card">', unsafe_allow_html=True)
        role = st.radio("Masuk sebagai", ["Perawat Bed", "Perawat Ruangan"], horizontal=True)
        with st.form("login"):
            if role == "Perawat Bed":
                uid = st.text_input("ID perawat", placeholder="NRS-001")
                code = st.text_input("Kode bed", placeholder="BED-01")
            else:
                uid = st.text_input("ID perawat ruangan", placeholder="ADM-01")
                code = st.text_input("Password", type="password")
            ok = st.form_submit_button("Masuk", type="primary", width="stretch")
        st.markdown("</div>", unsafe_allow_html=True)
        if ok:
            uid = uid.strip().upper()
            if role == "Perawat Bed" and uid in BEDSIDE and code.strip().upper() == BEDSIDE[uid]["bed"]:
                st.session_state.user = {"id": uid, "role": "bedside", "name": BEDSIDE[uid]["name"]}
                st.rerun()
            elif role == "Perawat Ruangan" and uid in WARD and _h(code) == WARD[uid]["pw"]:
                st.session_state.user = {"id": uid, "role": "ward", "name": WARD[uid]["name"]}
                st.rerun()
            else:
                st.error("ID atau kode bed/password tidak cocok.")
        st.caption("Akun demo: NRS-001 + BED-01 (perawat bed) · ADM-01 / infusense123 (perawat ruangan)")


# ---------------- komponen bersama ----------------
def topbar(v):
    mode = v["mode"]
    if mode == "sim":
        link = chip("MODE SIMULASI · replay dataset", "sim")
    else:
        link = (chip('<span class="dot ok"></span>Broker tersambung', "ok") if v["broker_ok"]
                else chip(f'<span class="dot bad"></span>Broker belum tersambung {v["broker_err"]}', "crit"))
    dev = (chip('<span class="dot ok"></span>Alat online', "ok") if v["online"]
           else chip('<span class="dot bad"></span>Alat offline', "crit"))
    st.markdown(f'{link}{dev}{chip("Data terakhir: " + fmt_ago(v["last_rx"]))}', unsafe_allow_html=True)


def status_banner(v):
    p = v["last"]
    if not v["online"]:
        msg = "Tidak ada data dari alat lebih dari 35 s. Alarm di alat tetap berjalan; cek Wi-Fi/daya alat."
        if p:
            msg += f" Status terakhir: {core.diag_info(p['diagnosis'])[1]}."
        st.markdown(f'<div class="banner grey">{msg}</div>', unsafe_allow_html=True)
        return
    sev = p["severity"]
    if sev == "NORMAL":
        return
    label = core.diag_info(p["diagnosis"])[1]
    if p.get("acked"):
        st.markdown(f'<div class="banner info">Alarm {label} sudah di-ack; buzzer dibungkam maks. 120 s.</div>',
                    unsafe_allow_html=True)
    else:
        cls = "crit" if sev == "BAHAYA" else "warn"
        st.markdown(f'<div class="banner {cls}">⚠ {sev}: {label} sejak {p.get("alarm_umur_s", 0)} s lalu. '
                    f'Segera periksa pasien bed {core.BED_ID}.</div>', unsafe_allow_html=True)


def status_card(v):
    p = v["last"]
    if p is None:
        st.markdown('<div class="status st-offline"><div class="eyebrow">Bed 1</div>'
                    '<div class="diag">Menunggu data</div><div class="why">Belum ada pesan dari alat. '
                    'Pastikan ESP32 menyala dan tersambung Wi-Fi, atau aktifkan mode simulasi.</div></div>',
                    unsafe_allow_html=True)
        return
    sev = p["severity"] if v["online"] else "OFFLINE"
    cls, sev_txt = SEV_STYLE[sev]
    _, label, why = core.diag_info(p["diagnosis"])
    extra = ""
    if v["mode"] == "sim":
        cocok = "✓ cocok" if p.get("prediksi_model") == p.get("label_asli") else "✗ beda"
        extra = (f'<div class="why"><b>Simulasi</b> · sesi {p.get("sesi")} · label rekaman: '
                 f'{p.get("label_asli")} · prediksi model: {p.get("prediksi_model")} ({cocok})</div>')
    st.markdown(
        f'<div class="status {cls}"><div class="eyebrow">Bed {core.BED_ID} · '
        f'{"prediksi model (simulasi)" if v["mode"] == "sim" else "hasil model di ESP32"}</div>'
        f'<div class="diag">{label}</div><div><span class="pill {cls}" style="border:1px solid currentColor">'
        f'{sev_txt}</span></div><div class="why">{why}</div>{extra}</div>', unsafe_allow_html=True)


def command_buttons(v, key):
    role = st.session_state.user["role"]
    p = v["last"] or {}
    c1, c2 = st.columns(2)
    can_ack = bool(p) and p.get("severity") != "NORMAL" and not p.get("acked")
    if c1.button("🔕 Ack alarm", key=f"ack{key}", disabled=not can_ack, width="stretch", type="primary",
                 help="Membungkam buzzer & relay di alat. Alarm aktif lagi setelah 120 s bila masalah masih ada."):
        ok, msg = hub.publish_cmd({"ack": True})
        (st.toast if ok else st.error)(msg)
    if c2.button("🧴 Kantong baru", key=f"bag{key}", disabled=role != "bedside", width="stretch",
                 help="Hanya perawat bed. Alat masuk mode 'Menyiapkan' 30 s."):
        ok, msg = hub.publish_cmd({"kantong_baru": True})
        (st.toast if ok else st.error)(msg)


def history_df(v):
    if not v["history"]:
        return pd.DataFrame()
    df = pd.DataFrame(v["history"])
    df["jam"] = pd.to_datetime(df["waktu"], unit="s", utc=True).dt.tz_convert("Asia/Jakarta").dt.tz_localize(None)
    df["label"] = df["diagnosis"].map(lambda d: core.diag_info(d)[1])
    return df


# ---------------- notifikasi pos perawat ----------------
def beep_wav(n: int, freq: int = 2200, on_s: float = 0.18, off_s: float = 0.12) -> bytes:
    """WAV pendek berisi n bunyi bip. Sedikit jeda acak di akhir supaya elemen audio selalu dibuat ulang."""
    rate = 16000
    frames = bytearray()
    for _ in range(n):
        for i in range(int(rate * on_s)):
            frames += struct.pack("<h", int(9000 * math.sin(2 * math.pi * freq * i / rate)))
        frames += b"\x00\x00" * int(rate * off_s)
    frames += b"\x00\x00" * random.randint(1, 400)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


SOUND_EVERY_S = {"BAHAYA": 4, "WASPADA": 12}   # BAHAYA berulang lebih rapat
SOUND_BEEPS = {"BAHAYA": 3, "WASPADA": 1}


@st.fragment(run_every=2)
def nurse_alert():
    """Notifikasi pos perawat: toast saat kondisi berubah + bunyi di browser selama alarm belum di-ack.
    Hanya menampilkan keputusan alat (diagnosis/severity dari MQTT); dashboard tidak membuat alarm sendiri."""
    ss = st.session_state
    v = hub.view()
    p = v["last"]
    ruang = v["setup"].get("ruang", "Ruang")
    now = time.time()
    if p is None:
        return
    if not v["online"]:
        if ss.get("nurse_key") != "OFFLINE":
            st.toast(f"📡 {ruang} · Bed {core.BED_ID}: alat offline, data tidak masuk lebih dari "
                     f"{core.OFFLINE_AFTER_S} s. Alarm di alat tetap berjalan.", icon="⚠️")
            ss.nurse_key = "OFFLINE"
        return
    sev = p.get("severity")
    if sev == "NORMAL":
        if ss.get("nurse_key") not in (None, "NORMAL"):
            st.toast(f"✅ {ruang} · Bed {core.BED_ID}: kondisi kembali normal.")
        ss.nurse_key = "NORMAL"
        return
    label = core.diag_info(p["diagnosis"])[1]
    key = f'{p["diagnosis"]}|{sev}'
    if ss.get("nurse_key") != key:
        sejak = datetime.fromtimestamp(now - (p.get("alarm_umur_s") or 0)).strftime("%H:%M:%S")
        st.toast(f"🔔 {ruang} · Bed {core.BED_ID}: {label} ({sev}) sejak {sejak}. Segera periksa pasien.",
                 icon="🚨" if sev == "BAHAYA" else "⚠️")
        ss.nurse_key = key
        ss.nurse_last_beep = 0
    if p.get("acked") or not ss.get("sound_on"):
        return
    if now - ss.get("nurse_last_beep", 0) >= SOUND_EVERY_S.get(sev, 12):
        ss.nurse_last_beep = now
        st.audio(beep_wav(SOUND_BEEPS.get(sev, 1)), format="audio/wav", autoplay=True)


# ---------------- halaman ----------------
@st.fragment(run_every=2)
def page_status():
    v = hub.view()
    topbar(v)
    status_banner(v)
    left, right = st.columns([1.15, 1])
    with left:
        status_card(v)
        st.write("")
        command_buttons(v, "s")
    p = v["last"] or {}
    with right:
        a, b = st.columns(2)
        a.metric("Sisa cairan (ml)", num(p.get("sisa_ml"), "{:.0f}"))
        b.metric("Perkiraan habis (menit)", num(p.get("t_habis_menit"), "{:.0f}", "-"))
        a.metric("Laju dari tetesan (ml/jam)", num(p.get("laju_ml_jam"), "{:.0f}"))
        b.metric("Target (ml/jam)", num(p.get("target_ml_jam"), "{:.0f}"))
        a.metric("Total cairan masuk (ml)", num(p.get("fluid_total_ml"), "{:.1f}"))
        b.metric("Umur alarm (s)", p.get("alarm_umur_s", 0) if p else "-")
    st.markdown("#### Kondisi alat")
    chips = [
        chip("Sensor tetes OK", "ok") if p.get("ir_ok") else chip("Sensor tetes bermasalah", "crit"),
        chip("Load cell OK", "ok") if p.get("hx711_ok") else chip("Load cell bermasalah", "crit"),
        chip("Relay panggil perawat: AKTIF", "crit") if p.get("relay") else chip("Relay: diam"),
        chip("Alarm di-ack", "warn") if p.get("acked") else chip("Belum di-ack"),
        chip(f"Mode alat: {p.get('mode', '-')}"),
    ]
    st.markdown("".join(chips) if p else '<span class="muted">-</span>', unsafe_allow_html=True)
    st.markdown("#### Fitur yang dibaca model (jendela 10 s terakhir)")
    fit = p.get("fitur") or {}
    rows = [{"Fitur": core.FEATURE_LABEL[k][0], "Nama variabel": k,
             "Nilai": None if fit.get(k) is None else round(float(fit[k]), 3), "Satuan": core.FEATURE_LABEL[k][1]}
            for k in core.FEATURES]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Model: Logistic Regression di ESP32 (7 fitur, berat di-clip 200 g). Dashboard tidak mengubah "
               "hasil prediksi; diagnosis & severity diambil apa adanya dari pesan MQTT alat.")


@st.fragment(run_every=3)
def page_grafik():
    v = hub.view()
    topbar(v)
    df = history_df(v)
    if df.empty:
        st.info("Belum ada data historis.")
        return
    n = st.select_slider("Rentang", options=[30, 60, 180, 360, 1000], value=180,
                         format_func=lambda x: f"{x} jendela terakhir (~{x * 10 // 60} menit)")
    df = df.tail(n)
    base = alt.Chart(df).encode(x=alt.X("jam:T", title="Waktu"))
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("##### Sisa cairan (ml)")
        st.altair_chart(base.mark_line(color="#0A5E7D", strokeWidth=2.5).encode(
            y=alt.Y("sisa_ml:Q", title="ml", scale=alt.Scale(zero=False), axis=alt.Axis(format=".0f")),
            tooltip=["jam:T", "sisa_ml:Q"]), width="stretch")
    with c2:
        st.markdown("##### Laju vs target (ml/jam)")
        long = df.melt(id_vars=["jam"], value_vars=["laju_ml_jam", "target_ml_jam"], var_name="seri", value_name="ml_jam")
        long["seri"] = long["seri"].map({"laju_ml_jam": "Laju (tetesan)", "target_ml_jam": "Target"})
        st.altair_chart(alt.Chart(long).mark_line(strokeWidth=2.2).encode(
            x=alt.X("jam:T", title="Waktu"), y=alt.Y("ml_jam:Q", title="ml/jam"),
            color=alt.Color("seri:N", scale=alt.Scale(range=["#17957C", "#8A9AA3"]), title=None),
            strokeDash=alt.StrokeDash("seri:N", legend=None), tooltip=["jam:T", "seri:N", "ml_jam:Q"]),
            width="stretch")
    c3, c4 = st.columns(2)
    with c3:
        st.markdown("##### Jumlah tetes per jendela 10 s")
        st.altair_chart(base.mark_bar(color="#17957C").encode(
            y=alt.Y("drip_count:Q", title="tetes"), tooltip=["jam:T", "drip_count:Q"]), width="stretch")
    with c4:
        st.markdown("##### Timeline diagnosis model")
        st.altair_chart(alt.Chart(df).mark_tick(thickness=6, size=34).encode(
            x=alt.X("jam:T", title="Waktu"), y=alt.Y("label:N", title=None, sort=[
                core.DIAG[d][1] for d in core.DIAG]),
            color=alt.Color("severity:N", scale=alt.Scale(domain=list(SEV_COLOR), range=list(SEV_COLOR.values())),
                            title="Severity"),
            tooltip=["jam:T", "label:N", "severity:N"]), width="stretch")
    if v["mode"] == "sim" and df["label_asli"].notna().any():
        cocok = (df["prediksi_model"] == df["label_asli"]).mean()
        st.caption(f"Simulasi: prediksi model cocok dengan label rekaman pada {cocok:.0%} jendela yang ditampilkan.")
    st.download_button("⬇ Unduh data historis (CSV)", df.drop(columns=["jam"]).to_csv(index=False),
                       file_name=f"infusense_{v['mode']}_{datetime.now():%Y%m%d_%H%M}.csv", mime="text/csv")


@st.fragment(run_every=3)
def page_alarm():
    v = hub.view()
    topbar(v)
    st.markdown("##### Episode alarm")
    eps = v["episodes"]
    if eps:
        rows = []
        for e in reversed(eps):
            end = e.end or time.time()
            rows.append({
                "Mulai": fmt_time(e.start), "Selesai": fmt_time(e.end) if e.end else "masih aktif",
                "Durasi (s)": int(end - e.start), "Diagnosis": " → ".join(core.diag_info(d)[1] for d in e.diagnoses),
                "Severity tertinggi": e.severity,
                "Ack": fmt_time(e.acked_at) if e.acked_at else "-",
                "Eskalasi": fmt_time(e.escalated_at) if e.escalated_at else "-",
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        a, b, c = st.columns(3)
        a.metric("Total episode", len(eps))
        b.metric("Episode BAHAYA", sum(e.severity == "BAHAYA" for e in eps))
        c.metric("Tereskalasi", sum(e.escalated_at is not None for e in eps))
    else:
        st.info("Belum ada episode alarm.")
    st.markdown("##### Log kejadian")
    if v["events"]:
        ev = pd.DataFrame(v["events"])
        ev["waktu"] = ev["waktu"].map(fmt_time)
        st.dataframe(ev.rename(columns={"waktu": "Waktu", "jenis": "Jenis", "keterangan": "Keterangan"}),
                     hide_index=True, width="stretch")
    else:
        st.caption("Belum ada kejadian.")
    if v["rejected"]:
        st.caption(f"{v['rejected']} pesan ditolak karena format tidak valid.")


def page_setup():
    v = hub.view()
    p = v["last"] or {}
    role = st.session_state.user["role"]
    st.markdown("##### Data infus bed 1")
    s = v["setup"]
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(
            f'<div class="card"><div class="kv"><span>ID pasien</span><b>{s["pasien"]}</b></div>'
            f'<div class="kv"><span>Cairan</span><b>{s["cairan"]}</b></div>'
            f'<div class="kv"><span>Kapasitas botol</span><b>{s["kapasitas_ml"]} ml</b></div>'
            f'<div class="kv"><span>Set infus</span><b>20 tetes/ml (makro)</b></div>'
            f'<div class="kv"><span>Target di alat</span><b>{num(p.get("target_ml_jam"), "{:.0f} ml/jam")}</b></div>'
            f'</div>', unsafe_allow_html=True)
    with c2:
        st.markdown("**Ubah target laju**")
        if role != "bedside":
            st.caption("Hanya perawat bed yang dapat mengubah target (sama dengan Stage 2).")
        tgt = st.number_input("Target (ml/jam)", core.TARGET_MIN, core.TARGET_MAX,
                              int(p.get("target_ml_jam") or s["target_ml_jam"]), step=5, disabled=role != "bedside")
        tpm = tgt * 20 / 60
        st.caption(f"Setara ±{tpm:.0f} tetes/menit untuk set 20 tetes/ml (tpm = ml/jam ÷ 3).")
        if st.button("Kirim target ke alat", type="primary", disabled=role != "bedside"):
            hub.setup["target_ml_jam"] = tgt
            ok, msg = hub.publish_cmd({"target_ml_jam": tgt})
            (st.success if ok else st.error)(msg)
        st.write("")
        command_buttons(v, "setup")
    st.markdown("**Nama ruang** (dipakai di notifikasi pos perawat)")
    r = st.text_input("Nama ruang", s.get("ruang", ""), label_visibility="collapsed")
    if r.strip() and r.strip() != s.get("ruang"):
        hub.setup["ruang"] = r.strip()
        st.toast(f"Nama ruang: {r.strip()}")
    st.caption("Target hanya dipakai untuk tampilan dan perbandingan laju; model tidak memakai target sebagai input.")


def page_settings():
    role = st.session_state.user["role"]
    v = hub.view()
    st.markdown("##### Sumber data")
    if role != "ward":
        st.info("Pengaturan hanya untuk perawat ruangan.")
        return
    mode = st.radio("Mode", ["Live (MQTT dari alat)", "Simulasi (replay dataset rekaman)"],
                    index=0 if v["mode"] == "live" else 1, horizontal=True)
    new = "live" if mode.startswith("Live") else "sim"
    if new != v["mode"]:
        hub.set_mode(new)
        st.rerun()
    if new == "live":
        st.markdown(
            f'<div class="card"><div class="kv"><span>Broker</span><b>{core.BROKER}:{core.PORT}</b></div>'
            f'<div class="kv"><span>Topik data</span><b>{core.T_DATA}</b></div>'
            f'<div class="kv"><span>Topik status</span><b>{core.T_STATUS}</b></div>'
            f'<div class="kv"><span>Topik eskalasi</span><b>{core.T_ESK}</b></div>'
            f'<div class="kv"><span>Topik perintah</span><b>{core.T_CMD}</b></div>'
            f'<div class="kv"><span>Status broker</span><b>{"tersambung" if v["broker_ok"] else "belum tersambung " + v["broker_err"]}</b></div>'
            f'<div class="kv"><span>Batas offline</span><b>{core.OFFLINE_AFTER_S} s tanpa data</b></div></div>',
            unsafe_allow_html=True)
        st.caption(f"Log telemetri: {core.LOG_DIR}\\telemetry_live_YYYYMMDD.csv")
    else:
        si = v["sim"]
        if not si["ready"]:
            st.error("Dataset atau model belum ada (data/dataset_clean.csv, ml/export/model.h).")
            return
        opts = ["SEMUA"] + [s for s, _ in si["sessions"]]
        lab = dict(si["sessions"])
        sess = st.selectbox("Sesi rekaman", opts, index=opts.index(si["session"]),
                            format_func=lambda s: "Semua sesi berurutan" if s == "SEMUA" else f"{s} ({lab[s]})")
        speed = st.select_slider("Kecepatan replay", options=[0.5, 1.0, 2.0, 5.0, 10.0],
                                 value=si["interval_s"] if si["interval_s"] in (0.5, 1.0, 2.0, 5.0, 10.0) else 2.0,
                                 format_func=lambda x: f"1 jendela tiap {x:g} s ({10 / x:g}x)")
        hub.sim.configure(session=sess, interval_s=speed)
        c1, c2, c3 = st.columns(3)
        if c1.button("▶ Jalankan", width="stretch", type="primary"):
            hub.sim.start()
        if c2.button("⏸ Jeda", width="stretch"):
            hub.sim.pause()
        if c3.button("⟲ Ulang dari awal", width="stretch"):
            hub.sim.restart()
        si = hub.sim.info()
        st.progress(si["idx"] / max(si["total"], 1), text=f"Jendela {si['idx']} / {si['total']} · "
                                                         f"{'berjalan' if si['running'] else 'dijeda'}")
        st.caption("Simulasi memakai fitur dari rekaman sensor asli; diagnosis dihitung ulang dengan bobot model "
                   "yang sama dengan firmware (ml/export/model.h). Eskalasi & relay mengikuti aturan AlarmManager "
                   "secara sederhana, hanya untuk tampilan.")


@st.fragment(run_every=1)
def console_live():
    lines, raw = hub.console_view()
    if raw:
        r = raw[-1]
        lonjakan = r["adc_max"] - r["base"]
        c = st.columns(5)
        c[0].metric("Baseline ADC", f"{r['base']:.0f}",
                    help="Ideal 300–450. Mendekati 0: PT jenuh/IR terlalu dekat. Mendekati 4095: IR tidak diterima.")
        c[1].metric("Lonjakan maks (1 s)", f"+{lonjakan:.0f}", help=f"Tetes terhitung bila > +{r['thr']}.")
        c[2].metric("Tetes/s", r["tetes_s"])
        c[3].metric("Berat", f"{r['berat_g']:.1f} g")
        c[4].metric("HX711", "ok" if r["hx_ok"] else "TIDAK MERESPONS")
        if r["base"] < 100 or r["base"] > 3900:
            st.warning("Baseline di luar rentang wajar: posisi IR perlu dicek (jenuh atau tidak menerima cahaya).")
        df = pd.DataFrame(raw)
        df["t"] = pd.to_datetime(df["waktu"], unit="s")
        df["ambang"] = df["base"] + df["thr"]
        long = df.melt("t", ["adc_max", "base", "ambang"], var_name="seri", value_name="ADC")
        st.altair_chart(alt.Chart(long).mark_line().encode(
            x=alt.X("t:T", title=None), y=alt.Y("ADC:Q"),
            color=alt.Color("seri:N", scale=alt.Scale(domain=["adc_max", "base", "ambang"],
                                                     range=["#0E7C86", "#0B3B60", "#E0A100"]))
        ).properties(height=220), use_container_width=True)
    else:
        st.caption("Belum ada data RAW. Tekan \"RAW on/off\" (ESP32 harus online).")
    st.code("\n".join(f"{datetime.fromtimestamp(t).strftime('%H:%M:%S')}  {s}" for t, s in lines[-40:]) or "(kosong)",
            language=None)


def page_console():
    st.caption("Konsol jarak jauh: perintah dikirim lewat MQTT dan dijalankan ESP32 persis seperti mengetik di "
               "Serial Monitor. Berguna saat alat tidak tersambung USB (mis. ditenagai powerbank).")
    if hub.mode != "live":
        st.info("Konsol hanya untuk mode Live (alat asli).")
        return
    c = st.columns(5)
    for col, (label, cmd) in zip(c, [("RAW on/off", "r"), ("Status", "s"), ("Bantuan", "h"),
                                     ("Kembali ke model", "m"), ("Ack", "k")]):
        if col.button(label, width="stretch", key=f"cli_{cmd}"):
            ok, msg = hub.send_cli(cmd)
            (st.toast if ok else st.error)(msg)
    with st.form("cli_form", clear_on_submit=True):
        cc = st.columns([4, 1])
        line = cc[0].text_input("Perintah", placeholder="mis. r, s, 0-4, m, t, c550",
                                label_visibility="collapsed")
        if cc[1].form_submit_button("Kirim", width="stretch"):
            ok, msg = hub.send_cli(line)
            (st.toast if ok else st.error)(msg)
    st.caption("Hati-hati: t (tare) dan c<gram> (kalibrasi) mengubah kalibrasi load cell yang tersimpan di alat.")
    console_live()


# ---------------- main ----------------
if "user" not in st.session_state:
    login_page()
    st.stop()

user = st.session_state.user
PAGES = {"Status bed": page_status, "Grafik historis": page_grafik, "Setup & target": page_setup}
if user["role"] == "ward":
    PAGES = {"Status bed": page_status, "Grafik historis": page_grafik, "Alarm & riwayat": page_alarm,
             "Setup & target": page_setup, "Konsol alat": page_console, "Pengaturan & mode": page_settings}

with st.sidebar:
    st.markdown('<div class="brand">💧&nbsp;Infu<b>Sense</b>&nbsp;2.0</div>', unsafe_allow_html=True)
    st.markdown(f'<span class="chip {"ok" if user["role"] == "bedside" else ""}">'
                f'{"Perawat Bed" if user["role"] == "bedside" else "Perawat Ruangan"} · {user["id"]}</span>',
                unsafe_allow_html=True)
    page = st.radio("Menu", list(PAGES), label_visibility="collapsed")
    st.divider()
    st.caption(f"Bed {core.BED_ID} · alat InfuSense 2.0 (ESP32 + sensor tetes IR + load cell)")
    st.caption("Mode: " + ("SIMULASI" if hub.mode == "sim" else "LIVE"))
    snd = st.toggle("🔊 Suara alarm pos perawat", value=st.session_state.get("sound_on", False),
                    help="Browser hanya mengizinkan suara setelah diaktifkan oleh pengguna. "
                         "BAHAYA: 3 bip tiap 4 s, WASPADA: 1 bip tiap 12 s, berhenti saat di-ack.")
    if snd and not st.session_state.get("sound_on"):
        st.audio(beep_wav(1), format="audio/wav", autoplay=True)   # bunyi uji = izin autoplay
    st.session_state.sound_on = snd
    if st.button("Keluar", width="stretch"):
        del st.session_state["user"]
        st.rerun()

nurse_alert()
st.markdown(f"## {page}")
PAGES[page]()
