import type { AISpecificationRun } from "../../../types/api";
import type { DocumentBlock, SpecificationDocument } from "./documentTypes";
import { exportFilename, saveBlob } from "./exportUtils";
import { buildSpecificationDocument } from "./specificationDocument";

type PdfColor = [number, number, number];
type JsPdf = import("jspdf").jsPDF;
type TextOptions = { size?: number; bold?: boolean; color?: PdfColor; indent?: number; after?: number };

const COLORS = {
  blue: [16, 37, 63] as PdfColor,
  green: [23, 107, 92] as PdfColor,
  text: [23, 32, 51] as PdfColor,
  muted: [82, 98, 118] as PdfColor,
  warning: [138, 90, 0] as PdfColor,
  line: [220, 229, 239] as PdfColor,
  fill: [247, 249, 252] as PdfColor,
  white: [255, 255, 255] as PdfColor
};
const MARGIN = 46;
const TOP = 76;
const BOTTOM = 64;
const LINE = 15;

export async function downloadSpecificationPdf(run: AISpecificationRun) {
  saveBlob(await renderSpecificationPdf(run), exportFilename(run, "pdf"));
}

export async function renderSpecificationPdf(run: AISpecificationRun): Promise<Blob> {
  const model = toPdfCharacters(buildSpecificationDocument(run));
  const { jsPDF } = await import("jspdf");
  const pdf = new jsPDF({ unit: "pt", format: "a4", putOnlyUsedFonts: true });
  new PdfWriter(pdf).write(model);
  return pdf.output("blob");
}

class PdfWriter {
  private y = TOP;
  private readonly width: number;
  private readonly bottom: number;

  constructor(private readonly pdf: JsPdf) {
    this.width = pdf.internal.pageSize.getWidth();
    this.bottom = pdf.internal.pageSize.getHeight() - BOTTOM;
  }

  write(model: SpecificationDocument) {
    this.cover(model);
    this.newPage();
    for (const section of model.sections) {
      this.heading(section.title);
      for (const passage of section.passages) {
        if (passage.note) {
          this.ensureSpace(LINE * 3);
          this.text(passage.note, { bold: true, size: 9, color: COLORS.warning, after: 2 });
        }
        passage.blocks.forEach((block) => this.block(block));
      }
      this.y += 10;
    }
    this.headersAndFooters(model);
  }

  private cover(model: SpecificationDocument) {
    const { pdf } = this;
    pdf.setFont("helvetica", "bold");
    pdf.setFontSize(22);
    const title = pdf.splitTextToSize(model.title, this.width - MARGIN * 2) as string[];
    const height = 110 + title.length * 27;
    pdf.setFillColor(...COLORS.blue);
    pdf.rect(0, 0, this.width, height, "F");
    pdf.setFillColor(...COLORS.green);
    pdf.rect(0, height, this.width, 5, "F");
    pdf.setTextColor(...COLORS.white);
    title.forEach((line, index) => pdf.text(line, MARGIN, 100 + index * 27));
    pdf.setFontSize(12);
    pdf.text("CAHIER DES CHARGES", MARGIN, 54);
    this.y = height + 45;
    this.table(null, model.details.map((row) => [row.label, row.value]));
  }

  private block(block: DocumentBlock) {
    if (block.kind === "paragraph") this.text(block.text);
    else if (block.kind === "table") this.table(block.columns, block.rows);
    else {
      block.items.forEach((item) => {
        this.ensureSpace(LINE);
        this.pdf.setFont("helvetica", "normal");
        this.pdf.setFontSize(10.2);
        this.pdf.setTextColor(...COLORS.text);
        this.pdf.text("•", MARGIN + 6, this.y);
        this.text(item, { indent: 18, after: 2 });
      });
      this.y += 6;
    }
  }

  private text(value: string, options: TextOptions = {}) {
    const { pdf } = this;
    const indent = options.indent ?? 0;
    const style = () => {
      pdf.setFont("helvetica", options.bold ? "bold" : "normal");
      pdf.setFontSize(options.size ?? 10.2);
      pdf.setTextColor(...(options.color ?? COLORS.text));
    };
    style();
    for (const line of pdf.splitTextToSize(value, this.width - MARGIN * 2 - indent) as string[]) {
      this.ensureSpace(LINE);
      pdf.text(line, MARGIN + indent, this.y);
      this.y += LINE;
    }
    this.y += options.after ?? 7;
  }

  private heading(value: string) {
    const { pdf } = this;
    this.ensureSpace(90);
    pdf.setFillColor(...COLORS.blue);
    pdf.rect(MARGIN, this.y - 17, this.width - MARGIN * 2, 30, "F");
    pdf.setTextColor(...COLORS.white);
    pdf.setFont("helvetica", "bold");
    pdf.setFontSize(12.2);
    pdf.text(value, MARGIN + 12, this.y + 2);
    this.y += 32;
  }

