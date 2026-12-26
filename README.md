# Linux Masquerading Cryptojacking Detection System

AI-based host security system for **detecting, identifying, and analyzing** Linux cryptomining (*cryptojacking*) bots that masquerade as legitimate system processes (such as `[kworker/1:0H]`, `acpi_thermal`, `perfctl`, and `irqbalance`).

The system samples `/proc` telemetry for every process at 1-second intervals, constructs 20-second sliding windows (16 dynamic behavioral features + 14 static masquerading indicators), and compares seven approaches under session-level leave-one-session-out cross-validation (LOSO-CV): two heuristic rules, Isolation Forest, Random Forest, XGBoost, Hybrid ML (Isolation Forest + XGBoost), and a dual-branch LSTM.

## Key Findings (Held-Out Test Set: 34,225 Windows, 13 Miners)

| Model | Single-Window F1 (3 seeds) | PR-AUC (3 seeds) | F1 with M1 State (3 seeds) | FPR with M1 | PR-AUC Without Simulator Footprint (12 dyn only) |
|---|---:|---:|---:|---:|---:|
| Rule-CPU > 50% | 0.367 | – | – | – | – |
| Rule-Masquerade | 0.699 | – | – | – | – |
| Isolation Forest | 0.251 | 0.143 | – | – | – |
| **Random Forest** | 0.853 ± 0.004 | **1.000 ± 0.000** | **1.000 ± 0.000** | **0.0000** | **0.993 ± 0.001** |
| XGBoost | 0.834 ± 0.086 | 0.976 ± 0.000 | 0.897 ± 0.037 | 0.0009 | 0.859 ± 0.002 |
| Hybrid (IF + XGB) | 0.769 ± 0.002 | 0.976 ± 0.000 | 0.871 ± 0.000 | 0.0000 | – |
| Dual-Branch LSTM | **0.904 ± 0.023** | 0.901 ± 0.073 | 0.994 ± 0.008 | 0.0003 | 0.783 ± 0.042 |

- **Single-window F1:** Dual-branch LSTM achieves the highest raw single-window F1 (`0.904 ± 0.023`), retaining partial recall on paused-on-login miners and `/usr/sbin`-installed miners.
- **Ranking, stability & production deployment:** Random Forest leads threshold-free ranking (`PR-AUC = 1.000 ± 0.000`), reaches `F1 = 1.000 ± 0.000` (0 false positives across all 3 seeds) once per-process state latching (**M1**) is applied fairly, retains `PR-AUC = 0.993` even after removing simulator structural footprint features (`n_fds`, `n_sock`, `n_threads`, `rss_mb`), and provides native per-alert TreeSHAP attributions.

## Repository Structure

```text
.
├── docker-compose.yml        # Isolated lab (fakepool, victim, collector; internal: true)
├── requirements.txt          # Python dependencies
├── lab/
│   ├── miner_sim.c           # Safe XMRig host-behavior simulator (no real mining)
│   ├── fakepool.py           # Local fake Stratum server
│   ├── orchestrate.py        # Session orchestrator (miners, benign heavy loads, logins)
│   └── run_scenarios.sh      # Runs 8 train + 5 test sessions (240s each)
├── collector/
│   └── collect.py            # /proc host telemetry collector (1s interval)
├── model/
│   ├── dataset.py            # Builds 20s sliding windows -> data/windows.npz
│   ├── baselines.py          # Rule-CPU, Rule-Masquerade, RF, Isolation Forest
│   ├── lstm.py               # Dual-branch LSTM (2x64 LSTM + 16-unit static MLP)
│   ├── hybrid.py             # Full 7-model LOSO-CV benchmark + plots -> results/hybrid/
│   ├── finalize_lstm.py      # Saves final LSTM + permutation importance + branch ablation
│   ├── mitigation.py         # Fair M1/M2 evaluation across all supervised models
│   ├── ablation.py           # Shortcut-learning audit & footprint-removal ablation
│   ├── explain.py            # Permutation importance, SHAP, human-readable alert evidence
│   └── metrics.py            # Shared threshold, scenario, and latency metrics
├── detector/
│   └── detect.py             # Real-time / offline replay detector (--model rf|lstm|hybrid)
├── report/
│   ├── diagrams.py           # Generates architecture diagrams -> results/arsitektur_*.png
│   ├── build_docx.js         # Builds standard Word report from LAPORAN.md
│   └── build_ieee.js         # Builds 2-column IEEE Word paper (uas.docx)
├── data/                     # Recorded raw CSV telemetry, session ground-truth JSON, windows
├── results/                  # Saved models, JSON/CSV metrics, plots, and demo JSONL alerts
└── LAPORAN.md                # Full technical report (Indonesian)
```

---

## Step-by-Step Guide to Reproduce and Run

### Prerequisites
- **Docker** (Docker Desktop or OrbStack) with `docker compose`
- **Python 3.10+**
- **Node.js 18+** *(optional, only needed to generate `.docx` reports)*

---

### Step 1: Clone the Repository and Set Up Python

