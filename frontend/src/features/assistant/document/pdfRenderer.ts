import {
  buildInternalTraceabilityRecord,
  buildProfessionalProcurementDocument
} from "./contentMapper";
import { exportFilename, saveBlob } from "./exportUtils";
import type {
  BuildDocumentInput,
  DocumentBlock,
  ProfessionalProcurementDocument,
  ProfessionalSection
} from "./documentTypes";

type PdfColor = [number, number, number];
type JsPdf = import("jspdf").jsPDF;

const COLORS = {
  blue: [16, 37, 63] as PdfColor,
  green: [23, 107, 92] as PdfColor,
  text: [23, 32, 51] as PdfColor,
  muted: [82, 98, 118] as PdfColor,
  line: [220, 229, 239] as PdfColor,
  fill: [247, 249, 252] as PdfColor
};

export async function downloadProfessionalPdf(input: BuildDocumentInput) {
  const blob = await renderProfessionalPdfBlob(input);
  saveBlob(blob, exportFilename(input.tenderReference, "pdf"));
}

export async function renderProfessionalPdfBlob(input: BuildDocumentInput): Promise<Blob> {
  const { jsPDF } = await import("jspdf");
  const model = buildProfessionalProcurementDocument(input);
  buildInternalTraceabilityRecord(input);
  const pdf = new jsPDF({ unit: "pt", format: "a4", putOnlyUsedFonts: true });
  renderPdfDocument(pdf, model);
  return pdf.output("blob");
}

function renderPdfDocument(pdf: JsPdf, model: ProfessionalProcurementDocument) {
  const layout = {
    margin: 46,
    lineHeight: 15,
    pageWidth: pdf.internal.pageSize.getWidth(),
    pageHeight: pdf.internal.pageSize.getHeight(),
    y: 46
  };

  const ensureSpace = (height: number) => {
    if (layout.y + height > layout.pageHeight - 62) {
      pdf.addPage();
      layout.y = 76;
    }
  };

  const text = (
    value: string,
    options: { size?: number; bold?: boolean; color?: PdfColor; indent?: number; after?: number } = {}
  ) => {
    const size = options.size ?? 10.2;
    const after = options.after ?? 7;
    pdf.setFont("helvetica", options.bold ? "bold" : "normal");
    pdf.setFontSize(size);
    pdf.setTextColor(...(options.color ?? COLORS.text));
    const x = layout.margin + (options.indent ?? 0);
    const lines = pdf.splitTextToSize(value || " ", layout.pageWidth - layout.margin * 2 - (options.indent ?? 0)) as string[];
    for (const line of lines) {
      ensureSpace(layout.lineHeight);
      pdf.text(line, x, layout.y);
      layout.y += layout.lineHeight;
    }
    layout.y += after;
  };

  const heading = (value: string) => {
    ensureSpace(38);
    pdf.setFillColor(...COLORS.blue);
    pdf.rect(layout.margin, layout.y - 17, layout.pageWidth - layout.margin * 2, 30, "F");
    pdf.setTextColor(255, 255, 255);
    pdf.setFont("helvetica", "bold");
    pdf.setFontSize(12.2);
    pdf.text(value, layout.margin + 12, layout.y + 2);
    layout.y += 32;
  };

  const caption = (value: string) => {
    text(value, { bold: true, color: COLORS.green, after: 4 });
  };

  renderCover(pdf, model, layout, text);
  pdf.addPage();
  layout.y = 76;
  heading("Table des matières");
  model.sections.forEach((section) => text(`${section.number}. ${section.title}`, { bold: true, after: 2 }));
  pdf.addPage();
  layout.y = 76;

  model.sections.forEach((section) => {
    if (section.pageBreakBefore && layout.y > 90) {
      pdf.addPage();
      layout.y = 76;
    }
    renderSection(section, { pdf, layout, text, heading, caption, ensureSpace });
  });

  addHeadersAndFooters(pdf, model);
}

