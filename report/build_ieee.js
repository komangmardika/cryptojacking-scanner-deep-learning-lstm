// Membangun uas.docx dalam format artikel/paper IEEE (dua kolom, Times New Roman,
// gaya tabel booktabs IEEE, persamaan bernomor, sitasi & daftar pustaka IEEE [1]-[39]).
//   node report/build_ieee.js
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  WidthType, AlignmentType, ImageRun, BorderStyle, Header, Footer,
  PageNumber, SectionType, ShadingType,
} = require("docx");

const ROOT = path.resolve(__dirname, "..");
const OUTF = process.argv[2] || path.join(ROOT, "uas.docx");

// IEEE US Letter geometry: 8.5" x 11", top 0.75", bottom 1.0", left/right 0.625"
const PAGE_W = 12240, PAGE_H = 15840;
const M_TOP = 1080, M_BOT = 1440, M_LR = 900;
const FULL_W = PAGE_W - 2 * M_LR;        // 10440 DXA (7.25 in)
const COL_GAP = 360;                     // 0.25 in
const COL_W = Math.floor((FULL_W - COL_GAP) / 2); // 5040 DXA (3.50 in)
const FONT = "Times New Roman", MONO = "Courier New";

// Parser aman untuk **bold**, *italic* (termasuk nested), dan `code`
function runs(text, base = {}) {
  const out = [];
  let i = 0;
  let plain = "";
  const flush = () => {
    if (plain) { out.push(new TextRun({ text: plain, font: FONT, ...base })); plain = ""; }
  };
  while (i < text.length) {
    if (text[i] === "\\" && i + 1 < text.length && "*_`[]\\".includes(text[i + 1])) {
      plain += text[i + 1]; i += 2; continue;
    }
    if (text[i] === "`") {
      const end = text.indexOf("`", i + 1);
      if (end !== -1) {
        flush();
        out.push(new TextRun({ text: text.slice(i + 1, end), font: MONO, size: Math.max(15, (base.size || 20) - 2), ...base }));
        i = end + 1; continue;
      }
    }
    if (text.startsWith("***", i)) {
      const end = text.indexOf("***", i + 3);
      if (end !== -1) {
        flush();
        out.push(...runs(text.slice(i + 3, end), { ...base, bold: true, italics: true }));
        i = end + 3; continue;
      }
    }
    if (text.startsWith("**", i)) {
      let end = text.indexOf("**", i + 2);
      if (end !== -1 && text[end + 2] === "*") end += 1;
      if (end !== -1) {
        flush();
        out.push(...runs(text.slice(i + 2, end), { ...base, bold: true }));
        i = end + 2; continue;
      }
    }
    if (text[i] === "*" && !text.startsWith("**", i)) {
      const end = text.indexOf("*", i + 1);
      if (end !== -1) {
        flush();
        out.push(...runs(text.slice(i + 1, end), { ...base, italics: true }));
        i = end + 1; continue;
      }
    }
    plain += text[i++];
  }
  flush();
  return out;
}

function p(text, { indent = true, after = 80, before = 0, size = 20, align = AlignmentType.JUSTIFIED, bold = false, italics = false } = {}) {
  return new Paragraph({
    alignment: align,
    indent: indent ? { firstLine: 216 } : undefined,
    spacing: { before, after, line: 230 },
    children: runs(text, { size, bold, italics }),
  });
}

function h1(roman, title) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    keepNext: true,
    spacing: { before: 200, after: 100, line: 230 },
    children: [new TextRun({ text: `${roman}. ${title.toUpperCase()}`, font: FONT, size: 20, bold: false })],
  });
}

function h1NoNum(title) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    keepNext: true,
    spacing: { before: 200, after: 100, line: 230 },
    children: [new TextRun({ text: title.toUpperCase(), font: FONT, size: 20, bold: false })],
  });
}

function h2(letter, title) {
  return new Paragraph({
    alignment: AlignmentType.LEFT,
    keepNext: true,
    spacing: { before: 140, after: 60, line: 230 },
    children: [new TextRun({ text: `${letter}. ${title}`, font: FONT, size: 20, italics: true })],
  });
}

function bulletItem(text, numLabel = null) {
  const prefix = numLabel ? `${numLabel} ` : "• ";
  return new Paragraph({
    alignment: AlignmentType.JUSTIFIED,
    indent: { left: 260, hanging: 180 },
    spacing: { before: 0, after: 50, line: 225 },
    children: [new TextRun({ text: prefix, font: FONT, size: 20 }), ...runs(text, { size: 20 })],
  });
}

function equationBlock(eqs) {
  // Borderless 2-column table: centered equation + right-aligned (n)
  const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
  const borders = { top: none, bottom: none, left: none, right: none };
  const rows = eqs.map(([formula, num]) => new TableRow({
    cantSplit: true,
    children: [
      new TableCell({
        width: { size: Math.floor(COL_W * 0.86), type: WidthType.DXA }, borders,
        margins: { top: 20, bottom: 20, left: 20, right: 20 },
        children: [new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 0, line: 210 },
          children: [new TextRun({ text: formula, font: FONT, size: 18, italics: true })] })],
      }),
      new TableCell({
        width: { size: COL_W - Math.floor(COL_W * 0.86), type: WidthType.DXA }, borders,
        margins: { top: 20, bottom: 20, left: 0, right: 20 },
        children: [new Paragraph({ alignment: AlignmentType.RIGHT, spacing: { before: 0, after: 0, line: 210 },
          children: [new TextRun({ text: `(${num})`, font: FONT, size: 18 })] })],
      }),
    ],
  }));
  return [
    new Table({ width: { size: COL_W, type: WidthType.DXA }, columnWidths: [Math.floor(COL_W * 0.86), COL_W - Math.floor(COL_W * 0.86)], rows }),
    new Paragraph({ spacing: { before: 0, after: 60 }, children: [] }),
  ];
}

function ieeeTable(romanNum, caption, headers, bodyRows, { fullWidth = true, colRatios = null, fontSize = null, footnote = null } = {}) {
  const totalW = fullWidth ? FULL_W : COL_W;
  const n = headers.length;
  let widths;
  if (colRatios) {
    const s = colRatios.reduce((a, b) => a + b, 0);
    widths = colRatios.map((r) => Math.floor((totalW * r) / s));
  } else {
    const lens = headers.map((h, i) => Math.min(48, Math.max(7, ...[h, ...bodyRows.map((r) => String(r[i] || ""))].map((x) => x.replace(/\*/g, "").length))));
    const s = lens.reduce((a, b) => a + b, 0);
    widths = lens.map((l) => Math.floor((totalW * l) / s));
  }
  widths[n - 1] += totalW - widths.reduce((a, b) => a + b, 0);

  const sz = fontSize || (n >= 8 ? 15 : 16); // 7.5 pt or 8 pt
  const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
  const topHeavy = { style: BorderStyle.SINGLE, size: 10, color: "000000" };
  const midRule = { style: BorderStyle.SINGLE, size: 6, color: "000000" };
  const thinRow = { style: BorderStyle.SINGLE, size: 2, color: "D9D9D9" };

  const mkCell = (txt, i, { isHead = false, isLast = false, alignRight = false } = {}) => new TableCell({
    width: { size: widths[i], type: WidthType.DXA },
    borders: {
      top: isHead ? topHeavy : none,
      bottom: isHead ? midRule : (isLast ? topHeavy : thinRow),
      left: none,
      right: none,
    },
    margins: { top: 35, bottom: 35, left: 45, right: 45 },
    children: [new Paragraph({
      alignment: alignRight ? AlignmentType.RIGHT : AlignmentType.LEFT,
      spacing: { before: 0, after: 0, line: 200 },
      children: runs(String(txt), { size: sz, bold: isHead }),
    })],
  });

  const rows = [
    new TableRow({ tableHeader: true, cantSplit: true, children: headers.map((h, i) => mkCell(h, i, { isHead: true })) }),
    ...bodyRows.map((r, ri) => new TableRow({
      cantSplit: true,
      children: headers.map((_, i) => mkCell(r[i] ?? "", i, { isLast: ri === bodyRows.length - 1 })),
    })),
  ];

  const out = [
    new Paragraph({
      alignment: AlignmentType.CENTER,
      keepNext: true,
      spacing: { before: 120, after: 20, line: 200 },
      children: [new TextRun({ text: `TABEL ${romanNum}`, font: FONT, size: 16 })],
    }),
    new Paragraph({
      alignment: AlignmentType.CENTER,
      keepNext: true,
      spacing: { before: 0, after: 60, line: 200 },
      children: [new TextRun({ text: caption.toUpperCase(), font: FONT, size: 16 })],
    }),
    new Table({ width: { size: totalW, type: WidthType.DXA }, columnWidths: widths, rows }),
  ];
  if (footnote) {
    out.push(new Paragraph({
      alignment: AlignmentType.JUSTIFIED,
      spacing: { before: 40, after: 100, line: 195 },
      children: runs(footnote, { size: 15, italics: true }),
    }));
  } else {
    out.push(new Paragraph({ spacing: { before: 0, after: 80 }, children: [] }));
  }
  return out;
}

function pngSize(buf) { return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20) }; }

function ieeeFigure(figNo, relPath, caption, { fullWidth = false, maxWidthPx = null } = {}) {
  const buf = fs.readFileSync(path.join(ROOT, relPath));
  const { w, h } = pngSize(buf);
  const maxW = maxWidthPx || (fullWidth ? 640 : 320); // 96 dpi: 7.25"~696px, 3.5"~336px
  const width = Math.min(maxW, w);
  const height = Math.round((h * width) / w);
  return [
    new Paragraph({
      alignment: AlignmentType.CENTER,
      keepNext: true,
      spacing: { before: 100, after: 40 },
      children: [new ImageRun({ type: "png", data: buf, transformation: { width, height } })],
    }),
    new Paragraph({
      alignment: fullWidth ? AlignmentType.CENTER : AlignmentType.JUSTIFIED,
      spacing: { before: 0, after: 110, line: 200 },
      children: [
        new TextRun({ text: `Gbr. ${figNo}. `, font: FONT, size: 16 }),
        ...runs(caption, { size: 16 }),
      ],
    }),
  ];
}

