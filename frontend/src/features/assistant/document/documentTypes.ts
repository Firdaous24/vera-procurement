import type { EVAAIResponse } from "../../../types/api";

export type ProcurementAnswers = Record<string, string | undefined>;

export type DocumentBlock =
  | { kind: "paragraph"; text: string }
  | { kind: "bullets"; items: string[] }
  | { kind: "numbered"; items: string[] }
  | { kind: "table"; columns: string[]; rows: string[][]; caption?: string }
  | { kind: "checklist"; items: string[] }
  | { kind: "riskMatrix"; rows: RiskMatrixRow[] }
  | { kind: "evaluationMatrix"; rows: EvaluationMatrixRow[] }
  | { kind: "milestones"; rows: MilestoneRow[] }
  | { kind: "raci"; rows: RaciRow[] }
  | { kind: "signature"; rows: SignatureRow[] }
  | { kind: "diagram"; title: string; steps: string[] };

export type ProfessionalSection = {
  id: string;
  number: string;
  title: string;
  type:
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
  blocks: DocumentBlock[];
  pageBreakBefore?: boolean;
};

export type DocumentControlRow = {
  label: string;
  value: string;
};

export type RiskMatrixRow = {
  risk: string;
  probability: string;
  impact: string;
  mitigation: string;
  owner: string;
};

export type EvaluationMatrixRow = {
  criterion: string;
  weight: string;
  expectedEvidence: string;
};

export type MilestoneRow = {
  phase: string;
  expectedTiming: string;
  supplierObligations: string;
  acceptanceEvidence: string;
};

export type RaciRow = {
  activity: string;
  accountable: string;
  consulted: string;
  informed: string;
};

export type SignatureRow = {
  role: string;
  name: string;
  decision: string;
  date: string;
};

export type ProfessionalProcurementDocument = {
  title: string;
  subtitle: string;
  tenderReference: string;
  generationDate: string;
  version: string;
  language: "fr";
  classification: string;
  controlRows: DocumentControlRow[];
  sections: ProfessionalSection[];
};

export type InternalTraceabilityRecord = {
  requestId: string;
  sourceIds: string[];
  confidenceScore: number;
  provider: string | null;
  model: string | null;
  retrievalMethod: string;
  promptType: string;
  generationTimestamp: string;
  validationStatus: "draft_for_human_review";
};

export type BuildDocumentInput = {
  response: EVAAIResponse;
  answers: ProcurementAnswers;
  followUp: string;
  tenderReference: string;
};
