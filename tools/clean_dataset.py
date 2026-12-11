"""Bersihkan data/dataset.csv -> data/dataset_clean.csv (file asli tidak diubah).

Langkah:
1. Buang sesi gagal (DROP_SESSIONS).
2. Koreksi kalibrasi berat. Data direkam dengan kalibrasi sementara (scale 420,
   dua offset karena ada tare di jeda 01:12-01:19). Nilai dikembalikan ke hx_raw
   lalu dikonversi dengan kalibrasi final (tare 197375, scale -697.891), sama
   dengan yang dipakai firmware saat inference live.
3. weight_slope: pakai nilai firmware (dikonversi) bila wajar. Bila tidak wajar
   (regresi 180 s firmware ikut menghitung guncangan sebelum sesi), hitung ulang
   dengan regresi linear atas weight_remaining di dalam sesi saja. Window yang
   belum punya >= MIN_PTS titik dalam sesi dibuang.
4. flow_ratio dihitung ulang dengan rumus firmware: flow_drip / (-weight_slope).
"""
import csv
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
SRC, DST = DATA / "dataset.csv", DATA / "dataset_clean.csv"

DROP_SESSIONS = {"S005"}            # tetesan berhenti di tengah sesi, bukan hampir habis
OLD_SCALE = 420.0
OLD_OFFSET = {s: 6560.0 for s in ("S001", "S002", "S003", "S004", "S005")}
OLD_OFFSET_DEFAULT = -132400.0      # S006 dst (tare di jeda 01:12-01:19)
NEW_OFFSET, NEW_SCALE = 197375.0, -697.891
MIN_PTS = 3
CALIBRATED_FROM = 16               # S016 dst direkam dengan kalibrasi final: nilai dipakai apa adanya


def calibrated(sid):
    return int(sid[1:]) >= CALIBRATED_FROM


def to_true(w_old, sid):
    if calibrated(sid):
        return w_old
    raw = OLD_SCALE * w_old + OLD_OFFSET.get(sid, OLD_OFFSET_DEFAULT)
    return (raw - NEW_OFFSET) / NEW_SCALE


def slope_ok(slope, flow_drip):
    flow_w = -slope                 # ml/menit, positif saat cairan keluar
    return -1.5 <= flow_w <= 2 * flow_drip + 2


def regress(pts):
    n = len(pts)
    mt = sum(t for t, _ in pts) / n
    mw = sum(w for _, w in pts) / n
    sxx = sum((t - mt) ** 2 for t, _ in pts)
    return sum((t - mt) * (w - mw) for t, w in pts) / sxx if sxx else 0.0


def main():
    rows = list(csv.DictReader(open(SRC, newline="")))
    fields = list(rows[0].keys()) + ["slope_method"]
    out, stats = [], {"drop_session": 0, "fw": 0, "regresi": 0, "drop_window": 0}
    by_sess = {}
    for r in rows:
        by_sess.setdefault(r["session_id"], []).append(r)

    for sid, rs in by_sess.items():
        if sid in DROP_SESSIONS:
            stats["drop_session"] += len(rs)
            continue
        rs.sort(key=lambda r: int(r["window_idx"]))
        hist = []
        for r in rs:
            w = to_true(float(r["weight_remaining"]), sid)
            t_min = float(r["device_ts"]) / 60.0
            hist.append((t_min, w))
            slope = float(r["weight_slope"]) * (1.0 if calibrated(sid) else OLD_SCALE / NEW_SCALE)
            fd = float(r["flow_drip"])
            if slope_ok(slope, fd):
                method = "firmware"
                stats["fw"] += 1
            elif len(hist) >= MIN_PTS:
                slope = regress(hist)
                method = "regresi_sesi"
                stats["regresi"] += 1
            else:
                stats["drop_window"] += 1
                continue
            fw = -slope
            r = dict(r)
            r["weight_remaining"] = round(w, 2)
            r["weight_slope"] = round(slope, 3)
            r["flow_ratio"] = round(fd / fw, 3) if fw > 0.05 else 0
            r["slope_method"] = method
            out.append(r)

    with open(DST, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fields)
        wr.writeheader()
        wr.writerows(out)

    count = {}
    for r in out:
        count[r["label"]] = count.get(r["label"], 0) + 1
    print(f"{len(rows)} baris -> {len(out)} baris, {len({r['session_id'] for r in out})} sesi")
    print("rincian:", stats)
    print("per kelas:", count)
    print("tersimpan:", DST)


if __name__ == "__main__":
    sys.exit(main())
