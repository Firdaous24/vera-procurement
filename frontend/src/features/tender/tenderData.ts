import { ApiError, evaApi } from "../../api/client";
import type {
  AISpecificationRun,
  Dossier,
  EVAWorkflowEvent,
  GmailAwardRecommendation,
  GmailSupplierComparison,
  GmailSupplierResponseEvaluation,
  GmailSupplierResponseExtraction,
  OfferScoring,
  TenderActionAuditEvent,
  TenderLifecycleSummary,
  TenderLifecycleTrace,
  TenderPipelineEvent,
  ValidationRecord
} from "../../types/api";

export type TenderData = {
  dossier: Dossier | null;
  lifecycle: TenderLifecycleSummary;
  trace: TenderLifecycleTrace;
  document: TenderDocument;
  responses: GmailSupplierResponseExtraction[];
  evaluations: GmailSupplierResponseEvaluation[];
  comparison: GmailSupplierComparison | null;
  recommendation: GmailAwardRecommendation | null;
  /** The points of the document applied to the offers. */
  scoring: OfferScoring | null;
  /** The decision on the supplier, if it was asked for. */
  validation: ValidationRecord | null;
  audit: TenderActionAuditEvent[];
  workflowEvents: EVAWorkflowEvent[];
  references: string[];
};

/** The text of the tender: the approved version, or a copy from before versions were linked. */
export type TenderDocument =
  | { kind: "version"; run: AISpecificationRun }
  | { kind: "copy"; copy: Record<string, unknown> }
  | { kind: "unreadable" }
  | { kind: "none" };

/** The dossier exists as an interview, but is not saved as a tender yet. */
export class NotSavedYet extends Error {
  constructor(readonly dossier: Dossier) {
    super("Not saved as a tender.");
  }
}

export async function loadTender(reference: string): Promise<TenderData> {
  const search = evaApi.getDossiers({ search: reference, limit: 100, offset: 0 });
  // The error of the first request is the one to report.
  search.catch(() => undefined);
  const lifecycle = await optional(() => evaApi.getTenderLifecycle(reference));
  const dossier = (await search).dossiers.find((item) => item.tender_reference === reference) ?? null;
  if (!lifecycle) {
    if (dossier?.session_id && !dossier.saved_as_tender) throw new NotSavedYet(dossier);
    throw new ApiError("", 404);
  }
  const page = { limit: 100, offset: 0 };
  const [trace, responses, evaluations, comparison, recommendation, scoring, audit, tenders] = await Promise.all([
    evaApi.getTenderTrace(reference),
    evaApi.getTenderSupplierResponses(reference, page),
    evaApi.getTenderSupplierEvaluations(reference, page),
    optional(() => evaApi.getTenderLatestComparison(reference)),
    optional(() => evaApi.getTenderRecommendation(reference)),
    optional(() => evaApi.getOfferScoring(reference)),
    optional(() => evaApi.getTenderAudit(reference)),
    evaApi.getTenders({ limit: 200, offset: 0 })
  ]);
  const workflowId = findWorkflowId(trace);
  const validationId = lifecycle.validation_id;
  const [document, workflow, events, record] = await Promise.all([
    loadDocument(trace),
    workflowId ? optional(() => evaApi.getWorkflow(workflowId)) : null,
    workflowId ? optional(() => evaApi.getWorkflowEvents(workflowId)) : null,
    !trace.validation_record && validationId ? optional(() => evaApi.getValidationRecord(validationId)) : null
  ]);
  const later = workflow?.human_validation_id;
  const validation = trace.validation_record ?? record ?? (later ? await optional(() => evaApi.getValidationRecord(later)) : null);
  return {
    dossier,
    lifecycle,
    trace,
    document,
    responses: responses.responses,
    evaluations: evaluations.evaluations,
    comparison,
    recommendation,
    scoring,
    validation,
    audit: audit?.timelines.flatMap((timeline) => timeline.events) ?? [],
    workflowEvents: events?.events ?? [],
    references: tenders.tenders.map((tender) => tender.tender_reference)
  };
}

async function optional<T>(load: () => Promise<T>): Promise<T | null> {
  try {
    return await load();
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

async function loadDocument(trace: TenderLifecycleTrace): Promise<TenderDocument> {
  // A tender may be saved several times: its latest version wins.
  const latest = [...trace.pipeline_events].sort((a, b) => moment(b).localeCompare(moment(a)));
  const saved = latest.find((event) => event.event_type === "generated_tender_saved")?.payload;
  const session = text(saved?.session_id);
  const generation = text(saved?.generation_id);
  if (session && generation) {
    try {
      const run = await optional(() => evaApi.getSpecification(session, generation));
      if (run?.specification) return { kind: "version", run };
    } catch {
      // The rest of the dossier stays readable without its text.
      return { kind: "unreadable" };
    }
  }
  const copy =
    trace.pipeline_runs
      .map((run) => object(run.generated_specification_snapshot) ?? object(run.specification_snapshot))
      .find(Boolean) ??
    latest.map((event) => object(event.payload?.specification) ?? object(event.payload?.generated_specification)).find(Boolean);
  return copy ? { kind: "copy", copy } : { kind: "none" };
}

const moment = (event: TenderPipelineEvent) => event.created_at;

function findWorkflowId(trace: TenderLifecycleTrace): string {
  for (const { payload } of trace.pipeline_events) {
    const id = text(object(payload?.metadata)?.workflow_id ?? payload?.workflow_id);
    if (id) return id;
  }
  return text(trace.validation_record?.request.metadata?.workflow_id);
}

export type Offer = {
  id: string;
  name: string | null;
  price: number | null;
  currency: string | null;
  days: number | null;
  months: number | null;
  unmet: number | null;
};

/** The offers side by side, the cheapest first. Ranks and scores are left out. */
export function comparedOffers({ comparison, trace }: Pick<TenderData, "comparison" | "trace">): Offer[] {
  if (comparison) {
    return comparison.ranked_suppliers
      .map((item) => ({
        id: item.evaluation_id,
        name: item.supplier_name ?? item.supplier_email,
        price: item.total_price,
        currency: item.currency,
        days: item.delivery_days,
        months: item.warranty_months,
        unmet: item.mandatory_failure_count
      }))
      .sort((a, b) => (a.price ?? Infinity) - (b.price ?? Infinity) || (a.name ?? "").localeCompare(b.name ?? ""));
  }
  // The older pipeline does not keep the figures of the offers.
  const former = trace.ranking_snapshot?.ranking;
  return (Array.isArray(former) ? former : []).map((item, index) => ({
    id: String(index),
    name: text(object(item)?.supplier_name) || text(object(item)?.supplier_email) || null,
    price: null,
    currency: null,
    days: null,
    months: null,
    unmet: null
  }));
}

export type Proposal = { supplier: string | null; reasons: string[]; warnings: string[]; blocked: string[] };

export function proposalOf({ recommendation, trace }: Pick<TenderData, "recommendation" | "trace">): Proposal | null {
  if (recommendation) {
    return {
      supplier: recommendation.recommended_supplier,
      reasons: recommendation.recommendation_reasons,
      warnings: recommendation.recommendation_warnings,
      blocked: recommendation.blocked_reasons
    };
  }
  const former = trace.award_recommendation_snapshot;
  if (!former) return null;
  const supplier = text(former.recommended_supplier_name) || text(former.recommended_supplier) || null;
  const risks = Array.isArray(former.winning_supplier_risks) ? former.winning_supplier_risks.map(text) : [];
  return { supplier, reasons: [], warnings: risks, blocked: [] };
}

export function object(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

export function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}
