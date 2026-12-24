import type { AISpecificationRun } from "../../../types/api";

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function exportFilename(run: AISpecificationRun, extension: "docx" | "pdf"): string {
  const reference = run.tender_reference
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return `cahier-des-charges-${reference || "draft"}-v${run.version_number}.${extension}`;
}
