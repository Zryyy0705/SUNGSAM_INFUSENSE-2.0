/* InfuSense Dashboard — SPA (vanilla JS). Data real-time via WebSocket /ws. */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const LOGO = `<svg viewBox="0 0 64 80"><path d="M32 2C32 2 4 38 4 52a28 28 0 0 0 56 0C60 38 32 2 32 2z" fill="#17957C"/><path d="M12 54h12l5-10 7 18 5-8h11" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const BRAND = `<div class="brand">${LOGO}<span>Infu<b>Sense</b></span></div>`;
const DISC = "Prototipe edukasi (SIC Batch 8 Stage 3), bukan perangkat medis tervalidasi. Diagnosis berasal dari model ML di ESP32; data pasien adalah data contoh.";
const FEAT_L = {drip_interval_mean: ["Rata-rata jeda tetes", "s"], drip_interval_cv: ["Variasi jeda tetes (CV)", ""], drip_count: ["Jumlah tetes / 10 s", ""], flow_drip: ["Aliran dari tetes", "mL/menit"], weight_slope: ["Perubahan berat", "g/menit"], flow_ratio: ["Rasio tetes : berat", ""], weight_remaining: ["Berat tersisa", "g"]};

let ME = null, SNAP = null, WS = null, META = null, page = null;

/* ---------------- util ---------------- */
async function api(url, opt = {}) {
  const r = await fetch(url, {headers: {"Content-Type": "application/json"}, credentials: "same-origin", ...opt,
    body: opt.body ? JSON.stringify(opt.body) : undefined});
  let j = {}; try { j = await r.json(); } catch {}
  if (r.status === 401 && ME) { ME = null; closeWS(); location.hash = "#/login"; }
  if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
  return j;
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(t._h); t._h = setTimeout(() => t.hidden = true, 3200); }
function confirmBox(title, body, okLabel, cls = "") {
  return new Promise(res => {
    const m = $("#modal");
    m.innerHTML = `<div class="box"><h3>${esc(title)}</h3><div class="muted">${body}</div>
      <div class="acts"><button class="btn ghost" data-a="0">Batal</button><button class="btn ${cls}" data-a="1">${esc(okLabel)}</button></div></div>`;
    m.hidden = false;
    m.onclick = e => { const a = e.target.dataset.a; if (a !== undefined) { m.hidden = true; res(a === "1"); } };
  });
}
const hhmmss = t => t ? new Date(t * 1000).toLocaleTimeString("id-ID", {hour12: false}) : "—";
const dt = t => t ? new Date(t * 1000).toLocaleString("id-ID", {hour12: false, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit"}) : "—";
const ago = s => s == null ? "" : s < 60 ? `${Math.round(s)} dtk lalu` : `${Math.round(s / 60)} mnt lalu`;
const dur = s => s == null ? "—" : s < 60 ? `${Math.round(s)} dtk` : s < 3600 ? `${Math.floor(s / 60)} mnt ${Math.round(s % 60)} dtk` : `${(s / 3600).toFixed(1)} jam`;
const num = (v, d = 0) => (typeof v === "number" && isFinite(v)) ? v.toLocaleString("id-ID", {maximumFractionDigits: d, minimumFractionDigits: d}) : null;
const DIAG_L = k => META?.diag?.[k]?.label || k;
const pill = st => `<span class="pill st-${st.key}">${{normal:"●",waspada:"▲",kritis:"⬣",offline:"○",invalid:"⧄",unknown:"?"}[st.key]} ${esc(st.label)}</span>`;
const PRI = {kritis: 0, waspada: 1, offline: 2, invalid: 2, unknown: 2, normal: 3};

/* ---------------- websocket ---------------- */
function openWS() {
  closeWS();
  WS = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  WS.onmessage = e => { SNAP = JSON.parse(e.data); nurseAlert(SNAP); if (page?.update) page.update(SNAP); };
  WS.onclose = ev => { if (ME && ev.code !== 4401) setTimeout(openWS, 1500); };
}
function closeWS() { if (WS) { WS.onclose = null; WS.close(); WS = null; } }

/* ---------------- notifikasi pos perawat + suara (meneruskan keputusan alat, tidak membuat alarm) ---------------- */
const SND = {on: false, ctx: null, last: 0};
try { SND.on = localStorage.getItem("infusense_sound") === "1"; } catch {}
const SOUND_EVERY = {BAHAYA: 4, WASPADA: 12}, SOUND_BEEPS = {BAHAYA: 3, WASPADA: 1};
let NKEY = null;
function audioCtx() {
  if (!SND.ctx) { const C = window.AudioContext || window.webkitAudioContext; if (!C) return null; try { SND.ctx = new C(); } catch { return null; } }
  if (SND.ctx.state === "suspended") SND.ctx.resume().then(sndLabel).catch(() => {});
  return SND.ctx;
}
function beep(n) {
  const ctx = audioCtx(); if (!ctx || ctx.state !== "running") return false;
  const t0 = ctx.currentTime + 0.02;
  for (let i = 0; i < n; i++) {
    const o = ctx.createOscillator(), g = ctx.createGain(), t = t0 + i * 0.3;
    o.type = "square"; o.frequency.value = 2200;
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.12, t + 0.01);
    g.gain.setValueAtTime(0.12, t + 0.17); g.gain.linearRampToValueAtTime(0, t + 0.19);
    o.connect(g).connect(ctx.destination); o.start(t); o.stop(t + 0.2);
  }
  return true;
}
// Browser hanya mengizinkan suara setelah interaksi pengguna: klik di mana saja mengaktifkan ulang setelah reload.
document.addEventListener("click", () => { if (SND.on) audioCtx(); }, true);
function notify(msg, cls = "", sticky = false) {
  const box = $("#notifs"); if (!box) return;
  const el = document.createElement("div");
  el.className = `notif ${cls}`;
  el.innerHTML = `${esc(msg)}<span class="t">${hhmmss(Date.now() / 1000)}</span><button class="x" aria-label="Tutup">×</button>`;
  el.querySelector(".x").onclick = () => el.remove();
  box.prepend(el);
  while (box.children.length > 4) box.lastChild.remove();
  setTimeout(() => el.remove(), sticky ? 30000 : 10000);
}
function nurseAlert(s) {
  if (!ME || !s) return;
  const v = s.beds?.[0]; if (!v || !v.last_rx) return;
  const ruang = s.settings?.ruang || "Ruang", d = v.data || {};
  if (v.device === "offline") {
    if (NKEY !== "OFFLINE") {
      notify(`📡 ${ruang} · Bed ${v.bed}: alat offline, data tidak masuk lebih dari ${s.settings?.timeout_telemetri_s ?? 35} s. Alarm di alat tetap berjalan.`, "grey");
      NKEY = "OFFLINE";
    }
    return;
  }
  const sev = d.severity; if (!sev) return;
  if (sev === "NORMAL") {
    if (NKEY && NKEY !== "NORMAL") notify(`✅ ${ruang} · Bed ${v.bed}: kondisi kembali normal.`, "");
    NKEY = "NORMAL"; return;
  }
  const key = `${d.diagnosis}|${sev}`;
  if (NKEY !== key) {
    const sejak = hhmmss(s.now - (d.alarm_umur_s || 0));
    notify(`🔔 ${ruang} · Bed ${v.bed}: ${DIAG_L(d.diagnosis)} (${sev}) sejak ${sejak}. Segera periksa pasien.`, sev === "BAHAYA" ? "crit" : "warn", true);
    NKEY = key; SND.last = 0;
  }
}
setInterval(() => {
  if (!ME || !SND.on) return;
  const v = SNAP?.beds?.[0], d = v?.data;
  if (!v || v.device !== "online" || !d || !SOUND_EVERY[d.severity] || d.acked) return;
  const now = Date.now() / 1000;
  if (now - SND.last >= SOUND_EVERY[d.severity] && beep(SOUND_BEEPS[d.severity])) SND.last = now;
}, 1000);

/* ---------------- layout ---------------- */
const NAV = {
  bedside: [["#/bed", "01", "Detail Bed"], ["#/setup", "02", "Setup & Target Infus"]],
  ward: [["#/ward", "03", "Dashboard Bangsal"], ["#/monitor", "04", "Monitoring Pasien"], ["#/alarms", "05", "Alarm & Riwayat"],
         ["#/analytics", "06", "Analitik"], ["#/devices", "07", "Perangkat"], ["#/console", "08", "Konsol Alat"], ["#/settings", "09", "Pengaturan"]],
};
function shell(active, inner) {
  const mode = ME.role === "bedside" ? "bedside" : "ward";
  return `<div class="shell mode-${mode}">
    <aside class="side">${BRAND}
      <span class="mode-tag">${mode === "bedside" ? `Mode Bedside · Bed ${ME.bed}` : "Mode Ruang Perawat"}</span>
      <nav>${NAV[mode].map(([h, n, l]) => `<a href="${h}" class="${active === h ? "on" : ""}">${l}</a>`).join("")}</nav>
      <div class="foot">${DISC}</div>
    </aside>
    <main class="main">
      <div class="topbar">
        <div><span class="eyebrow" id="ruangLbl">${mode === "bedside" ? "Perawat Bed" : esc(SNAP?.settings?.ruang || "Ruang") + " · 1 alat InfuSense 2.0"}</span></div>
        <div class="right"><button class="snd" id="sndBtn" title="Bunyi peringatan di browser saat alat alarm (BAHAYA 3 bip tiap 4 s, WASPADA 1 bip tiap 12 s, berhenti saat di-ack)"></button><span id="broker" class="small"></span>
          <span class="small"><b>${esc(ME.name)}</b> · ${esc(ME.user)}</span>
          <button class="btn ghost sm" id="logout">Logout</button></div>
      </div>
      <div id="gbanner"></div>
      ${inner}
      <footer class="disc">InfuSense · Sense every drop. — ${DISC}</footer>
    </main></div>`;
}
function bindShell() {
  $("#logout").onclick = async () => { await api("/api/logout", {method: "POST"}).catch(() => {}); ME = null; NKEY = null; closeWS(); location.hash = "#/"; };
  $("#sndBtn").onclick = () => {
    SND.on = !SND.on;
    try { localStorage.setItem("infusense_sound", SND.on ? "1" : "0"); } catch {}
    if (SND.on) { audioCtx(); setTimeout(() => beep(1), 60); toast("Suara alarm pos perawat aktif."); }
    sndLabel();
  };
  sndLabel();
}
function sndLabel() {
  const b = $("#sndBtn"); if (!b) return;
  const blocked = SND.on && SND.ctx && SND.ctx.state !== "running";
  b.classList.toggle("on", SND.on);
  b.textContent = SND.on ? (blocked ? "🔊 Suara: klik untuk izinkan" : "🔊 Suara alarm: aktif") : "🔇 Suara alarm: mati";
}
function updShell(s) {
  const b = $("#broker"); if (!b) return;
  const rl = $("#ruangLbl"); if (rl && ME?.role === "ward") rl.textContent = `${s.settings?.ruang || "Ruang"} · 1 alat InfuSense 2.0`;
  sndLabel();
  const last = Math.max(0, ...s.beds.map(x => x.last_rx || 0));
  const sim = s.beds.some(x => x.sim);
  b.innerHTML = sim ? `<span class="chip sim">MODE SIMULASI · replay dataset</span> · Update ${hhmmss(last || null)}`
    : `<span class="dot ${s.broker.connected ? "ok" : "bad"}"></span><b>Broker ${s.broker.connected ? "terhubung" : "terputus"}</b> · Update ${hhmmss(last || null)}`;
  $("#gbanner").innerHTML = sim || s.broker.connected ? "" : `<div class="banner crit">⚠ Broker terputus — semua data di bawah adalah data terakhir yang diterima. Mencoba menyambung ulang…</div>`;
}

/* ---------------- bed rendering ---------------- */
function bedFacts(v) {
  const d = v.data || {}, st = v.status, inv = v.invalid || {};
  const sensorBad = d.diagnosis === "SENSOR_BERMASALAH" || d.diagnosis === "SENSOR_BERAT_BERMASALAH";
  const stale = st.key === "offline";
  const unrel = f => sensorBad || inv[f];
  const blocked = false;   // Stage 3: tidak ada klem/servo
  const sisa = unrel("sisa_ml") ? null : d.sisa_ml;
  const pct = sisa != null && v.kapasitas ? Math.max(0, Math.min(100, sisa / v.kapasitas * 100)) : null;
  const dev = (typeof d.laju_ml_jam === "number" && d.target_ml_jam) ? Math.abs(d.laju_ml_jam - d.target_ml_jam) / d.target_ml_jam * 100 : null;
  return {d, st, inv, sensorBad, stale, unrel, blocked, sisa, pct, dev};
}
function vitalsHTML(v) {
  const f = bedFacts(v), d = f.d;
  const chips = [];
  if (d.mode === "SIM") chips.push(`<span class="chip sim">Simulasi</span>`);
  chips.push(`<span class="chip ${v.device === "online" ? "ok" : ""}">Perangkat ${v.device}</span>`);
  if (d.relay && !f.stale) chips.push(`<span class="chip crit">Relay panggil perawat aktif</span>`);
  if (d.severity && d.severity !== "NORMAL" && !f.stale) chips.push(d.acked ? `<span class="chip">Di-ack</span>` : `<span class="chip crit">Belum di-ack</span>`);
  if (f.sensorBad && !f.stale) chips.push(`<span class="chip crit">${d.ir_ok === false ? "Sensor tetes" : "Load cell"} bermasalah</span>`);
  if (v.episode?.escalated) chips.push(`<span class="chip crit">Eskalasi terkirim</span>`);
  const unrelTxt = `<span class="muted">Tidak andal</span>`;
  const sisaBig = f.unrel("sisa_ml") ? `<div class="big">${unrelTxt}</div>${num(d.sisa_ml) != null ? `<div class="sub unreliable">${num(d.sisa_ml)} mL</div>` : ""}`
    : `<div class="big">${num(d.sisa_ml) ?? "—"}<small> mL</small></div><div class="sub">${f.pct != null ? num(f.pct) + "% dari " + num(v.kapasitas) + " mL" : ""}</div>
       <div class="bar"><i style="width:${f.pct ?? 0}%;background:${f.pct != null && f.pct <= 10 ? "var(--crit)" : f.pct != null && f.pct <= 20 ? "var(--warn)" : "var(--teal)"}"></i></div>`;
  let lajuSub = `target ${num(d.target_ml_jam) ?? "—"} mL/jam${f.dev != null && !f.blocked ? ` · deviasi ${num(f.dev)}%` : ""}`;
  lajuSub += " · dari hitungan tetes";
  const lajuBig = f.unrel("laju_ml_jam") ? `<div class="big">${unrelTxt}</div>` : `<div class="big">${num(d.laju_ml_jam) ?? "—"}<small> / ${num(d.target_ml_jam) ?? "—"} mL/jam</small></div>`;
  let est;
  if (f.sensorBad || f.inv.t_habis_menit) est = `<div class="big">${unrelTxt}</div>`;
  else if (f.blocked) est = `<div class="big" style="font-size:22px">Aliran ditahan</div><div class="sub">klem tertutup / udara</div>`;
  else if (d.t_habis_menit == null) est = `<div class="big" style="font-size:22px">Tidak dapat dihitung</div><div class="sub">laju terlalu kecil / aliran berhenti</div>`;
  else est = `<div class="big">${num(d.t_habis_menit)}<small> menit</small></div><div class="sub">sisa ÷ laju tetesan (dihitung di ESP32)</div>`;
  const st = f.st;
  const canAck = !f.stale && d.severity && d.severity !== "NORMAL" && !d.acked && !v.pending?.ack;
  if (v.pending?.ack) chips.push(`<span class="chip warn">Ack menunggu konfirmasi…</span>`);
  const ackBtn = canAck ? `<div style="margin-top:12px"><button class="btn crit sm" data-act="ack">🔕 Acknowledge alarm</button></div>` : "";
  return `<div class="vitals ${f.stale ? "stale" : ""}">
    <div class="card vital status-card k-${st.key}"><div class="lbl">Status · ${d.mode === "SIM" ? "prediksi model (simulasi)" : "hasil model ML di ESP32"}</div>
      <div class="big">${esc(st.label)}</div><div class="sub" style="color:inherit"><b>${esc(st.diag_label || "")}</b> ${esc(st.reason)}</div>
      ${st.extra ? `<div class="sub">${esc(st.extra)}</div>` : ""}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">${chips.join("")}</div>${ackBtn}</div>
    <div class="card vital"><div class="lbl">Sisa cairan <span class="muted">(load cell, termasuk botol ±15 g)</span></div>${sisaBig}</div>
    <div class="card vital"><div class="lbl">Laju aktual</div>${lajuBig}<div class="sub">${lajuSub}</div></div>
    <div class="card vital"><div class="lbl">Estimasi waktu habis</div>${est}</div>
  </div>`;
}
function detailHTML(v) {
  const f = bedFacts(v), d = f.d, ft = d.fitur || {}, sm = d.sim;
  const show = (k, txt) => f.inv[k] ? `<b class="muted">Data tidak valid</b>` : `<b>${txt}</b>`;
  const ok = x => x === true ? "OK" : x === false ? "Bermasalah" : "—";
  return `<div class="grid2"><div class="card"><h3>Kondisi alat</h3><div class="kv">
    <div><span>Sensor tetes (IR)</span>${show("ir_ok", ok(d.ir_ok))}</div>
    <div><span>Load cell (HX711)</span>${show("hx711_ok", ok(d.hx711_ok))}</div>
    <div><span>Relay panggil perawat</span>${show("relay", d.relay ? "Aktif" : "Diam")}</div>
    <div><span>Alarm di-ack</span>${show("acked", d.acked ? "Ya" : "Belum")}</div>
    <div><span>Sumber data</span>${show("mode", d.mode === "SIM" ? "Simulasi (replay dataset)" : d.mode === "LIVE" ? "Alat fisik (MQTT)" : "—")}</div>
    <div><span>Total cairan masuk (dari tetesan)</span>${show("fluid_total_ml", (num(d.fluid_total_ml, 1) ?? "—") + " mL")}</div>
    <div><span>Durasi alarm belum di-ack</span>${show("alarm_umur_s", dur(d.alarm_umur_s))}</div>
    ${sm ? `<div><span>Sesi rekaman (simulasi)</span><b>${esc(sm.sesi)} · label ${esc(sm.label_asli)} · prediksi ${esc(sm.prediksi_model)} ${sm.label_asli === sm.prediksi_model ? "✓" : "✗"}</b></div>` : ""}
  </div>
  <p class="small muted" style="margin:12px 0 0">Data terakhir ${hhmmss(v.last_rx)} (${ago(v.age)}) · ts perangkat ${v.last_ts ?? "—"} s · ${esc(v.fw_variant)}</p></div>
  <div class="card"><h3>Fitur yang dibaca model <span class="small muted">(jendela 10 s)</span></h3><div class="kv">
    ${Object.entries(FEAT_L).map(([k, [l, u]]) => `<div><span>${l} <span class="small muted mono">${k}</span></span><b>${num(ft[k], k === "drip_count" ? 0 : 2) ?? "—"}${u ? ` <small>${u}</small>` : ""}</b></div>`).join("")}
  </div><p class="small muted" style="margin:12px 0 0">${esc(META.fw.MODEL)}. Dashboard menampilkan hasil apa adanya, tidak membuat keputusan sendiri.</p></div></div>`;
}
function bedBanners(v) {
  const d = v.data || {}, out = [];
  if (v.status.key === "offline") out.push(`<div class="banner grey">○ Offline — ${esc(v.status.reason)}${v.age != null ? ` (${ago(v.age)})` : ""}. Angka di bawah dibekukan, bukan real-time.</div>`);
  if (d.mode === "SIM") out.push(`<div class="banner info">▶ Mode simulasi: memutar ulang rekaman sensor asli; diagnosis dihitung ulang dengan model yang sama dengan firmware.</div>`);
  if (v.reboot_warn) out.push(`<div class="banner warn">↻ Perangkat restart — target kembali ke default ${META.fw.TARGET_DEFAULT_ML_H} mL/jam. Target tersimpan: ${num(v.reboot_warn)} mL/jam${ME.role === "bedside" ? ' — <a href="#/setup">kirim ulang</a>' : ""}.</div>`);
  if (v.episode?.stale_ack) out.push(`<div class="banner warn">Ack tampak berasal dari episode sebelumnya [VERIF] — alarm ini mungkin belum benar-benar ditangani.</div>`);
  return out.join("");
}

/* ---------------- alarm panel ---------------- */
function alarmPanelHTML(v) {
  const d = v.data || {}, ep = v.episode, pend = v.pending.ack, res = v.results.ack;
  const offline = v.device === "offline";
  const canAck = !offline && !d.acked && d.severity && d.severity !== "NORMAL";
  let ackState = "";
  if (pend) ackState = `<span class="chip warn">Menunggu konfirmasi…</span>`;
  else if (res) ackState = `<span class="chip ${res.result === "Terkonfirmasi" ? "ok" : "crit"}">${res.result === "Terkonfirmasi" ? "Ack terkonfirmasi" : "Ack tidak terkonfirmasi — coba lagi"}</span>`;
  const klemNote = `<div class="small muted">Acknowledge membungkam buzzer & relay di alat; alarm aktif lagi setelah ${META.fw.ACK_SILENCE_S} dtk bila kondisi belum pulih.</div>`;
  const body = !ep ? `<div class="empty">Tidak ada alarm aktif.</div>` : `
    <table><tr><th>Diagnosis</th><th>Severity</th><th>Kategori</th><th>Mulai</th><th>Durasi</th><th>Status</th></tr>
    <tr><td><b>${esc(DIAG_L(ep.diagnosis))}</b><div class="small muted">${esc(META.diag[ep.diagnosis]?.reason || "")}</div></td>
      <td>${ep.severity === "BAHAYA" ? "Kritis" : "Waspada"}</td>
      <td>${esc(ep.category)}<div class="small muted">${esc(ep.source)}</div></td><td>${hhmmss(ep.started)}</td><td>${dur(SNAP.now - ep.started)}</td>
      <td>${ep.acked_seen_at ? "Sudah di-ack, kondisi belum pulih" : "Perlu tindakan"}${ep.escalated ? `<br><span class="chip crit">Eskalasi (≥${ep.severity === "BAHAYA" ? META.fw.ESK_BAHAYA_S : META.fw.ESK_WASPADA_S} dtk)</span>` : ""}${ep.ack_by ? `<div class="small muted">ack oleh ${esc(ep.ack_by)}</div>` : ""}</td></tr></table>`;
  return `<div class="card"><h3>Alarm & Tindakan</h3>${body}
    <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-top:14px">
      <button class="btn crit" id="ackBtn" ${canAck && !pend ? "" : "disabled"}>Acknowledge</button>${ackState}</div>${klemNote}
    ${offline ? `<div class="small muted">Perangkat offline — acknowledge tidak dapat dikirim.</div>` : ""}</div>`;
}
function noteHTML(v) {
  if (!v.episode) return "";
  return `<div class="card"><h3>Catatan penanganan <span class="small muted">(disimpan dashboard)</span></h3>
    <textarea id="noteTxt" placeholder="Tindakan yang dilakukan…"></textarea>
    <div style="margin-top:10px;display:flex;gap:10px;align-items:center"><button class="btn ocean sm" id="noteBtn" data-ep="${v.episode.id}">Simpan catatan</button>
    <span class="small muted" id="noteCur">${esc(v.episode.note || "")}</span></div></div>`;
}
function bindAlarm(root, n) {
  root.addEventListener("click", async e => {
    if (e.target.id === "ackBtn" || e.target.closest('[data-act="ack"]')) {
      try { toast((await api(`/api/bed/${n}/ack`, {method: "POST"})).msg); } catch (err) { toast(err.message); }
    }
    if (e.target.id === "noteBtn") {
      try { await api(`/api/bed/${n}/note`, {method: "POST", body: {episode_id: +e.target.dataset.ep, note: $("#noteTxt").value}}); toast("Catatan disimpan."); $("#noteTxt").value = ""; }
      catch (err) { toast(err.message); }
    }
  });
}

/* ---------------- chart (SVG, celah saat offline) ---------------- */
function chartSVG(series, {ymax, unit = "", h = 220} = {}) {
  const W = 760, H = h, L = 46, R = 12, T = 12, B = 26;
  const pts = series.flatMap(s => s.points.filter(p => p && p.y != null));
  if (!pts.length) return `<div class="empty">Data belum cukup — riwayat hanya sejak dashboard mulai berjalan.</div>`;
  const xs = series.flatMap(s => s.points.map(p => p.x));
  const x0 = Math.min(...xs), x1 = Math.max(...xs, x0 + 1);
  const ym = ymax ?? Math.max(10, ...pts.map(p => p.y)) * 1.1;
  const X = x => L + (x - x0) / (x1 - x0) * (W - L - R), Y = y => T + (1 - y / ym) * (H - T - B);
  let g = "";
  for (let i = 0; i <= 4; i++) { const y = ym * i / 4; g += `<line x1="${L}" x2="${W - R}" y1="${Y(y)}" y2="${Y(y)}"/><text x="${L - 6}" y="${Y(y) + 3}" text-anchor="end">${Math.round(y)}</text>`; }
  for (let i = 0; i <= 4; i++) { const x = x0 + (x1 - x0) * i / 4; g += `<text x="${X(x)}" y="${H - 6}" text-anchor="middle">${new Date(x * 1000).toLocaleTimeString("id-ID", {hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false})}</text>`; }
  const paths = series.map(s => {
    let d = "", pen = false;
    for (const p of s.points) { if (!p || p.y == null) { pen = false; continue; } d += `${pen ? "L" : "M"}${X(p.x).toFixed(1)},${Y(p.y).toFixed(1)}`; pen = true; }
    return `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2.2" ${s.dash ? 'stroke-dasharray="6 5"' : ""} stroke-linejoin="round"/>`;
  }).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><g class="grid">${g}</g>${paths}<text x="${L}" y="${T + 2}" font-weight="700">${unit}</text></svg>`;
}
function toSeries(pts, key, onlyValid = true) {
  return pts.map(p => p.gap ? null : {x: p.rx, y: (onlyValid && !p.valid) ? null : p[key]});
}
function trendBlock(tr, cap) {
  const p = tr.points;
  const sisa = chartSVG([{points: toSeries(p, "sisa"), color: "#17957C"}], {unit: "mL"});
  const laju = chartSVG([{points: toSeries(p, "laju"), color: "#0A5E7D"}, {points: toSeries(p, "target", false), color: "#F59E0B", dash: true}], {unit: "mL/jam"});
  return `<div class="grid2"><div class="card"><h3>Sisa cairan</h3>${sisa}<div class="legend"><span><i style="background:#17957C"></i>sisa_ml (estimasi)</span><span>Celah = offline / tidak valid</span></div></div>
    <div class="card"><h3>Laju vs target</h3>${laju}<div class="legend"><span><i style="background:#0A5E7D"></i>laju dari tetesan (mL/jam)</span><span><i style="background:#F59E0B"></i>target</span></div></div></div>`;
}
async function featBlock(n) {
  try {
    const r = await api(`/api/bed/${n}/features?limit=180`);
    if (!r.rows.length) return "";
    const pts = k => r.rows.map(x => ({x: x.rx, y: x[k]}));
    const tetes = chartSVG([{points: pts("drip_count"), color: "#17957C"}], {unit: "tetes/10 s", h: 180});
    const sev = {NORMAL: "#17957C", WASPADA: "#F59E0B", BAHAYA: "#D64545"};
    const strip = r.rows.map(x => `<i title="${hhmmss(x.rx)} · ${esc(DIAG_L(x.diagnosis))}" style="flex:1;background:${sev[x.severity] || "#8A9AA3"}"></i>`).join("");
    const cnt = {}; r.rows.forEach(x => cnt[x.diagnosis] = (cnt[x.diagnosis] || 0) + 1);
    return `<div class="grid2"><div class="card"><h3>Tetes per jendela 10 s</h3>${tetes}</div>
      <div class="card"><h3>Timeline diagnosis model</h3><div style="display:flex;height:34px;border-radius:8px;overflow:hidden;margin:6px 0 10px">${strip}</div>
      <div class="legend"><span><i style="background:#17957C"></i>Normal</span><span><i style="background:#F59E0B"></i>Waspada</span><span><i style="background:#D64545"></i>Bahaya</span></div>
      <div class="kv" style="margin-top:10px">${Object.entries(cnt).map(([k, c]) => `<div><span>${esc(DIAG_L(k))}</span><b>${c} jendela</b></div>`).join("")}</div>
      <p class="small muted">${r.rows.length} jendela terakhir sejak dashboard berjalan.</p></div></div>`;
  } catch { return ""; }
}
function logsHTML(l) {
  const al = l.alarms.length ? `<table><tr><th>Mulai</th><th>Diagnosis</th><th>Sumber</th><th>Durasi</th><th>Ack</th><th>Catatan</th></tr>${l.alarms.map(a => `<tr>
    <td>${dt(a.started)}</td><td>${esc(a.kind === "koneksi" ? "Koneksi (offline)" : DIAG_L(a.diagnosis))}</td><td>${esc(a.source)}</td>
    <td>${a.ended ? dur(a.ended - a.started) : "<b>aktif</b>"}</td><td>${a.acked_seen_at ? hhmmss(a.acked_seen_at) + (a.ack_by ? " · " + esc(a.ack_by) : " · Tombol alat") : "—"}</td><td class="small">${esc(a.note || "")}</td></tr>`).join("")}</table>` : `<div class="empty">Belum ada alarm tercatat.</div>`;
  const tg = l.targets.length ? `<table><tr><th>Waktu</th><th>Lama → Baru</th><th>Pengguna</th><th>Hasil</th></tr>${l.targets.map(t => `<tr><td>${dt(t.t)}</td><td>${num(t.old) ?? "—"} → ${num(t.new)}</td><td>${esc(t.user)}</td><td>${esc(t.result)}</td></tr>`).join("")}</table>` : `<div class="empty">Belum ada perubahan target.</div>`;
  const bg = l.bags.length ? `<table><tr><th>Waktu</th><th>Pengguna</th><th>Hasil</th></tr>${l.bags.map(t => `<tr><td>${dt(t.t)}</td><td>${esc(t.user)}</td><td>${esc(t.result)}</td></tr>`).join("")}</table>` : `<div class="empty">Belum ada ganti kantong.</div>`;
  const ev = l.events.length ? `<table><tr><th>Waktu</th><th>Peristiwa</th><th>Detail</th></tr>${l.events.map(t => `<tr><td>${dt(t.t)}</td><td>${esc(t.event === "reboot" ? "Perangkat restart" : t.event)}</td><td class="small">${esc(t.detail)}</td></tr>`).join("")}</table>` : `<div class="empty">—</div>`;
  return `<div class="card"><h3>Riwayat alarm & ack</h3>${al}<p class="small muted">Tercatat sejak dashboard berjalan.</p></div>
    <div class="grid2"><div class="card"><h3>Perubahan target</h3>${tg}</div><div class="card"><h3>Ganti kantong</h3>${bg}</div></div>
    <div class="card"><h3>Peristiwa perangkat</h3>${ev}</div>`;
}

