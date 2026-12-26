# Deteksi Bot Cryptomining yang Menyamar sebagai Proses Sistem Linux Menggunakan LSTM Dua Cabang

**Ujian Akhir Semester — Advanced Security System**

Program Magister · Desember 2026

---

## Ringkasan

Laporan ini merancang dan mengimplementasikan sistem untuk **mendeteksi, mengidentifikasi, dan menganalisis** bot *cryptomining* (cryptojacking) di server Linux yang menyamar sebagai proses sistem, misalnya `[kworker/0:2]`, `kswapd0`, `systemd-journald`, atau `perfctl`. Sistem ini mengumpulkan telemetri perilaku tiap proses dari `/proc`, membentuk jendela deret waktu 20 detik, lalu mengklasifikasikannya dengan **LSTM dua cabang**. Cabang pertama adalah LSTM untuk deret perilaku dinamis. Cabang kedua adalah MLP untuk indikator penyamaran statis. Model dibandingkan dengan dua aturan (ambang CPU dan aturan *masquerade*), Random Forest, dan Isolation Forest. Pengujian dilakukan di lab Docker terisolasi dengan *miner simulator* yang meniru teknik kampanye nyata 2024–2026. Simulator ini bukan malware dan tidak terhubung ke pool publik.

**Hasil utama.** Data uji berisi 34.225 jendela dari 5 sesi uji dengan 13 instans miner. Semua instans memakai nama samaran, tingkat throttling, dan mode penghindaran yang tidak ada di data latih. Pada data ini, LSTM dua cabang mencapai **F1 0,885** (presisi 1,000, recall 0,793) dengan **FPR 0** dan mendeteksi **13/13 instans miner** dalam median **20 detik**. Sebagai pembanding, aturan ambang CPU hanya mencapai F1 0,367 dengan FPR 32% pada workload sah yang berat, dan aturan *masquerade* mencapai F1 0,699. Ada dua temuan yang perlu dicatat dengan jujur. Pertama, **Random Forest** pada fitur agregat meranking data uji dengan sempurna (PR-AUC 1,000) dan mencapai F1 0,984 bila ambangnya 0,5. Artinya, keunggulan LSTM di protokol utama datang dari kalibrasi ambang, bukan dari pemodelan temporal. Kedua, LSTM lemah terhadap miner yang **berhenti saat admin login** (recall 0,275). Model hibrida LSTM + aturan masquerade menaikkan recall keseluruhan menjadi 0,970.

---

## a. Identifikasi Permasalahan dan Pertanyaan Penelitian

### a.1 Latar belakang: insiden terbaru

Cryptojacking adalah pemakaian sumber daya komputasi korban tanpa izin untuk menambang mata uang kripto. Di MITRE ATT&CK teknik ini tercatat sebagai **T1496 Resource Hijacking**. Targetnya kini bergeser ke server Linux, cloud, dan server AI/GPU. Penyerang hampir selalu menambang **Monero (XMR)** dengan **XMRig**, karena algoritma RandomX efisien di CPU dan transaksinya sulit dilacak. Beberapa kampanye nyata yang relevan:

| Kampanye (pelapor, waktu) | Akses awal | Teknik penyamaran / penghindaran |
|---|---|---|
| **SANSAR / REF3364** (Elastic Security Labs, Okt–Nov 2026) | Ray job agent tanpa autentikasi di host GPU | XMRig 6.25.0 diganti nama menjadi `kurt`, SRBMiner menjadi `tilki`. Rootkit kernel `acpi_thermal_mgr.ko` (ftrace) menyembunyikan proses, file, dan socket. NVML dimodifikasi sehingga penggunaan GPU tampil 0%. |
| **Langflow CVE-2026-33017** (Trend Micro, Mar–Apr 2026) | RCE tanpa autentikasi di Langflow (server AI) | Dropper Go `lambsys` mematikan miner pesaing dan mengekstrak XMRig custom `procq` ke direktori tersembunyi. Koneksi ke pool lewat TCP/3333. Persistence lewat cron tiap 5 menit plus loop watchdog bash tiap 60 detik. |
| **XMRig + penyalahgunaan PAM** (Group-IB, Mei 2026) | — | Menyalahgunakan Linux PAM supaya miner tidak terlihat oleh analis SOC. |
| **Penyamaran kernel thread** (Security Boulevard, Okt 2026; Trend Micro QLNX 2026) | beragam | Proses user-space menamai dirinya `[kworker/...]`, `[ksoftirqd/..]`, dll. Penyamaran ini hanya pada nama: kernel thread asli punya PPID 2, tidak punya file executable, dan VSZ/RSS-nya 0. |
| **perfctl** (Aqua Nautilus, Okt 2024) | >20.000 jenis miskonfigurasi, CVE-2023-33246 (RocketMQ), eskalasi CVE-2021-4034 | Nama meniru tool `perf`. Menyalin diri dengan nama binary sistem, memasang rootkit dan utilitas palsu (`ldd`, `lsof`). **Berhenti menambang saat ada user login** dan hanya aktif saat server idle. |
| **RedTail** (Akamai, Mei 2024) | PAN-OS CVE-2024-3400 (CVSS 10) | Memakai pool privat dan teknik anti-riset. |

