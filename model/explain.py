"""Analisis/penjelasan: permutation importance (LSTM) dan SHAP (Random Forest)."""
import numpy as np
from sklearn.metrics import average_precision_score


def permutation_importance(score_fn, X, S, y, dyn_names, static_names, seed=0, max_n=20000):
    rng = np.random.default_rng(seed)
    if len(y) > max_n:                                  # sampel bertingkat agar cepat
        idx = np.concatenate([np.flatnonzero(y == 1), rng.choice(np.flatnonzero(y == 0), max_n, replace=False)])
        X, S, y = X[idx], S[idx], y[idx]
    base = average_precision_score(y, score_fn(X, S))
    imp = {}
    for j, n in enumerate(dyn_names):
        Xp = X.copy()
        Xp[:, :, j] = Xp[rng.permutation(len(Xp)), :, j]   # acak seluruh deret fitur j antar-jendela
        imp[f"dyn:{n}"] = float(base - average_precision_score(y, score_fn(Xp, S)))
    for j, n in enumerate(static_names):
        Sp = S.copy()
        Sp[:, j] = Sp[rng.permutation(len(Sp)), j]
        imp[f"static:{n}"] = float(base - average_precision_score(y, score_fn(X, Sp)))
    return imp


def rf_shap(rf, F, names, n=2000, seed=0):
    import shap
    rng = np.random.default_rng(seed)
    F = F[rng.choice(len(F), min(n, len(F)), replace=False)]
    sv = shap.TreeExplainer(rf).shap_values(F, check_additivity=False)
    sv = sv[1] if isinstance(sv, list) else (sv[..., 1] if sv.ndim == 3 else sv)
    mean_abs = np.abs(sv).mean(0)
    order = np.argsort(-mean_abs)[:15]
    return {names[i]: float(mean_abs[i]) for i in order}


def explain_alert(row_static, x_window, dyn_names, static_names):
    """Alasan yang bisa dibaca analis untuk satu alert."""
    s = dict(zip(static_names, row_static))
    d = {n: x_window[:, i] for i, n in enumerate(dyn_names)}
    why = []
    if s.get("kname_has_exe"): why.append("nama mirip kernel thread tetapi punya file executable")
    if s.get("exe_deleted"): why.append("file executable sudah dihapus dari disk (fileless)")
    if s.get("exe_in_tmp"): why.append("berjalan dari direktori sementara (/tmp, /var/tmp, /dev/shm)")
    if s.get("exe_hidden_dir"): why.append("berjalan dari direktori tersembunyi")
    if s.get("cmd_brackets"): why.append("cmdline diberi kurung siku seperti kernel thread")
    if s.get("pkg_owned_no"): why.append("binary tidak tercatat milik paket sistem (dpkg)")
    if s.get("comm_exe_mismatch"): why.append("nama proses berbeda dengan nama file executable")
    cpu = float(np.mean(d["cpu_pct"]))
    if cpu > 20: why.append(f"CPU rata-rata {cpu:.0f}% dengan {int(np.median(d['busy_threads']))} thread sibuk")
    if np.max(d["n_remote_nonstd"]) > 0: why.append("koneksi TCP ke port non-standar")
    elif np.max(d["n_tcp_est"]) > 0: why.append("koneksi TCP keluar yang persisten")
    return why
