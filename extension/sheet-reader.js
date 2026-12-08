// Minimal, dependency-free reader for .xlsx / .xlsm / .csv files.
// Uses the browser's native DecompressionStream to unzip, so no third-party
// library has to be bundled. Reads the FIRST worksheet only and returns
// rows as arrays of strings (cell values exactly as stored, numbers unformatted).
(function (root) {
  const td = new TextDecoder("utf-8");

  function u16(b, o) { return b[o] | (b[o + 1] << 8); }
  function u32(b, o) { return (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0; }

  async function inflateRaw(data) {
    const stream = new Blob([data]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  // Returns Map<filename, () => Promise<Uint8Array>>
  function readZipDirectory(bytes) {
    let eocd = -1;
    for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 65557); i--) {
      if (u32(bytes, i) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) throw new Error("Not a valid .xlsx file (zip directory not found). Save it as .xlsx or .csv.");
    const count = u16(bytes, eocd + 10);
    let p = u32(bytes, eocd + 16);
    const entries = new Map();
    for (let n = 0; n < count; n++) {
      if (u32(bytes, p) !== 0x02014b50) throw new Error("Corrupt .xlsx file (bad central directory).");
      const method = u16(bytes, p + 10);
      const compSize = u32(bytes, p + 20);
      const nameLen = u16(bytes, p + 28);
      const extraLen = u16(bytes, p + 30);
      const commentLen = u16(bytes, p + 32);
      const localOff = u32(bytes, p + 42);
      const name = td.decode(bytes.subarray(p + 46, p + 46 + nameLen));
      entries.set(name, async () => {
        const lNameLen = u16(bytes, localOff + 26);
        const lExtraLen = u16(bytes, localOff + 28);
        const start = localOff + 30 + lNameLen + lExtraLen;
        const raw = bytes.subarray(start, start + compSize);
        if (method === 0) return raw;
        if (method === 8) return inflateRaw(raw);
        throw new Error(`Unsupported compression method ${method} in .xlsx file.`);
      });
      p += 46 + nameLen + extraLen + commentLen;
    }
    return entries;
  }

  function decodeXml(s) {
    return s
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"')
      .replace(/&apos;/g, "'")
      .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
      .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)))
      .replace(/&amp;/g, "&");
  }

  // Concatenate <t> text inside an <si>/<is> fragment, skipping phonetic runs.
  function textOfRich(fragment) {
    const noPhonetic = fragment.replace(/<rPh\b[\s\S]*?<\/rPh>/g, "");
    let out = "";
    const re = /<t\b[^>]*?(?:\/>|>([\s\S]*?)<\/t>)/g;
    let m;
    while ((m = re.exec(noPhonetic))) out += decodeXml(m[1] || "");
    return out;
  }

  function colIndex(ref) {
    const letters = (ref.match(/^[A-Z]+/i) || ["A"])[0].toUpperCase();
    let n = 0;
    for (const ch of letters) n = n * 26 + (ch.charCodeAt(0) - 64);
    return n - 1;
  }

  function numberToPlain(v) {
    // Excel stores e.g. 6602045 as "6602045", but long numbers as "1.23E+15".
    if (/e/i.test(v) && !Number.isNaN(Number(v))) {
      return Number(v).toLocaleString("en-US", { useGrouping: false, maximumFractionDigits: 20 });
    }
    return v;
  }

  async function readXlsx(arrayBuffer) {
    const zip = readZipDirectory(new Uint8Array(arrayBuffer));
    const read = async (name) => (zip.has(name) ? td.decode(await zip.get(name)()) : null);

    // Resolve the first sheet via workbook.xml + its relationships.
    let sheetPath = "xl/worksheets/sheet1.xml";
    const wb = await read("xl/workbook.xml");
    const rels = await read("xl/_rels/workbook.xml.rels");
    if (wb && rels) {
      const firstSheet = wb.match(/<sheet\b[^>]*?\br:id="([^"]+)"/) || wb.match(/<sheet\b[^>]*?\bid="([^"]+)"/);
      if (firstSheet) {
        const relRe = new RegExp(`<Relationship\\b[^>]*\\bId="${firstSheet[1]}"[^>]*>`);
        const rel = rels.match(relRe);
        const target = rel && rel[0].match(/\bTarget="([^"]+)"/);
        if (target) {
          const t = target[1];
          sheetPath = t.startsWith("/") ? t.slice(1) : `xl/${t.replace(/^\.\//, "")}`;
        }
      }
    }

    const sheetXml = await read(sheetPath);
    if (!sheetXml) throw new Error("Could not find the first worksheet in the .xlsx file.");

    const shared = [];
    const ssXml = await read("xl/sharedStrings.xml");
    if (ssXml) {
      const siRe = /<si\b[^>]*>([\s\S]*?)<\/si>|<si\b[^>]*\/>/g;
      let m;
      while ((m = siRe.exec(ssXml))) shared.push(textOfRich(m[1] || ""));
    }

    const rows = [];
    const rowRe = /<row\b([^>]*)>([\s\S]*?)<\/row>|<row\b([^>]*)\/>/g;
    let rm;
    let implicitRow = 0;
    while ((rm = rowRe.exec(sheetXml))) {
      const attrs = rm[1] || rm[3] || "";
      const rAttr = attrs.match(/\br="(\d+)"/);
      const rowIdx = rAttr ? parseInt(rAttr[1], 10) - 1 : implicitRow;
      implicitRow = rowIdx + 1;
      const cells = [];
      const cellRe = /<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g;
      let cm;
      let implicitCol = 0;
      while ((cm = cellRe.exec(rm[2] || ""))) {
        const cAttrs = cm[1];
        const body = cm[2] || "";
        const ref = cAttrs.match(/\br="([A-Z]+\d+)"/i);
        const ci = ref ? colIndex(ref[1]) : implicitCol;
        implicitCol = ci + 1;
        const type = (cAttrs.match(/\bt="([^"]+)"/) || [])[1] || "n";
        const v = body.match(/<v>([\s\S]*?)<\/v>/);
        let val = "";
        if (type === "s") val = v ? shared[parseInt(v[1], 10)] ?? "" : "";
        else if (type === "inlineStr") val = textOfRich((body.match(/<is>([\s\S]*?)<\/is>/) || ["", ""])[1]);
        else if (type === "b") val = v ? (v[1] === "1" ? "TRUE" : "FALSE") : "";
        else if (type === "n") val = v ? numberToPlain(v[1]) : "";
        else val = v ? decodeXml(v[1]) : "";
        cells[ci] = val;
      }
      rows[rowIdx] = Array.from(cells, (c) => (c == null ? "" : String(c)));
    }
    return Array.from(rows, (r) => r || []);
  }

  function readCsv(text) {
    text = text.replace(/^﻿/, "");
    const firstLine = text.split(/\r?\n/, 1)[0] || "";
    const delim = (firstLine.match(/;/g) || []).length > (firstLine.match(/,/g) || []).length ? ";" : ",";
    const rows = [];
    let row = [];
    let field = "";
    let inQuotes = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (inQuotes) {
        if (ch === '"') {
          if (text[i + 1] === '"') { field += '"'; i++; }
          else inQuotes = false;
        } else field += ch;
      } else if (ch === '"') inQuotes = true;
      else if (ch === delim) { row.push(field); field = ""; }
      else if (ch === "\n" || ch === "\r") {
        if (ch === "\r" && text[i + 1] === "\n") i++;
        row.push(field); rows.push(row); row = []; field = "";
      } else field += ch;
    }
    if (field !== "" || row.length) { row.push(field); rows.push(row); }
    return rows;
  }

  async function readSheetFile(file) {
    const name = (file.name || "").toLowerCase();
    if (name.endsWith(".csv") || name.endsWith(".txt")) return readCsv(await file.text());
    if (name.endsWith(".xls")) {
      throw new Error("Old .xls format is not supported. In Excel use File > Save As > .xlsx (or .csv).");
    }
    return readXlsx(await file.arrayBuffer());
  }

  root.SheetReader = { readSheetFile, readXlsx, readCsv };
})(typeof window !== "undefined" ? window : globalThis);