### a.2 Rumusan masalah

Dari kasus-kasus di atas, miner modern menghindari deteksi dengan beberapa cara:

1. **Penyamaran nama (T1036.005 Match Legitimate Name or Location).** Nama proses (`comm`/`argv[0]`) diganti menjadi nama kernel thread atau daemon sistem. Admin yang melihat `top`/`ps` menganggapnya proses wajar.
2. **Fileless / penghapusan jejak.** Binary disalin ke direktori tersembunyi (`/tmp/.ICE-unix/.k`, `/var/tmp/.cache`), dijalankan, lalu dihapus. Karena tidak ada file di disk, antivirus berbasis *hash/signature* tidak punya objek untuk dipindai.
3. **Throttling CPU.** Miner hanya memakai 10–50% CPU sehingga tidak memicu alert ambang CPU.
4. **Sadar konteks.** Seperti perfctl, miner berhenti saat admin login. Pada saat itu perilakunya tidak tampak.
5. **Binary unik per kampanye.** XMRig dikompilasi ulang atau dipacking (`procq`, `kurt`), sehingga hash dan YARA cepat usang.

Akibatnya, deteksi berbasis tanda tangan atau satu aturan statis mudah ditembus. Yang dibutuhkan adalah pendekatan berbasis **perilaku temporal** proses yang tetap bisa **dijelaskan** kepada analis.

### a.3 Pertanyaan penelitian

- **RQ1.** Apakah LSTM yang memodelkan deret waktu perilaku proses dapat membedakan miner yang menyamar dari (i) service sistem yang sah dan (ii) beban kerja sah yang juga berat CPU, seperti kompresi, kompilasi, hashing, dan benchmark?
- **RQ2.** Seberapa tahan model terhadap teknik penghindaran yang **tidak ada di data latih**: throttling CPU yang lebih rendah (25% dan 10%), jeda saat admin login, nama samaran baru, dan binary yang "terpasang" di path sistem (bukan di /tmp)?
- **RQ3.** Fitur apa yang paling menentukan keputusan model, dan bagaimana alert dijelaskan kepada analis?

### a.4 Batasan

- Platform: server Linux (container Ubuntu 24.04). Target utama adalah miner CPU (XMRig/RandomX). Miner GPU dan rootkit kernel di luar cakupan. Implikasinya dibahas di bagian d.
- Miner yang dipakai adalah **simulator** yang meniru perilaku host-level XMRig. Simulator ini tidak menambang kripto sungguhan dan tidak memuat kode eksploitasi atau penyebaran.

---

## b. Studi Literatur dan Keterbatasan Metode

### b.1 Peta pendekatan deteksi cryptojacking

| Kelompok | Contoh karya | Ide utama | Keterbatasan |
|---|---|---|---|
| **Signature / IOC** | YARA, hash XMRig, daftar domain pool, ClamAV | Mencocokkan pola binary/string (`stratum+tcp`, `donate-level`) atau IOC | Gagal pada binary yang dikompilasi ulang, dipacking, atau fileless (`procq`, `kurt`). IOC cepat usang. |
| **Aturan perilaku sederhana** | Alert CPU > X%; aturan Elastic *Executable Masquerading as Kernel Process*; analitik Splunk kworker dari path writable | Ambang tetap atau pencocokan pola nama/path | Ambang CPU memicu banyak false positive pada beban sah dan mudah ditembus dengan throttling. Aturan masquerade hanya menangkap nama kernel thread, tidak menangkap nama daemon (`systemd-journald`, `perfctl`) yang dipasang di path sistem. |
| **Berbasis jaringan** | Deteksi protokol Stratum, DNS ke domain pool, CMTracker (Hong dkk., CCS 2018) | Pola lalu lintas atau metode JSON-RPC `login/submit` | Lalu lintas TLS, proxy, atau pool privat (RedTail, Linuxsys) menyembunyikan payload. Tidak bisa menunjuk proses mana pelakunya. |
| **Browser / WebAssembly** | MineSweeper (Konoth dkk., CCS 2018), CMTracker | Analisis kode wasm dan profil stack hashing | Khusus cryptojacking di browser, tidak berlaku untuk miner host. |
| **Hardware Performance Counter (HPC) + ML** | Gangwal dkk. (arXiv 1909.00268), survei HPC-ML (Pegoraro Chenet dkk., IEEE Access 2024) | Pola hitungan cache-miss/instruksi khas algoritma mining diklasifikasi dengan ML | Butuh akses PMU (sering tidak tersedia di VM/cloud). Fitur bergantung arsitektur CPU. Kebanyakan dievaluasi pada miner tanpa penyamaran atau throttling. |
| **Syscall / dinamis + Deep Learning** | Darabian dkk. (J. Grid Computing 2020): DL statis+dinamis pada sampel PE; CryptoGuard (arXiv 2510.18324, 2025): LSTM/CNN pada trace syscall di cloud Linux | Urutan system call sebagai sekuens untuk LSTM/CNN | Tracing syscall berat (overhead). Evaluasi umumnya *random split* di level sampel, sehingga bisa terjadi kebocoran antara train dan test. Jarang diuji terhadap throttling, jeda saat login, dan nama samaran baru. Model hitam sulit dijelaskan ke analis. |
| **Statis + DL** | CNN/LSTM pada opcode | Klasifikasi binary | Tidak berlaku untuk proses fileless (tidak ada file). Rentan terhadap obfuscation. |

