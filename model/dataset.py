"""Mengubah telemetri mentah per-proses menjadi jendela deret waktu berlabel."""
import glob
import json
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

DYN = ["cpu_pct", "n_threads", "busy_threads", "rss_mb", "vctx_rate", "ictx_rate",
       "minflt_rate", "majflt_rate", "rchar_rate", "wchar_rate", "rbytes_rate", "wbytes_rate",
       "n_fds", "n_sock", "n_tcp_est", "n_remote_nonstd"]
STATIC = ["has_exe", "exe_deleted", "exe_in_tmp", "exe_hidden_dir", "comm_exe_mismatch", "kname",
          "kname_has_exe", "ppid_is_kthreadd", "cmd_brackets", "parent_is_shell",
          "pkg_owned_yes", "pkg_owned_no", "pkg_owned_unknown", "uid0"]
LOG_COLS = [c for c in DYN if c.endswith("_rate") or c in ("rss_mb", "n_fds")]
W = 20          # panjang jendela (detik, interval 1 s)
VAL_SESSIONS = {"train_7", "train_8"}


def load_raw():
    files = sorted(glob.glob(os.path.join(DATA, "raw", "*.csv")))
    df = pd.concat([pd.read_csv(f, low_memory=False) for f in files], ignore_index=True)
    df = df[df.session.str.startswith(("train_", "test_"))].copy()
    df["pkg_owned_yes"] = (df.pkg_owned == 1).astype(int)
    df["pkg_owned_no"] = (df.pkg_owned == 0).astype(int)
    df["pkg_owned_unknown"] = (df.pkg_owned == -1).astype(int)
    df["uid0"] = (df.uid.astype(str) == "0").astype(int)
    df["y"] = (df.label == "miner").astype(int)
    df["label_miner_id"] = df.label_miner_id.fillna("").astype(str)
    df["exe"] = df.exe.fillna("")
    return df


def load_truth():
    truth = {}
    for f in glob.glob(os.path.join(DATA, "runs", "*.json")):
        t = json.load(open(f))
        truth[t["session"]] = t
    return truth


def paused_mask(ts, session_truth, cfg):
    """True bila miner -L sedang berhenti karena ada login admin."""
    if not cfg or not cfg.get("login_pause"):
        return np.zeros(len(ts), bool)
    t0 = session_truth["t0"]
    m = np.zeros(len(ts), bool)
    for e in session_truth["events"]:
        if e["type"] == "login":
            m |= (ts >= t0 + e["start"]) & (ts <= t0 + e["start"] + e["ttl"] + 1)
    return m


def build_windows(df, truth, stride=5, idle_keep=0.25, seed=0):
    rng = np.random.default_rng(seed)
    for c in LOG_COLS:
        df[c] = np.log1p(df[c].clip(lower=0))
    X, S, meta = [], [], []
    for (sess, pid, comm), g in df.groupby(["session", "pid", "comm"], sort=False):
        if len(g) < W:
            continue
        g = g.sort_values("ts")
        dyn = g[DYN].to_numpy(np.float32)
        st = g[STATIC].to_numpy(np.float32)
        ts = g.ts.to_numpy()
        lab = g.label.iloc[-1]
        mid = g.label_miner_id.iloc[-1]
        cfg = None
        if lab == "miner":
            cfg = next((e for e in truth[sess]["events"] if e.get("id") == mid and e["type"] == "miner"), None)
        pmask = paused_mask(ts, truth[sess], cfg)
        idle_proc = lab == "benign" and g.cpu_pct.max() < 2
        is_train = sess.startswith("train_")
        # stride rapat (2 s) untuk miner, workload berat, dan seluruh data uji; 5 s untuk sisanya
        stp = 2 if (lab != "benign" or not is_train) else stride
        for end in range(W, len(g) + 1, stp):
            if is_train and idle_proc and rng.random() > idle_keep:
                continue                     # kurangi jendela proses idle yang sangat banyak
            X.append(dyn[end - W:end])
            S.append(st[end - 1])
            meta.append({
                "session": sess, "split": "val" if sess in VAL_SESSIONS else sess.split("_")[0],
                "pid": pid, "comm": comm, "exe": g.exe.iloc[end - 1], "group": lab, "miner_id": mid,
                "y": int(lab == "miner"), "t_end": ts[end - 1], "t_first": ts[0],
                "name_kind": cfg["kind"] if cfg else "", "install": cfg["install"] if cfg else "",
                "duty": cfg["duty"] if cfg else -1, "login_pause": bool(cfg and cfg["login_pause"]),
                "paused": bool(pmask[end - W:end].mean() > 0.5),
                "cpu_mean": float(g.cpu_pct.iloc[end - W:end].mean()),
            })
    return np.stack(X), np.stack(S), pd.DataFrame(meta)


def get_dataset(cache=True):
    path = os.path.join(DATA, "windows.npz")
    if cache and os.path.exists(path):
        z = np.load(path, allow_pickle=True)
        return z["X"], z["S"], pd.read_pickle(os.path.join(DATA, "windows_meta.pkl"))
    X, S, meta = build_windows(load_raw(), load_truth())
    np.savez_compressed(path, X=X, S=S)
    meta.to_pickle(os.path.join(DATA, "windows_meta.pkl"))
    return X, S, meta


if __name__ == "__main__":
    X, S, meta = get_dataset(cache=False)
    print(X.shape, S.shape)
    print(meta.groupby(["split", "group"]).size())
