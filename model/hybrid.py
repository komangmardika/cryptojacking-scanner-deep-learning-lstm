"""Hybrid ML: Isolation Forest (tanpa label) -> skor anomali sebagai fitur -> XGBoost (berlabel) + SHAP.

Protokol evaluasi (sama untuk SEMUA model yang dilatih, termasuk LSTM pembanding):
  * 8 sesi pengembangan (train_1..train_8) -> leave-one-session-out CV -> prediksi out-of-fold (OOF)
  * ambang = F1 maksimum pada OOF (lebih kuat daripada 2 sesi validasi yang jenuh)
  * model final dilatih ulang pada ke-8 sesi, diuji SEKALI pada 5 sesi test
Output: results/hybrid/
"""
import json
import os
import sys

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_recall_curve, roc_curve
from xgboost import XGBClassifier

sys.path.insert(0, os.path.dirname(__file__))
import baselines as B
from dataset import DYN, ROOT, STATIC, W, get_dataset
from lstm import MinerLSTM, Scaler, predict
from metrics import best_threshold, core_metrics, latency, scenario_metrics

OUT = os.path.join(ROOT, "results", "hybrid")
os.makedirs(OUT, exist_ok=True)
SEEDS = [0, 1, 2]
LOGF = None
CPU = DYN.index("cpu_pct")
NTHR = DYN.index("n_threads")


def log(*a):
    global LOGF
    if LOGF is None:
        LOGF = open(os.path.join(OUT, "log.txt"), "w")
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    LOGF.write(s + "\n")
    LOGF.flush()


# ---------------------------------------------------------------- fitur
def eng_features(X):
    """Fitur rekayasa yang menangkap 'ritme' miner: CPU stabil, aktif terus, beban per thread."""
    cpu = X[:, :, CPU]
    mu, sd = cpu.mean(1), cpu.std(1)
    c0 = cpu - mu[:, None]
    ac1 = (c0[:, 1:] * c0[:, :-1]).mean(1) / (sd ** 2 + 1e-6)
    t = np.arange(X.shape[1]) - (X.shape[1] - 1) / 2
    slope = (c0 * t).sum(1) / (t ** 2).sum()
    return np.c_[sd / (mu + 1.0), (cpu > 5).mean(1), ac1, slope, mu / (X[:, :, NTHR].mean(1) + 1e-6)]


ENG_NAMES = ["cpu_cv", "cpu_active_frac", "cpu_autocorr1", "cpu_slope", "cpu_per_thread"]


def tab_features(X, S):
    return np.hstack([B.agg_features(X, S), eng_features(X)])


TAB_NAMES = B.agg_names() + ENG_NAMES


class HybridDetector:
    """Tahap 1: Isolation Forest dilatih pada perilaku normal -> skor anomali.
    Tahap 2: XGBoost memakai fitur tabular + skor anomali.
    Tahap 3: SHAP menjelaskan tiap keputusan."""

    def __init__(self, seed=0):
        self.seed = seed

    def fit(self, X, S, y):
        F = tab_features(X, S)
        self.iso = IsolationForest(n_estimators=300, random_state=self.seed).fit(F[y == 0])
        F2 = np.c_[F, -self.iso.score_samples(F)]
        self.xgb = XGBClassifier(n_estimators=400, max_depth=5, learning_rate=0.05, subsample=0.8,
                                 colsample_bytree=0.8, min_child_weight=2, eval_metric="aucpr",
                                 scale_pos_weight=float((y == 0).sum() / max(1, (y == 1).sum())),
                                 random_state=self.seed, n_jobs=8)
        self.xgb.fit(F2, y)
        return self

    def features(self, X, S):
        F = tab_features(X, S)
        return np.c_[F, -self.iso.score_samples(F)]

    def predict_proba(self, X, S):
        return self.xgb.predict_proba(self.features(X, S))[:, 1]

    names = TAB_NAMES + ["iforest_anomaly_score"]


