"""Menggambar diagram arsitektur sistem (terpisah offline vs online) dan arsitektur LSTM -> results/*.png"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results")
os.makedirs(OUT, exist_ok=True)
INK, MUTED = "#1F2937", "#6B7280"
C = {"lab": "#E8EEF7", "threat": "#FBE3E1", "data": "#E6F2EA", "ml": "#FFF4DC", "out": "#EDE7F6"}


def box(ax, x, y, w, h, title, lines=(), fc="#fff", ec=INK, fs=8.8, ls="-"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                fc=fc, ec=ec, lw=1.1, ls=ls))
    ax.text(x + w / 2, y + h - 0.16, title, ha="center", va="top", fontsize=fs, weight="bold", color=INK)
    for k, l in enumerate(lines):
        ax.text(x + w / 2, y + h - 0.45 - k * 0.23, l, ha="center", va="top", fontsize=fs - 1.5, color=INK)


def arrow(ax, a, b, label="", rad=0.0, lx=0, ly=0.12):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=11, lw=1.2, color=INK,
                                 connectionstyle=f"arc3,rad={rad}"))
    if label:
        ax.text((a[0] + b[0]) / 2 + lx, (a[1] + b[1]) / 2 + ly, label, ha="center", fontsize=7.0, color=MUTED, style="italic")


def system():
    fig, ax = plt.subplots(figsize=(11.5, 8.6))
    ax.set_xlim(0, 11.5); ax.set_ylim(0, 8.6); ax.axis("off")

    # Lapis 1: Lab terisolasi (kiri) + Collector /proc (kanan, di luar victim)
    ax.add_patch(FancyBboxPatch((0.2, 6.25), 7.35, 2.2, boxstyle="round,pad=0.02,rounding_size=0.1",
                                fc="#F8FAFC", ec=MUTED, lw=1, ls="--"))
    ax.text(0.4, 8.28, "Lapis 1: Lab Eksperimen Terisolasi (Docker, internal: true)", fontsize=8.8, color=MUTED, weight="bold")
    box(ax, 0.4, 6.45, 4.85, 1.65, "victim (Ubuntu 24.04, 6 CPU)", fc=C["lab"],
        lines=["service sah + 10 beban sah berat CPU (xz, gcc, openssl, hashlib...)"])
    box(ax, 0.65, 6.55, 4.35, 0.72, "miner_sim (simulator XMRig)", fc=C["threat"], ec="#B42318", fs=8.2,
        lines=["nama palsu · fileless · duty-cycle throttle · pause-on-login"])
    box(ax, 5.55, 6.95, 1.8, 1.05, "fakepool", fc=C["threat"], ec="#B42318", lines=["Stratum lokal", "(tanpa internet)"])
    arrow(ax, (5.0, 6.95), (5.55, 7.4))

    box(ax, 8.05, 6.45, 3.25, 1.85, "Lapis 2: Collector /proc", fc=C["data"],
        lines=["pid: host · sampling 1 s", "16 fitur dinamis + 14 statis", "output: CSV telemetri mentah"])
    arrow(ax, (5.25, 6.62), (8.05, 6.62), label="baca /proc/<pid>", ly=-0.18)

    # Lapis 3 (kiri): Pipeline Offline (Pelatihan, Kalibrasi, Audit)
    ax.add_patch(FancyBboxPatch((0.2, 0.4), 5.15, 5.45, boxstyle="round,pad=0.02,rounding_size=0.1",
                                fc="#FAFAF9", ec="#475569", lw=1.1))
    ax.text(0.4, 5.65, "Pipeline Offline: Pelatihan, Evaluasi & Audit", fontsize=9.0, color="#334155", weight="bold")
    box(ax, 0.45, 4.15, 4.65, 1.25, "1. Pembentukan Dataset (dataset.py)", fc=C["data"],
        lines=["jendela geser 20 s · log1p (laju, rss, n_fds)", "split per sesi (8 latih / 5 uji) · subsampling idle latih"])
    box(ax, 0.45, 2.45, 4.65, 1.35, "2. Pelatihan & LOSO-CV (hybrid.py)", fc=C["ml"],
        lines=["Rule-CPU, Rule-Masq, IForest, RF, XGB, Hybrid, LSTM", "leave-one-session-out CV per seed (3 seed)", "ambang F1 maks pada OOF (data uji tak disentuh)"])
    box(ax, 0.45, 0.7, 4.65, 1.4, "3. Interpretabilitas & Audit (explain.py, ablation.py)", fc=C["ml"],
        lines=["SHAP (RF/Hybrid) · permutation & branch ablation (LSTM)", "audit shortcut learning (hapus n_fds/n_sock/n_threads/rss)", "artefak: model_rf.joblib, model_lstm.pt, ambang"])
    arrow(ax, (9.1, 6.45), (2.8, 5.4), rad=0.08, label="data historis")
    arrow(ax, (2.77, 4.15), (2.77, 3.8))
    arrow(ax, (2.77, 2.45), (2.77, 2.1))

    # Lapis 4 (kanan): Pipeline Online (Deteksi Real-Time & Mitigasi)
    ax.add_patch(FancyBboxPatch((5.75, 0.4), 5.55, 5.45, boxstyle="round,pad=0.02,rounding_size=0.1",
                                fc="#FFFDF5", ec="#B7791F", lw=1.1))
    ax.text(5.95, 5.65, "Pipeline Online: Detektor Real-Time & Mitigasi (detect.py)", fontsize=9.0, color="#92400E", weight="bold")
    box(ax, 6.0, 4.35, 5.05, 1.05, "4. Buffer Stream 20 s per Proses (TTL 60 s)", fc=C["data"],
        lines=["evaluasi tiap 5 s · eviksi PID tidak aktif (anti-kebocoran memori)"])
    box(ax, 6.0, 2.95, 5.05, 1.1, "5. Inferensi Model (RF atau LSTM) + Ambang OOF", fc=C["ml"],
        lines=["skor probabilitas miner per proses"])
    box(ax, 6.0, 1.65, 2.42, 1.05, "M1 State per Proses", fc="#fff",
        lines=["latching tingkat-1", "(miner jeda login)"])
    box(ax, 8.63, 1.65, 2.42, 1.05, "M2 Alert Tingkat-2", fc="#fff",
        lines=["aturan masquerade", "→ triase analis"])
    box(ax, 6.0, 0.55, 3.3, 0.9, "M3 Alert JSON & Penjelasan", fc=C["out"],
        lines=["PID, exe asli, skor, MITRE", "T1496/T1036.005, bukti/SHAP"])
    box(ax, 9.48, 0.55, 1.57, 0.9, "M4/M5*", fc="#fff", ls="--", fs=8.0,
        lines=["Cross-view", "& Retrain"])

    arrow(ax, (9.8, 6.45), (9.8, 5.4), label="stream live", lx=0.55, ly=0.0)
    arrow(ax, (5.1, 1.4), (6.0, 3.5), rad=-0.12, label="model\n+ thr", lx=-0.02, ly=0.0)
    arrow(ax, (8.52, 4.35), (8.52, 4.05))
    arrow(ax, (7.2, 2.95), (7.2, 2.7))
    arrow(ax, (9.8, 2.95), (9.8, 2.7))
    arrow(ax, (7.6, 1.65), (7.6, 1.45))
    arrow(ax, (9.3, 1.0), (9.48, 1.0))

    ax.text(0.25, 0.08, "* M4 (pemeriksaan lintas-sumber anti-rootkit) dan M5 (pelatihan ulang periodik) merupakan rancangan lanjutan yang belum diuji eksperimental.",
            fontsize=7.3, color=MUTED, style="italic")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "arsitektur_sistem.png"), dpi=170)


def lstm():
    fig, ax = plt.subplots(figsize=(11.2, 3.3))
    ax.set_xlim(0, 11.2); ax.set_ylim(0, 3.3); ax.axis("off")
    box(ax, 0.2, 1.9, 2.0, 1.15, "x ∈ R^(20×16)", fc=C["data"], lines=["deret perilaku", "(CPU, thread, I/O, TCP...)"])
    box(ax, 2.55, 1.9, 1.65, 1.15, "LSTM 64", fc=C["ml"], lines=["lapis 1", "(dropout 0,2)"])
    box(ax, 4.5, 1.9, 1.5, 1.15, "LSTM 64", fc=C["ml"], lines=["lapis 2, h_T"])
    box(ax, 0.2, 0.25, 2.0, 1.15, "s ∈ R^14", fc=C["data"], lines=["indikator", "penyamaran statis"])
    box(ax, 2.55, 0.25, 3.45, 1.15, "Dense 16 + ReLU", fc=C["ml"], lines=["cabang statis (MLP)"])
    box(ax, 6.4, 1.05, 1.15, 1.15, "concat", fc=C["out"], lines=["80 dim"])
    box(ax, 7.85, 1.05, 1.75, 1.15, "Dense 32 + ReLU", fc=C["out"], lines=["Dropout 0,2", "→ Dense 1"])
    box(ax, 9.95, 1.05, 1.0, 1.15, "σ", fc=C["threat"], ec="#B42318", lines=["P(miner)"])
    arrow(ax, (2.2, 2.47), (2.55, 2.47)); arrow(ax, (4.2, 2.47), (4.5, 2.47))
    arrow(ax, (2.2, 0.82), (2.55, 0.82))
    arrow(ax, (6.0, 2.47), (6.4, 1.85)); arrow(ax, (6.0, 0.82), (6.4, 1.4))
    arrow(ax, (7.55, 1.62), (7.85, 1.62)); arrow(ax, (9.6, 1.62), (9.95, 1.62))
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "arsitektur_lstm.png"), dpi=170)


if __name__ == "__main__":
    system()
    lstm()
    print("ok")