function ieeeSideBySideFigures(figA, pathA, capA, figB, pathB, capB) {
  const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
  const borders = { top: none, bottom: none, left: none, right: none };
  const half = Math.floor(FULL_W / 2);
  const mkImgCell = (no, rp, cap) => {
    const buf = fs.readFileSync(path.join(ROOT, rp));
    const { w, h } = pngSize(buf);
    const width = Math.min(265, w);
    const height = Math.round((h * width) / w);
    return new TableCell({
      width: { size: half, type: WidthType.DXA }, borders,
      margins: { top: 20, bottom: 20, left: 40, right: 40 },
      children: [
        new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 40, after: 30 },
          children: [new ImageRun({ type: "png", data: buf, transformation: { width, height } })] }),
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 40, line: 195 },
          children: [new TextRun({ text: `Gbr. ${no}. `, font: FONT, size: 16 }), ...runs(cap, { size: 16 })] }),
      ],
    });
  };
  return [
    new Table({
      width: { size: FULL_W, type: WidthType.DXA },
      columnWidths: [half, FULL_W - half],
      rows: [new TableRow({ cantSplit: true, children: [mkImgCell(figA, pathA, capA), mkImgCell(figB, pathB, capB)] })],
    }),
    new Paragraph({ spacing: { before: 0, after: 80 }, children: [] }),
  ];
}

function codeBlock(lines, size = 14) {
  return lines.map((line, k) => new Paragraph({
    spacing: { before: k === 0 ? 60 : 0, after: k === lines.length - 1 ? 90 : 0, line: 185 },
    shading: { type: ShadingType.CLEAR, fill: "F4F4F4", color: "auto" },
    indent: { left: 60, right: 60 },
    children: [new TextRun({ text: line || " ", font: MONO, size })],
  }));
}

function refItem(num, text) {
  return new Paragraph({
    alignment: AlignmentType.JUSTIFIED,
    indent: { left: 320, hanging: 320 },
    spacing: { before: 0, after: 45, line: 195 },
    children: [new TextRun({ text: `[${num}]\t`, font: FONT, size: 16 }), ...runs(text, { size: 16 })],
  });
}

// Section factory (consistent IEEE margins, header, footer)
const runningHeader = new Header({
  children: [new Paragraph({
    alignment: AlignmentType.RIGHT,
    children: [new TextRun({ text: "UAS ADVANCED SECURITY SYSTEM — PROGRAM MAGISTER, DESEMBER 2026", font: FONT, size: 15, italics: true, color: "555555" })],
  })],
});
const emptyHeader = new Header({ children: [new Paragraph({ children: [] })] });
const runningFooter = new Footer({
  children: [new Paragraph({
    alignment: AlignmentType.CENTER,
    children: [new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 16 })],
  })],
});
const emptyFooter = new Footer({ children: [new Paragraph({ children: [] })] });

function makeSection(children, { cols = 2, continuous = true, firstSection = false } = {}) {
  const properties = {
    page: { size: { width: PAGE_W, height: PAGE_H }, margin: { top: M_TOP, bottom: M_BOT, left: M_LR, right: M_LR, header: 450, footer: 550 } },
    titlePage: firstSection,
  };
  if (continuous && !firstSection) properties.type = SectionType.CONTINUOUS;
  if (cols === 2) properties.column = { count: 2, space: COL_GAP, equalWidth: true };
  else properties.column = { count: 1 };
  return {
    properties,
    headers: firstSection ? { default: runningHeader, first: emptyHeader } : { default: runningHeader },
    footers: firstSection ? { default: runningFooter, first: emptyFooter } : { default: runningFooter },
    children,
  };
}

// ============================= DOCUMENT SECTIONS =============================
const sections = [];

// ---- SECTION 1: Title & Author Block (1-column) ----
sections.push(makeSection([
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 60, after: 140, line: 270 },
    children: [new TextRun({
      text: "Rancang Bangun dan Evaluasi Sistem Deteksi Cryptojacking Berbasis Arsitektur Dual-branch LSTM pada Proses Sistem Linux yang Menyamar",
      font: FONT, size: 44, // 22 pt IEEE title
    })],
  }),
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 0, after: 40 },
    children: [new TextRun({ text: "[Nama Mahasiswa]", font: FONT, size: 22 })],
  }),
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 0, after: 20 },
    children: [new TextRun({ text: "Program Magister — Mata Kuliah Advanced Security System", font: FONT, size: 20, italics: true })],
  }),
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 0, after: 20 },
    children: [new TextRun({ text: "ITB STIKOM Bali, Denpasar, Indonesia", font: FONT, size: 20, italics: true })],
  }),
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 0, after: 180 },
    children: [new TextRun({ text: "NIM: [NIM] · [email@stikom-bali.ac.id]", font: FONT, size: 18 })],
  }),
], { cols: 1, continuous: false, firstSection: true }));

// ---- SECTION 2: Abstract, Index Terms, Section I (2-column) ----
sections.push(makeSection([
  new Paragraph({
    alignment: AlignmentType.JUSTIFIED,
    spacing: { before: 0, after: 90, line: 215 },
    children: [
      new TextRun({ text: "Abstract", font: FONT, size: 18, bold: true, italics: true }),
      new TextRun({ text: "—", font: FONT, size: 18, bold: true }),
      ...runs("Penelitian ini merancang, mengimplementasikan, dan mengevaluasi sistem keamanan berbasis kecerdasan buatan (machine learning dan deep learning) untuk mendeteksi, mengidentifikasi, dan menganalisis bot cryptomining (cryptojacking) di server Linux yang menyamar sebagai proses sistem sah seperti [kworker/1:0H], acpi_thermal, perfctl, atau irqbalance. Sistem membaca perilaku proses melalui /proc setiap 1 detik dalam sliding window 20 detik, mengekstrak 16 fitur dinamis dan 14 indikator masquerading statis, lalu membandingkan tujuh metode: dua rule-based heuristik, Isolation Forest, Random Forest, XGBoost, Hybrid (IF+XGBoost), dan dual-branch LSTM. Evaluasi memakai protokol leave-one-session-out cross-validation (LOSO-CV) per sesi pada 8 sesi latih (12.199 window, 19 instans miner) dan diuji sekali pada 5 sesi uji terpisah (34.225 window, 13 instans miner) dengan nama samaran baru, CPU throttling (25% dan 10%), jeda login admin, serta benign heavy workload baru. Hasil menunjukkan trade-off kinerja yang jelas: pada evaluasi single window dengan threshold OOF, dual-branch LSTM meraih F1 tertinggi 0,904 ± 0,023 (seed 0: 0,937) dibanding Random Forest (0,853 ± 0,004), tetapi Random Forest unggul pada metrik bebas-threshold dengan PR-AUC 1,000 ± 0,000 (LSTM: 0,901 ± 0,073). Setelah lapisan per-process state (M1) diterapkan secara adil pada semua model, Random Forest + M1 mencapai F1 1,000 ± 0,000 (FPR 0,000) di semua 3 seed, lebih stabil dibanding LSTM + M1 (0,994 ± 0,008; FPR 0,0008 pada seed 1). Audit shortcut learning mengungkap bahwa ciri tetap simulator (n_fds=4, n_sock=1, n_tcp_est=1, 4<=n_threads<=7) sudah dapat dipisahkan aturan statis (F1 1,000); saat keempat fitur tersebut dihapus, PR-AUC LSTM turun menjadi 0,783 ± 0,042 (dinamis murni), sedangkan Random Forest bertahan di 0,993 ± 0,001. Temuan ini merekomendasikan Random Forest + M1 + M2 sebagai konfigurasi produksi paling stabil dan mudah dijelaskan (TreeSHAP) pada telemetri /proc.", { size: 18, bold: true }),
    ],
  }),
  new Paragraph({
    alignment: AlignmentType.JUSTIFIED,
    spacing: { before: 0, after: 140, line: 215 },
    children: [
      new TextRun({ text: "Index Terms", font: FONT, size: 18, bold: true, italics: true }),
      new TextRun({ text: "—", font: FONT, size: 18, bold: true }),
      new TextRun({ text: "Cryptojacking, Linux process masquerading, Random Forest, LSTM, shortcut learning, /proc telemetry, SHAP.", font: FONT, size: 18, bold: true }),
    ],
  }),

  h1("I", "Pendahuluan"),
  h2("A", "Latar Belakang dan Insiden Terkini"),
  p("*Cryptojacking* merupakan pemanfaatan sumber daya CPU/GPU milik korban tanpa izin untuk menambang mata uang kripto dan diklasifikasikan sebagai MITRE ATT&CK T1496 (*Resource Hijacking*) [8]. Dampaknya mencakup lonjakan biaya server *cloud*, degradasi kinerja layanan, serta indikasi kompromi awal yang membuka peluang pemasangan *backdoor* maupun pencurian kredensial. Survei sistematis Tekiner dkk. [9] atas 42 publikasi, sekitar 26.000 sampel, dan 45 insiden besar mencatat dominasi Monero (XMR) dengan mesin penambang XMRig karena algoritma *memory-hard* RandomX efisien pada CPU server umum dan transaksinya sulit ditelusuri."),
  p("Kampanye nyata periode 2024–2026 menunjukkan pergeseran teknik *evasion* ke arah *process masquerading* dan *fileless execution*, seperti dirangkum pada Tabel I. Dari kasus-kasus tersebut terlihat bahwa indikator statis seperti hash biner atau *YARA rules* cepat usang karena tiap kampanye mengganti nama biner (`kurt`, `procq`) dan menyembunyikan eksekusi di memori."),

  h2("B", "Rumusan Masalah dan Threat Model"),
  p("Cryptominer Linux modern menggabungkan lima mekanisme *evasion* sekaligus: (1) *process masquerading* (ATT&CK T1036.005 [8]) via `prctl(PR_SET_NAME)` dan menimpa `argv[0]`; (2) *fileless execution* dengan menyalin biner ke direktori sementara atau tersembunyi lalu menghapus file (`unlink`) sehingga *signature-based scanner* kehilangan artefak disk; (3) *CPU throttling* (*duty-cycle throttling*) 10–50% yang meloloskan miner dari detektor berasumsi CPU jenuh [9]; (4) *observer-aware evasion* seperti `perfctl` [6] yang menghentikan hashing saat admin login; serta (5) biner polimorfik/unik per kampanye (`procq`, `kurt`). Di sisi lain, server produksi secara sah menjalankan *CPU-intensive workload* seperti kompresi (`xz`), kompilasi (`gcc`), kriptografi (`openssl`, `sha256sum`), pemeriksaan integritas file (`hashlib`), dan *load testing* (`ab`, `redis-benchmark`). Mani dkk. [15] menegaskan kemiripan profil komputasi mining dengan kompresi/encoding sah, sehingga *CPU threshold* tunggal menghasilkan banyak *false positive*."),
  p("*Threat model dan batasan:* Penyerang diasumsikan memperoleh eksekusi kode *user-space* di server Linux (container Ubuntu 24.04) dan menjalankan miner CPU secara tersamar. Kernel Linux dan antarmuka `/proc` diasumsikan tepercaya (*trusted computing base*). Ancaman tingkat kernel (rootkit `ftrace`/LKM seperti pada SANSAR [1] dan `perfctl` [6]) serta miner GPU berada di luar cakupan implementasi dan dibahas sebagai rancangan ekstensi (M4). Pengujian memakai simulator `miner_sim.c` tanpa penambangan kripto nyata, tanpa koneksi internet, dan tanpa kode eksploitasi."),

  h2("C", "Pertanyaan Penelitian"),
  bulletItem("**RQ1 (Deteksi & pembandingan AI):** Sejauh mana LSTM dua cabang dibanding model ML klasikal (Random Forest, XGBoost, Isolation Forest, Hybrid IF+XGB) dan aturan industri mampu membedakan miner tersamar dari layanan sah dan beban sah berat CPU pada protokol bebas kebocoran data?", "1)"),
  bulletItem("**RQ2 (Ketahanan penghindaran & mitigasi):** Bagaimana ketahanan masing-masing model terhadap variasi penghindaran tak terlihat (*throttling* 25%/10%, jeda saat login, nama baru, biner terpasang di `/usr/sbin`), serta bagaimana dampak penerapan lapisan *state per proses* (M1) dan alert tingkat-2 (M2) secara setara di semua model?", "2)"),
  bulletItem("**RQ3 (Identifikasi, interpretabilitas, & validitas fitur):** Fitur telemetri apa yang menentukan keputusan model, apakah model mempelajari perilaku mining hakiki atau sekadar memanfaatkan *shortcut* artefak simulator [27], dan bagaimana alert menyajikan identifikasi serta bukti terstruktur bagi analis?", "3)"),
], { cols: 2, continuous: true }));