### b.2 Keterbatasan metode yang dipilih (LSTM) dan sejenisnya

Metode yang dipilih adalah LSTM (Hochreiter & Schmidhuber, 1997) pada deret metrik proses. Keterbatasan yang tercatat di literatur dan di keluarga metode serupa:

1. **Butuh data berlabel dan lab yang realistis.** Dataset publik cryptojacking host-level hampir tidak ada. Akibatnya, sebagian besar studi memakai data lab sendiri yang mungkin tidak mewakili produksi.
2. **Generalisasi.** Model bisa menghafal artefak lab, misalnya nama tertentu atau port tertentu. Dengan *random split* per jendela, jendela yang tumpang tindih dari proses yang sama masuk ke train dan test sekaligus (*data leakage*), sehingga akurasi tampak 99% padahal generalisasinya buruk.
3. **Penghindaran adaptif.** Penyerang bisa meniru profil beban sah, menurunkan duty cycle, atau berhenti saat diamati. Model hanya melihat yang tampak di telemetri.
4. **Kebutaan terhadap rootkit.** Bila rootkit kernel menyembunyikan proses dari `/proc` (SANSAR, perfctl), semua detektor berbasis `/proc` termasuk sistem ini buta. Diperlukan sumber telemetri lain seperti eBPF atau pemantauan dari luar host.
5. **Interpretabilitas.** LSTM adalah model hitam. Analis SOC butuh alasan sebuah alert dibuat.
6. **Concept drift.** Workload sah berubah seiring waktu sehingga model perlu dilatih ulang.

### b.3 Posisi penelitian ini

Penelitian ini menjawab sebagian keterbatasan di atas:

- **Telemetri ringan** dari `/proc` (tanpa PMU dan tanpa tracing syscall), sehingga bisa jalan di VM/cloud.
- **Gabungan sinyal temporal dan sinyal penyamaran** dalam satu model dua cabang.
- **Split per sesi** dengan nama samaran, tingkat throttling, mode login-pause, dan workload sah tambahan yang **sengaja berbeda** antara train dan test, untuk mengukur generalisasi dengan jujur.
- **Ablasi** model tanpa fitur statis, untuk melihat apakah model hanya menghafal nama.
- **Penjelasan**: permutation importance, SHAP, dan alasan per alert dalam bahasa manusia.

---

## c. Arsitektur Sistem

### c.1 Gambaran umum

Sistem terdiri atas empat lapis: (1) lab terisolasi yang menghasilkan ancaman dan aktivitas normal, (2) collector telemetri host, (3) pipeline dataset–model–analisis, dan (4) detektor real-time yang mengeluarkan alert beserta penjelasannya.

![Arsitektur sistem deteksi cryptominer yang menyamar](results/arsitektur_sistem.png)

### c.2 Komponen

**1. Lab dan simulator ancaman** (`lab/`)

- `miner_sim.c` meniru perilaku host XMRig:
  - thread hashing dengan *scratchpad* 2 MiB per thread dan akses memori acak (memory-hard seperti RandomX);
  - klien Stratum (`login` dengan agent `XMRig/6.25.0`, `submit` share, `keepalived`);
  - menyamar lewat `prctl(PR_SET_NAME)` dan penimpaan `argv[0]` (opsional dengan kurung siku seperti kernel thread);
  - mode *fileless*: menyalin diri ke direktori tersembunyi, `execv`, lalu `unlink`;
  - throttling *duty cycle*;
  - berhenti saat admin login, meniru perfctl.
- `orchestrate.py` menjalankan sesi acak (seed tetap) yang berisi 2–3 miner, 4–6 workload sah berat, dan 2 sesi login admin. Ground truth ditulis ke `data/runs/*.json`.
- Variasi yang **sengaja dipisah** antara train dan test:

| Aspek | Train (8 sesi; 2 terakhir = validasi) | Test (5 sesi) |
|---|---|---|
| Nama samaran kernel | `kworker/0:2`, `kworker/u8:1`, `kswapd0`, `kdevtmpfsi` | `ksoftirqd/1`, `kworker/1:0H`, `acpi_thermal` |
| Nama samaran service | `dbus-daemon`, `rsyslogd`, `sshd`, `cron-helper` | `systemd-journald`, `perfctl`, `kurt`, `procq`, `irqbalance` |
| Duty cycle CPU | 100, 60, 40 % | 100, 50, **25, 10** % |
| Pause saat login | tidak ada | 40% miner |
| Workload sah | 8 jenis | 8 jenis + **hashlib integrity checker** + **stress-ng fft** |