```bash
git clone <your-github-repo-url>
cd advanced_security_system

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

---

### Step 2: Build and Start the Isolated Docker Lab

```bash
docker compose up -d --build
docker compose ps
```

Verify that all three containers are `Up`:
- **`fakepool`**: Local mock Stratum pool server.
- **`victim`**: Ubuntu 24.04 container (capped at 6 CPUs) running normal services (`nginx`, `redis-server`, `cron`, `rsyslogd`, `queue-worker`, `telemetry-agent`), legitimate CPU-heavy workloads, and `miner_sim`.
- **`collector`**: Host-PID `/proc` telemetry collector (`pid: host`, `SYS_PTRACE`) writing 1-second snapshots to `data/raw/telemetry_<epoch>.csv`.

The Docker network `labnet` is configured with `internal: true` so containers have **no outbound internet access**.

---

### Step 3: Collect Telemetry Data (13 Sessions)

> **Skip option:** Pre-recorded telemetry (`data/raw/`) and ground-truth session files (`data/runs/`) are already included in this repository. To reproduce training/evaluation directly from the recorded dataset, skip to **Step 4**.

To record a fresh dataset (8 training sessions + 5 test sessions, 240 seconds each, ~55 minutes total):

```bash
./lab/run_scenarios.sh
```

For a quick smoke test (60 seconds per session, ~15 minutes total):

```bash
DUR=60 ./lab/run_scenarios.sh
```

Outputs are written to `data/raw/telemetry_*.csv` and `data/runs/{train_1..8,test_1..5}.json`.

---

### Step 4: Build 20-Second Sliding Windows

Convert raw CSV telemetry into labeled 20-second sliding windows (`data/windows.npz` and `data/windows_meta.pkl`):

```bash
.venv/bin/python model/dataset.py
```

Expected output confirms tensor shapes `(46424, 20, 16)` for dynamic features and `(46424, 14)` for static features (12,199 development windows + 34,225 test windows).

---

### Step 5: Train, Evaluate, Run Ablations, and Generate Plots

Run the evaluation pipeline in order (~10–12 minutes total on laptop CPU):

```bash
# 1. Train & evaluate all 7 models with per-seed LOSO-CV (3 seeds)
.venv/bin/python model/hybrid.py

# 2. Save final LSTM + compute permutation importance & branch ablation
.venv/bin/python model/finalize_lstm.py

# 3. Evaluate M1 (per-process state) & M2 (tier-2) fairly across all models + 3-seed ensemble
.venv/bin/python model/mitigation.py

# 4. Run shortcut-learning audit (static artifact rule + drop n_fds/n_sock/n_threads/rss_mb)
.venv/bin/python model/ablation.py

# 5. Regenerate system & LSTM architecture diagrams
.venv/bin/python report/diagrams.py
```

Key generated artifacts:
- `results/hybrid/metrics.json` and `results/hybrid/summary_table.csv` — main 7-model metrics and inference cost
- `results/hybrid/lstm_branch_ablation.json` — dynamic vs. static branch ablation for LSTM
- `results/hybrid/ablation_shortcut.json` and `ablation_shortcut.png` — shortcut-learning audit
- `results/mitigation/metrics.json` and `mitigation_recall.png` — fair M1/M2 mitigation comparison
- `results/model_rf.joblib`, `results/model_lstm.pt`, `results/model_hybrid.joblib` — saved models for the detector

---

### Step 6: Run the Detector and Inspect JSONL Alerts

You can run the detector either **live against Docker** or in **offline replay mode**.

#### Option A: Live Detection (with Docker running)

1. Make sure the lab containers are running:
   ```bash
   docker compose up -d
   ```
2. **Terminal 1** — Start the real-time detector (default `--model rf`; also supports `--model lstm` or `--model hybrid`):
   ```bash
   .venv/bin/python detector/detect.py --model rf
   ```
3. **Terminal 2** — Trigger the unseen 150-second demo session (3 simulated miners + 5 benign heavy workloads):
   ```bash
   docker compose exec victim python3 /opt/lab/orchestrate.py \
     --session demo --split test --seed 999 --duration 150
   ```
4. Watch **Terminal 1**: within **21–24 seconds** of each miner starting, a `"tier": 1` JSONL alert is printed with process identification (`pid`, `cmdline`, `real_exe`, `parent`), probability score, MITRE ATT&CK tags, human-readable evidence, and local SHAP attributions (plus one `"tier": 2` triage alert for `queue-worker`).

#### Option B: Offline Replay (No Docker Needed)

Replay the recorded demo session telemetry directly:

```bash
.venv/bin/python detector/detect.py --model rf \
  --csv data/raw/telemetry_1798223093.csv --once
```

Sample JSONL output (`tier: 1`, 10% throttled miner):

```json
{"time": "2026-12-26 02:26:20", "tier": 1, "alert": "Suspected cryptominer masquerading as system process", "pid": 432336, "process_name": "acpi_thermal", "cmdline": "[acpi_thermal]", "real_exe": "/root/.cache/.x/acpi_thermal", "parent": "docker-init", "score": 0.92, "mitre": ["T1496 Resource Hijacking", "T1036.005 Match Legitimate Name or Location"], "evidence": ["nama mirip kernel thread tetapi punya file executable", "file executable sudah dihapus dari disk (fileless)", "berjalan dari direktori tersembunyi", "cmdline diberi kurung siku seperti kernel thread", "binary tidak tercatat milik paket sistem (dpkg)", "CPU rata-rata 31% dengan 0 thread sibuk", "koneksi TCP keluar yang persisten"], "model": "rf", "shap_top_features": ["min_cpu_pct (+0.05)", "mean_cpu_pct (+0.05)", "cpu_active_frac (+0.05)", "exe_deleted (+0.04)", "exe_hidden_dir (+0.03)"]}
```

---

### Step 7: Build Word Reports (Optional) and Clean Up

To generate the Word reports (excluded from Git via `.gitignore`):

```bash
cd report && npm install && cd ..

# Standard report from LAPORAN.md
node report/build_docx.js LAPORAN.md LAPORAN.docx

# 2-column IEEE conference paper format
node report/build_ieee.js uas.docx
```

Stop and remove the Docker lab containers when done:

```bash
docker compose down
```

---

## Safety & Research Ethics

`lab/miner_sim.c` is strictly a **host-behavior simulator** built for defensive detection research. It does not mine real cryptocurrency, contains no exploitation or propagation code, and communicates exclusively with `fakepool` over an isolated Docker network (`internal: true`) with no internet access.