// ---- SECTION 3: Wide Table I (1-column continuous) ----
sections.push(makeSection([
  ...ieeeTable("I", "Ringkasan Kampanye Cryptojacking Linux Nyata (2024–2026) sebagai Acuan Desain Lab",
    ["Kampanye (Pelapor, Waktu)", "Initial Access Vector", "Teknik Masquerading dan Evasion"],
    [
      ["SANSAR / REF3364 (Elastic Security Labs, Okt–Nov 2026) [1]", "Ray job agent tanpa autentikasi pada server GPU/AI", "XMRig 6.25.0 diganti nama menjadi `kurt`; kernel rootkit `ftrace` (`acpi_thermal_mgr.ko`) menyembunyikan proses/socket; modifikasi pustaka NVML agar utilisasi GPU terbaca 0%."],
      ["Langflow CVE-2026-33017 (Trend Micro, Mar–Apr 2026) [2]", "RCE tanpa autentikasi pada endpoint publik Langflow (CVSS 9,8)", "Dropper `lambsys` mematikan miner pesaing, menonaktifkan SELinux/AppArmor, mengekstrak XMRig kustom `procq` ke direktori tersembunyi; pool TCP/3333; persistensi cron & watchdog."],
      ["XMRig + PAM Abuse (Group-IB, Mei 2026) [3]", "*Post-compromise* host Linux (tidak terbatas satu CVE)", "Penyalahgunaan Pluggable Authentication Modules (PAM) dan biner *self-unlinking* untuk akses persisten sekaligus menyamarkan XMRig dari analis SOC."],
      ["*Fake Kernel Thread* (Sec. Blvd. Okt 2026 [4]; QLNX [5])", "Beragam (termasuk kompromi *supply chain* pengembang QLNX)", "Proses *user-space* menamai diri `[kworker/...]`, `[ksoftirqd/...]`. Berbeda dari kernel thread asli (PPID 2, tanpa `exe`, RSS 0), proses palsu tetap punya file executable dan memori *user-space*."],
      ["perfctl (Aqua Nautilus, Okt 2024) [6]", ">20.000 miskonfigurasi dan CVE-2023-33246", "Meniru `perf`, menyalin diri dengan nama biner sistem, memasang rootkit, dan menghentikan hashing setiap kali ada sesi login pengguna."],
      ["RedTail (Akamai SIRT, Mei 2024) [7]", "PAN-OS CVE-2024-3400 (CVSS 10,0)", "Pool privat serta teknik *anti-analysis* dan *anti-debugging*."],
    ],
    { fullWidth: true, colRatios: [26, 24, 50] }
  ),
], { cols: 1, continuous: true }));

// ---- SECTION 4: Section II Literature & Limitations (2-column) ----
sections.push(makeSection([
  h1("II", "Studi Literatur dan Keterbatasan Metode"),
  h2("A", "Formulasi LSTM dan Perbandingan Paradigma"),
  p("Deteksi berbasis telemetri sistem operasi memetakan pengamatan proses pada jendela waktu tertentu ke probabilitas ancaman. *Recurrent Neural Network* (RNN) standar mengalami *vanishing gradient* pada urutan panjang melalui *backpropagation through time* [22], [39]. *Long Short-Term Memory* (LSTM) [20] dengan *forget gate* Gers dkk. [21] mengatasinya lewat jalur *cell state* `c_t` yang diatur tiga gerbang. Untuk vektor fitur `x_t ∈ R^d` (`t = 1, ..., 20`) dan *hidden state* `h_{t-1} ∈ R^k`:"),
  ...equationBlock([
    ["f_t = σ(W_f · [h_{t-1}, x_t] + b_f)", 1],
    ["i_t = σ(W_i · [h_{t-1}, x_t] + b_i)", 2],
    ["c~_t = tanh(W_c · [h_{t-1}, x_t] + b_c)", 3],
    ["c_t = f_t ⊙ c_{t-1} + i_t ⊙ c~_t", 4],
    ["o_t = σ(W_o · [h_{t-1}, x_t] + b_o)", 5],
    ["h_t = o_t ⊙ tanh(c_t)", 6],
  ]),
  p("dengan `σ` fungsi sigmoid, `⊙` *Hadamard product*, dan `(W_*, b_*)` bobot terlatih. Pada konteks proses Linux, `c_t` mengintegrasikan kontinuitas CPU, kestabilan thread, dan persistensi koneksi TCP sepanjang 20 detik tanpa ringkasan statistik manual.", { indent: false }),
  p("*Perbandingan arsitektur dan alasan dual-branch late fusion:* 1D-CNN efisien menangkap pola lokal seperti n-gram *system call* [17], [25], namun *receptive field*-nya terbatas tanpa lapisan dalam. GRU menyederhanakan gerbang LSTM tetapi tanpa pemisahan memori eksplisit `c_t`. Transformer memerlukan korpus latih sangat besar agar tidak *overfitting* pada dataset host berukuran sedang (12.199 jendela). Di sisi lain, Grinsztajn dkk. [29] membuktikan model pohon (Random Forest [32], XGBoost [34]) kerap menyamai atau melampaui *deep learning* pada data tabular dengan variansi lebih rendah. Pada LSTM usulan, pemisahan cabang (*late fusion* antara cabang LSTM `20×16` dan cabang MLP statis `14`) dipilih ketimbang pengulangan fitur statis di setiap langkah waktu agar dinamika rekuren tidak didominasi variabel biner konstan."),

  h2("B", "Peta Pendekatan dan Literatur Pendukung"),
  p("Pendekatan deteksi cryptojacking terdahulu terbagi dalam enam kelompok utama (Tabel II), didukung oleh literatur pemodelan sekuensial dan metodologi evaluasi keamanan pada Tabel III. CryptoGuard (Park dkk. [17]) merupakan acuan terdekat karena menguji LSTM/CNN vs Random Forest pada 123 sampel cryptojacker cloud Linux (F1 96,12% dan 92,26%, overhead CPU 0,06%), namun masih mengandalkan *tracing* system call."),

  h2("C", "Keterbatasan Metode LSTM dan Pendekatan Sejenis"),
  bulletItem("*Ketergantungan data berlabel & lab-only evaluation [9], [27]:* Ketiadaan dataset publik level host memaksa pembangunan lab mandiri yang berisiko menyempitkan variasi produksi.", "1)"),
  bulletItem("*Kebocoran data (data snooping) [27], [28]:* Pemisahan acak per jendela menyebarkan instans proses yang sama ke latih dan uji sehingga menghasilkan metrik terlalu optimistis.", "2)"),
  bulletItem("*Shortcut learning (korelasi palsu) [27]:* Model pada data lab rentan menghafal artefak konstan simulator (jumlah FD, socket, thread) ketimbang pola komputasi mining.", "3)"),
  bulletItem("*Persaingan dengan model pohon [29]:* Pada telemetri terstruktur berdimensi kecil, model pohon dengan fitur agregat dapat melampaui LSTM dalam PR-AUC dan stabilitas.", "4)"),
  bulletItem("*Variansi inisialisasi & kalibrasi ambang:* Pelatihan stokastik memicu fluktuasi antar-seed, terutama saat data pengembangan mengalami kejenuhan (OOF F1 = 1,0).", "5)"),
  bulletItem("*Sifat black-box:* Aproksimasi *permutation importance* [32], [38] dapat menyesatkan pada fitur kolinear, berbeda dari TreeSHAP eksak pada model pohon [35].", "6)"),
  bulletItem("*Titik buta rootkit kernel [1], [6]:* Kolektor berbasis `/proc` buta terhadap modul kernel yang menyembunyikan PID.", "7)"),
  bulletItem("*Jendela tetap & concept drift [28]:* Proses berumur < 20 detik tidak dinilai, dan perubahan beban server menurunkan akurasi tanpa pelatihan ulang berkala.", "8)"),
], { cols: 2, continuous: true }));