**2. Collector telemetri** (`collector/collect.py`)

Collector berjalan di PID namespace host dan membaca `/proc/<pid>/{stat,status,io,fd,net/tcp,exe,cmdline}` untuk semua proses setiap 1 detik.

- **16 fitur dinamis:** CPU%, jumlah thread, *busy threads* (thread dengan CPU > 40%), RSS, laju context switch sukarela/paksa, laju minor/major page fault, laju rchar/wchar/read_bytes/write_bytes, jumlah fd, jumlah socket, koneksi TCP ESTABLISHED, dan koneksi ke port non-standar.
- **14 fitur statis (indikator penyamaran):** punya exe, exe terhapus, exe di direktori sementara, exe di direktori tersembunyi, nama ≠ nama file exe, nama mirip kernel thread, nama kernel thread tetapi punya exe, PPID = 2, cmdline berkurung siku, parent berupa shell/cron, binary dimiliki paket dpkg (ya/tidak/tak diketahui; dicek lewat `/proc/<pid>/root/var/lib/dpkg`), dan uid 0.
- Label diambil dari variabel lingkungan `LAB_LABEL` yang ditanam orkestrator. Label **hanya dipakai sebagai ground truth**, tidak pernah sebagai fitur.

**3. Pembentukan dataset** (`model/dataset.py`)

- Jendela geser **W = 20 langkah (20 detik)** per proses.
- Fitur laju diberi transformasi log1p lalu standardisasi.
- Split **per sesi**, bukan per jendela, untuk menghindari kebocoran data. Jendela proses idle di data latih disubsampel 25%.

**4. Model utama: LSTM dua cabang** (`model/lstm.py`)

![Arsitektur LSTM dua cabang](results/arsitektur_lstm.png){width=600}

- Pelatihan: loss BCE dengan `pos_weight` untuk ketidakseimbangan kelas, Adam (lr 1e-3), *early stopping* berdasarkan PR-AUC validasi, dan 3 seed.
- Ambang keputusan dipilih dari F1 maksimum di set validasi.
- **Ablasi** *LSTM (dyn only)* tanpa cabang statis.

**5. Pembanding** (`model/baselines.py`)

- *Rule-CPU*: rata-rata CPU > 50%.
- *Rule-Masquerade*: nama kernel thread yang punya exe, atau exe terhapus di /tmp (setara aturan Elastic/Splunk).
- *Random Forest*: fitur agregat jendela, yaitu mean/std/max/min/last ditambah fitur statis.
- *Isolation Forest*: tanpa label, hanya dilatih pada data benign.

**6. Analisis dan penjelasan** (`model/explain.py`)

- Permutation importance untuk LSTM: penurunan PR-AUC bila satu fitur diacak.
- SHAP TreeExplainer untuk RF.
- `explain_alert()` mengubah fitur menjadi alasan dalam bahasa manusia.

**7. Detektor real-time** (`detector/detect.py`)

Detektor membaca stream CSV collector, menyimpan buffer 20 detik per proses, dan menjalankan inferensi tiap 5 detik. Hasilnya berupa alert JSON yang **mengidentifikasi** PID, nama samaran, exe asli, parent, skor, teknik MITRE ATT&CK (T1496, T1036.005), dan bukti.

---

## d. Hasil Eksperimen

### d.1 Lingkungan dan dataset

| Item | Nilai |
|---|---|
| Host | MacBook (Apple Silicon, 10 core), Docker (OrbStack) VM Linux arm64; victim dibatasi 6 CPU |
| Koleksi | 13 sesi × 240 detik (8 train, termasuk 2 validasi; 5 test), sampling 1 detik, ±55 menit |
| Telemetri mentah | 198.599 baris (proses × detik), 1.172 instans proses, 40 nama proses unik |
| Label baris | benign 180.885 · benign_heavy 13.106 · miner 4.608 |
| Jendela (20 s) | total 46.424: train 9.321 (834 miner), validasi 2.878 (361 miner), test 34.225 (813 miner, 1.232 benign_heavy) |
| Instans miner | train 15, validasi 5, test 13 (nama, duty cycle, dan mode di test tidak ada di train) |

Proses latar yang sah mencakup service di container victim (nginx, redis, cron, rsyslog, queue-worker, telemetry-agent) dan proses lain di VM Docker yang sama (dockerd, containerd, postgres, java, dan lain-lain). Ini menambah keragaman perilaku normal. Workload sah yang berat CPU di set test mencakup `ab`, `gcc/cc1`, `xz`, `stress-ng` (matrixprod dan **fft**, baru), `redis-benchmark`, dan **pemeriksa integritas hashlib Python** (baru, perilaku hashing yang sangat mirip miner).

