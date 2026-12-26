"""Metode pembanding: aturan (rule), Random Forest, Isolation Forest."""
import numpy as np
from sklearn.ensemble import IsolationForest, RandomForestClassifier

from dataset import DYN, STATIC

CPU = DYN.index("cpu_pct")


def agg_features(X, S):
    """Fitur agregat per jendela (pendekatan 'snapshot' seperti studi ML terdahulu)."""
    return np.hstack([X.mean(1), X.std(1), X.max(1), X.min(1), X[:, -1], S])


def agg_names():
    return [f"{s}_{d}" for s in ("mean", "std", "max", "min", "last") for d in DYN] + STATIC


def rule_cpu(X, S, thr=50.0):
    """R1: alert bila rata-rata CPU proses dalam jendela > thr % (ala alert monitoring)."""
    return (X[:, :, CPU].mean(1) > thr).astype(float)


def rule_masquerade(X, S):
    """R2: aturan penyamaran ala Elastic/Splunk: nama kernel thread tetapi punya exe,
    atau exe terhapus yang berjalan dari direktori sementara."""
    k = S[:, STATIC.index("kname_has_exe")]
    d = S[:, STATIC.index("exe_deleted")] * S[:, STATIC.index("exe_in_tmp")]
    return np.clip(k + d, 0, 1)


def train_rf(Xtr, Str, ytr, seed=0):
    rf = RandomForestClassifier(n_estimators=300, min_samples_leaf=2, class_weight="balanced",
                                n_jobs=-1, random_state=seed)
    rf.fit(agg_features(Xtr, Str), ytr)
    return rf


def train_iforest(Xtr, Str, ytr, seed=0):
    """Tanpa label: dilatih hanya pada perilaku normal (benign)."""
    iso = IsolationForest(n_estimators=300, contamination="auto", random_state=seed)
    iso.fit(agg_features(Xtr[ytr == 0], Str[ytr == 0]))
    return iso


def iforest_score(iso, X, S):
    return -iso.score_samples(agg_features(X, S))