// ---- SECTION 5: Wide Tables II & III (1-column continuous) ----
sections.push(makeSection([
  ...ieeeTable("II", "Taksonomi Pendekatan Deteksi Cryptojacking dan Keterbatasannya",
    ["Pendekatan", "Karya Acuan", "Mekanisme Utama", "Keterbatasan Utama"],
    [
      ["Signature / IOC", "*YARA rules*, hash XMRig, *pool blocklist*", "Pencocokan string, hash biner, atau domain pool", "Gagal pada biner terkompilasi ulang, *packing*, pool privat, dan *fileless execution* [2], [7], [9]."],
      ["Heuristik / *Rule-Based*", "Elastic [18]; Splunk kworker [19]", "*CPU threshold* atau aturan kecocokan nama/path", "*CPU threshold* tinggi FP dan lolos *throttling* [9]; aturan nama hanya menangkap pola tertentu."],
      ["Analisis Jaringan", "Crypto-Aegis [12] (F1 0,96); CMTracker [10]", "Klasifikasi ML pola ukuran paket & *inter-arrival time* (termasuk trafik terenkripsi)", "Tidak menunjuk PID/file pelaku di host; butuh sensor jaringan."],
      ["Deteksi Browser", "MineSweeper [11], CMTracker [10]", "Analisis WebAssembly/JS dan profiler browser", "Terbatas pada *drive-by mining* browser, tidak berlaku untuk server Linux."],
      ["Hardware Counter + ML", "Gangwal dkk. [13]; DeCrypto Pro [15]; [14]", "Pola *cache miss* dan instruksi CPU dari PMU", "Akses *hardware* PMU sering dibatasi di VM/*cloud*; bergantung mikroarsitektur CPU."],
      ["Syscall / Dinamis + DL", "Darabian dkk. [16]; CryptoGuard [17]", "Urutan *system call* pada *sliding window* dengan LSTM/CNN", "Overhead/integrasi tracing syscall; sebagian studi memakai *random split* [27], [28]."],
    ],
    { fullWidth: true, colRatios: [16, 22, 29, 33] }
  ),
  ...ieeeTable("III", "Ringkasan Literatur Kunci Pendukung Model dan Protokol Evaluasi",
    ["Rujukan", "Metode dan Data", "Temuan Utama", "Peran dalam Penelitian"],
    [
      ["Hochreiter & Schmidhuber [20]; Gers dkk. [21]; Bengio dkk. [22]", "Arsitektur LSTM, *forget gate*, analisis *vanishing gradient*", "LSTM mempertahankan ketergantungan jangka panjang", "Dasar teori model sekuensial"],
      ["Kim dkk. [23]; Du dkk. (DeepLog) [24]", "LSTM pada KDD Cup 99 dan log sistem", "Efektif memodelkan anomali urutan (DeepLog F1 ~96%)", "Validasi LSTM pada keamanan sistem"],
      ["Kolosnjaji dkk. [25]; Tobiyama dkk. [26]", "CNN+LSTM pada syscall; RNN+CNN pada API per proses", "Klasifikasi malware dari perilaku dinamis proses", "Unit analisis per proses"],
      ["Mani dkk. (DeCrypto Pro) [15]; Park dkk. (CryptoGuard) [17]", "RF/kNN/LSTM (Windows HPC); LSTM/CNN vs RF (123 sampel Linux)", "CryptoGuard: LSTM/CNN > RF (F1 96,12%/92,26%, overhead 0,06%)", "Acuan utama host Linux & pembandingan ML vs DL"],
      ["Arp dkk. [27]; Pendlebury dkk. (TESSERACT) [28]", "10 jebakan ML keamanan; bias ruang-waktu malware", "*Data snooping* & korelasi palsu membuat hasil terlalu optimistis", "Protokol LOSO-CV per sesi & audit *shortcut*"],
      ["Grinsztajn dkk. [29]; Saito & Rehmsmeier [30]; Davis & Goadrich [31]", "Benchmark pohon vs DL (45 dataset); analisis ROC vs PR", "Model pohon unggul di tabular; PR-AUC lebih jujur di data timpang", "Kewajiban pembanding RF/XGB & metrik PR-AUC"],
    ],
    { fullWidth: true, colRatios: [24, 26, 28, 22] }
  ),
], { cols: 1, continuous: true }));

// ---- SECTION 6: Section III Architecture intro (2-column) ----
sections.push(makeSection([
  h1("III", "Arsitektur Sistem"),
  h2("A", "Pemisahan Pipeline Offline dan Online"),
  p("Arsitektur sistem terdiri atas empat lapis yang dipisahkan tegas menjadi **Pipeline Offline** (pembentukan dataset, pelatihan, kalibrasi ambang LOSO-CV per seed, interpretabilitas, dan audit *shortcut learning*) serta **Pipeline Online** (buffer stream 20 detik, inferensi real-time, mitigasi M1/M2/M3, dan keluaran alert JSON), seperti diperlihatkan pada Gbr. 1."),
  h2("B", "Laboratorium, Collector /proc, dan Dataset"),
  p("Lab berjalan pada Docker jaringan internal (`internal: true`) dengan container `victim` (Ubuntu 24.04, 6 CPU) dan `fakepool` (Stratum lokal). Simulator `miner_sim.c` menjalankan thread hashing dengan *scratchpad* 2 MiB/thread (catatan: lebih kecil dibanding dataset ~2 GiB RandomX penuh pada XMRig asli), klien Stratum JSON-RPC, penyamaran via `prctl(PR_SET_NAME)` + penimpaan `argv[0]`, mode *fileless* (`execv` lalu `unlink`), *duty-cycle throttling* slot 100 ms, serta jeda saat `/run/lab_login` hadir. Latar belakang menjalankan `nginx`, `redis-server`, `cron`, `rsyslogd`, `queue-worker` (worker Python sah dengan executable terhapus), dan `telemetry-agent` (direktori tersembunyi, port 9100). Variasi latih vs uji dipisahkan pada Tabel IV."),
  p("Kolektor `collector/collect.py` (`pid: host`, `SYS_PTRACE`) membaca `/proc/<pid>/{stat,status,io,fd,net/tcp,net/tcp6,exe,cmdline}` tiap 1 detik dan mengekstrak **16 fitur dinamis** (`cpu_pct`, `n_threads`, `busy_threads`, `rss_mb`, `vctx_rate`, `ictx_rate`, `minflt_rate`, `majflt_rate`, `rchar_rate`, `wchar_rate`, `rbytes_rate`, `wbytes_rate`, `n_fds`, `n_sock`, `n_tcp_est`, `n_remote_nonstd`) serta **14 fitur statis** (`has_exe`, `exe_deleted`, `exe_in_tmp`, `exe_hidden_dir`, `comm_exe_mismatch`, `kname`, `kname_has_exe`, `ppid_is_kthreadd`, `cmd_brackets`, `parent_is_shell`, one-hot `dpkg` 3 kelas, `uid0`). Label *ground truth* dibaca dari `/proc/<pid>/environ` hanya untuk evaluasi."),
  p("Pada `model/dataset.py`, deret per `(session, pid, comm)` dipotong menjadi jendela `W = 20` detik. Seluruh kolom laju (`*_rate`), `rss_mb`, dan `n_fds` ditransformasi `log1p(clip(x,0))`, lalu dinormalisasi z-score khusus LSTM. Pembagian data dilakukan **per sesi** [27]. Secara transparan, sesi latih memakai `stride = 5` detik bagi proses `benign` biasa dan subsampling `idle_keep = 0,25` untuk proses idle (`max cpu_pct < 2%`), sedangkan seluruh miner, beban berat, dan seluruh sesi uji memakai `stride = 2` detik tanpa subsampling. Hal ini menggeser rasio kelas miner dari 9,80% (latih) ke 2,38% (uji)."),
], { cols: 2, continuous: true }));

// ---- SECTION 7: Wide Fig 1, Fig 2, Tables IV, V, VI (1-column continuous) ----
sections.push(makeSection([
  ...ieeeFigure(1, "results/arsitektur_sistem.png", "Arsitektur sistem deteksi cryptojacking: pemisahan pipeline pelatihan/audit offline dan detektor real-time online.", { fullWidth: true, maxWidthPx: 620 }),
  ...ieeeFigure(2, "results/arsitektur_lstm.png", "Arsitektur LSTM dua cabang (late fusion): cabang perilaku (LSTM 2×64, dropout 0,2) dan cabang penyamaran statis (Dense 16 + ReLU).", { fullWidth: true, maxWidthPx: 590 }),
  ...ieeeTable("IV", "Pemisahan Variasi Ancaman dan Beban Kerja antara Sesi Latih dan Uji",
    ["Aspek Variasi", "Konfigurasi Latih (8 Sesi)", "Konfigurasi Uji (5 Sesi)"],
    [
      ["Nama kernel", "`kworker/0:2`, `kworker/u8:1`, `kswapd0`, `kdevtmpfsi`", "`ksoftirqd/1`, `kworker/1:0H`, `acpi_thermal` (ketiganya muncul)"],
      ["Nama service", "`dbus-daemon`, `rsyslogd`, `sshd`, `cron-helper`", "Pool: `systemd-journald`, `perfctl`, `kurt`, `procq`, `irqbalance` (tersampel: `perfctl`, `irqbalance`)"],
      ["Duty cycle CPU", "100%, 60%, 40%", "100%, 50%, 25%, 10%"],
      ["Jeda login admin", "Tidak aktif", "Aktif acak (~40%; muncul pada 7/13 miner uji)"],
      ["Beban sah berat", "`xz`, `openssl`, `stress-ng matrix`, `py_sieve`, `gcc`, `sha256sum`, `ab`, `redis-benchmark`", "8 jenis latih + `py_hash_integrity` (SHA-256/BLAKE2b kontinu) + `stress-ng fft`"],
    ],
    { fullWidth: true, colRatios: [20, 38, 42] }
  ),
], { cols: 1, continuous: true }));