# ---------------------------------------------------------------- model-model
def fit_predict(name, Xa, Sa, ya, Xb, Sb, seed):
    """Melatih model `name` pada (a), mengembalikan (skor pada b, objek model)."""
    if name == "IsolationForest":
        iso = IsolationForest(n_estimators=300, random_state=seed).fit(tab_features(Xa[ya == 0], Sa[ya == 0]))
        return -iso.score_samples(tab_features(Xb, Sb)), iso
    if name == "RandomForest":
        rf = RandomForestClassifier(n_estimators=300, min_samples_leaf=2, class_weight="balanced",
                                    n_jobs=-1, random_state=seed).fit(tab_features(Xa, Sa), ya)
        return rf.predict_proba(tab_features(Xb, Sb))[:, 1], rf
    if name == "XGBoost":
        xg = XGBClassifier(n_estimators=400, max_depth=5, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
                           min_child_weight=2, scale_pos_weight=float((ya == 0).sum() / max(1, ya.sum())),
                           random_state=seed, n_jobs=8).fit(tab_features(Xa, Sa), ya)
        return xg.predict_proba(tab_features(Xb, Sb))[:, 1], xg
    if name == "Hybrid (IF+XGB)":
        h = HybridDetector(seed).fit(Xa, Sa, ya)
        return h.predict_proba(Xb, Sb), h
    if name == "LSTM (DL)":
        m, sc = train_lstm_fixed(Xa, Sa, ya, seed)
        return predict(m, sc, Xb, Sb), (m, sc)
    raise ValueError(name)


def train_lstm_fixed(X, S, y, seed, epochs=8):
    """LSTM dua cabang, jumlah epoch tetap (tanpa early stopping, agar adil di CV)."""
    torch.manual_seed(seed)
    np.random.seed(seed)
    sc = Scaler().fit(X)
    model = MinerLSTM(X.shape[-1], S.shape[-1])
    opt = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    lossf = nn.BCEWithLogitsLoss(pos_weight=torch.tensor((y == 0).sum() / max(1, y.sum()), dtype=torch.float32))
    xt, st, yt = map(torch.tensor, (sc(X), S.astype(np.float32), y.astype(np.float32)))
    for _ in range(epochs):
        model.train()
        perm = torch.randperm(len(yt))
        for i in range(0, len(perm), 256):
            b = perm[i:i + 256]
            opt.zero_grad()
            lossf(model(xt[b], st[b]), yt[b]).backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
    return model, sc


MODELS = ["IsolationForest", "RandomForest", "XGBoost", "Hybrid (IF+XGB)", "LSTM (DL)"]


