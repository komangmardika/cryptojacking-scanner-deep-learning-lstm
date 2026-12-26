"""Host telemetry collector: membaca /proc untuk SEMUA proses (pid: host) tiap INTERVAL detik.

Output: /data/raw/telemetry_<epoch>.csv, satu baris per (waktu, proses).
Kolom label_* diambil dari environ proses (ditanam oleh orchestrator lab) dan HANYA dipakai
sebagai ground truth, tidak pernah sebagai fitur.
"""
import csv
import os
import re
import time

INTERVAL = float(os.environ.get("INTERVAL", "1.0"))
OUT_DIR = os.environ.get("OUT_DIR", "/data/raw")
CLK = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
NCPU = os.cpu_count() or 1

KTHREAD_RE = re.compile(
    r"^\[?(kworker|ksoftirqd|kswapd|kthreadd|migration|rcu_|watchdog|kdevtmpfs|khugepaged|"
    r"kcompactd|jbd2|cpuhp|irq/|scsi_|oom_reaper|writeback|kblockd|kintegrityd|ksmd|"
    r"kauditd|khungtaskd|kthrotld|ext4-|xfs|netns|mm_percpu|idle_inject|acpi_thermal)")
TMP_PREFIX = ("/tmp/", "/dev/shm/", "/var/tmp/", "/run/", "/dev/mqueue/")
STD_PORTS = {22, 25, 53, 80, 443, 3306, 5432, 6379, 8080, 8443}
SHELLS = {"sh", "bash", "dash", "zsh", "cron", "crond", "busybox", "nohup", "setsid"}

FIELDS = ["ts", "pid", "ppid", "comm", "exe", "cmdline0", "parent_comm", "uid", "state",
          "cpu_pct", "n_threads", "busy_threads", "rss_mb", "vms_mb", "vctx_rate", "ictx_rate",
          "minflt_rate", "majflt_rate", "rchar_rate", "wchar_rate", "rbytes_rate", "wbytes_rate",
          "n_fds", "n_sock", "n_tcp_est", "n_remote_nonstd", "age_s",
          "has_exe", "exe_deleted", "exe_in_tmp", "exe_hidden_dir", "comm_exe_mismatch",
          "kname", "kname_has_exe", "ppid_is_kthreadd", "cmd_brackets", "parent_is_shell",
          "pkg_owned", "label", "label_miner_id", "session"]


def rd(path, mode="r"):
    try:
        with open(path, mode) as f:
            return f.read()
    except (OSError, ValueError):
        return None


def boot_time():
    for line in (rd("/proc/stat") or "").splitlines():
        if line.startswith("btime"):
            return int(line.split()[1])
    return 0


BOOT = boot_time()
_pkg_cache = {}


def pkg_files(pid):
    """Set file milik paket dpkg di mount namespace proses (via /proc/pid/root)."""
    root = f"/proc/{pid}/root"
    try:
        st = os.stat(root)
    except OSError:
        return None
    key = (st.st_dev, st.st_ino)
    if key in _pkg_cache:
        return _pkg_cache[key]
    info = f"{root}/var/lib/dpkg/info"
    files = None
    try:
        names = os.listdir(info)
        files = set()
        for n in names:
            if n.endswith(".list"):
                files.update((rd(f"{info}/{n}") or "").split("\n"))
    except OSError:
        files = None                      # tidak ada dpkg (mis. LinuxKit) -> unknown
    _pkg_cache[key] = files
    return files


def tcp_table(pid):
    """inode -> (state, remote_port) dari net namespace proses."""
    tab = {}
    for proto in ("tcp", "tcp6"):
        for line in (rd(f"/proc/{pid}/net/{proto}") or "").splitlines()[1:]:
            p = line.split()
            if len(p) < 10:
                continue
            rport = int(p[2].split(":")[1], 16)
            tab[p[9]] = (p[3], rport)
    return tab