// ---- SECTION 8: Section III-C & III-D + Section IV-A (2-column) ----
sections.push(makeSection([
  h2("C", "Model Utama, Pembanding, dan Detektor Real-Time"),
  p('Tujuh model dibandingkan pada protokol identik: `Rule-CPU>50%`, `Rule-Masquerade` [18], [19], `IsolationForest` (300 pohon pada normal [33]), `RandomForest` (300 pohon, `min_samples_leaf=2`, `class_weight="balanced"` [32]), `XGBoost` (400 pohon, `max_depth=5`, `lr=0,05`, `scale_pos_weight` [34]), `Hybrid (IF+XGB)` (skor IForest sebagai fitur ke-100), dan `LSTM (DL)` dua cabang (Gbr. 2; 8 epoch tetap, Adam `lr=1e-3`, `weight_decay=1e-5`, *gradient clipping* 1,0, `BCEWithLogitsLoss(pos_weight)` [20], [36], [37]). Model pohon membaca 99 fitur tabular: 80 agregasi (`mean/std/max/min/last` × 16 dinamis), 5 fitur ritme CPU (`cpu_cv`, `cpu_active_frac`, `cpu_autocorr1`, `cpu_slope`, `cpu_per_thread`), dan 14 fitur statis.'),
  p("Detektor real-time (`detector/detect.py`) mendukung `--model rf` (default), `--model lstm`, atau `--model hybrid`. Stream CSV dibaca ke buffer 20 detik per `(pid, comm)` dan dievaluasi tiap 5 detik dengan eviksi proses tidak aktif (`TTL = 60` detik) guna mencegah kebocoran memori dan tabrakan *PID reuse*. Keluaran JSON menyertakan `tier` (1 atau 2), identifikasi proses (`pid`, `process_name`, `cmdline`, `real_exe`, `parent`), skor, pemetaan MITRE ATT&CK, bukti terbaca manusia (`explain_alert`), serta atribusi TreeSHAP lokal pada model pohon. Pemetaan keterbatasan ke komponen mitigasi (M1–M5) diringkas pada Tabel V."),

  h1("IV", "Hasil Eksperimen dan Analisis"),
  h2("A", "Lingkungan, Dataset, dan Protokol Evaluasi"),
  p("Eksperimen berjalan pada MacBook Apple Silicon M2 Pro (10 core) dengan Docker OrbStack (VM Linux arm64, `victim` 6 CPU). Koleksi 13 sesi × 240 detik (~55 menit) menghasilkan 198.599 baris mentah (`benign`: 180.885; `benign_heavy`: 13.106; `miner`: 4.608), 1.172 pasangan `(session, pid, comm)` (498 `(pid, comm)` unik; 40 nama `comm`), dan 46.424 *window* 20 detik: **12.199 *window* latih** (1.195 miner; **19 instans miner**) serta **34.225 *window* uji** (813 miner; 1.232 `benign_heavy`; **13 instans miner**). Ke-13 miner uji terdiri atas 9 nama kernel *fileless*, 3 nama service *fileless*, dan 1 nama service terpasang di `/usr/sbin/irqbalance` (`test_3/m2`, 80 *window*)."),
  p("*Protokol LOSO-CV dan saturasi OOF:* Untuk tiap seed (`0, 1, 2`), model dilatih 8 kali pada 7 sesi latih lalu memprediksi 1 sesi latih tersisa secara bergiliran (*out-of-fold* / OOF) untuk memilih *threshold* F1 maksimum (`model/hybrid.py`). Data uji baru disentuh sekali di akhir [27]. Karena data uji sangat *imbalanced* (2,38% miner), evaluasi memakai Precision, Recall, F1, FPR, ROC-AUC, dan PR-AUC [30], [31]. Pada data OOF, Random Forest dan LSTM keduanya mencapai skor sempurna (`OOF F1 = 1,000`, `PR-AUC = 1,000`), sehingga muncul rentang lebar (*plateau*) *threshold* yang sama-sama memberi F1 = 1,0. Akibatnya `argmax` memilih *threshold* ekstrem pada LSTM (`0,9996 / 0,9995 / 0,9991`) dan tidak stabil pada XGBoost seed 1 (`0,0038` vs `0,981`/`0,987`). Karena itu, laporan juga menyajikan hasil pada *threshold* netral `0,5` dan memakai **PR-AUC** sebagai tolok ukur peringkat utama."),

  h2("B", "Hasil Keseluruhan pada Data Uji (RQ1)"),
  p("Tabel VI serta Gbr. 3–5 menyajikan hasil utama seluruh tujuh model. Pada F1 jendela tunggal (ambang OOF), LSTM dua cabang meraih rata-rata tertinggi `0,904 ± 0,023` (seed 0: `0,937`; seed 1: `0,888`; seed 2: `0,886`), diikuti Random Forest `0,853 ± 0,004` (`0,854 / 0,848 / 0,857`), XGBoost `0,834 ± 0,086`, dan Hybrid `0,769 ± 0,002`. Sebaliknya, pada kualitas peringkat bebas-ambang dan stabilitas lintas-seed, **Random Forest unggul mutlak dengan PR-AUC `1,000 ± 0,000` (FPR `0,000` di semua seed)** dibanding LSTM `0,901 ± 0,073` (`0,999 / 0,825 / 0,879`). Seed 0 merupakan inisialisasi terbaik LSTM; pada ambang netral `0,5` rata-rata F1 3 seed adalah LSTM `0,919 ± 0,042`, Hybrid `0,894 ± 0,003`, XGBoost `0,886 ± 0,015`, dan RF `0,884 ± 0,007`. Isolation Forest tunggal lemah (PR-AUC `0,143`, FP pada 11 proses sah), dan penggabungannya ke XGBoost (`Hybrid`) tidak memperbaiki performa."),
], { cols: 2, continuous: true }));

// ---- SECTION 9: Wide Tables V, VI, VII + Figs 3, 4, 5, 6 (1-column continuous) ----
sections.push(makeSection([
  ...ieeeTable("V", "Pemetaan Keterbatasan Metode terhadap Komponen Mitigasi pada Arsitektur",
    ["Keterbatasan / Tantangan", "Komponen Mitigasi", "Status & Bukti"],
    [
      ["Kebocoran data & bias ambang [27], [28]", "Split per sesi + LOSO-CV per seed (ambang dari OOF latih)", "Diterapkan (IV-A)"],
      ["Korelasi palsu / *shortcut learning* [27]", "Variasi baru di uji + audit ablasi penghapusan fitur *footprint* (`ablation.py`)", "Diterapkan; artefak terungkap (IV-D)"],
      ["Persaingan DL vs model pohon [29]", "Pembandingan adil 7 metode (termasuk RF & XGBoost) lintas 3 seed", "Diterapkan (IV-B)"],
      ["Miner berhenti saat admin login (S3)", "**M1 State per proses (latching + TTL)** diuji adil di semua model; **M2 Alert tingkat-2** masquerade", "Diterapkan (IV-E)"],
      ["Sifat *black-box*", "**M3 Penjelasan:** bukti alert, MITRE ATT&CK, TreeSHAP (RF/Hybrid), permutasi & ablasi cabang (LSTM)", "Diterapkan (IV-D, IV-F)"],
      ["Variansi antar-seed LSTM", "Epoch tetap, ambang per seed; ensemble 3 seed diuji tetapi menurunkan F1 (tidak dipakai)", "Hasil negatif dilaporkan (IV-E)"],
      ["Rootkit kernel [1], [6] & *concept drift* [28]", "**M4 Cross-view + eBPF**; **M5 Latih ulang periodik** + agregasi lintas-PID (<20 s)", "Rancangan lanjutan (belum diuji)"],
    ],
    { fullWidth: true, colRatios: [28, 48, 24] }
  ),
  ...ieeeTable("VI", "Hasil Keseluruhan Tujuh Model pada Data Uji (34.225 Jendela, 13 Instans Miner)",
    ["Model", "Thr (s0)", "P (s0)", "R (s0)", "F1 (s0)", "FPR (s0)", "F1 (3 seed)", "PR-AUC (3 seed)", "Miner (s0)"],
    [
      ["Rule-CPU>50%", "0,500", "0,336", "0,403", "0,367", "0,0194", "0,367", "–", "7/13"],
      ["Rule-Masquerade", "0,500", "0,571", "**0,902**", "0,699", "0,0165", "0,699", "–", "12/13"],
      ["IsolationForest", "0,537", "0,243", "0,260", "0,251", "0,0197", "0,251", "0,143", "6/13"],
      ["RandomForest", "0,636", "**1,000**", "0,745", "0,854", "**0,0000**", "0,853 ± 0,004", "**1,000 ± 0,000**", "**13/13**"],
      ["XGBoost", "0,981", "**1,000**", "0,632", "0,775", "**0,0000**", "0,834 ± 0,086", "0,976 ± 0,000", "10/13"],
      ["Hybrid (IF+XGB)", "0,982", "**1,000**", "0,629", "0,772", "**0,0000**", "0,769 ± 0,002", "0,976 ± 0,000", "10/13"],
      ["LSTM (DL)", "1,000", "**1,000**", "0,881", "**0,937**", "**0,0000**", "**0,904 ± 0,023**", "0,901 ± 0,073", "**13/13**"],
    ],
    { fullWidth: true, colRatios: [19, 8, 8, 8, 8, 9, 15, 16, 9] }
  ),
  ...ieeeFigure(3, "results/hybrid/roc_pr.png", "Kurva ROC (sumbu FPR logaritmik) dan Precision-Recall seluruh model probabilistik pada data uji (seed 0).", { fullWidth: true, maxWidthPx: 620 }),
  ...ieeeSideBySideFigures(4, "results/hybrid/confusion_lstm.png", "Confusion matrix LSTM (seed 0).", 5, "results/hybrid/confusion_rf.png", "Confusion matrix Random Forest (seed 0)."),
  ...ieeeTable("VII", "Recall (Detection Rate) per Skenario Penghindaran pada Data Uji (Seed 0)",
    ["Skenario Uji", "n", "R-CPU", "R-Masq", "IForest", "RF", "XGB", "Hybrid", "LSTM"],
    [
      ["S1 CPU penuh (100%)", "118", "1,000", "1,000", "0,966", "1,000", "1,000", "1,000", "1,000"],
      ["S2 throttle 50%*", "118", "0,669", "0,568", "0,585", "0,898", "0,568", "0,568", "**0,924**"],
      ["S2 throttle 25% (baru)", "300", "0,403", "1,000", "0,053", "0,977", "0,917", "0,907", "**1,000**"],
      ["S2 throttle 10% (baru)", "70", "0,000", "1,000", "0,000", "0,800", "0,286", "0,286", "**0,986**"],
      ["S3 berhenti saat login (baru)", "207", "0,048", "**0,860**", "0,058", "0,159", "0,164", "0,164", "0,580"],
      ["S4 nama kernel baru", "550", "0,355", "**1,000**", "0,265", "0,704", "0,622", "0,622", "0,858"],
      ["S4 nama service, fileless", "183", "0,661", "1,000", "0,344", "0,984", "0,940", "0,923", "**1,000**"],
      ["S4 nama service, /usr/sbin*", "80", "0,150", "0,000", "0,025", "0,488", "0,000", "0,000", "**0,762**"],
      ["S5 FPR beban sah berat (↓)", "1.232", "0,320", "0,000", "0,192", "**0,000**", "**0,000**", "**0,000**", "**0,000**"],
    ],
    {
      fullWidth: true,
      colRatios: [27, 8, 9, 9, 9, 9, 9, 10, 10],
      footnote: "Catatan: S1–S3 (813 jendela) dan S4 (813 jendela) adalah dua partisi tumpang tindih atas 813 jendela miner uji yang sama. *Confounding: 51 dari 118 jendela S2 throttle 50% berasal dari satu-satunya instans terpasang di /usr/sbin/irqbalance (test_3/m2), menyebabkan penurunan Rule-Masquerade dan XGB/Hybrid menjadi 0,568 pada S2 throttle 50%.",
    }
  ),
  ...ieeeFigure(6, "results/hybrid/scenario_recall.png", "Perbandingan detection rate per skenario penghindaran pada data uji (seed 0).", { fullWidth: true, maxWidthPx: 620 }),
], { cols: 1, continuous: true }));

