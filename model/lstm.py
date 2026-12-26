"""LSTM dua cabang: deret waktu perilaku (LSTM) + indikator penyamaran statis (MLP)."""
import numpy as np
import torch
import torch.nn as nn


class MinerLSTM(nn.Module):
    def __init__(self, n_dyn, n_static, hidden=64, use_static=True):
        super().__init__()
        self.use_static = use_static
        self.lstm = nn.LSTM(n_dyn, hidden, num_layers=2, batch_first=True, dropout=0.2)
        self.static = nn.Sequential(nn.Linear(n_static, 16), nn.ReLU()) if use_static else None
        self.head = nn.Sequential(nn.Linear(hidden + (16 if use_static else 0), 32), nn.ReLU(),
                                  nn.Dropout(0.2), nn.Linear(32, 1))

    def forward(self, x, s):
        _, (h, _) = self.lstm(x)
        z = h[-1]
        if self.use_static:
            z = torch.cat([z, self.static(s)], 1)
        return self.head(z).squeeze(1)


class Scaler:
    def fit(self, X):
        flat = X.reshape(-1, X.shape[-1])
        self.mu, self.sd = flat.mean(0), flat.std(0) + 1e-6
        return self

    def __call__(self, X):
        return ((X - self.mu) / self.sd).astype(np.float32)


def train_lstm(Xtr, Str, ytr, Xva, Sva, yva, use_static=True, epochs=25, seed=0, log=print):
    from sklearn.metrics import average_precision_score
    torch.manual_seed(seed)
    np.random.seed(seed)
    sc = Scaler().fit(Xtr)
    model = MinerLSTM(Xtr.shape[-1], Str.shape[-1], use_static=use_static)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    pos_w = torch.tensor((ytr == 0).sum() / max(1, (ytr == 1).sum()), dtype=torch.float32)
    lossf = nn.BCEWithLogitsLoss(pos_weight=pos_w)
    xt, st, yt = map(torch.tensor, (sc(Xtr), Str.astype(np.float32), ytr.astype(np.float32)))
    best, best_state, bad = -1, None, 0
    for ep in range(epochs):
        model.train()
        perm = torch.randperm(len(yt))
        tot = 0.0
        for i in range(0, len(perm), 256):
            b = perm[i:i + 256]
            opt.zero_grad()
            loss = lossf(model(xt[b], st[b]), yt[b])
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            tot += loss.item() * len(b)
        pva = predict(model, sc, Xva, Sva)
        ap = average_precision_score(yva, pva)
        log(f"  epoch {ep + 1:02d} loss={tot / len(yt):.4f} val_PR-AUC={ap:.4f}")
        if ap > best + 1e-4:
            best, bad = ap, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= 5:
                break
    model.load_state_dict(best_state)
    return model, sc


@torch.no_grad()
def predict(model, sc, X, S):
    model.eval()
    out = []
    for i in range(0, len(X), 2048):
        out.append(torch.sigmoid(model(torch.tensor(sc(X[i:i + 2048])),
                                       torch.tensor(S[i:i + 2048].astype(np.float32)))).numpy())
    return np.concatenate(out)
