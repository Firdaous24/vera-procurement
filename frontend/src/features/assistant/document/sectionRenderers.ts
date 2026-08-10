export type SectionRendererName =
  | "narrative"
  | "list"
  | "requirements"
  | "technical"
  | "security"
  | "governance"
  | "planning"
  | "evaluation"
  | "risk"
  | "commercial"
  | "approval"
  | "appendix";

export const SECTION_RENDERER_LABELS: Record<SectionRendererName, string> = {
  narrative: "Narrative paragraphs",
  list: "Structured lists",
  requirements: "Requirement checklist",
  technical: "Technical specification table",
  security: "Security and compliance narrative",
  governance: "Governance / RACI table",
  planning: "Planning and process diagram",
  evaluation: "Weighted evaluation matrix",
  risk: "Risk matrix",
  commercial: "Commercial and pricing table",
  approval: "Signature block",
  appendix: "Appendix table"
};