  private table(columns: string[] | null, rows: string[][]) {
    const count = columns?.length ?? rows[0].length;
    const width = (this.width - MARGIN * 2) / count;
    const header = () => {
      if (columns) this.row(columns, width, true);
    };
    this.ensureSpace(60);
    header();
    rows.forEach((row) => this.row(row, width, false, header));
    this.y += 22;
  }

  /** Draw a row, continued on the next page when it does not fit. */
  private row(cells: string[], width: number, isHeader: boolean, repeatHeader = () => {}) {
    const { pdf } = this;
    const font = (index: number) => {
      pdf.setFont("helvetica", isHeader || index === 0 ? "bold" : "normal");
      pdf.setFontSize(isHeader ? 8.8 : 8.5);
    };
    let remaining = cells.map((cell, index) => {
      font(index);
      return pdf.splitTextToSize(cell || " ", width - 14) as string[];
    });
    while (remaining.some((lines) => lines.length)) {
      const needed = Math.max(...remaining.map((lines) => lines.length));
      let available = Math.floor((this.bottom - this.y - 12) / LINE);
      // Start a new page rather than leave one or two lines of a row alone.
      if (available < Math.min(needed, 3)) {
        this.newPage();
        repeatHeader();
        available = Math.floor((this.bottom - this.y - 12) / LINE);
      }
      const taken = Math.max(1, Math.min(needed, available));
      const height = Math.max(26, taken * LINE + 12);
      remaining.forEach((lines, index) => {
        const x = MARGIN + index * width;
        pdf.setDrawColor(...COLORS.line);
        pdf.setFillColor(...(isHeader ? COLORS.blue : index === 0 ? COLORS.fill : COLORS.white));
        pdf.rect(x, this.y, width, height, "FD");
        font(index);
        pdf.setTextColor(...(isHeader ? COLORS.white : COLORS.text));
        lines.slice(0, taken).forEach((line, row) => pdf.text(line, x + 7, this.y + 17 + row * LINE));
      });
      this.y += height;
      remaining = remaining.map((lines) => lines.slice(taken));
    }
  }

  private ensureSpace(height: number) {
    if (this.y + height > this.bottom) this.newPage();
  }

  private newPage() {
    this.pdf.addPage();
    this.y = TOP;
  }

  private headersAndFooters(model: SpecificationDocument) {
    const { pdf, width } = this;
    const pages = pdf.getNumberOfPages();
    const height = pdf.internal.pageSize.getHeight();
    pdf.setFont("helvetica", "normal");
    pdf.setFontSize(8);
    for (let page = 1; page <= pages; page += 1) {
      pdf.setPage(page);
      pdf.setTextColor(...COLORS.muted);
      pdf.setDrawColor(...COLORS.line);
      if (page > 1) {
        pdf.line(MARGIN, 42, width - MARGIN, 42);
        pdf.text(model.reference, width - MARGIN, 30, { align: "right" });
      }
      pdf.line(MARGIN, height - 42, width - MARGIN, height - 42);
      pdf.text(`Page ${page} / ${pages}`, width - MARGIN, height - 24, { align: "right" });
    }
  }
}

// The built-in PDF fonts only hold Windows-1252 characters.
const WINDOWS_1252 = "€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ";
const EQUIVALENTS: Record<string, string> = {
  "\u202f": "\u00a0",
  "\u2009": "\u00a0",
  "\u2007": "\u00a0",
  "\u2010": "-",
  "\u2011": "-",
  "\u2212": "-",
  "≥": ">=",
  "≤": "<=",
  "→": "->"
};

/** Fit the text to the PDF fonts. Refuse the file rather than lose a character. */
function toPdfCharacters(model: SpecificationDocument): SpecificationDocument {
  const missing = new Set<string>();
  const convert = (value: string) =>
    Array.from(value)
      .map((character) => {
        const converted = EQUIVALENTS[character] ?? character;
        if (converted.length === 1 && converted > "\u00ff" && !WINDOWS_1252.includes(converted)) {
          missing.add(converted);
        } else if (character.length > 1) missing.add(character);
        return converted;
      })
      .join("");
  const result = JSON.parse(
    JSON.stringify(model, (_key, value: unknown) => (typeof value === "string" ? convert(value) : value))
  ) as SpecificationDocument;
  if (missing.size) {
    throw new Error(
      `The PDF format cannot show these characters: ${[...missing].join(" ")}. Download the Word file, or correct the text.`
    );
  }
  return result;
}
