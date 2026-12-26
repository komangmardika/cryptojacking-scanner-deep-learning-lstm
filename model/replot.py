"""Render ulang semua grafik dari results/metrics.json + test_scores.npz (tanpa melatih ulang)."""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(__file__))
import train_eval as T
from dataset import DATA

res = json.load(open(os.path.join(T.RES, "metrics.json")))
z = np.load(os.path.join(T.RES, "test_scores.npz"))
meta = pd.read_pickle(os.path.join(DATA, "windows_meta.pkl")).reset_index(drop=True)
mt = meta[meta.split == "test"].reset_index(drop=True)
T.plots(res, {k: z[k] for k in z.files}, mt, res["_explain"]["lstm_permutation_importance"])
print("ok")