### d.2 Protokol evaluasi

- **Split per sesi.** Seluruh proses dari satu sesi masuk ke satu split saja.
- **Ambang keputusan** model yang dilatih (RF, IsolationForest, LSTM) dipilih dari F1 maksimum di set **validasi**. Aturan memakai ambang tetap.
- **Pengulangan.** RF dan LSTM dilatih dengan 3 seed. Tabel utama memakai seed dengan F1 validasi-ambang terbaik, dan rata-rata ± simpangan baku dilaporkan terpisah.
- **Metrik.** Precision, recall, F1, FPR, ROC-AUC, dan PR-AUC dihitung per jendela. Detection rate per skenario S1–S4, FPR pada workload berat (S5), jumlah instans miner yang terdeteksi, dan latensi deteksi.

### d.3 Hasil keseluruhan (data uji)

| Model | Precision | Recall | F1 | FPR | ROC-AUC | PR-AUC | Instans terdeteksi |
|---|---|---|---|---|---|---|---|
| Rule-CPU > 50% | 0,336 | 0,403 | 0,367 | 0,019 | – | – | 7/13 |
| Rule-Masquerade | 0,571 | 0,902 | 0,699 | 0,016 | – | – | 12/13 |
| Isolation Forest | 0,212 | 0,272 | 0,238 | 0,025 | 0,900 | 0,148 | 5/13 |
| Random Forest | **1,000** | 0,449 | 0,620 | **0,000** | **1,000** | **1,000** | 7/13 |
| **LSTM (dyn+static)** | **1,000** | 0,793 | **0,885** | **0,000** | 0,989 | 0,864 | **13/13** |
| LSTM (dyn only), ablasi | 0,991 | 0,786 | 0,877 | 0,000 | 1,000 | 0,988 | 13/13 |
| Hibrida LSTM ∨ Rule-Masquerade | 0,589 | **0,970** | 0,733 | 0,016 | – | – | 13/13 |

Rata-rata 3 seed (± simpangan baku): LSTM (dyn+static) F1 0,838 ± 0,033 dan PR-AUC 0,908 ± 0,065. LSTM (dyn only) F1 0,771 ± 0,091 dan PR-AUC 0,780 ± 0,228. Random Forest F1 0,614 ± 0,004 dan PR-AUC 1,000 ± 0,000.

![Kurva ROC (sumbu FPR logaritmik) dan Precision-Recall pada data uji](results/roc_pr.png)

![Confusion matrix LSTM dua cabang pada data uji](results/confusion_lstm.png){width=320}

### d.4 Hasil per skenario (detection rate / recall per jendela)

| Skenario | n jendela | Rule-CPU | Rule-Masq. | IForest | RF | LSTM | LSTM dyn | Hibrida |
|---|---|---|---|---|---|---|---|---|
| S1 CPU penuh | 118 | 1,000 | 1,000 | 0,958 | 0,915 | 1,000 | 1,000 | 1,000 |
| S2 throttle 50% | 118 | 0,669 | 0,568 | 0,568 | 0,568 | 0,966 | 0,975 | 0,966 |
| S2 throttle 25% *(baru)* | 300 | 0,403 | 1,000 | 0,110 | 0,633 | 0,957 | 0,917 | 1,000 |
| S2 throttle 10% *(baru)* | 70 | 0,000 | 1,000 | 0,000 | 0,000 | 0,986 | 0,986 | 1,000 |
| S3 berhenti saat login *(baru)* | 207 | 0,048 | 0,860 | 0,039 | 0,000 | 0,275 | 0,300 | 0,903 |
| S4 nama kernel baru | 550 | 0,355 | 1,000 | 0,256 | 0,456 | 0,747 | 0,744 | 1,000 |
| S4 nama service baru, fileless | 183 | 0,661 | 1,000 | 0,437 | 0,623 | 0,973 | 0,934 | 1,000 |
| S4 nama service baru, terpasang di /usr/sbin | 80 | 0,150 | **0,000** | 0,000 | 0,000 | **0,700** | 0,738 | 0,700 |
| **S5 FPR workload sah berat** | 1.232 | **0,320** | 0,000 | 0,192 | 0,000 | **0,000** | 0,000 | 0,000 |

Proses sah yang memicu false positive: Rule-CPU memicu alert pada `ab`, `cc1`, `python3`, `redis-benchmark`, `stress-ng-cpu`, dan `xz`. Rule-Masquerade memicu alert pada `queue-worker` (worker sah yang exe-nya terhapus setelah "upgrade"). Isolation Forest memicu alert pada 10 proses sah, termasuk `dockerd`, `java`, dan `nginx`. Pada ambang validasi, LSTM dan RF tidak menghasilkan false positive.

![Detection rate per skenario pada data uji](results/scenario_recall.png)

### d.5 Analisis sensitivitas ambang (temuan penting)

