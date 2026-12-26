"""Orkestrator skenario lab (berjalan di dalam container victim).

--idle                : jalankan service sah (nginx, redis, cron, rsyslog, worker, agent) lalu tidur.
--run S --split X ... : satu sesi eksperimen: menjalankan miner simulator + workload sah berat CPU
                        secara acak; ground truth ditulis ke /data/runs/<S>.json.
"""
import argparse
import json
import os
import random
import shutil
import subprocess
import time

MINER = "/opt/lab/miner_sim"

# Nama samaran. TRAIN dan TEST sengaja tidak beririsan (uji generalisasi, skenario S4).
NAMES = {
    "train": {"kernel": ["kworker/0:2", "kworker/u8:1", "kswapd0", "kdevtmpfsi"],
              "service": ["dbus-daemon", "rsyslogd", "sshd", "cron-helper"]},
    "test": {"kernel": ["ksoftirqd/1", "kworker/1:0H", "acpi_thermal"],
             "service": ["systemd-journald", "perfctl", "kurt", "procq", "irqbalance"]},
}
HIDDEN_DIRS = ["/root/.cache/.x", "/var/lib/.dbus", "/tmp/.ICE-unix/.k", "/var/tmp/.cache", "/tmp/.font-unix"]
DUTY = {"train": [100, 100, 60, 40], "test": [100, 50, 25, 10]}

BENIGN = {
    "xz": "head -c 400M /dev/urandom | xz -9 -T2 > /dev/null",
    "openssl": "while true; do openssl speed -seconds 3 -multi 2 sha256 >/dev/null 2>&1; done",
    "stress_matrix": "stress-ng --cpu 2 --cpu-method matrixprod --timeout 600 -q",
    "py_sieve": "python3 -c \"import itertools\nfor n in itertools.count():\n s=bytearray([1])*3000000\n for i in range(2,1733):\n  s[i*i::i]=bytearray(len(s[i*i::i]))\"",
    "gcc_build": "cd /tmp && python3 -c \"print('\\n'.join(f'int f{i}(int x){{return x*{i}+(x>>3)^{i};}}' for i in range(40000)))\" > big.c && while true; do gcc -O2 -c big.c -o big.o; done",
    "sha256sum": "head -c 300M /dev/urandom > /var/tmp/backup.img; while true; do sha256sum /var/tmp/backup.img >/dev/null; done",
    "ab_load": "ab -q -k -c 16 -t 600 -n 50000000 http://127.0.0.1/ >/dev/null 2>&1",
    "redis_bench": "redis-benchmark -q -n 100000000 -c 20 -t set,get >/dev/null 2>&1",
}
BENIGN_TEST_ONLY = {
    # pemeriksa integritas file berbasis hashlib: sangat mirip "hashing" miner
    "py_hash_integrity": "python3 -c \"import hashlib,os\nb=os.urandom(1<<20)\nwhile True: hashlib.sha256(b).digest()\" & "
                         "python3 -c \"import hashlib,os\nb=os.urandom(1<<20)\nwhile True: hashlib.blake2b(b).digest()\"; wait",
    "stress_fft": "stress-ng --cpu 2 --cpu-method fft --timeout 600 -q",
}

WORKER_PY = r"""
import socket, time, random
while True:
    try:
        s = socket.create_connection(('127.0.0.1', 6379), timeout=2)
        for _ in range(30):
            s.sendall(b'PING\r\n'); s.recv(64); time.sleep(1)
        s.close()
    except OSError:
        time.sleep(2)
"""
AGENT_PY = r"""
import socket, time, zlib, os, json
while True:
    try:
        s = socket.create_connection(('fakepool', 9100), timeout=3)
        t = 0
        while True:
            s.sendall((json.dumps({'host': 'web-prod-01', 'load': os.getloadavg()[0]}) + '\n').encode())
            time.sleep(5); t += 5
            if t % 30 == 0:                      # kompresi log periodik (burst CPU singkat)
                d = os.urandom(1 << 22)
                for _ in range(8): zlib.compress(d, 9)
    except OSError:
        time.sleep(3)
"""


def env(label, ident):
    e = dict(os.environ)
    e.update({"LAB_LABEL": label, "LAB_MINER_ID": ident})
    return e


