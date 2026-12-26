"""Audit shortcut learning & ablasi fitur (Arp dkk. 2022):
1. Uji aturan artefak lab statis (n_fds==4, n_sock==1, n_tcp_est==1, 4<=n_threads<=7).
2. Ablasi dengan menghapus 4 fitur footprint struktural simulator (n_fds, n_sock, n_threads, rss_mb),
   baik dengan cabang/fitur statis maupun murni dinamis, memakai protokol LOSO-CV yang sama.

Output: results/hybrid/ablation_shortcut.json dan results/hybrid/ablation_shortcut.png
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score
from xgboost import XGBClassifier

sys.path.insert(0, os.path.dirname(__file__))
import hybrid as H
from dataset import DYN, ROOT, get_dataset
from lstm import predict
from metrics import best_threshold, core_metrics

OUT = os.path.join(ROOT, "results", "hybrid")
SEEDS = [0, 1, 2]
DROP_COLS = {"n_fds", "n_sock", "n_threads", "rss_mb"}


def tab_reduced(Xa, Sa, keep_names):
    cpu_i = keep_names.index("cpu_pct")
    cpu = Xa[:, :, cpu_i]
    mu, sd = cpu.mean(1), cpu.std(1)
    c0 = cpu - mu[:, None]
    ac1 = (c0[:, 1:] * c0[:, :-1]).mean(1) / (sd ** 2 + 1e-6)
    t = np.arange(Xa.shape[1]) - (Xa.shape[1] - 1) / 2
    slope = (c0 * t).sum(1) / (t ** 2).sum()
    eng = np.c_[sd / (mu + 1.0), (cpu > 5).mean(1), ac1, slope]
    agg = np.hstack([Xa.mean(1), Xa.std(1), Xa.max(1), Xa.min(1), Xa[:, -1], Sa])
    return np.hstack([agg, eng])


def fit_predict_red(mname, Xa, Sa, ya, Xb, Sb, keep_names, seed):
    if mname == "RandomForest":
        m = RandomForestClassifier(n_estimators=300, min_samples_leaf=2, class_weight="balanced",
                                   n_jobs=-1, random_state=seed).fit(tab_reduced(Xa, Sa, keep_names), ya)
        return m.predict_proba(tab_reduced(Xb, Sb, keep_names))[:, 1]
    if mname == "XGBoost":
        m = XGBClassifier(n_estimators=400, max_depth=5, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
                          min_child_weight=2, scale_pos_weight=float((ya == 0).sum() / max(1, ya.sum())),
                          random_state=seed, n_jobs=8).fit(tab_reduced(Xa, Sa, keep_names), ya)
        return m.predict_proba(tab_reduced(Xb, Sb, keep_names))[:, 1]
    if mname == "LSTM (DL)":
        m, sc = H.train_lstm_fixed(Xa, Sa, ya, seed)
        return predict(m, sc, Xb, Sb)
    raise ValueError(mname)


def run_setting(X, S, y, sess, dev, te, keep_names, label):
    idx_dev = np.flatnonzero(dev)
    dev_sessions = sorted(set(sess[dev]))
    out = {}
    for mname in ("RandomForest", "XGBoost", "LSTM (DL)"):
        oof = np.zeros((len(SEEDS), dev.sum()))
        for s_out in dev_sessions:
            a = idx_dev[sess[idx_dev] != s_out]
            b = idx_dev[sess[idx_dev] == s_out]
            for k, seed in enumerate(SEEDS):
                oof[k, np.searchsorted(idx_dev, b)] = fit_predict_red(mname, X[a], S[a], y[a], X[b], S[b], keep_names, seed)
        thrs = [best_threshold(y[dev], oof[k]) for k in range(len(SEEDS))]
        runs = []
        for k, seed in enumerate(SEEDS):
            pt = fit_predict_red(mname, X[dev], S[dev], y[dev], X[te], S[te], keep_names, seed)
            m_oof = core_metrics(y[te], pt, thrs[k])
            m_05 = core_metrics(y[te], pt, 0.5)
            runs.append({"seed": seed, "thr_oof": thrs[k], "pr_auc": m_oof["pr_auc"],
                         "f1_oof": m_oof["f1"], "recall_oof": m_oof["recall"], "fpr_oof": m_oof["fpr"],
                         "f1_05": m_05["f1"]})
        out[mname] = {
            "per_seed": runs,
            "pr_auc_mean": float(np.mean([r["pr_auc"] for r in runs])),
            "pr_auc_std": float(np.std([r["pr_auc"] for r in runs])),
            "f1_oof_mean": float(np.mean([r["f1_oof"] for r in runs])),
            "f1_oof_std": float(np.std([r["f1_oof"] for r in runs])),
            "f1_05_mean": float(np.mean([r["f1_05"] for r in runs])),
            "f1_05_std": float(np.std([r["f1_05"] for r in runs])),
        }
        print(f"[{label}] {mname:13s} | PR-AUC={out[mname]['pr_auc_mean']:.4f}±{out[mname]['pr_auc_std']:.4f} | "
              f"F1(OOF)={out[mname]['f1_oof_mean']:.4f}±{out[mname]['f1_oof_std']:.4f} | "
              f"F1@0.5={out[mname]['f1_05_mean']:.4f}±{out[mname]['f1_05_std']:.4f}", flush=True)
    return out


def main():
    X, S, meta = get_dataset()
    meta = meta.reset_index(drop=True)
    y = meta.y.to_numpy()
    dev = (meta.split != "test").to_numpy()
    te = ~dev
    sess = meta.session.to_numpy()
    yt = y[te]
    Xt = X[te]

    # 1. Aturan artefak lab statis (tanpa CPU / tanpa deret waktu)
    nfds = np.expm1(Xt[:, :, DYN.index("n_fds")].mean(1))
    nthr = Xt[:, :, DYN.index("n_threads")].mean(1)
    ntcp = Xt[:, :, DYN.index("n_tcp_est")].mean(1)
    nsock = Xt[:, :, DYN.index("n_sock")].mean(1)
    art_rule = (np.abs(nfds - 4.0) < 0.1) & (nsock == 1.0) & (ntcp == 1.0) & (nthr >= 4.0) & (nthr <= 7.0)
    artifact_check = {
        "rule": "n_fds==4 & n_sock==1 & n_tcp_est==1 & 4<=n_threads<=7",
        "precision": float(precision_score(yt, art_rule)),
        "recall": float(recall_score(yt, art_rule)),
        "f1": float(f1_score(yt, art_rule)),
        "fp": int((art_rule & (yt == 0)).sum()),
        "fn": int((~art_rule & (yt == 1)).sum()),
    }
    print("Artifact rule check:", artifact_check, flush=True)

    # 2. Ablasi tanpa 4 fitur footprint struktural simulator
    keep_idx = [i for i, c in enumerate(DYN) if c not in DROP_COLS]
    keep_names = [DYN[i] for i in keep_idx]
    Xr = X[:, :, keep_idx]
    S_zero = np.zeros((len(S), 1), dtype=np.float32)

    res = {
        "dropped_features": sorted(DROP_COLS),
        "remaining_dyn_features": keep_names,
        "artifact_rule_check": artifact_check,
        "no_footprint_with_static": run_setting(Xr, S, y, sess, dev, te, keep_names, "no_footprint+static"),
        "no_footprint_dyn_only": run_setting(Xr, S_zero, y, sess, dev, te, keep_names, "no_footprint_dyn_only"),
    }
    json.dump(res, open(os.path.join(OUT, "ablation_shortcut.json"), "w"), indent=1)

    # Plot PR-AUC di 3 konfigurasi fitur: Penuh vs Tanpa Footprint (+Statis) vs Tanpa Footprint (Dinamis Saja)
    full_m = json.load(open(os.path.join(OUT, "metrics.json")))
    models = ["RandomForest", "XGBoost", "LSTM (DL)"]
    cfg_labels = ["Fitur penuh\n(16 din + 14 stat)", "Tanpa footprint\n(12 din + 14 stat)", "Tanpa footprint\n(12 din saja)"]
    x = np.arange(len(cfg_labels))
    w = 0.25
    colors = {"RandomForest": "#1D4ED8", "XGBoost": "#059669", "LSTM (DL)": "#D97706"}
    fig, ax = plt.subplots(figsize=(8.6, 4.1))
    for i, m in enumerate(models):
        means = [
            full_m[m]["seeds"]["pr_auc"]["mean"],
            res["no_footprint_with_static"][m]["pr_auc_mean"],
            res["no_footprint_dyn_only"][m]["pr_auc_mean"],
        ]
        stds = [
            full_m[m]["seeds"]["pr_auc"]["std"],
            res["no_footprint_with_static"][m]["pr_auc_std"],
            res["no_footprint_dyn_only"][m]["pr_auc_std"],
        ]
        ax.bar(x + (i - 1) * w, means, w, yerr=stds, capsize=3, label=m, color=colors[m])
        for j, v in enumerate(means):
            ax.text(j + (i - 1) * w, v + stds[j] + 0.015, f"{v:.3f}", ha="center", fontsize=7.5)
    ax.set_xticks(x, cfg_labels, fontsize=8.5)
    ax.set(ylabel="PR-AUC (rata-rata 3 seed ± std)", ylim=(0.6, 1.09),
           title="Ablasi shortcut learning: ketahanan PR-AUC saat fitur footprint simulator dihapus")
    ax.legend(fontsize=8.5, loc="lower left")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "ablation_shortcut.png"), dpi=150)


if __name__ == "__main__":
    main()