function renderCover(
  pdf: JsPdf,
  model: ProfessionalProcurementDocument,
  layout: { margin: number; pageWidth: number; pageHeight: number; y: number; lineHeight: number },
  text: (value: string, options?: { size?: number; bold?: boolean; color?: PdfColor; indent?: number; after?: number }) => void
) {
  pdf.setFillColor(...COLORS.blue);
  pdf.rect(0, 0, layout.pageWidth, 188, "F");
  pdf.setFillColor(...COLORS.green);
  pdf.rect(0, 188, layout.pageWidth, 5, "F");
  pdf.setTextColor(255, 255, 255);
  pdf.setFont("helvetica", "bold");
  pdf.setFontSize(15);
  pdf.text("EVA PROCUREMENT", layout.margin, 54);
  pdf.setFontSize(27);
  pdf.text(model.title, layout.margin, 112, { maxWidth: layout.pageWidth - layout.margin * 2 });
  pdf.setFont("helvetica", "normal");
  pdf.setFontSize(11.5);
  pdf.text(model.subtitle, layout.margin, 152, { maxWidth: layout.pageWidth - layout.margin * 2 });

  layout.y = 235;
  renderTable(pdf, layout, ["Élément", "Valeur"], model.controlRows.map((row) => [row.label, row.value]), true);
  layout.y += 18;
  text(
    "Ce document constitue un projet de cahier des charges destiné à la revue humaine avant diffusion aux soumissionnaires.",
    { bold: true, color: COLORS.green }
  );
}

function renderSection(
  section: ProfessionalSection,
  helpers: {
    pdf: JsPdf;
    layout: { margin: number; lineHeight: number; pageWidth: number; pageHeight: number; y: number };
    text: (value: string, options?: { size?: number; bold?: boolean; color?: PdfColor; indent?: number; after?: number }) => void;
    heading: (value: string) => void;
    caption: (value: string) => void;
    ensureSpace: (height: number) => void;
  }
) {
  helpers.heading(`${section.number}. ${section.title}`);
  section.blocks.forEach((block) => renderBlock(block, helpers));
}

function renderBlock(
  block: DocumentBlock,
  helpers: {
    pdf: JsPdf;
    layout: { margin: number; lineHeight: number; pageWidth: number; pageHeight: number; y: number };
    text: (value: string, options?: { size?: number; bold?: boolean; color?: PdfColor; indent?: number; after?: number }) => void;
    caption: (value: string) => void;
    ensureSpace: (height: number) => void;
  }
) {
  switch (block.kind) {
    case "paragraph":
      helpers.text(block.text);
      break;
    case "bullets":
      block.items.forEach((item) => helpers.text(`• ${item}`, { indent: 14, after: 2 }));
      helpers.layout.y += 6;
      break;
    case "numbered":
      block.items.forEach((item, index) => helpers.text(`${index + 1}. ${item}`, { indent: 10, after: 2 }));
      helpers.layout.y += 6;
      break;
    case "checklist":
      block.items.forEach((item) => helpers.text(`□ ${item}`, { indent: 10, after: 2 }));
      helpers.layout.y += 6;
      break;
    case "table":
      if (block.caption) helpers.caption(block.caption);
      renderTable(helpers.pdf, helpers.layout, block.columns, block.rows, true);
      break;
    case "riskMatrix":
      helpers.caption("Matrice des risques");
      renderTable(
        helpers.pdf,
        helpers.layout,
        ["Risque", "Probabilité", "Impact", "Mitigation", "Responsable"],
        block.rows.map((row) => [row.risk, row.probability, row.impact, row.mitigation, row.owner]),
        true
      );
      break;
    case "evaluationMatrix":
      helpers.caption("Grille d'évaluation pondérée");
      renderTable(
        helpers.pdf,
        helpers.layout,
        ["Critère", "Pondération", "Preuve attendue"],
        block.rows.map((row) => [row.criterion, row.weight, row.expectedEvidence]),
        true
      );
      break;
    case "milestones":
      helpers.caption("Planning prévisionnel");
      renderTable(
        helpers.pdf,
        helpers.layout,
        ["Phase", "Échéance", "Obligations du titulaire", "Preuve d'acceptation"],
        block.rows.map((row) => [row.phase, row.expectedTiming, row.supplierObligations, row.acceptanceEvidence]),
        true
      );
      break;
    case "raci":
      helpers.caption("Matrice de responsabilités");
      renderTable(
        helpers.pdf,
        helpers.layout,
        ["Activité", "Responsable", "Consulté", "Informé"],
        block.rows.map((row) => [row.activity, row.accountable, row.consulted, row.informed]),
        true
      );
      break;
    case "signature":
      renderTable(
        helpers.pdf,
        helpers.layout,
        ["Rôle", "Nom", "Décision", "Date"],
        block.rows.map((row) => [row.role, row.name, row.decision, row.date]),
        true
      );
      break;
    case "diagram":
      helpers.caption(block.title);
      renderDiagram(helpers.pdf, helpers.layout, block.steps);
      break;
  }
}