def main():
    X, S, meta = get_dataset()
    meta = meta.reset_index(drop=True)
    y = meta.y.to_numpy()
    dev = (meta.split != "test").to_numpy()
    te = ~dev
    sess = meta.session.to_numpy()
    mt = meta[te].reset_index(drop=True)
    dev_sessions = sorted(set(sess[dev]))
    log("dev sessions:", dev_sessions, "| windows dev", dev.sum(), "test", te.sum())

    results, scores, oof_all = {}, {}, {}

    def evaluate(p_test, thr):
        m = core_metrics(y[te], p_test, thr)
        m["threshold"] = float(thr)
        m["scenarios"] = scenario_metrics(mt, p_test, thr)
        m["latency"] = latency(mt, p_test, thr)
        return m

    for name, fn in [("Rule-CPU>50%", B.rule_cpu), ("Rule-Masquerade", B.rule_masquerade)]:
        p = fn(X[te], S[te])
        results[name], scores[name] = evaluate(p, 0.5), p

    final_models = {}
    for name in MODELS:
        # 1) leave-one-session-out -> OOF per seed -> ambang masing-masing seed
        idx_dev = np.flatnonzero(dev)
        seeds_to_run = SEEDS if name != "IsolationForest" else [0]
        oof_per_seed = np.zeros((len(seeds_to_run), dev.sum()))
        for s_out in dev_sessions:
            a = idx_dev[sess[idx_dev] != s_out]
            b = idx_dev[sess[idx_dev] == s_out]
            for k, seed in enumerate(seeds_to_run):
                pb, _ = fit_predict(name, X[a], S[a], y[a], X[b], S[b], seed=seed)
                oof_per_seed[k, np.searchsorted(idx_dev, b)] = pb
        thrs = [best_threshold(y[dev], oof_per_seed[k]) for k in range(len(seeds_to_run))]
        oof_m = core_metrics(y[dev], oof_per_seed[0], thrs[0])
        oof_all[name] = {
            "threshold": thrs[0],
            "thresholds_per_seed": thrs,
            "oof_f1": oof_m["f1"],
            "oof_pr_auc": oof_m.get("pr_auc"),
        }
        log(f"{name}: OOF(seed0) thr={thrs[0]:.4f} F1={oof_m['f1']:.4f} PR-AUC={oof_m.get('pr_auc', float('nan')):.4f} | all_thrs={[round(t, 4) for t in thrs]}")
        # 2) model final pada semua sesi dev, tiap seed memakai ambang OOF-nya sendiri
        runs = []
        for k, seed in enumerate(seeds_to_run):
            pt, mdl = fit_predict(name, X[dev], S[dev], y[dev], X[te], S[te], seed)
            runs.append((evaluate(pt, thrs[k]), pt, mdl))
            log(f"   seed {seed} (thr={thrs[k]:.4f}): test F1={runs[-1][0]['f1']:.4f} R={runs[-1][0]['recall']:.4f} PR-AUC={runs[-1][0].get('pr_auc', float('nan')):.4f} FPR={runs[-1][0]['fpr']:.5f}")
        results[name] = runs[0][0]          # seed 0 untuk rincian per-skenario; mean±std 3 seed selalu dilaporkan
        results[name]["per_seed"] = [
            {k: r[0][k] for k in ("precision", "recall", "f1", "fpr", "roc_auc", "pr_auc", "threshold") if k in r[0]}
            for r in runs
        ]
        results[name]["seeds"] = {k: {"mean": float(np.mean([r[0][k] for r in runs])), "std": float(np.std([r[0][k] for r in runs]))}
                                  for k in ("precision", "recall", "f1", "fpr", "roc_auc", "pr_auc")}
        scores[name] = runs[0][1]
        for k, seed in enumerate(seeds_to_run):
            scores[f"{name}__seed{seed}"] = runs[k][1]
        final_models[name] = runs[0][2]

    hyb = final_models["Hybrid (IF+XGB)"]
    joblib.dump({"model": hyb, "threshold": results["Hybrid (IF+XGB)"]["threshold"], "dyn": DYN, "static": STATIC, "W": W,
                 "names": HybridDetector.names}, os.path.join(ROOT, "results", "model_hybrid.joblib"))
    rf_mdl = final_models["RandomForest"]
    joblib.dump({"model": rf_mdl, "threshold": results["RandomForest"]["threshold"], "dyn": DYN, "static": STATIC, "W": W,
                 "names": TAB_NAMES}, os.path.join(ROOT, "results", "model_rf.joblib"))

    # SHAP global untuk Hybrid
    import shap
    rng = np.random.default_rng(0)
    Xt, St = X[te], S[te]
    pick = np.r_[np.flatnonzero(y[te] == 1), rng.choice(np.flatnonzero(y[te] == 0), 3000, replace=False)]
    F = hyb.features(Xt[pick], St[pick])
    sv = shap.TreeExplainer(hyb.xgb).shap_values(F)
    mean_abs = np.abs(sv).mean(0)
    order = np.argsort(-mean_abs)[:20]
    shap_top = {HybridDetector.names[i]: float(mean_abs[i]) for i in order}
    # kontribusi SHAP untuk jendela miner yang sedang berhenti (S3)
    mt_pick = mt.iloc[pick].reset_index(drop=True)
    pz = mt_pick.paused.to_numpy() & (mt_pick.y == 1).to_numpy()
    shap_paused = {HybridDetector.names[i]: float(sv[pz].mean(0)[i]) for i in np.argsort(-np.abs(sv[pz]).mean(0))[:10]} if pz.any() else {}
    results["_explain"] = {"hybrid_shap_top": shap_top, "hybrid_shap_paused_mean": shap_paused}
    results["_oof"] = oof_all
    results["_sensitivity_thr_0.5"] = {
        n: {
            "seed0": {k: v for k, v in core_metrics(y[te], scores[n], 0.5).items() if k in ("precision", "recall", "f1", "fpr")},
            "mean_f1": float(np.mean([core_metrics(y[te], scores[f"{n}__seed{s}"], 0.5)["f1"] for s in SEEDS])),
            "std_f1": float(np.std([core_metrics(y[te], scores[f"{n}__seed{s}"], 0.5)["f1"] for s in SEEDS])),
        }
        for n in ("RandomForest", "XGBoost", "Hybrid (IF+XGB)", "LSTM (DL)")
    }
    results["_cost"] = cost(final_models, X[te][:5000], S[te][:5000])
    json.dump(results, open(os.path.join(OUT, "metrics.json"), "w"), indent=1, default=float)
    np.savez_compressed(os.path.join(OUT, "test_scores.npz"), **scores)
    plots(results, scores, mt, sv, F)
    table(results)