/* ---------------- page: Detail Bed (bedside S03 & ward S09) ---------------- */
function pageBed(n, fromWard) {
  let tab = "detail", trendH = 1, timer = null;
  const active = fromWard ? "#/ward" : "#/bed";
  return {
    mount(el) {
      el.innerHTML = shell(active, `
        <div class="page-h"><div>${fromWard ? `<a href="#/ward" class="small">← Kembali ke Dashboard Bangsal</a>` : ""}
          <h1>Bed ${n} <span class="muted" style="font-weight:600;font-size:16px" id="pmeta"></span></h1></div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          ${fromWard ? [1].map(b => `<a class="btn ${b === n ? "ocean" : "ghost"} sm" href="#/bed/${b}">Bed ${b}</a>`).join("") + `<a class="btn ghost sm" href="#/devices">Perangkat</a>`
                     : `<a class="btn ghost sm" href="#/setup">Setup & Target →</a>`}</div></div>
        <div id="banners"></div><div id="vitals"></div>
        <div class="tabs" id="tabs"><button data-t="detail" class="on">Detail & Fitur Model</button><button data-t="alarm">Alarm & Tindakan</button><button data-t="tren">Tren & Riwayat</button></div>
        <div id="tabBody"></div><div id="noteSlot"></div><div id="trendSlot"></div>`);
      bindShell(); bindAlarm(el, n);
      $("#tabs").onclick = e => { const t = e.target.dataset.t; if (!t) return; tab = t; [...$("#tabs").children].forEach(b => b.classList.toggle("on", b.dataset.t === t)); this.renderTab(true); };
      if (SNAP) this.update(SNAP);
    },
    async loadTrend() {
      const s = $("#trendSlot"); if (!s || tab !== "tren") return;
      try {
        const [tr, lg] = await Promise.all([api(`/api/bed/${n}/trend?hours=${trendH}`), api(`/api/bed/${n}/logs`)]);
        const v = SNAP?.beds.find(b => b.bed === n);
        s.innerHTML = `<div class="filters" style="margin-bottom:12px"><span class="small muted">Rentang:</span>${[1, 6, 24].map(h => `<button class="btn ${h === trendH ? "ocean" : "ghost"} sm" data-h="${h}">${h} jam</button>`).join("")}</div>`
          + trendBlock(tr, v?.kapasitas || 600) + (await featBlock(n)) + logsHTML(lg);
        s.querySelectorAll("[data-h]").forEach(b => b.onclick = () => { trendH = +b.dataset.h; this.loadTrend(); });
      } catch (e) { s.innerHTML = `<div class="banner crit">${esc(e.message)}</div>`; }
    },
    renderTab(changed) {
      const v = SNAP?.beds.find(b => b.bed === n); if (!v) return;
      if (tab === "detail") $("#tabBody").innerHTML = detailHTML(v);
      if (tab === "alarm") $("#tabBody").innerHTML = alarmPanelHTML(v);
      if (tab !== "tren") $("#trendSlot").innerHTML = "";
      const ns = $("#noteSlot");
      if (tab === "alarm") { const want = v.episode?.id || 0; if (+ns.dataset.ep !== want) { ns.innerHTML = noteHTML(v); ns.dataset.ep = want; } else if ($("#noteCur")) $("#noteCur").textContent = v.episode?.note || ""; }
      else { ns.innerHTML = ""; ns.dataset.ep = ""; }
      if (tab === "tren") { $("#tabBody").innerHTML = ""; if (changed) { this.loadTrend(); clearInterval(timer); timer = setInterval(() => this.loadTrend(), 10000); } }
      else clearInterval(timer);
    },
    update(s) {
      updShell(s);
      const v = s.beds.find(b => b.bed === n);
      if (!v) { $("#vitals").innerHTML = `<div class="banner crit">Akses dibatasi ke bed Anda.</div>`; return; }
      $("#pmeta").textContent = `· ${v.pasien} · ${v.cairan}`;
      $("#banners").innerHTML = bedBanners(v);
      $("#vitals").innerHTML = vitalsHTML(v);
      this.renderTab(false);
    },
    unmount() { clearInterval(timer); },
  };
}

