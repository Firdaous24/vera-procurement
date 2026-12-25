import type { AISpecificationParagraph, AISpecificationRun } from "../../../types/api";
import type { DocumentBlock, SpecificationDocument } from "./documentTypes";

const statusLabels: Record<string, string> = {
  generated: "Projet, non approuvé",
  review_required: "Projet à revoir, non approuvé",
  submitted: "Soumis, en attente de décision",
  changes_requested: "Modifications demandées, non approuvé",
  rejected: "Refusé",
  superseded: "Version remplacée, non approuvée",
  approved: "Approuvé"
};

/**
 * Describe a stored version. The screen, the Word file and the PDF file all use
 * this result, so they always hold the same text. Nothing is added to it.
 */
export function buildSpecificationDocument(run: AISpecificationRun): SpecificationDocument {
  const specification = run.specification;
  if (!specification) throw new Error("This version has no text.");
  return {
    title: specification.title || "Cahier des charges",
    reference: run.tender_reference,
    details: [
      { label: "Référence", value: run.tender_reference },
      { label: "Version", value: String(run.version_number) },
      { label: "Date", value: formatDate(specification.generated_at) },
      { label: "Statut", value: statusLabels[run.status] ?? run.status },
      ...(run.status === "approved" ? [{ label: "Approbateur", value: approver(run) }] : [])
    ],
    sections: specification.sections
      .filter((section) => section.paragraphs.length)
      .map((section, index) => ({
        id: section.section_id,
        title: `${index + 1}. ${section.title}`,
        passages: section.paragraphs.map((paragraph) => ({
          id: paragraph.paragraph_id,
          note: reviewNote(paragraph),
          blocks: textBlocks(paragraph.text)
        }))
      }))
  };
}

/** Earlier approvals did not record who decided: say so. */
function approver(run: AISpecificationRun): string {
  if (!run.approved_by_name || !run.approved_at) return "Non enregistré";
  return `${run.approved_by_name}, le ${formatDate(run.approved_at)}`;
}

function reviewNote(paragraph: AISpecificationParagraph): string | null {
  if (!paragraph.needs_review) return null;
  if (paragraph.origin === "answers") {
    return "À vérifier : texte repris des réponses de l'acheteur, non rédigé par l'IA.";
  }
  if (paragraph.origin === "missing") return "À compléter : aucune information fournie.";
  if (paragraph.vague_terms?.length) {
    return `À vérifier : formulation imprécise (« ${paragraph.vague_terms.join(" », « ")} »).`;
  }
  return "À vérifier : une information reste à préciser.";
}

/** Split a passage into paragraphs, lists and tables. */
export function textBlocks(text: string): DocumentBlock[] {
  const lines = cleanText(text).split("\n").map((line) => line.trim());
  const blocks: DocumentBlock[] = [];
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    if (!line) continue;
    if (isTableRow(line) && isTableSeparator(lines[index + 1] ?? "")) {
      const columns = tableCells(line);
      const rows: string[][] = [];
      index += 2;
      while (index < lines.length && isTableRow(lines[index])) {
        rows.push(tableCells(lines[index]));
        index += 1;
      }
      index -= 1;
      // A row may be longer than the header: keep its extra cells.
      const width = Math.max(columns.length, ...rows.map((row) => row.length));
      const fill = (row: string[]) => [...row, ...Array<string>(width - row.length).fill("")];
      blocks.push({ kind: "table", columns: fill(columns), rows: rows.map(fill) });
      continue;
    }
    const item = /^[-*•]\s+(.*)$/.exec(line);
    const previous = blocks[blocks.length - 1];
    if (item && previous?.kind === "bullets" && lines[index - 1]) previous.items.push(item[1]);
    else if (item) blocks.push({ kind: "bullets", items: [item[1]] });
    else blocks.push({ kind: "paragraph", text: line.replace(/^#{1,6}\s+/, "") });
  }
  return blocks;
}

function cleanText(text: string): string {
  return (
    text
      .normalize("NFC")
      .replace(/\r\n?/g, "\n")
      .replace(/\t/g, " ")
      .replace(/\*\*(.+?)\*\*/g, "$1")
      // Control characters make a Word file unreadable.
      // eslint-disable-next-line no-control-regex
      .replace(/[\u0000-\u0009\u000b-\u001f\u007f\u200b\ufeff]/g, "")
  );
}

function isTableRow(line: string): boolean {
  return line.startsWith("|") && line.length > 1;
}

function isTableSeparator(line: string): boolean {
  return isTableRow(line) && /^[\s|:-]+$/.test(line) && line.includes("-");
}

function tableCells(line: string): string[] {
  return line
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "long" }).format(new Date(value));
}