Set validasi ternyata **jenuh**: PR-AUC validasi = 1,000 untuk semua model, karena isinya mirip data latih. Akibatnya ambang yang dipilih menjadi sangat ketat (RF 0,97–0,985) dan tidak mewakili data uji yang lebih sulit. Karena itu evaluasi diulang dengan ambang probabilitas standar 0,5:

| Model (seed terbaik) | Precision | Recall | F1 | FPR | S3 login | S4 terpasang | FP pada |
|---|---|---|---|---|---|---|---|
| Random Forest | 1,000 | 0,968 | **0,984** | 0,000 | **0,884** | 0,675 | – |
| LSTM (dyn+static) | 0,575 | 0,813 | 0,673 | 0,015 | 0,309 | 0,725 | `python3` (hashlib), `stress-ng-cpu` |
| LSTM (dyn only) | 0,961 | 0,855 | 0,905 | 0,001 | 0,464 | 0,800 | `stress-ng-cpu` |

Pada ambang 0,5, F1 Random Forest stabil di ketiga seed (0,984–0,985). F1 LSTM (dyn+static) bervariasi antara 0,673 dan 0,758. **Kesimpulannya: dalam lab ini, keunggulan LSTM di tabel d.3 datang dari pemilihan ambang, bukan dari kemampuan membedakan yang lebih baik.** Statistik agregat jendela 20 detik (rata-rata/minimum CPU, jumlah thread, koneksi TCP, exe terhapus) sudah cukup untuk memisahkan kelas. LSTM juga lebih sensitif terhadap pergeseran distribusi (workload hashing baru yang tidak ada di data latih).

### d.6 Analisis dan penjelasan model (RQ3)

![Permutation importance LSTM: penurunan PR-AUC uji bila satu fitur diacak](results/feature_importance_lstm.png){width=460}

- **LSTM** bertumpu hampir sepenuhnya pada **fitur dinamis**. Penurunan PR-AUC bila fitur diacak: `cpu_pct` (0,41), `n_fds` (0,17), `n_threads` (0,12), `n_tcp_est` (0,11), `rss_mb` (0,05), `n_remote_nonstd` (0,05). Fitur statis hanya berkontribusi kecil (`pkg_owned_yes` 0,035; `kname` 0,019; `exe_deleted` 0,017). Ini konsisten dengan hasil ablasi: menghapus cabang statis hampir tidak mengubah hasil. Sidik jari perilaku yang dipelajari adalah "CPU stabil, beberapa thread, fd sedikit, satu koneksi TCP persisten".
- **Random Forest (SHAP)**: fitur teratas adalah `min_cpu_pct`, `mean_cpu_pct`, **`exe_deleted`**, `last_cpu_pct`, `mean_n_threads`, `min_n_threads`, dan **`pkg_owned_no`**. RF memakai indikator penyamaran secara eksplisit. Inilah yang menjelaskan mengapa RF tetap mendeteksi miner yang sedang berhenti (S3), sedangkan LSTM tidak.
- **Mengapa LSTM gagal di S3.** Selama data latih, setiap miner selalu aktif, sehingga model tidak pernah melihat miner yang "diam". Ketika miner berhenti, sinyal dinamisnya hilang, dan cabang statis tidak cukup kuat untuk mempertahankan skor. Ilustrasinya ada pada gambar berikut: skor LSTM turun dari 0,89 ke 0,19 sekitar 20 detik setelah admin login, tepat ketika CPU turun ke 0%.

![Contoh timeline: miner acpi_thermal (duty 10%) berhenti saat admin login](results/timeline_example.png)

**Uji detektor real-time.** Sesi demo baru (seed 999, tidak dipakai saat pelatihan) dijalankan dengan 3 miner: `[acpi_thermal]` 3 thread dengan pause-on-login, `[acpi_thermal]` duty 10%, dan `[kworker/1:0H]`. Detektor mengeluarkan **3 alert untuk 3 miner** dengan latensi 23,8 s, 23,0 s, dan 21,9 s, tanpa alert salah. Contoh alert:

```
{"alert": "Suspected cryptominer masquerading as system process",
 "pid": 432336, "process_name": "acpi_thermal", "cmdline": "[acpi_thermal]",
 "real_exe": "/root/.cache/.x/acpi_thermal", "parent": "docker-init", "score": 0.8939,
 "mitre": ["T1496 Resource Hijacking", "T1036.005 Match Legitimate Name or Location"],
 "evidence": ["nama mirip kernel thread tetapi punya file executable",
              "file executable sudah dihapus dari disk (fileless)",
              "berjalan dari direktori tersembunyi",
              "cmdline diberi kurung siku seperti kernel thread",
              "binary tidak tercatat milik paket sistem (dpkg)",
              "CPU rata-rata 30% dengan 0 thread sibuk", "koneksi TCP keluar yang persisten"]}
```