def parse_stat(pid):
    s = rd(f"/proc/{pid}/stat")
    if not s:
        return None
    r = s.rfind(")")
    comm = s[s.find("(") + 1:r]
    f = s[r + 2:].split()
    return {"comm": comm, "state": f[0], "ppid": int(f[1]), "minflt": int(f[7]),
            "majflt": int(f[9]), "cpu": int(f[11]) + int(f[12]), "nthr": int(f[17]),
            "start": int(f[19]) / CLK, "vsize": int(f[20]), "rss": int(f[21]) * PAGE}


def thread_cpu(pid):
    out = {}
    try:
        for tid in os.listdir(f"/proc/{pid}/task"):
            s = rd(f"/proc/{pid}/task/{tid}/stat")
            if s:
                f = s[s.rfind(")") + 2:].split()
                out[tid] = int(f[11]) + int(f[12])
    except OSError:
        pass
    return out


def status_fields(pid):
    d = {}
    for line in (rd(f"/proc/{pid}/status") or "").splitlines():
        k, _, v = line.partition(":")
        d[k] = v.strip()
    return d


def io_fields(pid):
    d = {}
    for line in (rd(f"/proc/{pid}/io") or "").splitlines():
        k, _, v = line.partition(":")
        d[k] = int(v)
    return d


def environ_labels(pid):
    raw = rd(f"/proc/{pid}/environ", "rb")
    lab = {}
    if raw:
        for kv in raw.split(b"\0"):
            if kv.startswith(b"LAB_"):
                k, _, v = kv.partition(b"=")
                lab[k.decode()] = v.decode(errors="replace")
    return lab