/* ---------------- page: Setup & Target (S04) ---------------- */
function pageSetup() {
  const n = ME.bed;
  return {
    mount(el) {
      el.innerHTML = shell("#/setup", `<div class="page-h"><h1>Setup & Target Infus · Bed ${n}</h1></div><div id="banners"></div>
        <div class="grid2">
          <div class="card"><h3>Target laju</h3>
            <div class="vital"><div class="lbl">Target aktif (dari telemetri)</div><div class="big" id="tgtNow">—</div></div>
            <div class="field" style="margin-top:12px"><label>Target laju baru (mL/jam) · rentang 10–500</label>
              <input id="tgtIn" type="number" min="10" max="500" step="1" placeholder="mis. 80"></div>
            <div class="err" id="tgtErr"></div>
            <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><button class="btn" id="tgtBtn">Kirim ke perangkat</button><span id="tgtState"></span></div>
          </div>
          <div class="card"><h3>Informasi (read-only)</h3><div class="kv" style="grid-template-columns:1fr 1fr" id="ro"></div></div>
        </div>
        <div class="card"><h3>Ganti kantong baru</h3><p class="small muted" style="margin-top:0">Alat me-reset total cairan masuk dan masuk mode "Menyiapkan" ${META.fw.INIT_S} dtk. Lakukan setelah botol baru terpasang di load cell.</p>
          <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><button class="btn ocean" id="bagBtn">Ganti kantong baru</button><span id="bagState"></span></div></div>
        <div class="card"><h3>Nama ruang</h3><p class="small muted" style="margin-top:0">Dipakai di notifikasi pos perawat, mis. "Ruang Rawat Inap 1 · Bed 1: Lambat / oklusi (BAHAYA)".</p>
          <div class="cliform"><input id="ruangIn" maxlength="60" placeholder="Ruang Rawat Inap 1"><button class="btn ocean" id="ruangBtn">Simpan</button></div></div>
        <div id="tlog"></div>`);
      bindShell();
      $("#ruangIn").value = SNAP?.settings?.ruang || "";
      $("#ruangBtn").onclick = async () => {
        try { const r = await api("/api/ruang", {method: "POST", body: {ruang: $("#ruangIn").value}}); toast(`Nama ruang: ${r.ruang}`); }
        catch (e) { toast(e.message); }
      };
      $("#tgtBtn").onclick = async () => {
        const v = parseFloat($("#tgtIn").value);
        if (!isFinite(v) || v < 10 || v > 500) { $("#tgtErr").textContent = "Target harus angka 10–500 mL/jam (tidak dikirim)."; return; }
        $("#tgtErr").textContent = "";
        try { toast((await api(`/api/bed/${n}/target`, {method: "POST", body: {value: v}})).msg); } catch (e) { $("#tgtErr").textContent = e.message; }
      };
      $("#bagBtn").onclick = async () => {
        if (!(await confirmBox(`Ganti kantong baru di Bed ${n}?`, `Total cairan masuk direset dan alat menyiapkan ulang ${META.fw.INIT_S} dtk. Pastikan botol baru sudah terpasang.`, "Ya, lanjut"))) return;
        if (!(await confirmBox("Konfirmasi kedua", "Kirim perintah <b>kantong baru</b> ke perangkat sekarang?", "Kirim", "ocean"))) return;
        try { toast((await api(`/api/bed/${n}/bag`, {method: "POST"})).msg); } catch (e) { toast(e.message); }
      };
      this.loadLog(); if (SNAP) this.update(SNAP);
    },
    async loadLog() {
      try { const l = await api(`/api/bed/${n}/logs`);
        $("#tlog").innerHTML = `<div class="card"><h3>Perubahan target terakhir</h3>${l.targets.length ? `<table><tr><th>Waktu</th><th>Lama → Baru</th><th>Pengguna</th><th>Hasil</th></tr>${l.targets.map(t => `<tr><td>${dt(t.t)}</td><td>${num(t.old) ?? "—"} → ${num(t.new)}</td><td>${esc(t.user)}</td><td>${esc(t.result)}</td></tr>`).join("")}</table>` : `<div class="empty">Belum ada.</div>`}</div>`;
      } catch {}
    },
    update(s) {
      updShell(s);
      const v = s.beds[0]; if (!v) return; const d = v.data || {};
      const off = v.device === "offline";
      $("#banners").innerHTML = bedBanners(v);
      $("#tgtNow").innerHTML = `${num(d.target_ml_jam) ?? "—"}<small> mL/jam</small>`;
      if (v.reboot_warn && !$("#tgtIn").value) $("#tgtIn").value = v.reboot_warn;
      const pt = v.pending.target, rt = v.results.target, pb = v.pending.bag, rb = v.results.bag;
      $("#tgtBtn").disabled = off || !!pt;
      const prevT = $("#tgtState").textContent;
      $("#tgtState").innerHTML = off ? `<span class="chip">Perangkat offline</span>` : pt ? `<span class="chip warn">Menunggu konfirmasi (${num(pt.value)} mL/jam)…</span>`
        : rt ? `<span class="chip ${rt.result === "Terkonfirmasi" ? "ok" : "crit"}">${rt.result === "Terkonfirmasi" ? "Berhasil — terkonfirmasi telemetri" : "Tidak terkonfirmasi — kirim ulang?"}</span>` : "";
      $("#bagBtn").disabled = off || !!pb;
      $("#bagState").innerHTML = off ? `<span class="chip">Perangkat offline</span>` : pb ? `<span class="chip warn">Menunggu konfirmasi…</span>`
        : rb ? `<span class="chip ${rb.result === "Terkonfirmasi" ? "ok" : "crit"}">${rb.result === "Terkonfirmasi" ? "Kantong baru terkonfirmasi" : "Tidak terkonfirmasi"}</span>` : "";
      if ($("#tgtState").textContent !== prevT) this.loadLog();
      $("#ro").innerHTML = `<div><span>Kapasitas kantong</span><b>${num(v.kapasitas)} mL</b></div>
        <div><span>Set infus</span><b>${META.fw.DROP_FACTOR_PER_ML} tetes/mL (±${num((+d.target_ml_jam || 0) / 3)} tpm untuk target ini)</b></div>
        <div><span>ID pasien</span><b>${esc(v.pasien)}</b></div><div><span>Jenis cairan</span><b style="font-size:14px">${esc(v.cairan)}</b></div>`;
    },
  };
}