Alert ini memenuhi tiga tujuan sistem. Alert **mendeteksi** ancaman (skor di atas ambang), **mengidentifikasi** pelakunya (PID, nama samaran vs exe asli, parent), dan **menganalisis** ancaman tersebut (bukti yang bisa dibaca analis dan pemetaan ke MITRE ATT&CK).

### d.7 Jawaban pertanyaan penelitian

- **RQ1 – Ya, dengan catatan.** LSTM membedakan miner yang menyamar dari service sah dan dari workload sah yang berat. Hasilnya FPR 0 pada 33.412 jendela benign uji (termasuk 1.232 jendela workload berat), sedangkan Rule-CPU salah di 32% jendela workload berat. Namun Random Forest pada fitur agregat **setara atau lebih baik** (PR-AUC 1,000). Untuk jendela 20 detik di lab ini, pemodelan urutan temporal belum memberi keuntungan yang terbukti dibanding statistik agregat.
- **RQ2 – Tahan terhadap throttling dan nama baru, lemah terhadap jeda saat login.**
  - Throttling: recall LSTM tetap ≥ 0,96 bahkan pada duty 10% yang tidak ada di data latih. Rule-CPU dan RF (ambang validasi) gagal total di duty 10%.
  - Nama samaran baru: recall 0,97 untuk service fileless. Untuk miner yang terpasang di `/usr/sbin` (tanpa artefak /tmp atau exe terhapus), LSTM mencapai 0,70, sedangkan Rule-Masquerade 0,00. Ini menunjukkan nilai deteksi berbasis perilaku.
  - Jeda saat login: titik lemah LSTM (recall 0,28). Indikator statis menutup celah ini (Rule-Masquerade 0,86; RF ambang 0,5: 0,88; hibrida 0,90).
- **RQ3 – Fitur yang menentukan** adalah CPU yang stabil dan konstan, jumlah thread/fd, dan koneksi TCP persisten ke pool (dinamis), ditambah exe terhapus dan binary yang bukan milik paket (statis). Setiap alert disertai bukti dalam bahasa manusia dan teknik ATT&CK.

### d.8 Keterbatasan dan ancaman validitas

1. **Simulator, bukan XMRig asli.** Pola memori, instruksi, dan protokolnya mirip tetapi tidak identik. Validasi dengan sampel nyata di sandbox masih diperlukan.
2. **Sampel kecil.** Data uji hanya berisi 13 instans miner, dan hanya 1 instans "terpasang" (80 jendela). Angka per skenario punya ketidakpastian yang besar.
3. **Kernel thread asli tidak terlihat** di VM OrbStack. Akibatnya tidak ada contoh benign bernama kernel thread, dan fitur `kname` menjadi terlalu mudah di lab ini. Di Linux sungguhan, kernel thread asli tidak punya exe, sehingga aturan `kname_has_exe` tetap valid. Meski begitu, presisinya perlu diuji di host fisik.
4. **Proses berumur < 20 detik tidak dievaluasi.** Contohnya iterasi `openssl speed` dan `sha256sum`. Miner yang sering restart (watchdog cron) bisa lolos jendela.
5. **Validasi jenuh** sehingga pemilihan ambang tidak stabil (lihat d.5). Validasi seharusnya memuat kasus sulit atau memakai kalibrasi probabilitas.
6. **Buta terhadap rootkit.** Rootkit kernel seperti SANSAR (`acpi_thermal_mgr.ko`) atau perfctl yang menyembunyikan proses dari `/proc` membuat semua detektor berbasis `/proc` buta.
7. **Satu host, satu jenis workload server.** Generalisasi ke lingkungan produksi lain belum teruji.

### d.9 Kesimpulan dan saran

Sistem berbasis telemetri `/proc` yang ringan ditambah model ML mampu mendeteksi, mengidentifikasi, dan menjelaskan cryptominer yang menyamar sebagai proses sistem. Sistem ini jauh lebih baik daripada aturan ambang CPU, dan tetap tahan terhadap throttling serta nama samaran baru. Temuan yang paling penting secara ilmiah:

- **Kombinasi sinyal perilaku dan sinyal penyamaran itu krusial.** Perilaku menangkap miner yang "rapi" (terpasang di path sistem), sedangkan indikator penyamaran menangkap miner yang sedang diam. Model hibrida mencapai recall 0,97.
- **LSTM bukan satu-satunya jawaban.** Pada data ini, Random Forest dengan fitur agregat setara atau lebih baik dan lebih stabil. Ini penting dilaporkan supaya kompleksitas model tidak dilebih-lebihkan.

Saran penelitian lanjutan:

- Telemetri berbasis **eBPF** dan pemeriksaan lintas-sumber (*cross-view*: `/proc` vs eBPF vs penggunaan CPU total) untuk melawan rootkit.
- Data latih yang memuat miner diam/terjeda, serta *adversarial training* terhadap miner yang meniru profil workload sah.
- Jendela multi-skala (detik sampai jam) supaya LSTM/Temporal CNN/Transformer bisa memanfaatkan pola jangka panjang, misalnya miner yang aktif hanya saat idle.
- Kalibrasi ambang dengan validasi yang lebih sulit, serta pengujian pada sampel XMRig nyata di sandbox dan pada host fisik.