def static_features(pid, st, comm_of):
    exe = None
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        pass
    cmd = (rd(f"/proc/{pid}/cmdline", "rb") or b"").split(b"\0")[0].decode(errors="replace")
    deleted = bool(exe and exe.endswith(" (deleted)"))
    path = exe[:-10] if deleted else exe
    base = os.path.basename(path) if path else ""
    comm = st["comm"]
    kname = bool(KTHREAD_RE.match(comm))
    pkg = -1
    if path:
        files = pkg_files(pid)
        if files is not None:
            alt = path[4:] if path.startswith("/usr/") else "/usr" + path
            pkg = int(path in files or alt in files)
    pcomm = comm_of.get(st["ppid"], "")
    return {
        "exe": path or "", "cmdline0": cmd[:64], "parent_comm": pcomm,
        "has_exe": int(bool(path)), "exe_deleted": int(deleted),
        "exe_in_tmp": int(bool(path) and path.startswith(TMP_PREFIX)),
        "exe_hidden_dir": int(bool(path) and any(c.startswith(".") for c in path.split("/")[:-1] if c)),
        # comm dibatasi 15 char oleh kernel; mismatch bila basename exe tidak diawali comm
        "comm_exe_mismatch": int(bool(base) and not base.startswith(comm[:15]) and not comm.startswith(base[:15])),
        "kname": int(kname), "kname_has_exe": int(kname and bool(path)),
        "ppid_is_kthreadd": int(st["ppid"] == 2),
        "cmd_brackets": int(cmd.startswith("[")),
        "parent_is_shell": int(pcomm in SHELLS),
        "pkg_owned": pkg,
    }


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    out = open(f"{OUT_DIR}/telemetry_{int(time.time())}.csv", "w", newline="")
    w = csv.DictWriter(out, FIELDS)
    w.writeheader()
    prev, prev_thr, static_cache = {}, {}, {}
    last = time.time()
    while True:
        time.sleep(max(0.0, INTERVAL - (time.time() - last)))
        now = time.time()
        dt, last = now - last, now
        session = (rd("/data/current_session") or "none").strip()
        pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
        stats = {}
        for pid in pids:
            st = parse_stat(pid)
            if st:
                stats[pid] = st
        comm_of = {p: s["comm"] for p, s in stats.items()}
        cur = {}
        rows = []
        for pid, st in stats.items():
            key = (pid, st["start"])
            stt = status_fields(pid)
            io = io_fields(pid)
            vctx = int(stt.get("voluntary_ctxt_switches", 0) or 0)
            ictx = int(stt.get("nonvoluntary_ctxt_switches", 0) or 0)
            c = {"cpu": st["cpu"], "minflt": st["minflt"], "majflt": st["majflt"], "vctx": vctx,
                 "ictx": ictx, "rchar": io.get("rchar", 0), "wchar": io.get("wchar", 0),
                 "rb": io.get("read_bytes", 0), "wb": io.get("write_bytes", 0)}
            cur[key] = c
            p = prev.get(key)
            if p is None:
                continue                      # butuh 2 sampel untuk menghitung rate
            rate = lambda k: max(0, c[k] - p[k]) / dt
            cpu_pct = 100.0 * (c["cpu"] - p["cpu"]) / CLK / dt
            busy = 0
            if cpu_pct > 5:
                tc = thread_cpu(pid)
                pt = prev_thr.get(key, {})
                busy = sum(1 for t, v in tc.items() if t in pt and 100.0 * (v - pt[t]) / CLK / dt > 40)
                prev_thr[key] = tc
            else:
                prev_thr.pop(key, None)
            # socket
            n_fds = n_sock = n_est = n_ns = 0
            try:
                inodes = []
                for fd in os.listdir(f"/proc/{pid}/fd"):
                    n_fds += 1
                    try:
                        l = os.readlink(f"/proc/{pid}/fd/{fd}")
                    except OSError:
                        continue
                    if l.startswith("socket:["):
                        n_sock += 1
                        inodes.append(l[8:-1])
                if inodes:
                    tab = tcp_table(pid)
                    for ino in inodes:
                        if ino in tab and tab[ino][0] == "01":
                            n_est += 1
                            n_ns += int(tab[ino][1] not in STD_PORTS)
            except OSError:
                pass
            # dihitung ulang bila comm berubah (exec / prctl) atau tiap 15 detik
            sc = static_cache.get(key)
            if sc is None or sc[2] != st["comm"] or now - sc[3] > 15:
                static_cache[key] = (static_features(pid, st, comm_of), environ_labels(pid), st["comm"], now)
            sf, lab = static_cache[key][:2]
            sf["parent_comm"] = comm_of.get(st["ppid"], "")
            sf["parent_is_shell"] = int(sf["parent_comm"] in SHELLS)
            rows.append({
                "ts": round(now, 2), "pid": pid, "ppid": st["ppid"], "comm": st["comm"],
                "uid": (stt.get("Uid", "0").split() or ["0"])[0], "state": st["state"],
                "cpu_pct": round(cpu_pct, 2), "n_threads": st["nthr"], "busy_threads": busy,
                "rss_mb": round(st["rss"] / 2**20, 2), "vms_mb": round(st["vsize"] / 2**20, 1),
                "vctx_rate": round(rate("vctx"), 2), "ictx_rate": round(rate("ictx"), 2),
                "minflt_rate": round(rate("minflt"), 2), "majflt_rate": round(rate("majflt"), 2),
                "rchar_rate": round(rate("rchar")), "wchar_rate": round(rate("wchar")),
                "rbytes_rate": round(rate("rb")), "wbytes_rate": round(rate("wb")),
                "n_fds": n_fds, "n_sock": n_sock, "n_tcp_est": n_est, "n_remote_nonstd": n_ns,
                "age_s": round(now - (BOOT + st["start"]), 1),
                **sf,
                "label": lab.get("LAB_LABEL", "benign"), "label_miner_id": lab.get("LAB_MINER_ID", ""),
                "session": session,
            })
        # environ tidak bisa dibaca setelah proses selesai exec -> refresh label untuk proses baru
        for k in list(static_cache):
            if k not in cur:
                static_cache.pop(k, None)
        prev = cur
        w.writerows(rows)
        out.flush()


if __name__ == "__main__":
    main()