def cost(models, X, S):
    """Waktu inferensi per 1000 jendela (CPU laptop) dan ukuran model."""
    import time, pickle
    out = {}
    for n, m in models.items():
        t = time.perf_counter()
        if n == "LSTM (DL)":
            predict(m[0], m[1], X, S)
            size = sum(p.numel() for p in m[0].parameters()) * 4
        elif n == "IsolationForest":
            m.score_samples(tab_features(X, S))
            size = len(pickle.dumps(m))
        elif n == "Hybrid (IF+XGB)":
            m.predict_proba(X, S)
            size = len(pickle.dumps(m))
        else:
            m.predict_proba(tab_features(X, S))
            size = len(pickle.dumps(m))
        out[n] = {"ms_per_1000_windows": (time.perf_counter() - t) * 1000 / len(X) * 1000, "model_kb": size / 1024}
    return out


def table(results):
    rows = []
    for name, m in results.items():
        if name.startswith("_"):
            continue
        sc = m["scenarios"]
        rows.append({"model": name, "thr": m["threshold"], "P": m["precision"], "R": m["recall"], "F1": m["f1"], "FPR": m["fpr"],
                     "ROC-AUC": m.get("roc_auc", np.nan), "PR-AUC": m.get("pr_auc", np.nan),
                     **{k: v["recall"] for k, v in sc.items() if k.startswith(("S1", "S2", "S3", "S4"))},
                     "FPR_heavy": sc["S5_fpr_benign_heavy"]["fpr"], "FP_procs": ",".join(sc["S5_false_positive_processes"]),
                     "det_inst": f"{m['latency']['detected_instances']}/{m['latency']['instances']}",
                     "lat_med_s": m["latency"]["median_s"]})
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT, "summary_table.csv"), index=False)
    log(df.drop(columns=["FP_procs"]).round(3).to_string(index=False))
    log(df[["model", "FP_procs"]].to_string(index=False))


