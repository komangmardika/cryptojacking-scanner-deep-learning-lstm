"""Detektor real-time: membaca stream telemetri collector (CSV yang terus bertambah),
menjalankan LSTM per proses tiap STEP detik, dan mengeluarkan alert JSON beserta penjelasan.

  python detector/detect.py [--csv data/raw/telemetry_X.csv] [--once]
"""
import argparse
import glob
import json
import os
import sys
import time
from collections import defaultdict, deque

import numpy as np
import pandas as pd
import torch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "model"))
import hybrid  # noqa: E402,F401  (kelas HybridDetector untuk joblib)
from dataset import LOG_COLS  # noqa: E402
from explain import explain_alert  # noqa: E402
from lstm import MinerLSTM, Scaler, predict  # noqa: E402


def load_model(kind):
    """kind = rf (default, Random Forest + SHAP), lstm (LSTM dua cabang), atau hybrid (IF+XGBoost+SHAP)."""
    if kind == "rf":
        import joblib
        import shap
        ck = joblib.load(os.path.join(ROOT, "results", "model_rf.joblib"))
        rf = ck["model"]
        expl = shap.TreeExplainer(rf)

        def score(X, S):
            return rf.predict_proba(hybrid.tab_features(X, S))[:, 1]

        def why(X, S):
            sv = expl.shap_values(hybrid.tab_features(X, S), check_additivity=False)
            sv = sv[1][0] if isinstance(sv, list) else (sv[0, :, 1] if sv.ndim == 3 else sv[0])
            top = np.argsort(-sv)[:5]
            return [f"{ck['names'][i]} (+{sv[i]:.2f})" for i in top if sv[i] > 0]
        return score, why, ck
    if kind == "hybrid":
        import joblib
        import shap
        ck = joblib.load(os.path.join(ROOT, "results", "model_hybrid.joblib"))
        h = ck["model"]
        expl = shap.TreeExplainer(h.xgb)

        def score(X, S):
            return h.predict_proba(X, S)

        def why(X, S):
            sv = expl.shap_values(h.features(X, S))[0]
            top = np.argsort(-sv)[:5]
            return [f"{ck['names'][i]} (+{sv[i]:.2f})" for i in top if sv[i] > 0]
        return score, why, ck
    ens_path = os.path.join(ROOT, "results", "model_lstm_ensemble.pt")
    ck = torch.load(ens_path if os.path.exists(ens_path) else os.path.join(ROOT, "results", "model_lstm.pt"), weights_only=False)
    members = []
    for st in ck.get("members", [ck]):                 # opsional: ensemble beberapa seed (diuji, tidak membantu)
        m = MinerLSTM(len(ck["dyn"]), len(ck["static"]))
        m.load_state_dict(st["state"])
        sc = Scaler()
        sc.mu, sc.sd = st["mu"], st["sd"]
        members.append((m, sc))
    return (lambda X, S: np.mean([predict(m, sc, X, S) for m, sc in members], 0)), (lambda X, S: []), ck


def featurize(df):
    df = df.copy()
    df["pkg_owned_yes"] = (df.pkg_owned == 1).astype(int)
    df["pkg_owned_no"] = (df.pkg_owned == 0).astype(int)
    df["pkg_owned_unknown"] = (df.pkg_owned == -1).astype(int)
    df["uid0"] = (df.uid.astype(str) == "0").astype(int)
    df["exe"] = df.exe.fillna("")
    return df