function renderTable(
  pdf: JsPdf,
  layout: { margin: number; lineHeight: number; pageWidth: number; pageHeight: number; y: number },
  columns: string[],
  rows: string[][],
  repeatHeader: boolean
) {
  const tableWidth = layout.pageWidth - layout.margin * 2;
  const columnWidth = tableWidth / columns.length;
  const drawHeader = () => {
    drawRow(pdf, layout, columns, columnWidth, true);
  };
  drawHeader();
  rows.forEach((row) => {
    const height = rowHeight(pdf, row, columnWidth, layout.lineHeight);
    if (layout.y + height > layout.pageHeight - 64) {
      pdf.addPage();
      layout.y = 76;
      if (repeatHeader) drawHeader();
    }
    drawRow(pdf, layout, row, columnWidth, false);
  });
  layout.y += 12;
}

function drawRow(
  pdf: JsPdf,
  layout: { margin: number; lineHeight: number; y: number },
  row: string[],
  columnWidth: number,
  header: boolean
) {
  const lines = row.map((cell) => pdf.splitTextToSize(cell || " ", columnWidth - 14) as string[]);
  const height = Math.max(26, Math.max(...lines.map((item) => item.length)) * layout.lineHeight + 12);
  row.forEach((_, index) => {
    const x = layout.margin + index * columnWidth;
    pdf.setDrawColor(...COLORS.line);
    pdf.setFillColor(...(header ? COLORS.blue : index === 0 ? COLORS.fill : ([255, 255, 255] as PdfColor)));
    pdf.rect(x, layout.y, columnWidth, height, "FD");
    pdf.setFont("helvetica", header || index === 0 ? "bold" : "normal");
    pdf.setFontSize(header ? 8.8 : 8.5);
    pdf.setTextColor(...(header ? ([255, 255, 255] as PdfColor) : COLORS.text));
    lines[index].forEach((line, lineIndex) => {
      pdf.text(line, x + 7, layout.y + 15 + lineIndex * layout.lineHeight);
    });
  });
  layout.y += height;
}

function rowHeight(pdf: JsPdf, row: string[], columnWidth: number, lineHeight: number): number {
  const lineCount = Math.max(
    ...row.map((cell) => (pdf.splitTextToSize(cell || " ", columnWidth - 14) as string[]).length)
  );
  return Math.max(26, lineCount * lineHeight + 12);
}

function renderDiagram(
  pdf: JsPdf,
  layout: { margin: number; pageWidth: number; pageHeight: number; y: number },
  steps: string[]
) {
  const boxWidth = (layout.pageWidth - layout.margin * 2 - 20) / 3;
  steps.forEach((step, index) => {
    if (layout.y + 46 > layout.pageHeight - 64) {
      pdf.addPage();
      layout.y = 76;
    }
    const col = index % 3;
    const x = layout.margin + col * (boxWidth + 10);
    if (col === 0 && index > 0) layout.y += 56;
    pdf.setDrawColor(...COLORS.line);
    pdf.setFillColor(...COLORS.fill);
    pdf.roundedRect(x, layout.y, boxWidth, 42, 4, 4, "FD");
    pdf.setFont("helvetica", "bold");
    pdf.setFontSize(8.8);
    pdf.setTextColor(...COLORS.green);
    pdf.text(`${index + 1}. ${step}`, x + 8, layout.y + 24, { maxWidth: boxWidth - 16 });
  });
  layout.y += 68;
}

function addHeadersAndFooters(pdf: JsPdf, model: ProfessionalProcurementDocument) {
  const pageCount = pdf.getNumberOfPages();
  const width = pdf.internal.pageSize.getWidth();
  const height = pdf.internal.pageSize.getHeight();
  for (let page = 1; page <= pageCount; page += 1) {
    pdf.setPage(page);
    if (page > 1) {
      pdf.setDrawColor(...COLORS.line);
      pdf.line(46, 42, width - 46, 42);
      pdf.setFont("helvetica", "bold");
      pdf.setFontSize(8.5);
      pdf.setTextColor(...COLORS.green);
      pdf.text("EVA PROCUREMENT", 46, 30);
      pdf.setFont("helvetica", "normal");
      pdf.setTextColor(...COLORS.muted);
      pdf.text(model.tenderReference, width - 46, 30, { align: "right" });
    }
    pdf.setDrawColor(...COLORS.line);
    pdf.line(46, height - 42, width - 46, height - 42);
    pdf.setFont("helvetica", "normal");
    pdf.setFontSize(8);
    pdf.setTextColor(...COLORS.muted);
    pdf.text(model.classification, 46, height - 24);
    pdf.text(`Page ${page} / ${pageCount}`, width - 46, height - 24, { align: "right" });
  }
}