/* ---------------- ward: summary & cards ---------------- */
function sortBeds(beds) { return [...beds].sort((a, b) => PRI[a.status.key] - PRI[b.status.key] || a.bed - b.bed); }
function bedCardHTML(v) {
  const f = bedFacts(v), d = f.d;
  return `<div class="card bedcard k-${v.status.key} ${f.stale ? "stale" : ""}" data-bed="${v.bed}">
    <div class="row"><span class="bn">Bed ${v.bed}</span>${pill(v.status)}</div>
    <div class="small muted">${esc(v.pasien)} · ${esc(v.cairan)}</div>
    <div class="small"><b>${esc(v.status.diag_label || "")}</b> ${esc(v.status.reason)}</div>
    <div class="m"><div><span>Sisa</span><b>${f.unrel("sisa_ml") ? "—" : (num(d.sisa_ml) ?? "—")}<small class="muted"> mL</small></b><span>${f.pct != null ? num(f.pct) + "%" : ""}</span></div>
      <div><span>Laju / target</span><b>${f.unrel("laju_ml_jam") ? "—" : (num(d.laju_ml_jam) ?? "—")}</b><span>/ ${num(d.target_ml_jam) ?? "—"} mL/jam</span></div>
      <div><span>Est. habis</span><b>${d.t_habis_menit == null || f.sensorBad ? "—" : num(d.t_habis_menit)}</b><span>${d.t_habis_menit != null ? "menit" : ""}</span></div></div>
    <div class="row small muted"><span>Data terakhir ${hhmmss(v.last_rx)}</span>
      <span>${d.mode === "SIM" ? '<span class="chip sim">Simulasi</span>' : ""}${v.episode && !v.episode.acked_seen_at && !f.stale ? ' <span class="chip crit">Belum di-ack</span>' : ""}</span></div>
    ${v.status.extra ? `<div class="small muted">${esc(v.status.extra)}</div>` : ""}</div>`;
}
function summaryHTML(beds) {
  const c = k => beds.filter(b => (k === "invalid" ? ["invalid", "unknown"].includes(b.status.key) : b.status.key === k)).length;
  return `<div class="summary">
    <div class="s st-normal">Normal<b>${c("normal")}</b></div><div class="s st-waspada">Waspada<b>${c("waspada")}</b></div>
    <div class="s st-kritis">Kritis<b>${c("kritis")}</b></div><div class="s st-offline">Offline<b>${c("offline")}</b></div>
    <div class="s st-invalid">Tidak valid<b>${c("invalid")}</b></div></div>`;
}
function bindCards(el) { el.addEventListener("click", e => { const c = e.target.closest("[data-bed]"); if (c) location.hash = `#/bed/${c.dataset.bed}`; }); }