def plots(results, scores, mt, sv, F):
    import shap
    y = mt.y.to_numpy()
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    for name in ("IsolationForest", "RandomForest", "XGBoost", "Hybrid (IF+XGB)", "LSTM (DL)"):
        p = scores[name]
        f, t, _ = roc_curve(y, p)
        lw = 1.8 if name in ("RandomForest", "LSTM (DL)") else 1.2
        ax[0].plot(f, t, label=f"{name} ({results[name]['roc_auc']:.3f})", lw=lw)
        pr, rc, _ = precision_recall_curve(y, p)
        ax[1].plot(rc, pr, label=f"{name} ({results[name]['pr_auc']:.3f})", lw=lw)
    ax[0].set(xlabel="False positive rate", ylabel="True positive rate", title="Kurva ROC pada data uji (seed 0)", xscale="log", xlim=(1e-4, 1))
    ax[1].set(xlabel="Recall", ylabel="Precision", title="Kurva Precision-Recall pada data uji (seed 0)")
    for a in ax:
        a.legend(fontsize=8)
        a.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "roc_pr.png"), dpi=150)

    keys = ["S1_full_cpu", "S2_throttle_50", "S2_throttle_25", "S2_throttle_10", "S3_paused_login",
            "S4_kernel_name", "S4_service_fileless", "S4_service_installed"]
    models = [k for k in results if not k.startswith("_")]
    fig, ax = plt.subplots(figsize=(12, 4.6))
    wd = 0.8 / len(models)
    for i, mname in enumerate(models):
        v = [results[mname]["scenarios"][k]["recall"] or 0 for k in keys]
        ax.bar(np.arange(len(keys)) + i * wd, v, wd, label=mname)
    ax.set_xticks(np.arange(len(keys)) + 0.4 - wd / 2, [k.replace("_", "\n", 1) for k in keys], fontsize=8)
    ax.set(ylabel="Recall (detection rate)", title="Detection rate per skenario pada data uji (seed 0)", ylim=(0, 1.12))
    ax.legend(fontsize=8, ncol=4, loc="upper center")
    ax.grid(axis="y", alpha=.3)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "scenario_recall.png"), dpi=150)

    for mkey, fname, title in [
        ("Hybrid (IF+XGB)", "confusion_hybrid.png", "Confusion matrix Hybrid (test)"),
        ("RandomForest", "confusion_rf.png", "Confusion matrix Random Forest (test)"),
    ]:
        m = results[mkey]
        cm = np.array([[m["tn"], m["fp"]], [m["fn"], m["tp"]]])
        fig, ax = plt.subplots(figsize=(4, 3.6))
        ax.imshow(cm, cmap="Blues", vmax=cm.max() * 1.6)
        for (i, j), v in np.ndenumerate(cm):
            ax.text(j, i, f"{v}", ha="center", va="center")
        ax.set(xticks=[0, 1], yticks=[0, 1], xticklabels=["benign", "miner"], yticklabels=["benign", "miner"],
               xlabel="Prediksi", ylabel="Aktual", title=title)
        fig.tight_layout()
        fig.savefig(os.path.join(OUT, fname), dpi=150)

    plt.figure()
    shap.summary_plot(sv, F, feature_names=HybridDetector.names, max_display=15, show=False, plot_size=(8, 6))
    plt.title("SHAP Hybrid (IF+XGB): kontribusi fitur pada data uji")
    plt.tight_layout()
    plt.savefig(os.path.join(OUT, "shap_summary.png"), dpi=150)
    plt.close("all")

    # timeline miner yang berhenti saat login: RF vs Hybrid vs LSTM (dengan ambang masing-masing)
    cand = mt[(mt.y == 1) & mt.login_pause]
    s, mid = cand.iloc[0][["session", "miner_id"]]
    g = mt[(mt.session == s) & (mt.miner_id == mid)].sort_values("t_end")
    t = g.t_end - g.t_first.min()
    fig, ax = plt.subplots(figsize=(9.5, 3.8))
    ax.plot(t, g.cpu_mean, color="#4B5563", lw=1.4, label="CPU % (rata-rata jendela)")
    ax2 = ax.twinx()
    for n, c, ls in [("RandomForest", "#1D4ED8", "-."), ("Hybrid (IF+XGB)", "#DC2626", "-"), ("LSTM (DL)", "#D97706", "--")]:
        thr_n = results[n]["threshold"]
        ax2.plot(t, scores[n][g.index], color=c, ls=ls, lw=1.5, label=f"skor {n} (ambang {thr_n:.3f})")
        ax2.axhline(thr_n, color=c, ls=":", lw=0.9, alpha=0.7)
    pz = g.paused.to_numpy()
    ax.fill_between(t, 0, 1, where=pz, transform=ax.get_xaxis_transform(), color="gold", alpha=0.22, lw=0, label="admin login (miner berhenti)")
    ax.set(xlabel="detik sejak proses muncul", ylabel="CPU %", title=f"{g.comm.iloc[0]} ({s}/{mid}, duty {g.duty.iloc[0]}%)")
    ax2.set(ylabel="skor probabilitas", ylim=(-0.03, 1.05))
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="lower left", fontsize=7.5, framealpha=0.9)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "timeline_example.png"), dpi=150)


if __name__ == "__main__":
    import hybrid  # agar kelas tersimpan sebagai hybrid.HybridDetector (bisa dimuat detektor)
    hybrid.main()