def follow(path):
    """Generator: menghasilkan DataFrame baris baru dari CSV yang terus ditulis."""
    with open(path) as f:
        header = f.readline().strip().split(",")
        buf = ""
        while True:
            chunk = f.read()
            if not chunk:
                yield None
                continue
            buf += chunk
            lines, buf = buf.rsplit("\n", 1) if "\n" in buf else ("", buf)
            if lines:
                from io import StringIO
                yield pd.read_csv(StringIO(lines), names=header, low_memory=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--step", type=float, default=5.0)
    ap.add_argument("--once", action="store_true", help="proses file sekali lalu keluar (offline replay)")
    ap.add_argument("--model", choices=["rf", "lstm", "hybrid"], default="rf")
    ap.add_argument("--ttl", type=float, default=60.0, help="bersihkan state PID tidak aktif setelah N detik")
    a = ap.parse_args()
    path = a.csv or sorted(glob.glob(os.path.join(ROOT, "data", "raw", "*.csv")))[-1]
    score_fn, why_fn, ck = load_model(a.model)
    DYN, STATIC, W, thr = ck["dyn"], ck["static"], ck["W"], ck["threshold"]
    bufs = defaultdict(lambda: deque(maxlen=W))
    info, alerted, last_seen = {}, set(), {}
    last_eval = 0.0
    print(f"[detector] model={a.model} | membaca {path} | W={W}s threshold={thr:.4f}", file=sys.stderr)
    iK, iD, iT = STATIC.index("kname_has_exe"), STATIC.index("exe_deleted"), STATIC.index("exe_in_tmp")
    tier2 = set()

    def cleanup_stale(now_ts):
        stale = [k for k, ts in last_seen.items() if now_ts - ts > a.ttl]
        for k in stale:
            last_seen.pop(k, None)
            bufs.pop(k, None)
            info.pop(k, None)
            alerted.discard(k)
            tier2.discard(k)

    def emit(k, tier, score, xw, sw, now_ts, extra):
        exe, cmd, parent = info[k]
        print(json.dumps({
            "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now_ts)),
            "tier": tier,
            "alert": ("Suspected cryptominer masquerading as system process" if tier == 1 else
                      "Masquerading indicators without active mining behaviour - analyst triage"),
            "pid": int(k[0]), "process_name": k[1], "cmdline": cmd, "real_exe": exe,
            "parent": parent, "score": round(float(score), 4),
            "mitre": ["T1496 Resource Hijacking", "T1036.005 Match Legitimate Name or Location"] if tier == 1
            else ["T1036.005 Match Legitimate Name or Location"],
            "evidence": explain_alert(sw, xw, DYN, STATIC), "model": a.model, **extra,
        }, ensure_ascii=False), flush=True)

    def evaluate(now_ts):
        keys = [k for k, b in bufs.items() if len(b) == W and b[-1][2] >= now_ts - 3 and k not in alerted]
        if not keys:
            return
        X = np.stack([np.stack([x for x, _, _ in bufs[k]]) for k in keys])
        S = np.stack([bufs[k][-1][1] for k in keys])
        for k, score, xw, sw in zip(keys, score_fn(X, S), X, S):
            if score >= thr:
                # tingkat-1; M1: proses tetap ditandai (tidak dinilai ulang) sampai keluar
                alerted.add(k)
                emit(k, 1, score, xw, sw, now_ts, {"shap_top_features": why_fn(xw[None], sw[None])})
            elif (sw[iK] > 0 or (sw[iD] > 0 and sw[iT] > 0)) and k not in tier2:
                # M2: indikator penyamaran tanpa perilaku miner (mis. miner sedang berhenti)
                tier2.add(k)
                emit(k, 2, score, xw, sw, now_ts, {})

    for new in follow(path):
        if new is None:
            if a.once:
                break
            time.sleep(1)
            continue
        new = featurize(new)
        for c in LOG_COLS:
            new[c] = np.log1p(new[c].clip(lower=0))
        for ts, grp in new.groupby("ts", sort=True):      # proses per detik (live maupun replay)
            for r in grp.itertuples(index=False):
                k = (r.pid, r.comm)
                bufs[k].append((np.array([getattr(r, c) for c in DYN], np.float32),
                                np.array([getattr(r, c) for c in STATIC], np.float32), r.ts))
                info[k] = (r.exe, r.cmdline0, r.parent_comm)
                last_seen[k] = float(r.ts)
            now_ts = float(ts)
            if now_ts - last_eval < a.step:
                continue
            last_eval = now_ts
            cleanup_stale(now_ts)
            evaluate(now_ts)

if __name__ == "__main__":
    main()