function pageWard() {
  return {
    mount(el) {
      el.innerHTML = shell("#/ward", `<div class="page-h"><h1>Dashboard Bangsal</h1><span class="small muted">1 alat InfuSense 2.0 terpasang</span></div>
        <div id="sum"></div><div class="bedcards" id="cards"></div>
        <div class="card"><h3>Alarm terbaru belum ditangani</h3><div id="recent"></div><a href="#/alarms" class="small">Lihat semua alarm →</a></div>`);
      bindShell(); bindCards($("#cards"));
      $("#recent").addEventListener("click", e => { const r = e.target.closest("[data-bed]"); if (r) location.hash = `#/bed/${r.dataset.bed}`; });
      if (SNAP) this.update(SNAP);
    },
    update(s) {
      updShell(s);
      $("#sum").innerHTML = summaryHTML(s.beds);
      $("#cards").innerHTML = sortBeds(s.beds).map(bedCardHTML).join("");
      const a = s.alarms || [];
      $("#recent").innerHTML = a.length ? `<table><tr><th>Bed</th><th>Jenis</th><th>Mulai</th><th>Durasi</th><th>Status</th></tr>${a.map(r => `<tr class="click" data-bed="${r.bed}">
        <td><b>Bed ${r.bed}</b></td><td>${r.kind === "koneksi" ? "Koneksi — perangkat offline" : esc(DIAG_L(r.diagnosis))} ${r.diagnosis === "UDARA" ? '<span class="chip sim">SIMULASI</span>' : ""}</td>
        <td>${hhmmss(r.started)}</td><td>${dur(s.now - r.started)}</td><td>${r.escalated ? '<span class="chip crit">Eskalasi</span>' : "Belum di-ack"}</td></tr>`).join("")}</table>` : `<div class="empty">Tidak ada alarm yang perlu ditangani.</div>`;
    },
  };
}

