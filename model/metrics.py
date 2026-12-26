"""Fungsi metrik bersama: ambang, metrik inti, metrik per skenario, latensi deteksi."""
import numpy as np
from sklearn.metrics import (average_precision_score, confusion_matrix, f1_score,
                             precision_recall_curve, precision_score, recall_score, roc_auc_score)


def best_threshold(y, p):
    pr, rc, th = precision_recall_curve(y, p)
    f1 = 2 * pr * rc / (pr + rc + 1e-12)
    i = int(np.nanargmax(f1[:-1]))
    return float(th[i])


def core_metrics(y, p, thr):
    yh = (p >= thr).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, yh, labels=[0, 1]).ravel()
    out = {"precision": precision_score(y, yh, zero_division=0), "recall": recall_score(y, yh),
           "f1": f1_score(y, yh), "fpr": fp / max(1, fp + tn), "tp": int(tp), "fp": int(fp),
           "fn": int(fn), "tn": int(tn)}
    if len(np.unique(p)) > 2:
        out["roc_auc"] = roc_auc_score(y, p)
        out["pr_auc"] = average_precision_score(y, p)
    return out


def scenario_metrics(mt, p, thr):
    yh = p >= thr
    pos, neg = mt.y == 1, mt.y == 0
    sub = {
        "S1_full_cpu": pos & (mt.duty == 100) & ~mt.paused,
        "S2_throttle_50": pos & (mt.duty == 50) & ~mt.paused,
        "S2_throttle_25": pos & (mt.duty == 25) & ~mt.paused,
        "S2_throttle_10": pos & (mt.duty == 10) & ~mt.paused,
        "S3_paused_login": pos & mt.paused,
        "S4_kernel_name": pos & (mt.name_kind == "kernel"),
        "S4_service_fileless": pos & (mt.name_kind == "service") & (mt.install == "fileless"),
        "S4_service_installed": pos & (mt.name_kind == "service") & (mt.install == "installed"),
    }
    r = {k: {"recall": float(yh[m].mean()) if m.sum() else None, "n": int(m.sum())} for k, m in sub.items()}
    heavy = neg & (mt.group == "benign_heavy")
    r["S5_fpr_benign_heavy"] = {"fpr": float(yh[heavy].mean()), "n": int(heavy.sum())}
    r["S5_fpr_all_benign"] = {"fpr": float(yh[neg].mean()), "n": int(neg.sum())}
    fp_proc = mt[neg & yh].groupby(["session", "pid", "comm"]).size()
    r["S5_false_positive_processes"] = sorted({c for (_, _, c) in fp_proc.index})
    return r


def latency(mt, p, thr):
    """Detik dari proses miner pertama teramati sampai jendela pertama yang memicu alert."""
    out = []
    for (s, mid), g in mt[mt.y == 1].groupby(["session", "miner_id"]):
        g = g.assign(p=p[g.index]).sort_values("t_end")
        hit = g[g.p >= thr]
        out.append(float(hit.t_end.iloc[0] - g.t_first.min() + 1) if len(hit) else np.inf)
    out = np.array(out)
    return {"detected_instances": int(np.isfinite(out).sum()), "instances": len(out),
            "median_s": float(np.median(out[np.isfinite(out)])) if np.isfinite(out).any() else None}