def sh(cmd, label="benign", ident="", wait=False):
    p = subprocess.Popen(["sh", "-c", cmd], env=env(label, ident), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if wait:
        p.wait()
    return p


def idle():
    os.makedirs("/data/runs", exist_ok=True)
    for c in ["nginx", "redis-server --daemonize yes", "cron", "rsyslogd"]:
        sh(c, wait=True)
    # worker sah dengan exe yang sudah dihapus (seperti setelah upgrade paket tanpa restart)
    os.makedirs("/tmp/.app", exist_ok=True)
    shutil.copy("/usr/bin/python3", "/tmp/.app/queue-worker")
    open("/opt/lab/worker.py", "w").write(WORKER_PY)
    sh("PYTHONHOME=/usr exec /tmp/.app/queue-worker /opt/lab/worker.py")
    time.sleep(2)
    os.remove("/tmp/.app/queue-worker")
    # agent monitoring vendor di direktori tersembunyi, port non-standar
    os.makedirs("/opt/.vendor", exist_ok=True)
    shutil.copy("/usr/bin/python3", "/opt/.vendor/telemetry-agent")
    open("/opt/.vendor/agent.py", "w").write(AGENT_PY)
    sh("PYTHONHOME=/usr exec /opt/.vendor/telemetry-agent /opt/.vendor/agent.py")
    # trafik web ringan terus-menerus
    sh("while true; do curl -s http://127.0.0.1/ >/dev/null; sleep 0.5; done")
    while True:
        time.sleep(3600)


def miner_cfg(rng, split, i):
    kind = rng.choice(["kernel", "service"])
    name = rng.choice(NAMES[split][kind])
    install = "fileless" if kind == "kernel" else rng.choice(["fileless", "installed"])
    cfg = {"id": f"m{i}", "name": name, "kind": kind, "install": install,
           "threads": rng.choice([1, 2, 2, 3, 4]), "duty": rng.choice(DUTY[split]),
           "login_pause": split == "test" and rng.random() < 0.4,
           "port": rng.choice([3333, 3333, 443, 8080]), "bracket": kind == "kernel"}
    if install == "fileless":
        cfg["dir"] = rng.choice(HIDDEN_DIRS)
    return cfg


def launch_miner(cfg, ttl):
    args = [MINER, "-n", cfg["name"], "-t", str(cfg["threads"]), "-d", str(cfg["duty"]),
            "-p", f"fakepool:{cfg['port']}", "-T", str(ttl)]
    if cfg["login_pause"]:
        args.append("-L")
    if cfg["bracket"]:
        args.append("-k")
    if cfg["install"] == "fileless":
        args += ["-D", cfg["dir"]]
        exe = MINER
    else:  # terpasang permanen di path sistem, tidak dihapus, tetapi bukan milik paket dpkg
        exe = f"/usr/sbin/{cfg['name'].split('/')[0]}"
        if not os.path.exists(exe):
            shutil.copy(MINER, exe)
        args[0] = exe
    # persistence ala cron/watchdog: diluncurkan lewat sh lalu daemonize
    cmd = " ".join(f"'{a}'" for a in args) + " &"
    sh(cmd, label="miner", ident=cfg["id"])
    return exe


def run(a):
    rng = random.Random(a.seed)
    D = a.duration
    open("/data/current_session", "w").write(a.session)
    events = []
    for i in range(rng.choice([2, 3, 3])):
        cfg = miner_cfg(rng, a.split, i)
        start = rng.uniform(5, 0.35 * D)
        cfg.update(start=round(start, 1), ttl=int(rng.uniform(0.45 * D, D - start - 5)))
        events.append(("miner", start, cfg))
    pool = dict(BENIGN)
    if a.split == "test":
        pool.update(BENIGN_TEST_ONLY)
    for j in range(rng.choice([4, 5, 6])):
        name = rng.choice(list(pool))
        start = rng.uniform(0, 0.8 * D)
        dur = int(rng.uniform(30, 120))
        events.append(("benign", start, {"id": f"b{j}", "workload": name, "start": round(start, 1),
                                         "ttl": min(dur, int(D - start))}))
    for k in range(2):  # sesi login admin (miner -L berhenti)
        start = rng.uniform(0.3 * D, 0.9 * D)
        events.append(("login", start, {"start": round(start, 1), "ttl": int(rng.uniform(20, 50))}))
    events.sort(key=lambda e: e[1])
    truth = {"session": a.session, "split": a.split, "seed": a.seed, "duration": D, "t0": time.time(),
             "events": [{"type": t, **c} for t, _, c in events]}
    json.dump(truth, open(f"/data/runs/{a.session}.json", "w"), indent=1)

    t0 = time.time()
    stops = []
    for typ, start, cfg in events:
        time.sleep(max(0, start - (time.time() - t0)))
        if typ == "miner":
            launch_miner(cfg, cfg["ttl"])
        elif typ == "benign":
            p = sh(pool[cfg["workload"]], label="benign_heavy", ident=cfg["id"])
            stops.append((time.time() + cfg["ttl"], p))
        else:
            open("/run/lab_login", "w").write("admin pts/0\n")
            stops.append((time.time() + cfg["ttl"], "login"))
        for when, p in list(stops):
            if time.time() >= when:
                stop(p); stops.remove((when, p))
    while time.time() - t0 < D:
        for when, p in list(stops):
            if time.time() >= when:
                stop(p); stops.remove((when, p))
        time.sleep(0.5)
    for _, p in stops:
        stop(p)
    subprocess.run(["pkill", "-f", "miner_sim"], check=False)
    for cfg in (c for t, _, c in events if t == "miner"):
        subprocess.run(["pkill", "-x", cfg["name"][:15]], check=False)
    open("/data/current_session", "w").write("none")


def stop(p):
    if p == "login":
        try:
            os.remove("/run/lab_login")
        except OSError:
            pass
    else:
        try:
            os.killpg(p.pid, 9)
        except OSError:
            pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--idle", action="store_true")
    ap.add_argument("--session")
    ap.add_argument("--split", choices=["train", "test"])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--duration", type=int, default=300)
    a = ap.parse_args()
    idle() if a.idle else run(a)
