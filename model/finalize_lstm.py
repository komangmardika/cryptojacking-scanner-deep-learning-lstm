"""Model LSTM final (protokol CV per sesi, seed 0): simpan untuk detektor, hitung permutation importance,
gambar confusion matrix. Dijalankan setelah model/hybrid.py."""
import json
import os
import shutil
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch

sys.path.insert(0, os.path.dirname(__file__))
import hybrid as H
from dataset import DYN, ROOT, STATIC, W, get_dataset
from explain import permutation_importance
from lstm import predict

OUT = os.path.join(ROOT, "results", "hybrid")
X, S, meta = get_dataset()
meta = meta.reset_index(drop=True)
y = meta.y.to_numpy()
dev = (meta.split != "test").to_numpy()
te = ~dev
res = json.load(open(os.path.join(OUT, "metrics.json")))
thr = res["LSTM (DL)"]["threshold"]

model, sc = H.train_lstm_fixed(X[dev], S[dev], y[dev], seed=0)
p = predict(model, sc, X[te], S[te])
ref = np.load(os.path.join(OUT, "test_scores.npz"))["LSTM (DL)"]
print("sama dengan model yang dievaluasi:", np.allclose(p, ref, atol=1e-5), "max diff", float(np.abs(p - ref).max()))

old = os.path.join(ROOT, "results", "model_lstm.pt")
if os.path.exists(old) and not os.path.exists(old.replace(".pt", "_protokol_awal.pt")):
    shutil.copy(old, old.replace(".pt", "_protokol_awal.pt"))
torch.save({"state": model.state_dict(), "mu": sc.mu, "sd": sc.sd, "threshold": thr, "dyn": DYN, "static": STATIC, "W": W},
           old)

imp = permutation_importance(lambda Xa, Sa: predict(model, sc, Xa, Sa), X[te], S[te], y[te], DYN, STATIC)
json.dump(imp, open(os.path.join(OUT, "lstm_permutation.json"), "w"), indent=1)

# Ablasi cabang pada model LSTM final (untuk menguji kontribusi cabang statis vs dinamis)
from sklearn.metrics import average_precision_score, f1_score
rng = np.random.default_rng(0)
p_full = p
p_zero_s = predict(model, sc, X[te], np.zeros_like(S[te]))
p_zero_x = predict(model, sc, np.zeros_like(X[te]), S[te])
p_perm_s = predict(model, sc, X[te], S[te][rng.permutation(len(S[te]))])
p_perm_x = predict(model, sc, X[te][rng.permutation(len(X[te]))], S[te])
w_head = model.head[0].weight.detach().numpy()
ablation_branch = {
    "full": {"pr_auc": float(average_precision_score(y[te], p_full)), "f1": float(f1_score(y[te], p_full >= thr))},
    "zero_static": {"pr_auc": float(average_precision_score(y[te], p_zero_s)), "f1": float(f1_score(y[te], p_zero_s >= thr)),
                    "max_prob_diff": float(np.abs(p_full - p_zero_s).max())},
    "group_perm_static": {"pr_auc": float(average_precision_score(y[te], p_perm_s)), "f1": float(f1_score(y[te], p_perm_s >= thr))},
    "zero_dynamic": {"pr_auc": float(average_precision_score(y[te], p_zero_x)), "f1": float(f1_score(y[te], p_zero_x >= thr))},
    "group_perm_dynamic": {"pr_auc": float(average_precision_score(y[te], p_perm_x)), "f1": float(f1_score(y[te], p_perm_x >= thr))},
    "head_weight_l2": {"lstm_branch": float(np.linalg.norm(w_head[:, :64])), "static_branch": float(np.linalg.norm(w_head[:, 64:]))},
}
json.dump(ablation_branch, open(os.path.join(OUT, "lstm_branch_ablation.json"), "w"), indent=1)
print("branch ablation:", json.dumps(ablation_branch))

top = sorted(imp.items(), key=lambda kv: -kv[1])[:15]
fig, ax = plt.subplots(figsize=(6, 4.5))
ax.barh([k for k, _ in top][::-1], [v for _, v in top][::-1], color="#4C72B0")
ax.set(xlabel="Penurunan PR-AUC bila fitur diacak", title="Permutation importance LSTM (model final)")
fig.tight_layout()
fig.savefig(os.path.join(OUT, "feature_importance_lstm.png"), dpi=150)

m = res["LSTM (DL)"]
cm = np.array([[m["tn"], m["fp"]], [m["fn"], m["tp"]]])
fig, ax = plt.subplots(figsize=(4, 3.6))
ax.imshow(cm, cmap="Blues", vmax=cm.max() * 1.6)
for (i, j), v in np.ndenumerate(cm):
    ax.text(j, i, f"{v}", ha="center", va="center")
ax.set(xticks=[0, 1], yticks=[0, 1], xticklabels=["benign", "miner"], yticklabels=["benign", "miner"],
       xlabel="Prediksi", ylabel="Aktual", title="Confusion matrix LSTM (test)")
fig.tight_layout()
fig.savefig(os.path.join(OUT, "confusion_lstm.png"), dpi=150)
print(sorted(imp.items(), key=lambda kv: -kv[1])[:10])