/* ---------------- S08 Monitoring ---------------- */
function pageMonitor() {
  return {
    mount(el) {
      el.innerHTML = shell("#/monitor", `<div class="page-h"><h1>Monitoring Semua Pasien</h1></div>
        <div class="filters"><input id="q" placeholder="Cari bed / ID pasien / cairan…"><select id="fs"><option value="">Semua status</option>
        <option value="normal">Normal</option><option value="waspada">Waspada</option><option value="kritis">Kritis</option><option value="offline">Offline</option><option value="invalid">Tidak valid</option><option value="unknown">Tidak dikenal</option></select></div>
        <div class="card" style="padding:8px 12px"><div id="tbl"></div></div>`);
      bindShell();
      $("#q").oninput = $("#fs").onchange = () => this.update(SNAP);
      $("#tbl").addEventListener("click", e => { const r = e.target.closest("[data-bed]"); if (r) location.hash = `#/bed/${r.dataset.bed}`; });
      if (SNAP) this.update(SNAP);
    },
    update(s) {
      if (!s) return; updShell(s);
      const q = $("#q").value.toLowerCase(), fs = $("#fs").value;
      const rows = sortBeds(s.beds).filter(v => (!fs || v.status.key === fs) && (!q || `bed ${v.bed} ${v.pasien} ${v.cairan}`.toLowerCase().includes(q)));
      $("#tbl").innerHTML = rows.length ? `<table><tr><th>Bed</th><th>Pasien</th><th>Status</th><th>Sisa</th><th>Laju / target</th><th>Est. habis</th><th>Sumber</th><th>Data terakhir</th></tr>
        ${rows.map(v => { const f = bedFacts(v), d = f.d; return `<tr class="click ${f.stale ? "stale" : ""}" data-bed="${v.bed}"><td><b>Bed ${v.bed}</b></td><td>${esc(v.pasien)}<div class="small muted">${esc(v.cairan)}</div></td>
          <td>${pill(v.status)}<div class="small muted">${esc(v.status.reason)}</div></td><td>${f.unrel("sisa_ml") ? "Tidak andal" : (num(d.sisa_ml) ?? "—") + " mL" + (f.pct != null ? ` (${num(f.pct)}%)` : "")}</td>
          <td>${num(d.laju_ml_jam) ?? "—"} / ${num(d.target_ml_jam) ?? "—"} mL/jam</td><td>${d.t_habis_menit == null ? "Tidak dapat dihitung" : num(d.t_habis_menit) + " menit"}</td>
          <td>${d.mode === "SIM" ? "Simulasi (replay)" : "Alat fisik"}</td><td>${hhmmss(v.last_rx)}<div class="small muted">${ago(v.age)}</div></td></tr>`; }).join("")}</table>` : `<div class="empty">Tidak ada bed yang cocok dengan filter.</div>`;
    },
  };
}

/* ---------------- S10 Alarm & Riwayat ---------------- */
function pageAlarms() {
  let tab = "aktif";
  return {
    mount(el) {
      el.innerHTML = shell("#/alarms", `<div class="page-h"><h1>Alarm & Riwayat</h1></div>
        <div class="tabs" id="tabs"><button data-t="aktif" class="on">Alarm aktif</button><button data-t="riwayat">Riwayat</button></div><div id="body"></div>`);
      bindShell();
      $("#tabs").onclick = e => { const t = e.target.dataset.t; if (!t) return; tab = t; [...$("#tabs").children].forEach(b => b.classList.toggle("on", b.dataset.t === t)); this.render(); };
      $("#body").addEventListener("click", async e => {
        const b = e.target.closest("[data-ack]");
        if (b) { e.stopPropagation(); const n = +b.dataset.ack;
          try { toast((await api(`/api/bed/${n}/ack`, {method: "POST"})).msg); } catch (err) { toast(err.message); } return; }
        const r = e.target.closest("[data-bed]"); if (r) location.hash = `#/bed/${r.dataset.bed}`;
      });
      this.render();
    },
    render() { if (tab === "aktif") { if (SNAP) this.update(SNAP); } else this.history(); },
    async history() {
      $("#body").innerHTML = `<div class="filters" style="margin-bottom:12px">
        <select id="fh"><option value="1">1 jam</option><option value="6">6 jam</option><option value="24" selected>24 jam</option><option value="168">7 hari</option></select>
        <select id="fb"><option value="0">Semua bed</option><option>1</option></select>
        <select id="fk"><option value="">Semua jenis</option><option value="infus">Infus</option><option value="koneksi">Koneksi</option></select>
        <select id="fst"><option value="">Semua status</option><option value="aktif">Aktif</option><option value="pulih">Pulih</option></select>
        <button class="btn ghost sm" disabled title="Pengembangan lanjutan">Ekspor CSV (lanjutan)</button></div><div class="card" style="padding:8px 12px" id="hist"></div>`;
      const load = async () => {
        const r = await api(`/api/alarms?hours=${$("#fh").value}&bed=${$("#fb").value}&kind=${$("#fk").value}&status=${$("#fst").value}`);
        $("#hist").innerHTML = r.rows.length ? `<table><tr><th>Waktu</th><th>Bed</th><th>Diagnosis</th><th>Severity</th><th>Sumber</th><th>Durasi</th><th>Ack</th><th>Pelaku ack</th><th>Status</th></tr>
          ${r.rows.map(a => `<tr class="click" data-bed="${a.bed}"><td>${dt(a.started)}</td><td>Bed ${a.bed}</td><td>${a.kind === "koneksi" ? "Koneksi (offline)" : esc(DIAG_L(a.diagnosis))}${a.escalated ? ' <span class="chip crit">Eskalasi</span>' : ""}</td>
          <td>${a.kind === "koneksi" ? "—" : a.severity === "BAHAYA" ? "Kritis" : "Waspada"}</td><td>${esc(a.source)}</td>
          <td>${dur((a.ended || Date.now() / 1000) - a.started)}</td><td>${a.acked_seen_at ? hhmmss(a.acked_seen_at) : "—"}</td><td>${a.acked_seen_at ? esc(a.ack_by || "Tombol di alat") : "—"}</td>
          <td>${a.ended ? "Pulih" : "<b>Aktif</b>"}</td></tr>`).join("")}</table><p class="small muted">Tercatat sejak dashboard berjalan.</p>` : `<div class="empty">Riwayat kosong untuk filter ini — tercatat sejak dashboard berjalan.</div>`;
      };
      ["#fh", "#fb", "#fk", "#fst"].forEach(id => $(id).onchange = load); load();
    },
    update(s) {
      updShell(s); if (tab !== "aktif") return;
      const inf = sortBeds(s.beds).filter(v => v.episode && v.status.key !== "offline");
      const con = s.beds.filter(v => v.status.key === "offline");
      $("#body").innerHTML = `<div class="card"><h3>Alarm infus</h3>${inf.length ? `<table><tr><th>Prioritas</th><th>Bed</th><th>Diagnosis</th><th>Alasan</th><th>Mulai</th><th>Durasi</th><th>Status</th><th></th></tr>
        ${inf.map(v => { const ep = v.episode, d = v.data; return `<tr class="click" data-bed="${v.bed}"><td>${pill(v.status)}</td><td><b>Bed ${v.bed}</b></td>
          <td>${esc(DIAG_L(ep.diagnosis))}<div class="small muted">${esc(ep.category)}</div></td><td class="small">${esc(META.diag[ep.diagnosis]?.reason || "")}</td>
          <td>${hhmmss(ep.started)}</td><td>${dur(s.now - ep.started)}</td>
          <td>${v.pending.ack ? '<span class="chip warn">Menunggu konfirmasi</span>' : ep.acked_seen_at ? "Sudah di-ack" : "Belum di-ack"}${ep.escalated ? ' <span class="chip crit">Eskalasi</span>' : ""}</td>
          <td><button class="btn crit sm" data-ack="${v.bed}" ${ep.acked_seen_at || v.pending.ack ? "disabled" : ""}>Acknowledge</button></td></tr>`; }).join("")}</table>` : `<div class="empty">Tidak ada alarm infus aktif.</div>`}</div>
        <div class="card"><h3>Alarm koneksi</h3>${con.length ? `<table><tr><th>Bed</th><th>Keterangan</th><th>Data terakhir</th></tr>${con.map(v => `<tr class="click" data-bed="${v.bed}"><td><b>Bed ${v.bed}</b></td><td>${esc(v.status.reason)}${v.status.extra ? `<div class="small muted">${esc(v.status.extra)}</div>` : ""}</td><td>${hhmmss(v.last_rx)} ${v.age != null ? "· " + ago(v.age) : ""}</td></tr>`).join("")}</table>` : `<div class="empty">Semua perangkat online.</div>`}</div>`;
    },
  };
}

/* ---------------- S11 Analitik ---------------- */
function pageAnalytics() {
  let h = 1;
  return {
    mount(el) {
      el.innerHTML = shell("#/analytics", `<div class="page-h"><h1>Analitik Bangsal</h1><div class="filters" id="rg"></div></div><div id="body"><div class="empty">Memuat…</div></div>`);
      bindShell(); this.load(); this.t = setInterval(() => this.load(), 15000);
    },
    async load() {
      $("#rg").innerHTML = [1, 6, 24].map(x => `<button class="btn ${x === h ? "ocean" : "ghost"} sm" data-h="${x}">${x} jam</button>`).join("");
      $("#rg").querySelectorAll("button").forEach(b => b.onclick = () => { h = +b.dataset.h; this.load(); });
      const a = await api(`/api/analytics?hours=${h}`);
      const col = {1: "#17957C"};
      const sisa = chartSVG([1].map(n => ({points: toSeries(a.trends[n].points, "sisa"), color: col[n]})), {unit: "mL"});
      const laju = chartSVG([1].map(n => ({points: toSeries(a.trends[n].points, "laju"), color: col[n]})), {unit: "mL/jam"});
      const leg = `<div class="legend">${[1].map(n => `<span><i style="background:${col[n]}"></i>Bed ${n}</span>`).join("")}<span>Celah = offline / tidak valid</span></div>`;
      const mx = Math.max(1, ...a.by_diag.map(r => r.c));
      $("#body").innerHTML = `<div class="grid2"><div class="card"><h3>Tren sisa cairan</h3>${sisa}${leg}</div><div class="card"><h3>Tren laju</h3>${laju}${leg}</div></div>
        <div class="grid2"><div class="card"><h3>Jumlah alarm per diagnosis</h3>${a.by_diag.length ? a.by_diag.map(r => `<div style="margin:8px 0"><div class="small"><b>${esc(DIAG_L(r.diagnosis))}</b> · ${r.c}</div><div class="bar"><i style="width:${r.c / mx * 100}%;background:var(--ocean)"></i></div></div>`).join("") : `<div class="empty">Belum ada alarm.</div>`}</div>
        <div class="card"><h3>Jumlah alarm per bed</h3><div class="kv" style="grid-template-columns:repeat(3,1fr)">${[1].map(n => `<div><span>Bed ${n}</span><b>${a.by_bed.find(r => r.bed === n)?.c || 0}</b></div>`).join("")}</div>
        <p class="small muted">Analitik lanjutan (waktu respons ack, % data valid) belum ditampilkan. Data tercatat sejak dashboard berjalan.</p></div></div>`;
    },
    update(s) { updShell(s); },
    unmount() { clearInterval(this.t); },
  };
}