// ---- SECTION 10: Section IV-C & IV-D (2-column) ----
sections.push(makeSection([
  h2("C", "Hasil per Skenario Penghindaran (RQ2)"),
  p("Seperti tampak pada Tabel VII dan Gbr. 6, keempat model terawasi meraih **0 alarm palsu** pada 1.232 jendela beban sah berat (S5), termasuk terhadap `py_hash_integrity` (hashing SHA-256/BLAKE2b kontinu), sementara `Rule-CPU>50%` salah menuduh 32,0% jendela S5 (`ab`, `cc1`, `python3`, `redis-benchmark`, `stress-ng-cpu`, `xz`) dan `Rule-Masquerade` memicu 551 alarm palsu pada `queue-worker`. Pada jendela tunggal, LSTM lebih tahan terhadap *throttling* 10% (`0,986` vs RF `0,800`) dan miner terpasang di `/usr/sbin` (`0,762` vs RF `0,488`; `Rule-Masquerade`/XGBoost `0,000`). Pada skenario tersulit **S3 (berhenti saat login)**, model pohon turun ke ≤ 0,164, sedangkan LSTM seed 0 memperoleh `0,580` (tetapi hanya `0,271` pada seed 1 dan `0,251` pada seed 2)."),

  h2("D", "Interpretabilitas, Ablasi Cabang, dan Audit Shortcut Learning (RQ3)"),
  p("*1) Permutation importance dan ablasi cabang LSTM:* Permutasi fitur tunggal (Gbr. 7) menempatkan `cpu_pct` (0,353), `n_fds` (0,262), `n_threads` (0,197), `n_tcp_est` (0,166), `rss_mb` (0,088), dan `n_sock` (0,079) di puncak penurunan PR-AUC, sedangkan setiap fitur statis tunggal bernilai `< 8×10^-5`. Namun, ablasi cabang pada Tabel VIII membuktikan model **tidak mengabaikan cabang statis**: menolkan seluruh `S` menurunkan F1 dari `0,937` menjadi `0,818` (`-0,118`, perubahan probabilitas maks `0,282`), dan norma bobot L2 head cabang statis adalah `1,83` dibanding `4,28` untuk cabang LSTM. Nilai permutasi tunggal tampak nol akibat kolinearitas fitur statis dan kejenuhan PR-AUC."),
  ...ieeeFigure(7, "results/hybrid/feature_importance_lstm.png", "Permutation importance fitur tunggal pada LSTM final (penurunan PR-AUC saat fitur diacak).", { fullWidth: false, maxWidthPx: 325 }),
  ...ieeeTable("VIII", "Ablasi Cabang Dinamis vs Statis pada LSTM Final (Seed 0)",
    ["Kondisi Ablasi", "PR-AUC", "F1 (thr 0,9996)"],
    [
      ["Model penuh (`X` + `S`)", "0,9987", "0,9366"],
      ["Cabang statis dinolkan (`S=0`)", "0,9982", "0,8183"],
      ["Cabang statis diacak (`perm(S)`)", "0,9983", "0,8468"],
      ["Cabang dinamis dinolkan (`X=0`)", "0,0145", "0,0000"],
      ["Cabang dinamis diacak (`perm(X)`)", "0,0276", "0,0185"],
    ],
    { fullWidth: false, colRatios: [54, 22, 24], fontSize: 15 }
  ),
  p("*2) Audit shortcut learning [27]:* Tingginya peringkat `n_fds` (#2) dan `n_threads` (#3) mendorong audit artefak simulator (`model/ablation.py`). Seluruh 813 jendela miner uji memiliki tepat `n_fds = 4`, `n_sock = 1`, `n_tcp_est = 1`, dan `4 <= n_threads <= 7`, sedangkan `benign_heavy` hanya memiliki `1 <= n_threads <= 3`. Akibatnya, aturan statis `(n_fds==4) & (n_sock==1) & (n_tcp_est==1) & (4<=n_threads<=7)` mencapai **P = 1,000, R = 1,000, F1 = 1,000 (FP=0, FN=0)** tanpa informasi CPU atau deret waktu. Hal ini menjelaskan lonjakan skor LSTM kembali ke `1,000` saat CPU `0,0%` pada Gbr. 8. Saat keempat fitur jejak simulator (`n_fds`, `n_sock`, `n_threads`, `rss_mb`) dihapus (Tabel IX dan Gbr. 9), **keunggulan F1 LSTM hilang dan PR-AUC LSTM anjlok ke `0,783 ± 0,042`** (12 fitur dinamis murni), sementara **Random Forest mempertahankan PR-AUC `0,993 ± 0,001`**."),
  p("*3) Analisis SHAP (model pohon):* Pada Gbr. 10 (`Hybrid`), kontribusi rata-rata absolut terbesar berasal dari `mean_cpu_pct` (2,965), `exe_deleted` (2,465), `min_cpu_pct` (1,235), `mean_n_threads` (0,834), dan `pkg_owned_no` (0,518). Skor `iforest_anomaly_score` berada di peringkat ke-19 (0,017), menjelaskan kegagalan Hybrid mengungguli XGBoost. Pada jendela S3 terjeda, penurunan akibat CPU rendah (`-2,794` dan `-1,441`) melebihi kontribusi positif `exe_deleted` (`+2,117`) dan `kname` (`+1,198`)."),
  ...ieeeFigure(10, "results/hybrid/shap_summary.png", "SHAP summary plot model Hybrid pada data uji (merah = nilai fitur tinggi).", { fullWidth: false, maxWidthPx: 325 }),
], { cols: 2, continuous: true }));

// ---- SECTION 11: Wide Figs 8, 9, 11 + Tables IX, X (1-column continuous) ----
sections.push(makeSection([
  ...ieeeFigure(8, "results/hybrid/timeline_example.png", "Timeline miner acpi_thermal (test_1/m0, duty 10%) selama jeda login admin (area kuning): perbandingan skor RF, Hybrid, dan LSTM dengan garis ambang masing-masing.", { fullWidth: true, maxWidthPx: 620 }),
  ...ieeeTable("IX", "Ablasi Shortcut Learning: Performa 3 Seed Saat 4 Fitur Footprint Simulator (n_fds, n_sock, n_threads, rss_mb) Dihapus",
    ["Konfigurasi Fitur", "Model", "PR-AUC (3 seed)", "F1 Ambang OOF (3 seed)", "F1 Ambang 0,5 (3 seed)"],
    [
      ["Fitur penuh (16 din + 14 stat)", "Random Forest", "**1,000 ± 0,000**", "0,853 ± 0,004", "0,884 ± 0,007"],
      ["", "XGBoost", "0,976 ± 0,000", "0,834 ± 0,086", "0,886 ± 0,015"],
      ["", "LSTM (DL)", "0,901 ± 0,073", "**0,904 ± 0,023**", "**0,919 ± 0,042**"],
      ["Tanpa footprint (12 din + 14 stat)", "Random Forest", "**1,000 ± 0,000**", "**0,864 ± 0,008**", "**0,872 ± 0,002**"],
      ["", "XGBoost", "0,976 ± 0,000", "0,823 ± 0,035", "0,855 ± 0,008"],
      ["", "LSTM (DL)", "0,867 ± 0,045", "0,862 ± 0,039", "0,870 ± 0,037"],
      ["Tanpa footprint (12 din saja)", "Random Forest", "**0,993 ± 0,001**", "0,793 ± 0,008", "**0,859 ± 0,002**"],
      ["", "XGBoost", "0,859 ± 0,002", "**0,822 ± 0,000**", "0,820 ± 0,000"],
      ["", "LSTM (DL)", "0,783 ± 0,042", "0,793 ± 0,093", "0,844 ± 0,030"],
    ],
    { fullWidth: true, colRatios: [28, 18, 18, 18, 18] }
  ),
  ...ieeeFigure(9, "results/hybrid/ablation_shortcut.png", "Ketahanan PR-AUC rata-rata 3 seed ketika keempat fitur footprint struktural simulator dihapus.", { fullWidth: true, maxWidthPx: 560 }),
  ...ieeeTable("X", "Evaluasi Adil Lapisan Mitigasi M1 (State per Proses) di Semua Model Terawasi dan Uji Negatif Ensemble",
    ["Konfigurasi Model", "F1 Tanpa M1 (3s)", "F1 + M1 (s0)", "F1 + M1 (3 seed)", "FPR + M1 (3 seed)", "S3 + M1", "S4 Inst + M1", "Miner"],
    [
      ["**Random Forest + M1**", "0,853 ± 0,004", "**1,000**", "**1,000 ± 0,000**", "**0,0000 ± 0,0000**", "**1,000**", "**1,000**", "**13/13**"],
      ["LSTM (DL) + M1", "0,904 ± 0,023", "**1,000**", "0,994 ± 0,008", "0,0003 ± 0,0004", "**1,000**", "**1,000**", "**13/13**"],
      ["XGBoost + M1", "0,834 ± 0,086", "0,871", "0,897 ± 0,037", "0,0009 ± 0,0012", "0,570", "0,000", "10/13"],
      ["Hybrid (IF+XGB) + M1", "0,769 ± 0,002", "0,871", "0,871 ± 0,000", "**0,0000 ± 0,0000**", "0,570", "0,000", "10/13"],
      ["LSTM Ensemble 3-seed (tanpa M1)", "–", "0,882", "–", "0,0000", "0,256", "0,688", "13/13"],
    ],
    { fullWidth: true, colRatios: [24, 14, 10, 15, 15, 7, 8, 7] }
  ),
  ...ieeeFigure(11, "results/mitigation/mitigation_recall.png", "Perbandingan F1 rata-rata 3 seed sebelum dan sesudah penerapan lapisan M1 secara adil pada keempat model terawasi.", { fullWidth: true, maxWidthPx: 540 }),
], { cols: 1, continuous: true }));

