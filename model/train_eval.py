"""Melatih LSTM + pembanding, mengevaluasi skenario S1-S5, menyimpan metrik, grafik, dan model."""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from sklearn.metrics import (average_precision_score, confusion_matrix, f1_score,
                             precision_recall_curve, precision_score, recall_score,
                             roc_auc_score, roc_curve)

sys.path.insert(0, os.path.dirname(__file__))
import baselines as B
from dataset import DYN, ROOT, STATIC, W, get_dataset
from explain import permutation_importance, rf_shap
from lstm import predict, train_lstm
from metrics import best_threshold, core_metrics, latency, scenario_metrics

RES = os.path.join(ROOT, "results")
os.makedirs(RES, exist_ok=True)
SEEDS = [0, 1, 2]
LOG = open(os.path.join(RES, "train_log.txt"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOG.write(s + "\n")
    LOG.flush()


def main():
    X, S, meta = get_dataset(cache="--rebuild" not in sys.argv)
    meta = meta.reset_index(drop=True)
    tr, va, te = (meta.split == "train").to_numpy(), (meta.split == "val").to_numpy(), (meta.split == "test").to_numpy()
    y = meta.y.to_numpy()
    mt = meta[te].reset_index(drop=True)
    log("windows:", X.shape, "| per split/group:\n", meta.groupby(["split", "group"]).size().to_string())
    log("miner instances per split:\n", meta[meta.y == 1].groupby("split").miner_id.nunique().to_string())

    results, scores = {}, {}

    def evaluate(name, p_val, p_test, thr=None):
        thr = best_threshold(y[va], p_val) if thr is None else thr
        m = core_metrics(y[te], p_test, thr)
        m["threshold"] = thr
        m["scenarios"] = scenario_metrics(mt, p_test, thr)
        m["latency"] = latency(mt, p_test, thr)
        return m

    # --- Rules
    for name, fn in [("Rule-CPU>50%", B.rule_cpu), ("Rule-Masquerade", B.rule_masquerade)]:
        results[name] = evaluate(name, fn(X[va], S[va]), fn(X[te], S[te]), thr=0.5)
        scores[name] = fn(X[te], S[te])

    # --- Isolation Forest (tanpa label)
    iso = B.train_iforest(X[tr], S[tr], y[tr])
    results["IsolationForest"] = evaluate("IF", B.iforest_score(iso, X[va], S[va]), B.iforest_score(iso, X[te], S[te]))
    scores["IsolationForest"] = B.iforest_score(iso, X[te], S[te])

    # --- Random Forest & LSTM, beberapa seed
    multi = {"RandomForest": [], "LSTM (dyn+static)": [], "LSTM (dyn only)": []}
    for seed in SEEDS:
        rf = B.train_rf(X[tr], S[tr], y[tr], seed)
        pva, pte = rf.predict_proba(B.agg_features(X[va], S[va]))[:, 1], rf.predict_proba(B.agg_features(X[te], S[te]))[:, 1]
        multi["RandomForest"].append((evaluate("RF", pva, pte), pte, rf))
        for name, us in [("LSTM (dyn+static)", True), ("LSTM (dyn only)", False)]:
            log(f"train {name} seed={seed}")
            model, sc = train_lstm(X[tr], S[tr], y[tr], X[va], S[va], y[va], use_static=us, seed=seed, log=log)
            pva, pte = predict(model, sc, X[va], S[va]), predict(model, sc, X[te], S[te])
            multi[name].append((evaluate(name, pva, pte), pte, (model, sc)))

    summary = {}
    for name, runs in multi.items():
        best_i = int(np.argmax([r[0]["f1"] for r in runs]))
        results[name] = runs[best_i][0]
        scores[name] = runs[best_i][1]
        summary[name] = {k: {"mean": float(np.mean([r[0][k] for r in runs])), "std": float(np.std([r[0][k] for r in runs]))}
                         for k in ("precision", "recall", "f1", "fpr", "roc_auc", "pr_auc")}
        if name == "LSTM (dyn+static)":
            model, sc = runs[best_i][2]
            torch.save({"state": model.state_dict(), "mu": sc.mu, "sd": sc.sd, "threshold": runs[best_i][0]["threshold"],
                        "dyn": DYN, "static": STATIC, "W": W}, os.path.join(RES, "model_lstm.pt"))
            best_lstm = (model, sc)
        if name == "RandomForest":
            best_rf = runs[best_i][2]

    # --- Sensitivitas ambang: ambang validasi vs 0.5 (validasi jenuh, PR-AUC=1 untuk semua model)
    sens = {}
    for name in ("RandomForest", "LSTM (dyn+static)", "LSTM (dyn only)"):
        sens[name] = {}
        for i, (r, pte, _) in enumerate(multi[name]):
            m05 = core_metrics(y[te], pte, 0.5)
            sens[name][f"seed{SEEDS[i]}"] = {"val_thr": r["threshold"], "f1_val_thr": r["f1"], "recall_val_thr": r["recall"],
                                             "fpr_val_thr": r["fpr"], "f1_0.5": m05["f1"], "recall_0.5": m05["recall"],
                                             "precision_0.5": m05["precision"], "fpr_0.5": m05["fpr"]}
    results["_threshold_sensitivity"] = sens

    # --- Hibrida: LSTM OR Rule-Masquerade (menutup celah miner yang sedang berhenti)
    hyb = np.maximum((scores["LSTM (dyn+static)"] >= results["LSTM (dyn+static)"]["threshold"]).astype(float),
                     scores["Rule-Masquerade"])
    hyb_val = np.maximum((predict(*best_lstm, X[va], S[va]) >= results["LSTM (dyn+static)"]["threshold"]).astype(float),
                         B.rule_masquerade(X[va], S[va]))
    results["Hybrid LSTM+Rule"] = evaluate("hyb", hyb_val, hyb, thr=0.5)
    scores["Hybrid LSTM+Rule"] = hyb
    np.savez_compressed(os.path.join(RES, "test_scores.npz"), **{k: v for k, v in scores.items()})

    # --- Penjelasan (RQ3)
    model, sc = best_lstm
    imp = permutation_importance(lambda Xa, Sa: predict(model, sc, Xa, Sa), X[te], S[te], y[te], DYN, STATIC)
    shap_top = rf_shap(best_rf, B.agg_features(X[te], S[te]), B.agg_names())
    results["_explain"] = {"lstm_permutation_importance": imp, "rf_shap_top": shap_top}
    results["_multi_seed_summary"] = summary
    results["_dataset"] = {"windows_total": int(len(y)), "train": int(tr.sum()), "val": int(va.sum()), "test": int(te.sum()),
                           "pos_train": int(y[tr].sum()), "pos_test": int(y[te].sum()),
                           "miner_instances_test": int(mt[mt.y == 1].miner_id.groupby(mt.session).nunique().sum()),
                           "window_s": W}
    json.dump(results, open(os.path.join(RES, "metrics.json"), "w"), indent=1, default=float)
    plots(results, scores, mt, imp)
    table(results)


def table(results):
    rows = []
    for name, m in results.items():
        if name.startswith("_"):
            continue
        sc = m["scenarios"]
        rows.append({"model": name, "P": m["precision"], "R": m["recall"], "F1": m["f1"], "FPR": m["fpr"],
                     "ROC-AUC": m.get("roc_auc", np.nan), "PR-AUC": m.get("pr_auc", np.nan),
                     **{k: v["recall"] for k, v in sc.items() if k.startswith(("S1", "S2", "S3", "S4"))},
                     "FPR_heavy": sc["S5_fpr_benign_heavy"]["fpr"],
                     "lat_med_s": m["latency"]["median_s"],
                     "det_inst": f"{m['latency']['detected_instances']}/{m['latency']['instances']}"})
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(RES, "summary_table.csv"), index=False)
    log(df.round(3).to_string(index=False))


def plots(results, scores, mt, imp):
    y = mt.y.to_numpy()
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    for name, p in scores.items():
        if len(np.unique(p)) <= 2:
            continue
        f, t, _ = roc_curve(y, p)
        ax[0].plot(f, t, label=f"{name} ({results[name]['roc_auc']:.3f})")
        pr, rc, _ = precision_recall_curve(y, p)
        ax[1].plot(rc, pr, label=f"{name} ({results[name]['pr_auc']:.3f})")
    ax[0].set(xlabel="False positive rate", ylabel="True positive rate", title="ROC (test)", xscale="log", xlim=(1e-4, 1))
    ax[1].set(xlabel="Recall", ylabel="Precision", title="Precision-Recall (test)")
    for a in ax:
        a.legend(fontsize=8)
        a.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(os.path.join(RES, "roc_pr.png"), dpi=150)

    keys = ["S1_full_cpu", "S2_throttle_50", "S2_throttle_25", "S2_throttle_10", "S3_paused_login",
            "S4_kernel_name", "S4_service_fileless", "S4_service_installed"]
    models = [k for k in results if not k.startswith("_")]
    fig, ax = plt.subplots(figsize=(12, 4.5))
    wd = 0.8 / len(models)
    for i, mname in enumerate(models):
        v = [results[mname]["scenarios"][k]["recall"] or 0 for k in keys]
        ax.bar(np.arange(len(keys)) + i * wd, v, wd, label=mname)
    ax.set_xticks(np.arange(len(keys)) + 0.4 - wd / 2, [k.replace("_", "\n", 1) for k in keys], fontsize=8)
    ax.set(ylabel="Recall (detection rate)", title="Detection rate per skenario (test)", ylim=(0, 1.05))
    ax.legend(fontsize=8, ncol=3)
    ax.grid(axis="y", alpha=.3)
    fig.tight_layout()
    fig.savefig(os.path.join(RES, "scenario_recall.png"), dpi=150)

    m = results["LSTM (dyn+static)"]
    cm = np.array([[m["tn"], m["fp"]], [m["fn"], m["tp"]]])
    fig, ax = plt.subplots(figsize=(4, 3.6))
    ax.imshow(cm, cmap="Blues")
    for (i, j), v in np.ndenumerate(cm):
        ax.text(j, i, f"{v}", ha="center", va="center", color="black")
    ax.set(xticks=[0, 1], yticks=[0, 1], xticklabels=["benign", "miner"], yticklabels=["benign", "miner"],
           xlabel="Prediksi", ylabel="Aktual", title="Confusion matrix LSTM (test)")
    fig.tight_layout()
    fig.savefig(os.path.join(RES, "confusion_lstm.png"), dpi=150)

    top = sorted(imp.items(), key=lambda kv: -kv[1])[:15]
    fig, ax = plt.subplots(figsize=(6, 4.5))
    ax.barh([k for k, _ in top][::-1], [v for _, v in top][::-1], color="#4C72B0")
    ax.set(xlabel="Penurunan PR-AUC bila fitur diacak", title="Permutation importance LSTM")
    fig.tight_layout()
    fig.savefig(os.path.join(RES, "feature_importance_lstm.png"), dpi=150)

    # timeline satu miner yang berhenti saat login
    cand = mt[(mt.y == 1) & mt.login_pause]
    if len(cand) == 0:
        cand = mt[mt.y == 1]
    s, mid = cand.iloc[0][["session", "miner_id"]]
    g = mt[(mt.session == s) & (mt.miner_id == mid)].sort_values("t_end")
    t = g.t_end - g.t_first.min()
    fig, ax = plt.subplots(figsize=(9, 3.4))
    ax.plot(t, g.cpu_mean, label="CPU % (rata-rata jendela)", color="gray")
    ax2 = ax.twinx()
    ax2.plot(t, scores["LSTM (dyn+static)"][g.index], label="skor LSTM", color="crimson")
    ax2.plot(t, scores["LSTM (dyn only)"][g.index], label="skor LSTM (dyn only)", color="orange", ls="--")
    ax2.axhline(results["LSTM (dyn+static)"]["threshold"], color="crimson", ls=":", lw=1)
    for _, r in g[g.paused].iterrows():
        ax.axvspan(r.t_end - r.t_first - W, r.t_end - r.t_first, color="yellow", alpha=0.08, lw=0)
    ax.set(xlabel="detik sejak proses muncul", ylabel="CPU %",
           title=f"{g.comm.iloc[0]} ({s}/{mid}, duty {g.duty.iloc[0]}%) - kuning = admin login")
    ax2.set(ylabel="skor", ylim=(-0.02, 1.02))
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="center left", fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(RES, "timeline_example.png"), dpi=150)


if __name__ == "__main__":
    main()