/* ---------------- S12 Perangkat ---------------- */
function pageDevices() {
  return {
    mount(el) {
      el.innerHTML = shell("#/devices", `<div class="page-h"><h1>Pengelolaan Perangkat</h1></div><div id="body"><div class="empty">Memuat…</div></div>`);
      bindShell(); this.load(); this.t = setInterval(() => this.load(), 5000);
    },
    async load() {
      const r = await api("/api/devices");
      if (document.activeElement?.tagName === "SELECT") return;
      $("#body").innerHTML = `<div class="card" style="padding:8px 12px"><table><tr><th>Bed</th><th>Topic</th><th>Client ID</th><th>Status</th><th>Telemetri terakhir</th><th>ts terakhir</th><th>Reboot</th><th>Sumber</th><th>Firmware</th><th>Perawat Bed</th></tr>
        ${r.rows.map(d => `<tr><td><b><a href="#/bed/${d.bed}">Bed ${d.bed}</a></b></td><td class="small mono">${esc(d.topic)}</td><td class="small mono">${esc(d.client_id)}</td>
        <td><span class="chip ${d.device === "online" ? "ok" : ""}">${d.device}</span></td><td>${d.last_rx ? dt(d.last_rx) : "Belum ada telemetri"}</td><td>${d.last_ts ?? "—"}</td><td>${d.reboots}</td>
        <td>${d.mode === "SIM" ? "Simulasi" : d.mode === "LIVE" ? "Alat fisik" : "—"}</td><td class="small">${esc(d.fw_variant)}</td><td class="small">${d.nurses.map(n => esc(n.id)).join(", ") || "—"}</td></tr>`).join("")}</table>
        <p class="small muted">{prefix} = TOPIC_PREFIX (dirahasiakan). Status sensor fisik (ir_ok, hx711_ok) ada di halaman detail bed.</p></div>
        <div class="card"><h3>Pairing akun Perawat Bed ↔ bed</h3><table><tr><th>ID Perawat</th><th>Nama</th><th>Bed</th></tr>
        ${r.nurses.map(n => `<tr><td><b>${esc(n.id)}</b></td><td>${esc(n.name)}</td><td><select data-u="${esc(n.id)}">${[1].map(b => `<option value="${b}" ${b === n.bed ? "selected" : ""}>Bed ${b} (BED-0${b})</option>`).join("")}</select></td></tr>`).join("")}</table></div>
        <div class="card"><h3>Log diagnostik (pesan ditolak / bed tidak dikenal)</h3>${r.diag_log.length ? `<table><tr><th>Waktu</th><th>Topic</th><th>Pesan</th></tr>${r.diag_log.map(l => `<tr><td>${hhmmss(l.t)}</td><td class="small mono">${esc(l.topic)}</td><td class="small">${esc(l.msg)}</td></tr>`).join("")}</table>` : `<div class="empty">Tidak ada pesan ditolak.</div>`}</div>`;
      $("#body").querySelectorAll("select[data-u]").forEach(s => s.onchange = async () => {
        try { await api("/api/pairing", {method: "POST", body: {user_id: s.dataset.u, bed: +s.value}}); toast(`Pairing ${s.dataset.u} → Bed ${s.value} disimpan.`); s.blur(); this.load(); } catch (e) { toast(e.message); }
      });
    },
    update(s) { updShell(s); },
    unmount() { clearInterval(this.t); },
  };
}

/* ---------------- Konsol alat (jarak jauh lewat MQTT topik debug/cmd) ---------------- */
function pageConsole() {
  const n = 1;
  return {
    mount(el) {
      el.innerHTML = shell("#/console", `<div class="page-h"><h1>Konsol Alat · Bed ${n}</h1></div>
        <div class="banner info">Perintah dikirim lewat MQTT dan dijalankan ESP32 persis seperti mengetik di Serial Monitor. Berguna saat alat tidak tersambung USB (mis. ditenagai powerbank). Semua baris tersimpan di logs/console_live_YYYYMMDD.csv.</div>
        <div id="cstate"></div>
        <div class="card"><div class="clibar">
          ${[["RAW on/off", "r"], ["Status", "s"], ["Bantuan", "h"], ["Kembali ke model", "m"], ["Ack", "k"]].map(([l, c]) => `<button class="btn ghost sm" data-cli="${c}">${l}</button>`).join("")}</div>
          <form class="cliform" id="cliForm"><input id="cliIn" maxlength="31" placeholder="mis. r, s, 0-4, m, t, c550" autocomplete="off"><button class="btn" type="submit">Kirim</button></form>
          <p class="small muted" style="margin:10px 0 0">Hati-hati: <b>t</b> (tare) dan <b>c&lt;gram&gt;</b> (kalibrasi) mengubah kalibrasi load cell yang tersimpan di alat.</p></div>
        <div id="cmet"></div>
        <div class="card"><h3>ADC sensor tetes (3 menit terakhir)</h3><div id="cchart"><div class="empty">Belum ada data RAW. Tekan "RAW on/off" (ESP32 harus online).</div></div>
          <div class="legend"><span><i style="background:#17957C"></i>adc_max (lonjakan per detik)</span><span><i style="background:#0A5E7D"></i>baseline</span><span><i style="background:#F59E0B"></i>ambang tetes (baseline + thr)</span></div></div>
        <div class="card"><h3>Log konsol (40 baris terakhir)</h3><pre class="console" id="clog">(kosong)</pre></div>`);
      bindShell();
      const send = async cmd => {
        try { toast((await api(`/api/bed/${n}/cli`, {method: "POST", body: {cmd}})).msg); this.load(); } catch (e) { toast(e.message); }
      };
      el.querySelectorAll("[data-cli]").forEach(b => b.onclick = () => send(b.dataset.cli));
      $("#cliForm").onsubmit = e => { e.preventDefault(); const c = $("#cliIn").value.trim(); if (c) { send(c); $("#cliIn").value = ""; } };
      this.load(); this.t = setInterval(() => this.load(), 1000);
      if (SNAP) updShell(SNAP);
    },
    async load() {
      let r; try { r = await api(`/api/bed/${n}/console`); } catch (e) { $("#cstate").innerHTML = `<div class="banner crit">${esc(e.message)}</div>`; return; }
      $("#cstate").innerHTML = !r.live ? `<div class="banner warn">Konsol hanya untuk mode Live (alat asli). Mode simulasi sedang aktif di Pengaturan.</div>`
        : !r.broker ? `<div class="banner crit">Broker MQTT terputus: perintah belum bisa dikirim.</div>` : "";
      const raw = r.raw || [];
      if (raw.length) {
        const x = raw[raw.length - 1], lon = x.adc_max - x.base;
        const warn = x.base < 100 || x.base > 3900 ? `<div class="banner warn" style="margin-top:12px">Baseline di luar rentang wajar: posisi IR perlu dicek (jenuh atau tidak menerima cahaya).</div>` : "";
        $("#cmet").innerHTML = `<div class="card"><div class="kv" style="grid-template-columns:repeat(5,1fr)">
          <div><span>Baseline ADC (ideal 300–450)</span><b>${num(x.base)}</b></div>
          <div><span>Lonjakan maks (1 s)</span><b>+${num(lon)}</b></div>
          <div><span>Tetes/s (tetes bila > +${x.thr})</span><b>${x.tetes_s}</b></div>
          <div><span>Berat</span><b>${num(x.berat_g, 1)} g</b></div>
          <div><span>HX711</span><b>${x.hx_ok ? "ok" : "TIDAK MERESPONS"}</b></div></div>${warn}
          <p class="small muted" style="margin:10px 0 0">Baris RAW terakhir ${hhmmss(x.t)}.</p></div>`;
        const pts = k => raw.map(p => ({x: p.t, y: k === "ambang" ? p.base + p.thr : p[k]}));
        $("#cchart").innerHTML = chartSVG([{points: pts("adc_max"), color: "#17957C"}, {points: pts("base"), color: "#0A5E7D"},
          {points: pts("ambang"), color: "#F59E0B", dash: true}], {unit: "ADC", h: 220});
      } else $("#cmet").innerHTML = "";
      const log = $("#clog"), atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 8;
      log.textContent = (r.lines || []).map(l => `${hhmmss(l.t)}  ${l.line}`).join("\n") || "(kosong)";
      if (atBottom) log.scrollTop = log.scrollHeight;
    },
    update(s) { updShell(s); },
    unmount() { clearInterval(this.t); },
  };
}