---

## Daftar Pustaka

1. Elastic Security Labs (2026). *SANSAR: Linux cryptomining malware* (REF3364). https://www.elastic.co/security-labs/threat-command/sansar-linux-cryptomining-malware ; liputan: The Hacker News, Nov 2026, https://thehackernews.com/2026/11/sansar-linux-cryptomining-malware-uses.html
2. Trend Micro Research (2026). *From Langflow to Monero: Inside CVE-2026-33017 Cryptominer*. https://www.trendmicro.com/en_us/research/26/f/from-langflow-to-monero-inside-cve-2026-33017-cryptominer.html
3. Group-IB (2026). *XMRig covert Linux PAM abuse*. https://www.group-ib.com/blog/xmrig-covert-linux-pam-abuse/
4. Security Boulevard (Okt 2026). *Fake kernel threads are hiding backdoors on Linux servers and appliances*. https://securityboulevard.com/2026/10/fake-kernel-threads-are-hiding-backdoors-on-linux-servers-and-appliances/
5. Trend Micro (2026). *Quasar Linux (QLNX): a silent foothold in the software supply chain*. https://www.trendmicro.com/en/research/26/e/quasar-linux-qlnx-a-silent-foothold-in-the-software-supply-chain.html
6. Aqua Nautilus (Okt 2024). *perfctl: A Stealthy Malware Targeting Millions of Linux Servers*. https://www.aquasec.com/blog/perfctl-a-stealthy-malware-targeting-millions-of-linux-servers/
7. Akamai SIRT (Mei 2024). *RedTail Cryptominer exploits PAN-OS CVE-2024-3400*. https://www.akamai.com/blog/security-research/2024/may/2024-redtail-cryptominer-pan-os-cve-exploit
8. Elastic. *Detection rule: Executable Masquerading as Kernel Process*. https://www.elastic.co/guide/en/security/current/executable-masquerading-as-kernel-process.html
9. Splunk Research. *Linux kworker process masquerading analytic*. https://research.splunk.com/endpoint/1cefb270-74a5-4e27-aa0c-2b6fa7c5b4ed
10. Konoth, R. K., dkk. (2018). MineSweeper: An In-depth Look into Drive-by Cryptocurrency Mining and Its Defense. *ACM CCS*.
11. Hong, G., dkk. (2018). How You Get Shot in the Back: A Systematical Study about Cryptojacking in the Real World. *ACM CCS*.
12. Gangwal, A., Piazzetta, S. G., Lain, G., & Conti, M. (2019/2020). Detecting Covert Cryptomining using HPC. arXiv:1909.00268.
13. Pegoraro Chenet, C., Savino, A., & Di Carlo, S. (2024). A Survey on Hardware-Based Malware Detection Approaches. *IEEE Access* 12, 54115–54128. arXiv:2303.12525.
14. Darabian, H., dkk. (2020). Detecting Cryptomining Malware: a Deep Learning Approach for Static and Dynamic Analysis. *Journal of Grid Computing* 18. doi:10.1007/s10723-020-09510-6.
15. CryptoGuard (2025). Lightweight Hybrid Detection and Response to Host-based Cryptojackers in Linux Cloud Environments. arXiv:2510.18324.
16. Tekiner, E., Acar, A., Uluagac, A. S., Kirda, E., & Selcuk, A. A. (2021). SoK: Cryptojacking Malware. *IEEE EuroS&P*.
17. Hochreiter, S., & Schmidhuber, J. (1997). Long Short-Term Memory. *Neural Computation* 9(8).
18. Liu, F. T., Ting, K. M., & Zhou, Z.-H. (2008). Isolation Forest. *IEEE ICDM*.
19. Breiman, L. (2001). Random Forests. *Machine Learning* 45.
20. Lundberg, S. M., & Lee, S.-I. (2017). A Unified Approach to Interpreting Model Predictions (SHAP). *NeurIPS*.
21. MITRE ATT&CK. T1496 Resource Hijacking; T1036.005 Masquerading: Match Legitimate Name or Location.

---

## Lampiran: Cara Menjalankan

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./lab/run_scenarios.sh                       # ±55 menit: 13 sesi x 4 menit, hasil di data/raw
.venv/bin/python model/train_eval.py --rebuild   # latih + evaluasi -> results/
docker compose up -d && .venv/bin/python detector/detect.py   # detektor real-time
docker compose exec victim python3 /opt/lab/orchestrate.py --session demo --split test --seed 999 --duration 120
```

**Etika:** `miner_sim` adalah simulator. Program ini tidak menambang kripto sungguhan, tidak memuat kode eksploitasi atau penyebaran, dan hanya berbicara dengan `fakepool` di jaringan Docker `internal: true` yang tidak punya akses internet.