// ---- SECTION 12: Section IV-E, IV-F, IV-G, Section V, References (2-column) ----
sections.push(makeSection([
  h2("E", "Evaluasi Adil Lapisan Mitigasi M1, M2, dan Ensemble"),
  p("Penerapan **M1 (*state per proses*)** secara setara (Tabel X dan Gbr. 11) membalik keunggulan operasional: **Random Forest + M1 mencapai F1 `1,000 ± 0,000` (FPR `0,000`, 13/13 miner)** di seluruh 3 seed karena RF sudah menangkap seluruh miner di jendela awal (median 20,07 detik) tanpa alarm palsu. Pada **LSTM + M1**, seed 1 mengunci satu proses sah `stress-ng-cpu` menjadi 28 jendela FP (`FPR 0,0008`, `F1 0,983`), sedangkan XGBoost seed 1 mengunci `python` dan `redis-server` (86 jendela FP). Oleh sebab itu, M1 wajib dipadukan dengan pelepasan manual analis (*allowlist*) dan TTL. Uji negatif **ensemble 3-seed LSTM** tanpa M1 justru menurunkan F1 ke `0,882` (S3 `0,256`) sehingga tidak digunakan. **M2 (alert tingkat-2)** memicu 551 jendela triase pada satu proses sah (`queue-worker`) tanpa menurunkan presisi tingkat-1 dan dipertahankan sebagai jaring pengaman bagi miner yang berhenti sejak awal eksekusi. Sebagai catatan, recall 1,000 dengan M1 bergantung pada keaktifan miner pada jendela 20 detik pertamanya."),

  h2("F", "Uji Detektor Real-Time, Biaya Komputasi, dan Refleksi Protokol"),
  p("Replay sesi demo terpisah (`seed 999`, 150 detik, 3 miner + 5 beban sah berat) pada `detector/detect.py --once` untuk `--model rf` maupun `--model lstm` menangkap **3/3 miner** sebagai alert tingkat-1 dalam 21–23 detik (0 FP tingkat-1) dan 1 alert tingkat-2 (`queue-worker`). Contoh keluaran verbatim `demo_alerts_rf.jsonl` (`pid 432336`, duty 10%):"),
  ...codeBlock([
    '{"time": "2026-12-26 02:26:20", "tier": 1,',
    ' "alert": "Suspected cryptominer masquerading as',
    '  system process", "pid": 432336,',
    ' "process_name": "acpi_thermal",',
    ' "cmdline": "[acpi_thermal]",',
    ' "real_exe": "/root/.cache/.x/acpi_thermal",',
    ' "parent": "docker-init", "score": 0.92,',
    ' "mitre": ["T1496 Resource Hijacking",',
    '  "T1036.005 Match Legitimate Name or Location"],',
    ' "evidence": ["nama mirip kernel thread tetapi',
    '  punya file executable", "file executable sudah',
    '  dihapus dari disk (fileless)", "berjalan dari',
    '  direktori tersembunyi", "cmdline diberi kurung',
    '  siku seperti kernel thread", "binary tidak',
    '  tercatat milik paket sistem (dpkg)", "CPU',
    '  rata-rata 31% dengan 0 thread sibuk", "koneksi',
    '  TCP keluar yang persisten"], "model": "rf",',
    ' "shap_top_features": ["min_cpu_pct (+0.05)",',
    '  "mean_cpu_pct (+0.05)", "cpu_active_frac (+0.05)",',
    '  "exe_deleted (+0.04)", "exe_hidden_dir (+0.03)"]}',
  ], 13),
  p("Alert tersebut memenuhi fungsi deteksi (`score 0,92 > 0,6363`), identifikasi (mengungkap `real_exe` asli dan `parent`), serta analisis (bukti, MITRE ATT&CK, dan TreeSHAP lokal; pada `--model lstm` kolom SHAP kosong `[]`).", { indent: false }),
  p("*Biaya komputasi & refleksi protokol:* Inferensi per 1.000 jendela di CPU laptop: XGBoost 2,0 ms (314 KB), Isolation Forest 8,5 ms (4,29 MB), Hybrid 9,2 ms (4,60 MB), Random Forest 10,3 ms (721 KB), dan LSTM 15,6 ms (223 KB). Latensi offline median 20,07 detik merupakan batas bawah jendela `W = 20` detik (live `--step 5`: 21–24 detik). Pada percobaan awal (validasi 2 sesi + *early stopping*), kejenuhan validasi mendorong ambang RF ke `0,97–0,985` (F1 uji RF tampak `0,614`, padahal di ambang `0,5` RF `0,984–0,985` vs LSTM `0,673–0,758`). Pergantian ke LOSO-CV 8 sesi memperbaiki stabilitas RF/LSTM, namun masih memperlihatkan fluktuasi ambang XGBoost seed 1 (`0,0038`), mengonfirmasi peringatan Arp dkk. [27] dan Pendlebury dkk. [28]."),

  h2("G", "Sintesis Jawaban RQ dan Ancaman Validitas"),
  p("Menjawab RQ1–RQ3: (1) seluruh model terawasi memisahkan miner dari beban sah berat tanpa alarm palsu (S5), dengan LSTM unggul di F1 jendela tunggal (`0,904` vs `0,853`) namun Random Forest unggul di PR-AUC (`1,000 ± 0,000` vs `0,901 ± 0,073`) [29]; (2) pada penghindaran jeda login (S3), penambahan M1 secara adil menjadikan Random Forest + M1 unggul (`F1 1,000 ± 0,000`) dibanding LSTM + M1 (`0,994 ± 0,008`); (3) ablasi membuktikan cabang statis LSTM aktif (`-0,118` F1 bila dinolkan), namun sebagian besar performa LSTM bertumpu pada artefak struktural simulator (`n_fds=4`, `n_threads=4..7`), yang jika dihapus menjatuhkan PR-AUC LSTM ke `0,783` sedangkan RF bertahan di `0,993`."),
  p("*Ancaman validitas:* (i) `miner_sim.c` berstruktur FD/socket/thread seragam dan belum mengalokasikan dataset RandomX ~2 GiB; (ii) sampel uji kecil (13 miner; 1 instans terpasang yang merancukan S2 50%; 3/5 nama service uji tidak tersampel RNG); (iii) subsampling idle latih menggeser prior 4×; (iv) kernel thread asli tidak terlihat di VM OrbStack; serta (v) proses < 20 detik, rootkit kernel [1], [6], dan *concept drift* [28] belum teruji."),

  h1("V", "Kesimpulan"),
  p("Sistem deteksi, identifikasi, dan analisis cryptojacking tersamar berbasis `/proc` telah dirancang, diimplementasikan, dan dievaluasi secara komparatif lintas tujuh metode dengan protokol LOSO-CV per sesi dan audit *shortcut learning*. Berdasarkan bukti eksperimental, **Random Forest + M1 (state per proses dengan TTL) + M2 (alert tingkat-2)** direkomendasikan sebagai konfigurasi operasional utama karena menghasilkan PR-AUC sempurna tanpa variansi (`1,000 ± 0,000`), F1 `1,000 ± 0,000` (0 FP) di semua seed bersama M1, ketahanan tertinggi tanpa fitur *shortcut* simulator (`PR-AUC 0,993` dinamis murni), inferensi ringan (10,3 ms/1.000 jendela), serta interpretabilitas lokal TreeSHAP bawaan. LSTM dua cabang tetap relevan untuk pemodelan deret waktu mentah tanpa rekayasa fitur (F1 jendela tunggal `0,904`), namun membutuhkan korpus latih lebih besar dan beragam guna menekan variansi seed (`±0,073` PR-AUC) dan ketergantungan artefak. Penelitian lanjutan diarahkan pada validasi biner XMRig nyata di host Linux fisik, kalibrasi probabilitas tanpa subsampling idle, integrasi **eBPF** dan *cross-view* (M4) melawan rootkit kernel, serta evaluasi 1D-CNN/GRU pada dataset bebas *shortcut*."),

  h1NoNum("Lampiran: Panduan Reproduksi Eksperimen"),
  p("Langkah ringkas berikut memungkinkan peneliti lain mereproduksi sistem dari setup Docker hingga melihat alert deteksi real-time:", { indent: false }),
  bulletItem("*1) Prasyarat & instalasi:* Pasang Docker (Desktop/OrbStack) dan Python 3.10+, lalu buat *virtual environment*:", "1)"),
  ...codeBlock([
    "git clone <url-repo> && cd advanced_security_system",
    "python3 -m venv .venv",
    ".venv/bin/pip install -r requirements.txt",
  ], 13),
  bulletItem("*2) Jalankan lab Docker terisolasi:* Bangun dan aktifkan `fakepool`, `victim`, dan `collector` (jaringan `internal: true` tanpa internet), lalu cek status:", "2)"),
  ...codeBlock([
    "docker compose up -d --build && docker compose ps",
  ], 13),
  bulletItem("*3) Koleksi data (13 sesi × 240 s ≈ 55 menit):* Jalankan `./lab/run_scenarios.sh` (atau uji singkat `DUR=60 ./lab/run_scenarios.sh`). Langkah 2–3 dapat dilewati bila memakai dataset tersimpan di `data/raw/`.", "3)"),
  bulletItem("*4) Bentuk dataset window 20 s & jalankan seluruh evaluasi:*", "4)"),
  ...codeBlock([
    ".venv/bin/python model/dataset.py",
    ".venv/bin/python model/hybrid.py",
    ".venv/bin/python model/finalize_lstm.py",
    ".venv/bin/python model/mitigation.py",
    ".venv/bin/python model/ablation.py",
    ".venv/bin/python report/diagrams.py",
  ], 13),
  bulletItem("*5) Jalankan detektor real-time & lihat hasil alert:* Buka Terminal 1 untuk detektor (`--model rf` atau `--model lstm`), lalu picu sesi demo di Terminal 2; alert JSON muncul dalam 21–24 detik. Untuk replay cepat tanpa Docker, gunakan `--once`:", "5)"),
  ...codeBlock([
    "# Terminal 1 (live): .venv/bin/python detector/detect.py --model rf",
    "# Terminal 2 (demo): docker compose exec victim python3 \\",
    "#   /opt/lab/orchestrate.py --session demo --split test \\",
    "#   --seed 999 --duration 150",
    "# Mode offline replay (tanpa Docker):",
    ".venv/bin/python detector/detect.py --model rf \\",
    "  --csv data/raw/telemetry_1798223093.csv --once",
    "# Hentikan container setelah selesai:",
    "docker compose down",
  ], 13),

  h1NoNum("Referensi"),
  refItem(1, 'Elastic Security Labs, "SANSAR: Linux cryptomining malware (REF3364)," Nov. 2026. [Online]. Available: https://www.elastic.co/security-labs/threat-command/sansar-linux-cryptomining-malware'),
  refItem(2, 'Trend Micro Research, "From Langflow to Monero: Inside CVE-2026-33017 Cryptominer," Apr. 2026. [Online]. Available: https://www.trendmicro.com/en_us/research/26/f/from-langflow-to-monero-inside-cve-2026-33017-cryptominer.html'),
  refItem(3, 'Group-IB, "XMRig covert Linux PAM abuse," May 2026. [Online]. Available: https://www.group-ib.com/blog/xmrig-covert-linux-pam-abuse/'),
  refItem(4, 'Security Boulevard, "Fake kernel threads are hiding backdoors on Linux servers and appliances," Oct. 2026. [Online]. Available: https://securityboulevard.com/2026/10/fake-kernel-threads-are-hiding-backdoors-on-linux-servers-and-appliances/'),
  refItem(5, 'Trend Micro Research, "Quasar Linux (QLNX): A silent foothold in the software supply chain," May 2026. [Online]. Available: https://www.trendmicro.com/en/research/26/e/quasar-linux-qlnx-a-silent-foothold-in-the-software-supply-chain.html'),
  refItem(6, 'Aqua Nautilus, "perfctl: A stealthy malware targeting millions of Linux servers," Oct. 2024. [Online]. Available: https://www.aquasec.com/blog/perfctl-a-stealthy-malware-targeting-millions-of-linux-servers/'),
  refItem(7, 'R. Barnett, S. Kupchik, and M. Zavodchik, "RedTail cryptominer exploits PAN-OS CVE-2024-3400," Akamai SIRT, May 2024.'),
  refItem(8, 'MITRE ATT&CK, "T1496 Resource Hijacking; T1036.005 Masquerading: Match Legitimate Name or Location." [Online]. Available: https://attack.mitre.org/'),
  refItem(9, 'E. Tekiner, A. Acar, A. S. Uluagac, E. Kirda, and A. A. Selcuk, "SoK: Cryptojacking malware," in *Proc. IEEE Eur. Symp. Security Privacy (EuroS&P)*, 2021, pp. 120–139.'),
  refItem(10, 'G. Hong *et al.*, "How you get shot in the back: A systematical study about cryptojacking in the real world," in *Proc. ACM CCS*, 2018, pp. 1701–1713.'),
  refItem(11, 'R. K. Konoth *et al.*, "MineSweeper: An in-depth look into drive-by cryptocurrency mining and its defense," in *Proc. ACM CCS*, 2018, pp. 1714–1730.'),
  refItem(12, 'M. Caprolu, S. Raponi, G. Oligeri, and R. Di Pietro, "Cryptomining makes noise: Detecting cryptojacking via machine learning," *Comput. Commun.*, vol. 171, pp. 126–139, 2021.'),
  refItem(13, 'A. Gangwal, S. G. Piazzetta, G. Lain, and M. Conti, "Detecting covert cryptomining using HPC," *arXiv:1909.00268*, 2019.'),
  refItem(14, 'C. Pegoraro Chenet, A. Savino, and S. Di Carlo, "A survey on hardware-based malware detection approaches," *IEEE Access*, vol. 12, pp. 54115–54128, 2024.'),
  refItem(15, 'G. Mani *et al.*, "DeCrypto Pro: Deep learning based cryptomining malware detection using performance counters," in *Proc. IEEE ACSOS*, 2020, pp. 109–118.'),
  refItem(16, 'H. Darabian *et al.*, "Detecting cryptomining malware: A deep learning approach for static and dynamic analysis," *J. Grid Comput.*, vol. 18, pp. 293–303, 2020.'),
  refItem(17, 'G. Park, J. Kim, J. Choi, and J. Kim, "CryptoGuard: Lightweight hybrid detection and response to host-based cryptojackers in Linux cloud environments," in *Proc. ACM ASIACCS*, 2025 (arXiv:2510.18324).'),
  refItem(18, 'Elastic Security, "Detection rule: Executable masquerading as kernel process." [Online]. Available: https://www.elastic.co/guide/en/security/current/executable-masquerading-as-kernel-process.html'),
  refItem(19, 'Splunk Threat Research Team, "Linux kworker process masquerading analytic." [Online]. Available: https://research.splunk.com/endpoint/1cefb270-74a5-4e27-aa0c-2b6fa7c5b4ed'),
  refItem(20, 'S. Hochreiter and J. Schmidhuber, "Long short-term memory," *Neural Comput.*, vol. 9, no. 8, pp. 1735–1780, 1997.'),
  refItem(21, 'F. A. Gers, J. Schmidhuber, and F. Cummins, "Learning to forget: Continual prediction with LSTM," *Neural Comput.*, vol. 12, no. 10, pp. 2451–2471, 2000.'),
  refItem(22, 'Y. Bengio, P. Simard, and P. Frasconi, "Learning long-term dependencies with gradient descent is difficult," *IEEE Trans. Neural Netw.*, vol. 5, no. 2, pp. 157–166, 1994.'),
  refItem(23, 'J. Kim, J. Kim, H. L. T. Thu, and H. Kim, "Long short term memory recurrent neural network classifier for intrusion detection," in *Proc. PlatCon*, 2016, pp. 1–5.'),
  refItem(24, 'M. Du, F. Li, G. Zheng, and V. Srikumar, "DeepLog: Anomaly detection and diagnosis from system logs through deep learning," in *Proc. ACM CCS*, 2017, pp. 1285–1298.'),
  refItem(25, 'B. Kolosnjaji, A. Zarras, G. Webster, and C. Eckert, "Deep learning for classification of malware system call sequences," in *Proc. AI 2016*, pp. 137–149.'),
  refItem(26, 'S. Tobiyama, Y. Yamaguchi, H. Shimada, T. Ikuse, and T. Yagi, "Malware detection with deep neural network using process behavior," in *Proc. IEEE COMPSACW*, 2016, pp. 577–582.'),
  refItem(27, 'D. Arp *et al.*, "Dos and don\'ts of machine learning in computer security," in *Proc. USENIX Security Symp.*, 2022, pp. 3971–3988.'),
  refItem(28, 'F. Pendlebury, F. Pierazzi, R. Jordaney, J. Kinder, and L. Cavallaro, "TESSERACT: Eliminating experimental bias in malware classification across space and time," in *Proc. USENIX Security Symp.*, 2019, pp. 729–746.'),
  refItem(29, 'L. Grinsztajn, E. Oyallon, and G. Varoquaux, "Why do tree-based models still outperform deep learning on typical tabular data?" in *Proc. NeurIPS Datasets and Benchmarks*, 2022.'),
  refItem(30, 'T. Saito and M. Rehmsmeier, "The precision-recall plot is more informative than the ROC plot when evaluating binary classifiers on imbalanced datasets," *PLoS ONE*, vol. 10, no. 3, p. e0118432, 2015.'),
  refItem(31, 'J. Davis and M. Goadrich, "The relationship between precision-recall and ROC curves," in *Proc. ICML*, 2006, pp. 233–240.'),
  refItem(32, 'L. Breiman, "Random forests," *Mach. Learn.*, vol. 45, no. 1, pp. 5–32, 2001.'),
  refItem(33, 'F. T. Liu, K. M. Ting, and Z.-H. Zhou, "Isolation forest," in *Proc. IEEE ICDM*, 2008, pp. 413–422.'),
  refItem(34, 'T. Chen and C. Guestrin, "XGBoost: A scalable tree boosting system," in *Proc. ACM SIGKDD*, 2016, pp. 785–794.'),
  refItem(35, 'S. M. Lundberg and S.-I. Lee, "A unified approach to interpreting model predictions," in *Proc. NeurIPS*, vol. 30, 2017.'),
  refItem(36, 'D. P. Kingma and J. Ba, "Adam: A method for stochastic optimization," in *Proc. ICLR*, 2015.'),
  refItem(37, 'N. Srivastava, G. Hinton, A. Krizhevsky, I. Sutskever, and R. Salakhutdinov, "Dropout: A simple way to prevent neural networks from overfitting," *J. Mach. Learn. Res.*, vol. 15, pp. 1929–1958, 2014.'),
  refItem(38, 'A. Fisher, C. Rudin, and F. Dominici, "All models are wrong, but many are useful: Learning a variable\'s importance by studying an entire class of prediction models simultaneously," *J. Mach. Learn. Res.*, vol. 20, no. 177, pp. 1–81, 2019.'),
  refItem(39, 'I. Goodfellow, Y. Bengio, and A. Courville, *Deep Learning*. Cambridge, MA, USA: MIT Press, 2016.'),
], { cols: 2, continuous: true }));

const doc = new Document({
  creator: "UAS Advanced Security System - IEEE Format",
  title: "Rancang Bangun dan Evaluasi Kritis Sistem Deteksi Cryptojacking Berbasis AI pada Proses Sistem Linux yang Menyamar",
  styles: {
    default: {
      document: { run: { font: FONT, size: 20 } },
    },
  },
  sections,
});

Packer.toBuffer(doc).then((buf) => {
  fs.writeFileSync(OUTF, buf);
  console.log(`${path.basename(OUTF)} written (${(buf.length / 1024).toFixed(1)} KB), ${sections.length} layout sections`);
});
