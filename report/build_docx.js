// Membangun LAPORAN.docx dari LAPORAN.md (subset Markdown: heading, paragraf, **bold**, `code`,
// daftar -, daftar bernomor, tabel |, blok kode ```, gambar ![caption](path), ---).
//   node report/build_docx.js
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, Table, TableRow, TableCell, WidthType,
  ShadingType, AlignmentType, ImageRun, LevelFormat, BorderStyle, Footer, PageNumber,
  TableOfContents, PageBreak,
} = require("docx");

const ROOT = path.resolve(__dirname, "..");
const IN = process.argv[2] || path.join(ROOT, "LAPORAN.md");
const OUTF = process.argv[3] || path.join(ROOT, "LAPORAN.docx");
const md = fs.readFileSync(IN, "utf8").split("\n");
const PAGE_W = 11906, MARGIN = 1440, CONTENT_W = PAGE_W - 2 * MARGIN; // A4, margin 1"
const FONT = "Calibri", MONO = "Consolas";

function runs(text, base = {}) {
  // Parser aman untuk **bold**, *italic* (termasuk nested), `code`, dan [teks](url)
  const out = [];
  let i = 0;
  let plain = "";
  const flush = () => {
    if (plain) { out.push(new TextRun({ text: plain, ...base })); plain = ""; }
  };
  while (i < text.length) {
    if (text[i] === "\\" && i + 1 < text.length && "*_`[]\\".includes(text[i + 1])) {
      plain += text[i + 1]; i += 2; continue;
    }
    if (text[i] === "`") {
      const end = text.indexOf("`", i + 1);
      if (end !== -1) {
        flush();
        out.push(new TextRun({ text: text.slice(i + 1, end), font: MONO, size: 19, ...base }));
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
      // Jika penutupnya adalah '***' (bold berakhir setelah *italic* di dalamnya), geser +1 agar *italic* ikut tertutup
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
    if (text[i] === "[") {
      const mid = text.indexOf("](", i + 1);
      const end = mid !== -1 ? text.indexOf(")", mid + 2) : -1;
      if (mid !== -1 && end !== -1) {
        flush();
        out.push(...runs(text.slice(i + 1, mid), base));
        i = end + 1; continue;
      }
    }
    plain += text[i++];
  }
  flush();
  return out;
}

function cellsOf(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

function table(lines) {
  const header = cellsOf(lines[0]);
  const body = lines.slice(2).map(cellsOf);
  const n = header.length;
  // lebar kolom proporsional terhadap panjang teks (dibatasi)
  const lens = header.map((h, i) => Math.min(60, Math.max(8, ...[h, ...body.map((r) => r[i] || "")].map((s) => s.length))));
  const tot = lens.reduce((a, b) => a + b, 0);
  let widths = lens.map((l) => Math.floor((CONTENT_W * l) / tot));
  widths[n - 1] += CONTENT_W - widths.reduce((a, b) => a + b, 0);
  const small = n >= 6 ? 15 : 18;
  const border = { style: BorderStyle.SINGLE, size: 4, color: "A6A6A6" };
  const borders = { top: border, bottom: border, left: border, right: border };
  const mk = (txt, i, head) => new TableCell({
    width: { size: widths[i], type: WidthType.DXA }, borders,
    shading: head ? { type: ShadingType.CLEAR, fill: "1F3864", color: "auto" } : undefined,
    margins: { top: 40, bottom: 40, left: 80, right: 80 },
    children: [new Paragraph({ spacing: { before: 0, after: 0 },
      children: runs(txt, { size: small, ...(head ? { bold: true, color: "FFFFFF" } : {}) }) })],
  });
  return new Table({
    width: { size: CONTENT_W, type: WidthType.DXA }, columnWidths: widths,
    rows: [new TableRow({ tableHeader: true, children: header.map((h, i) => mk(h, i, true)) }),
      ...body.map((r) => new TableRow({ children: header.map((_, i) => mk(r[i] || "", i, false)) }))],
  });
}

function pngSize(buf) { return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20) }; }

const children = [];
let i = 0, figNo = 0, inTitle = true;
while (i < md.length) {
  const line = md[i];
  if (line.startsWith("```")) {
    const code = [];
    for (i++; i < md.length && !md[i].startsWith("```"); i++) code.push(md[i]);
    i++;
    code.forEach((c, k) => children.push(new Paragraph({
      spacing: { before: k ? 0 : 80, after: k === code.length - 1 ? 160 : 0 },
      shading: { type: ShadingType.CLEAR, fill: "F2F2F2", color: "auto" },
      children: [new TextRun({ text: c || " ", font: MONO, size: 17 })],
    })));
    continue;
  }
  if (line.startsWith(">")) {
    // kotak penjelasan (callout): baris berawalan ">" digabung; baris "> " kosong = paragraf baru
    const paras = [[]];
    while (i < md.length && md[i].startsWith(">")) {
      const t = md[i].replace(/^>\s?/, "");
      if (t.trim() === "") paras.push([]);
      else if (/^(\d+\.|-) /.test(t)) paras.push([t]);          // butir daftar = paragraf sendiri
      else paras[paras.length - 1].push(t);
      i++;
    }
    const bar = { style: BorderStyle.SINGLE, size: 18, color: "2E75B6", space: 6 };
    paras.filter((p) => p.length).forEach((p, k, arr) => {
      const t = p.join(" ");
      const bul = t.match(/^- (.*)/);
      children.push(new Paragraph({
        shading: { type: ShadingType.CLEAR, fill: "EAF2FB", color: "auto" },
        border: { left: bar },
        indent: { left: 200, right: 200 },
        spacing: { before: k ? 0 : 160, after: k === arr.length - 1 ? 200 : 60, line: 290 },
        children: bul ? [new TextRun({ text: "\u2022  ", size: 21 }), ...runs(bul[1], { size: 21 })] : runs(t, { size: 21 }),
      }));
    });
    continue;
  }
  if (line.trim().startsWith("|")) {
    const t = [];
    while (i < md.length && md[i].trim().startsWith("|")) t.push(md[i++]);
    children.push(table(t));
    children.push(new Paragraph({ spacing: { after: 120 }, children: [] }));
    continue;
  }
  const img = line.match(/^!\[(.*)\]\(([^)]*)\)(?:\{width=(\d+)\})?\s*$/);
  if (img) {
    const buf = fs.readFileSync(path.join(ROOT, img[2]));
    const { w, h } = pngSize(buf);
    const maxW = img[3] ? parseInt(img[3], 10) : 600; // px pada 96 dpi (600 ~ 6.25")
    const width = Math.min(maxW, w), height = Math.round((h * width) / w);
    figNo++;
    children.push(new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 120, after: 60 },
      children: [new ImageRun({ type: "png", data: buf, transformation: { width, height } })] }));
    children.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 200 },
      children: [new TextRun({ text: `Gambar ${figNo}. `, bold: true, size: 19 }), ...runs(img[1], { size: 19, italics: true })] }));
    i++; continue;
  }
  if (/^---\s*$/.test(line)) { i++; continue; }
  if (line.startsWith("# ")) {
    children.push(new Paragraph({ heading: HeadingLevel.TITLE, alignment: AlignmentType.CENTER, children: runs(line.slice(2)) }));
    i++; continue;
  }
  if (line.startsWith("## ")) {
    if (inTitle) {
      inTitle = false;
      children.push(new Paragraph({ children: [new PageBreak()] }));
      children.push(new Paragraph({ spacing: { after: 160 }, children: [new TextRun({ text: "Daftar Isi", bold: true, size: 30, color: "1F3864" })] }));
      children.push(new TableOfContents("Daftar Isi", { hyperlink: true, headingStyleRange: "1-2" }));
      children.push(new Paragraph({ children: [new PageBreak()] }));
    } else if (/^## (a|b|c|d)\.|^## Daftar Pustaka|^## Lampiran|^## Glosarium|^## Panduan/.test(line)) {
      children.push(new Paragraph({ children: [new PageBreak()] }));
    }
    children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: runs(line.slice(3)) }));
    i++; continue;
  }
  if (line.startsWith("### ")) { children.push(new Paragraph({ heading: HeadingLevel.HEADING_2, children: runs(line.slice(4)) })); i++; continue; }
  if (line.startsWith("#### ")) { children.push(new Paragraph({ heading: HeadingLevel.HEADING_3, children: runs(line.slice(5)) })); i++; continue; }
  const bullet = line.match(/^(\s*)- (.*)/);
  if (bullet) {
    children.push(new Paragraph({ numbering: { reference: "bullets", level: bullet[1].length >= 2 ? 1 : 0 },
      spacing: { after: 60 }, children: runs(bullet[2]) }));
    i++; continue;
  }
  const num = line.match(/^(\d+)\. (.*)/);
  if (num) {
    // daftar pustaka: nomor manual agar konsisten; lainnya pakai numbering Word
    children.push(new Paragraph({ indent: { left: 400, hanging: 400 }, spacing: { after: 80 },
      children: [new TextRun(`${num[1]}. `), ...runs(num[2])] }));
    i++; continue;
  }
  if (line.trim() === "") { i++; continue; }
  // paragraf: gabungkan baris berurutan
  const para = [line];
  while (i + 1 < md.length && md[i + 1].trim() !== "" && !/^(#|\||```|- |\s+- |\d+\. |!\[|---|>)/.test(md[i + 1])) para.push(md[++i]);
  i++;
  const text = para.join(" ");
  children.push(new Paragraph({ alignment: inTitle ? AlignmentType.CENTER : AlignmentType.JUSTIFIED,
    spacing: { after: 140, line: 300 }, children: runs(text) }));
}

const H = (size, before, after) => ({ run: { font: FONT, size, bold: true, color: "1F3864" },
  paragraph: { spacing: { before, after }, keepNext: true, keepLines: true } });
const doc = new Document({
  creator: "Advanced Security System - UAS",
  title: "Deteksi Bot Cryptomining yang Menyamar sebagai Proses Sistem Linux",
  features: { updateFields: true },
  styles: {
    default: { document: { run: { font: FONT, size: 22 } } },
    paragraphStyles: [
      { id: "Title", name: "Title", basedOn: "Normal", run: { font: FONT, size: 36, bold: true, color: "1F3864" },
        paragraph: { spacing: { before: 2400, after: 360 }, keepNext: true } },
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, ...H(30, 240, 160), paragraph: { spacing: { before: 240, after: 160 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, ...H(25, 240, 100), paragraph: { spacing: { before: 240, after: 100 }, keepNext: true, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true, ...H(22, 180, 80), paragraph: { spacing: { before: 180, after: 80 }, keepNext: true, outlineLevel: 2 } },
    ],
  },
  numbering: { config: [{ reference: "bullets", levels: [
    { level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 270 } } } },
    { level: 1, format: LevelFormat.BULLET, text: "◦", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 1080, hanging: 270 } } } },
  ] }] },
  sections: [{
    properties: { page: { size: { width: PAGE_W, height: 16838 }, margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER,
      children: [new TextRun({ children: [PageNumber.CURRENT], size: 18 })] })] }) },
    children,
  }],
});
Packer.toBuffer(doc).then((b) => {
  fs.writeFileSync(OUTF, b);
  console.log(path.basename(OUTF) + " written,", children.length, "blocks,", figNo, "figures");
});