/* ---------------- S13 Pengaturan ---------------- */
function pageSettings() {
  return {
    async mount(el) {
      el.innerHTML = shell("#/settings", `<div class="page-h"><h1>Pengaturan Global</h1></div><div id="body"><div class="empty">Memuat…</div></div>`);
      bindShell();
      const r = await api("/api/settings"), s = r.settings, fw = r.fw;
      const f = (k, label, unit, def, impact) => `<div class="field"><label>${label} <span class="muted">(${unit}; default ${def})</span></label><input data-k="${k}" type="number" value="${s[k]}"><span class="small muted">${impact}</span></div>`;
      $("#body").innerHTML = `<div class="grid2"><div class="card"><h3>Dashboard</h3><div style="display:flex;flex-direction:column;gap:14px">
        <div class="field"><label>Sumber data</label><select data-k="mode_simulasi"><option value="0" ${+s.mode_simulasi ? "" : "selected"}>Live — MQTT dari alat</option><option value="1" ${+s.mode_simulasi ? "selected" : ""}>Simulasi — replay dataset rekaman</option></select>
          <span class="small muted">Simulasi memutar ulang data/dataset_clean.csv dengan model yang sama dengan firmware. ${r.sim?.ok ? `Dataset: ${r.sim.total} jendela.` : `<b>Dataset/model tidak ditemukan:</b> ${esc(r.sim?.err || "")}`}</span></div>
        <div class="field"><label>Nama ruang <span class="muted">(notifikasi pos perawat)</span></label><input data-k="ruang" type="text" maxlength="60" value="${esc(s.ruang || "")}"></div>
        ${f("sim_interval_s", "Kecepatan simulasi", "detik per jendela 10 s", 2, "2 = 5x lebih cepat dari waktu nyata.")}
        ${f("timeout_telemetri_s", "Timeout data basi / offline", "detik", 35, "Alat mengirim data tiap 10 s; lebih dari nilai ini tanpa data ditampilkan Offline.")}
        ${f("timeout_konfirmasi_s", "Timeout konfirmasi command", "detik", 25, "Ack/target/kantong baru dikonfirmasi lewat data berikutnya (maks. 10 s).")}
        ${f("idle_logout_min", "Auto-logout idle", "menit", 30, "Sesi berakhir setelah tidak aktif.")}
        ${f("kapasitas_1", "Kapasitas botol Bed 1", "mL", 600, "Dipakai untuk persen sisa.")}
        <button class="btn" id="save">Simpan pengaturan</button></div></div>
        <div class="card"><h3>Info firmware (read-only, dari include/config.h)</h3><div class="kv" style="grid-template-columns:1fr 1fr">
          <div><span>Model</span><b style="font-size:13px">${esc(fw.MODEL)}</b></div><div><span>Jendela fitur</span><b>${fw.WINDOW_S} dtk</b></div>
          <div><span>Eskalasi BAHAYA / WASPADA</span><b>${fw.ESK_BAHAYA_S} / ${fw.ESK_WASPADA_S} dtk</b></div><div><span>Bungkam setelah ack</span><b>${fw.ACK_SILENCE_S} dtk</b></div>
          <div><span>Menyiapkan (boot/kantong baru)</span><b>${fw.INIT_S} dtk</b></div><div><span>Target default</span><b>${fw.TARGET_DEFAULT_ML_H} mL/jam (${fw.TARGET_MIN_ML_H}–${fw.TARGET_MAX_ML_H})</b></div></div>
          <p class="small muted">Diagnosis & severity ditentukan model ML dan AlarmManager di ESP32; dashboard tidak dapat mengubahnya.</p>
          <div class="kv" style="grid-template-columns:1fr 1fr;margin-top:8px">${["NORMAL", "LAMBAT_OKLUSI", "TERLALU_CEPAT", "TERSENDAT", "HAMPIR_HABIS", "SENSOR_BERMASALAH"].map(k => `<div><span>${esc(META.diag[k].label)}</span><b>${META.diag[k].severity}</b></div>`).join("")}</div>
          <p class="small muted">Retensi riwayat: semua telemetri disimpan di SQLite (infusense.db). Akun: Perawat Ruangan ADM-01; Perawat Bed NRS-001.</p></div></div>`;
      $("#save").onclick = async () => {
        const body = {}; $("#body").querySelectorAll("input[data-k], select[data-k]").forEach(i => body[i.dataset.k] = i.value);
        try { await api("/api/settings", {method: "POST", body}); toast("Pengaturan disimpan."); } catch (e) { toast(e.message); }
      };
      if (SNAP) updShell(SNAP);
    },
    update(s) { updShell(s); },
  };
}

/* ---------------- S01 Landing & S02 Login ---------------- */
function pageLanding() {
  return { mount(el) {
    el.innerHTML = `<div class="landing"><div class="left">${BRAND}
      <div><div class="eyebrow">Smart Infusion Monitoring</div><div class="hero-tag">Sense<br>every drop.</div>
      <p class="lead">Pemantauan infus real-time: sensor tetes IR + load cell, diagnosis 5 kondisi oleh model ML di ESP32, dan alarm dalam satu dashboard.</p>
      <div style="display:flex;gap:10px;margin-top:22px"><a class="btn" href="#/login">Masuk ke Dashboard</a><a class="btn ghost" href="#/login">Login</a></div></div>
      <div class="small muted">Smart Infusion Monitoring · Teknik Elektro</div></div>
      <div class="right"><div class="eyebrow">Fitur utama</div><div class="feature-grid">
        <div class="feature" style="background:var(--mint)"><h3>Sisa cairan</h3><p>Sisa (mL dan %) dari load cell HX711.</p></div>
        <div class="feature" style="background:var(--teal);color:#fff"><h3>Laju & waktu habis</h3><p>Laju aliran (mL/jam) dibanding target, dan estimasi kapan cairan habis.</p></div>
        <div class="feature" style="background:var(--ocean);color:#fff"><h3>Diagnosis AI di alat</h3><p>Normal, Lambat/Oklusi, Terlalu Cepat, Tersendat, Hampir Habis — langsung dari model ESP32, dengan acknowledge & eskalasi.</p></div></div>
        <div class="eyebrow">Cara kerja</div><div class="flow"><span>Sensor tetes + load cell</span><i>→</i><span>Fitur 10 s</span><i>→</i><span>Model ML (ESP32)</span><i>→</i><span>MQTT</span><i>→</i><span>Dashboard</span><i>→</i><span>Perawat</span></div>
        <div class="eyebrow">Status infus</div><div class="flow"><span class="pill st-normal">● Normal</span><span class="pill st-waspada">▲ Waspada · Hampir habis</span><span class="pill st-kritis">⬣ Kritis · Oklusi / Terlalu cepat</span><span class="pill st-offline">○ Offline</span></div>
        <div class="disclaimer">⚠ ${DISC}</div></div></div>`;
  }};
}
function pageLogin() {
  return { mount(el) {
    el.innerHTML = `<div class="login-wrap"><div class="login-card">${BRAND}<h2 style="font-size:24px">Masuk</h2>
      <div class="field"><label>Masuk sebagai</label><select id="role"><option value="">— pilih —</option><option value="bedside">Perawat Bed</option><option value="ward">Perawat Ruangan</option></select></div>
      <div id="flds"></div><div class="err" id="err"></div><button class="btn" id="go" disabled>Masuk</button>
      <div class="small muted">Akun demo: Perawat Bed NRS-001 + BED-01 · Perawat Ruangan ADM-01 / infusense123</div>
      <a href="#/" class="small">← Kembali</a></div></div>`;
    const role = $("#role"), flds = $("#flds"), go = $("#go");
    const chk = () => go.disabled = !role.value || [...flds.querySelectorAll("input")].some(i => !i.value.trim());
    role.onchange = () => {
      flds.innerHTML = role.value === "bedside" ? `<div class="field"><label>ID Perawat</label><input id="uid" placeholder="NRS-001"></div><div class="field"><label>Kode Bed</label><input id="code" placeholder="BED-01"></div>`
        : role.value === "ward" ? `<div class="field"><label>ID Pengguna</label><input id="uid" placeholder="ADM-01"></div><div class="field"><label>Password</label><input id="pw" type="password"></div>` : "";
      flds.querySelectorAll("input").forEach(i => { i.oninput = chk; i.addEventListener("keydown", e => { if (e.key === "Enter" && !go.disabled) go.click(); }); }); chk();    };
    go.onclick = async () => {
      try {
        ME = await api("/api/login", {method: "POST", body: {role: role.value, id: $("#uid").value, bed_code: $("#code")?.value, password: $("#pw")?.value}});
        openWS(); location.hash = ME.role === "bedside" ? "#/bed" : "#/ward";
      } catch (e) { $("#err").textContent = e.message; }
    };
  }};
}

/* ---------------- router ---------------- */
async function route() {
  if (page?.unmount) page.unmount();
  const h = location.hash || "#/";
  const el = $("#app");
  if (!META) META = await api("/api/meta");
  if (h === "#/" || h === "") { page = pageLanding(); return page.mount(el); }
  if (h === "#/login") { page = pageLogin(); return page.mount(el); }
  if (!ME) { try { ME = await api("/api/me"); openWS(); } catch { location.hash = "#/login"; return; } }
  let m;
  if (ME.role === "bedside") {
    if (h === "#/setup") page = pageSetup();
    else if ((m = h.match(/^#\/bed\/(\d)$/)) && +m[1] !== ME.bed) { toast("Akses dibatasi ke bed Anda."); location.hash = "#/bed"; return; }
    else { if (h !== "#/bed") { location.hash = "#/bed"; return; } page = pageBed(ME.bed, false); }
  } else {
    if ((m = h.match(/^#\/bed\/(1)$/))) page = pageBed(+m[1], true);
    else page = ({"#/ward": pageWard, "#/monitor": pageMonitor, "#/alarms": pageAlarms, "#/analytics": pageAnalytics, "#/devices": pageDevices, "#/console": pageConsole, "#/settings": pageSettings}[h] || (() => { location.hash = "#/ward"; return null; }))();
    if (!page) return;
  }
  page.mount(el);
}
window.addEventListener("hashchange", route);
route();
