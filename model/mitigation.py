"""Evaluasi adil lapisan mitigasi (M1 state per proses, M2 alert tingkat-2, dan uji negatif ensemble).

Penomoran konsisten dengan arsitektur dan laporan:
  M1  State per proses (latching): sekali terdeteksi di tingkat-1, tetap ditandai sampai proses keluar.
      Diuji secara ADIL pada semua model terawasi (Random Forest, XGBoost, Hybrid, LSTM) di semua seed.
  M2  Alert tingkat-2 dari aturan masquerade (triase analis untuk miner yang berhenti sebelum terdeteksi).
  *   Ensemble 3 seed LSTM juga diuji secara terpisah (dilaporkan sebagai hasil negatif).

Output: results/mitigation/
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import baselines as B
import hybrid as H
from dataset import ROOT, get_dataset
from lstm import predict
from metrics import best_threshold, core_metrics, latency, scenario_metrics

OUT = os.path.join(ROOT, "results", "mitigation")
os.makedirs(OUT, exist_ok=True)
SEEDS = [0, 1, 2]


def latch(meta, pred):
    """M1: per proses (sesi, pid, comm), prediksi = 'pernah alert sampai jendela ini'."""
    out = np.zeros(len(pred), bool)
    for _, g in meta.groupby(["session", "pid", "comm"]).groups.items():
        idx = np.asarray(sorted(g, key=lambda i: meta.t_end.iat[i]))
        out[idx] = np.maximum.accumulate(pred[idx].astype(bool))
    return out


def summarize(mt, y, pred_bool, score=None):
    p = pred_bool.astype(float)
    m = core_metrics(y, p, 0.5)
    if score is not None:
        from sklearn.metrics import average_precision_score, roc_auc_score
        m["roc_auc"], m["pr_auc"] = float(roc_auc_score(y, score)), float(average_precision_score(y, score))
    m["scenarios"] = scenario_metrics(mt, p, 0.5)
    m["latency"] = latency(mt, p, 0.5)
    return m


def main():
    X, S, meta = get_dataset()
    meta = meta.reset_index(drop=True)
    y = meta.y.to_numpy()
    dev = (meta.split != "test").to_numpy()
    te = ~dev
    sess = meta.session.to_numpy()
    mt = meta[te].reset_index(drop=True)
    yt = y[te]
    idx_dev = np.flatnonzero(dev)
    dev_sessions = sorted(set(sess[dev]))

    # Muat skor dan ambang per seed dari results/hybrid/ agar 100% konsisten dengan tabel utama
    hyb_metrics = json.load(open(os.path.join(ROOT, "results", "hybrid", "metrics.json")))
    hyb_scores = np.load(os.path.join(ROOT, "results", "hybrid", "test_scores.npz"))
    rule = B.rule_masquerade(X[te], S[te]).astype(bool)

    res = {"models_with_M1": {}}
    for mname in ("RandomForest", "XGBoost", "Hybrid (IF+XGB)", "LSTM (DL)"):
        thrs = hyb_metrics["_oof"][mname]["thresholds_per_seed"]
        per_seed = []
        for k, seed in enumerate(SEEDS):
            p = hyb_scores[f"{mname}__seed{seed}"]
            raw_pred = p >= thrs[k]
            m1_pred = latch(mt, raw_pred)
            s_raw = summarize(mt, yt, raw_pred, p)
            s_m1 = summarize(mt, yt, m1_pred)
            per_seed.append({
                "seed": seed,
                "threshold": thrs[k],
                "raw": {key: s_raw[key] for key in ("precision", "recall", "f1", "fpr", "pr_auc")},
                "M1": {
                    **{key: s_m1[key] for key in ("precision", "recall", "f1", "fpr", "tp", "fp", "fn", "tn")},
                    "S2_10": s_m1["scenarios"]["S2_throttle_10"]["recall"],
                    "S3_login": s_m1["scenarios"]["S3_paused_login"]["recall"],
                    "S4_inst": s_m1["scenarios"]["S4_service_installed"]["recall"],
                    "fp_procs": s_m1["scenarios"]["S5_false_positive_processes"],
                    "detected": s_m1["latency"]["detected_instances"],
                },
            })
        res["models_with_M1"][mname] = {
            "per_seed": per_seed,
            "M1_mean": {
                k: {"mean": float(np.mean([r["M1"][k] for r in per_seed])),
                    "std": float(np.std([r["M1"][k] for r in per_seed]))}
                for k in ("precision", "recall", "f1", "fpr", "S2_10", "S3_login", "S4_inst")
            },
        }

    # Uji negatif: Ensemble 3 seed LSTM (ambang OOF ensemble dari CV)
    oof_lstm = np.zeros((len(SEEDS), dev.sum()))
    for s_out in dev_sessions:
        a = idx_dev[sess[idx_dev] != s_out]
        b = idx_dev[sess[idx_dev] == s_out]
        for k, seed in enumerate(SEEDS):
            m, sc = H.train_lstm_fixed(X[a], S[a], y[a], seed)
            oof_lstm[k, np.searchsorted(idx_dev, b)] = predict(m, sc, X[b], S[b])
    thr_ens = best_threshold(y[dev], oof_lstm.mean(0))
    ens_scores = np.mean([hyb_scores[f"LSTM (DL)__seed{s}"] for s in SEEDS], axis=0)
    res["lstm_ensemble_3seed"] = {
        "threshold": thr_ens,
        **summarize(mt, yt, ens_scores >= thr_ens, ens_scores),
    }

    # M2 (alert tingkat-2 = rule masquerade di luar tingkat-1 + M1) untuk RF dan LSTM (seed 0)
    res["tier2_info"] = {}
    for mname in ("RandomForest", "LSTM (DL)"):
        thr0 = hyb_metrics["_oof"][mname]["thresholds_per_seed"][0]
        p_m1 = latch(mt, hyb_scores[f"{mname}__seed0"] >= thr0)
        tier2_only = rule & ~p_m1
        res["tier2_info"][mname] = {
            "windows_tier2_only": int(tier2_only.sum()),
            "tier2_only_true_miner": int((tier2_only & (yt == 1)).sum()),
            "tier2_only_benign": int((tier2_only & (yt == 0)).sum()),
            "tier2_benign_processes": sorted(set(mt.comm[tier2_only & (yt == 0)])),
        }

    json.dump(res, open(os.path.join(OUT, "metrics.json"), "w"), indent=1, default=float)

    rows = []
    for mname in ("RandomForest", "XGBoost", "Hybrid (IF+XGB)", "LSTM (DL)"):
        r0 = res["models_with_M1"][mname]["per_seed"][0]
        mm = res["models_with_M1"][mname]["M1_mean"]
        rows.append({
            "model": mname,
            "raw_F1_s0": r0["raw"]["f1"],
            "M1_F1_s0": r0["M1"]["f1"],
            "M1_F1_mean": mm["f1"]["mean"],
            "M1_F1_std": mm["f1"]["std"],
            "M1_FPR_mean": mm["fpr"]["mean"],
            "M1_S3_s0": r0["M1"]["S3_login"],
            "M1_S4_inst_s0": r0["M1"]["S4_inst"],
            "det_s0": f"{r0['M1']['detected']}/13",
        })
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT, "summary.csv"), index=False)
    print(df.round(4).to_string(index=False))
    ens = res["lstm_ensemble_3seed"]
    print(f"LSTM Ensemble 3-seed (tanpa M1): P={ens['precision']:.4f} R={ens['recall']:.4f} F1={ens['f1']:.4f} PR-AUC={ens['pr_auc']:.4f} S3={ens['scenarios']['S3_paused_login']['recall']:.4f}")
    print("Tier-2:", res["tier2_info"])

    # Grafik perbandingan F1 sebelum vs sesudah M1 (rata-rata 3 seed) untuk semua model
    models = ["RandomForest", "XGBoost", "Hybrid (IF+XGB)", "LSTM (DL)"]
    raw_means = [hyb_metrics[m]["seeds"]["f1"]["mean"] for m in models]
    raw_stds = [hyb_metrics[m]["seeds"]["f1"]["std"] for m in models]
    m1_means = [res["models_with_M1"][m]["M1_mean"]["f1"]["mean"] for m in models]
    m1_stds = [res["models_with_M1"][m]["M1_mean"]["f1"]["std"] for m in models]

    x = np.arange(len(models))
    w = 0.35
    fig, ax = plt.subplots(figsize=(8.2, 4.0))
    ax.bar(x - w / 2, raw_means, w, yerr=raw_stds, capsize=4, label="Tanpa M1 (jendela tunggal)", color="#94A3B8")
    ax.bar(x + w / 2, m1_means, w, yerr=m1_stds, capsize=4, label="Dengan M1 (state per proses)", color="#1D4ED8")
    for i, (r, m1) in enumerate(zip(raw_means, m1_means)):
        ax.text(i - w / 2, r + 0.025, f"{r:.3f}", ha="center", fontsize=8)
        ax.text(i + w / 2, m1 + 0.025, f"{m1:.3f}", ha="center", fontsize=8, weight="bold")
    ax.set_xticks(x, models, fontsize=9)
    ax.set(ylabel="F1-score (rata-rata 3 seed ± std)", ylim=(0, 1.12),
           title="Efek lapisan M1 (state per proses) secara adil pada semua model (data uji)")
    ax.legend(fontsize=8.5, loc="lower right")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "mitigation_recall.png"), dpi=150)


if __name__ == "__main__":
    main()
