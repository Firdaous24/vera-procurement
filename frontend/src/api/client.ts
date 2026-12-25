import { serverText } from "../serverTexts";
import { texts } from "../texts";
import type {
  ActionList,
  ApiEnvelope,
  AIGenerationJob,
  AIGenerationStartResponse,
  AISpecificationRun,
  AISpecificationSummary,
  ApprovalGroup,
  ApprovalList,
  AwardDecisionRequest,
  ConnectionState,
  DossierList,
  EVACentralWorkflowState,
  EVAWorkflowEventsResponse,
  GeneratedTenderSaveResponse,
  GmailAwardRecommendation,
  GmailSupplierComparison,
  GmailSupplierEvaluationListResponse,
  GmailSupplierResponseListResponse,
  GmailSupplierResponseTenderAssignmentResponse,
  Home,
  ManagedAction,
  OfferScoring,
  PassageChange,
  QueryValue,
  ProcurementDraft,
  ProcurementSessionResult,
  ApprovedDossier,
  Reminder,
  RequirementRemark,
  TenderActionAcknowledgeRequest,
  TenderActionAuditTimeline,
  TenderActionAssignRequest,
  TenderActionResolutionRequest,
  TenderAuditResponse,
  TenderLifecycleSummary,
  TenderLifecycleTrace,
  TenderRegistryResponse,
  ValidationDecisionRequest,
  ValidationRecord
} from "../types/api";
import { getCsrfHeaders, notifySessionExpired } from "../auth/session";
import type { EVARole, SessionResponse } from "../auth/session";

export type WorkspaceUser = {
  user_id: string;
  email: string;
  display_name: string;
  roles: EVARole[];
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
  last_login_at: string | null;
};

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const baseUrl =
  import.meta.env.VITE_EVA_API_BASE_URL?.replace(/\/$/, "") ?? "";

export function buildQuery(params: Record<string, QueryValue>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(`${baseUrl}${path}`, { credentials: "include", ...init });
  if (response.ok) return response;
  if (response.status === 401 && path !== "/auth/login") notifySessionExpired();
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  // Details that are not a sentence describe the request, not something to tell the user.
  const detail = typeof body?.detail === "string" ? serverText(body.detail) : texts.common.refused(response.status);
  throw new ApiError(detail, response.status);
}

async function get<T>(path: string, params: Record<string, QueryValue> = {}): Promise<T> {
  const response = await send(`${path}${buildQuery(params)}`, { headers: { Accept: "application/json" } });
  return ((await response.json()) as ApiEnvelope<T>).data;
}

/** Read a file that only signed-in people may download. */
async function getFile(path: string, params: Record<string, QueryValue> = {}): Promise<Blob> {
  return (await send(`${path}${buildQuery(params)}`)).blob();
}

type Options = { signal?: AbortSignal };

async function write<T>(method: "POST" | "PATCH", path: string, body: unknown, { signal }: Options = {}): Promise<T> {
  const response = await send(path, {
    method,
    signal,
    headers: { Accept: "application/json", "Content-Type": "application/json", ...getCsrfHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  return ((await response.json()) as ApiEnvelope<T>).data;
}

const post = <T>(path: string, body?: unknown, options?: Options) => write<T>("POST", path, body, options);
const patch = <T>(path: string, body?: unknown, options?: Options) => write<T>("PATCH", path, body, options);

function aiPath(sessionId: string): string {
  return `/procurement/sessions/${encodeURIComponent(sessionId)}/ai`;
}

export const evaApi = {
  login: (email: string, password: string) =>
    post<SessionResponse>("/auth/login", { email, password }),
  getSession: () => get<SessionResponse>("/auth/me"),
  logout: () => post<Record<string, never>>("/auth/logout"),
  changePassword: (current_password: string, new_password: string) =>
    post<SessionResponse>("/auth/password", { current_password, new_password }),
  getUsers: () => get<{ users: WorkspaceUser[] }>("/auth/users"),
  createUser: (input: { email: string; display_name: string; roles: EVARole[] }) =>
    post<{ user: WorkspaceUser; temporary_password: string }>("/auth/users", input),
  updateUser: (userId: string, changes: { roles?: EVARole[]; is_active?: boolean }) =>
    post<{ user: WorkspaceUser }>(`/auth/users/${encodeURIComponent(userId)}`, changes),
  resetUserPassword: (userId: string) =>
    post<{ temporary_password: string }>(
      `/auth/users/${encodeURIComponent(userId)}/reset-password`
    ),
  getHome: () => {
    const midnight = new Date();
    midnight.setHours(0, 0, 0, 0);
    return get<Home>("/home", { day_start: midnight.toISOString() });
  },
  getDossiers: (params: Record<string, QueryValue>) => get<DossierList>("/tenders/overview", params),
  exportDossiers: (params: Record<string, QueryValue>) => getFile("/tenders/export.csv", params),
  getReminders: () => get<{ reminders: Reminder[]; late_count: number }>("/tenders/actions/reminders"),
  getActions: (params: Record<string, QueryValue>) => get<ActionList>("/tenders/actions/overview", params),
  /** The browser goes there by itself: Google needs a real page. */
  gmailConsentAddress: `${baseUrl}/integrations/gmail/oauth/authorize`,
  followGmail: () => post<unknown>("/integrations/gmail/watch"),
  getConnections: () => get<{ connections: ConnectionState[] }>("/integrations/status"),
  createProcurementSession: (body: { idempotency_key?: string } = {}) =>
    post<ProcurementSessionResult>("/procurement/sessions", body),
  getProcurementDrafts: () => get<{ drafts: ProcurementDraft[] }>("/procurement/drafts"),
  getProcurementSession: (sessionId: string) =>
    get<ProcurementSessionResult["session"]>(`/procurement/sessions/${encodeURIComponent(sessionId)}`),
  getApprovedDossiers: (sessionId: string, search?: string) =>
    get<{ dossiers: ApprovedDossier[] }>(`/procurement/sessions/${encodeURIComponent(sessionId)}/approved-dossiers`, { search }),
  getRequirementRemarks: (sessionId: string) =>
    get<{ remarks: RequirementRemark[] }>(`/procurement/sessions/${encodeURIComponent(sessionId)}/remarks`),
  updateProcurementAnswers: (
    sessionId: string,
    body: {
      expected_revision: number;
      answers: Array<{
        question_id: string;
        answer: string;
        skipped: boolean;
        data?: Record<string, unknown>;
      }>;
      idempotency_key?: string;
    }
  ) =>
    patch<ProcurementSessionResult>(
      `/procurement/sessions/${encodeURIComponent(sessionId)}/answers/batch`,
      body
    ),
  startAIGeneration: (sessionId: string) =>
    post<AIGenerationStartResponse>(`${aiPath(sessionId)}/generations`),
  getLatestAIGenerationJob: (sessionId: string) =>
    get<{ job: AIGenerationJob | null }>(`${aiPath(sessionId)}/generations`),
  getAIGenerationJob: (sessionId: string, jobId: string) =>
    get<AIGenerationJob>(`${aiPath(sessionId)}/generations/${encodeURIComponent(jobId)}`),
  cancelAIGenerationJob: (sessionId: string, jobId: string) =>
    post<AIGenerationJob>(`${aiPath(sessionId)}/generations/${encodeURIComponent(jobId)}/cancel`),
  retryAIGenerationJob: (sessionId: string, jobId: string) =>
    post<AIGenerationStartResponse>(
      `${aiPath(sessionId)}/generations/${encodeURIComponent(jobId)}/retry`
    ),
  getSpecificationVersions: (sessionId: string) =>
    get<{ specifications: AISpecificationSummary[] }>(`${aiPath(sessionId)}/specifications`, {
      include_text: false
    }),
  getSpecification: (sessionId: string, generationId: string) =>
    get<AISpecificationRun>(
      `${aiPath(sessionId)}/specifications/${encodeURIComponent(generationId)}`
    ),
  reviseSpecification: (sessionId: string, generationId: string, changes: PassageChange[]) =>
    post<AISpecificationRun>(
      `${aiPath(sessionId)}/specifications/${encodeURIComponent(generationId)}/revisions`,
      { changes }
    ),
  /** Freeze this version and ask for its approval. */
  submitSpecification: (sessionId: string, generationId: string) =>
    post<AISpecificationRun>(
      `${aiPath(sessionId)}/specifications/${encodeURIComponent(generationId)}/submit`,
      {}
    ),
  /** The server reads the text of this version from its database. */
  saveGeneratedTender: (body: { session_id: string; generation_id: string }) =>
    post<GeneratedTenderSaveResponse>("/tenders/generated-specification", body),
  getTenders: (params: Record<string, QueryValue>) =>
    get<TenderRegistryResponse>("/tenders", params),
  getTenderLifecycle: (tenderReference: string) =>
    get<TenderLifecycleSummary>(`/tenders/${encodeURIComponent(tenderReference)}/lifecycle`),
  getTenderTrace: (tenderReference: string) =>
    get<TenderLifecycleTrace>(`/tenders/${encodeURIComponent(tenderReference)}/trace`),
  getTenderSupplierResponses: (tenderReference: string, params: Record<string, QueryValue>) =>
    get<GmailSupplierResponseListResponse>(
      `/tenders/${encodeURIComponent(tenderReference)}/gmail/supplier-responses`,
      params
    ),
  getTenderSupplierEvaluations: (tenderReference: string, params: Record<string, QueryValue>) =>
    get<GmailSupplierEvaluationListResponse>(
      `/tenders/${encodeURIComponent(tenderReference)}/gmail/supplier-evaluations`,
      params
    ),
  getTenderLatestComparison: (tenderReference: string) =>
    get<GmailSupplierComparison>(`/tenders/${encodeURIComponent(tenderReference)}/gmail/latest-comparison`),
  getTenderRecommendation: (tenderReference: string) =>
    get<GmailAwardRecommendation>(`/tenders/${encodeURIComponent(tenderReference)}/gmail/recommendation`),
  getOfferScoring: (tenderReference: string) =>
    get<OfferScoring>(`/tenders/${encodeURIComponent(tenderReference)}/offer-scoring`),
  enterOfferScore: (
    tenderReference: string,
    body: { response_id: string; key: string; value: number | boolean | null; comment: string }
  ) => post<OfferScoring>(`/tenders/${encodeURIComponent(tenderReference)}/offer-scoring/entries`, body),
  requestSupplierDecision: (tenderReference: string) =>
    post<{ validation_id: string }>(`/tenders/${encodeURIComponent(tenderReference)}/offer-scoring/request-decision`),
  assignGmailSupplierResponseToTender: (
    responseId: string,
    body: { tender_reference: string; assigned_by: string; reason?: string }
  ) =>
    post<GmailSupplierResponseTenderAssignmentResponse>(
      `/integrations/gmail/supplier-responses/${encodeURIComponent(responseId)}/assign-tender`,
      body
    ),
  getValidationRecord: (validationId: string) =>
    get<ValidationRecord>(`/validation/${encodeURIComponent(validationId)}`),
  updateValidationDecision: (validationId: string, request: ValidationDecisionRequest) =>
    post<ValidationRecord>(`/validation/${encodeURIComponent(validationId)}/decision`, request),
  getApprovals: (params: { group: ApprovalGroup; limit: number; offset: number }) =>
    get<ApprovalList>("/validations", params),
  recordAward: (request: AwardDecisionRequest) => post<unknown>("/supplier/award-decision", request),
  getWorkflow: (workflowId: string) =>
    get<EVACentralWorkflowState>(`/eva/workflows/${encodeURIComponent(workflowId)}`),
  getWorkflowEvents: (workflowId: string) =>
    get<EVAWorkflowEventsResponse>(`/eva/workflows/${encodeURIComponent(workflowId)}/events`),
  resumeWorkflow: (workflowId: string, body: Record<string, unknown>) =>
    post<EVACentralWorkflowState>(`/eva/workflows/${encodeURIComponent(workflowId)}/resume`, body),
  getActionAudit: (actionId: string) =>
    get<TenderActionAuditTimeline>(
      `/tenders/actions/managed/${encodeURIComponent(actionId)}/audit`
    ),
  getTenderAudit: (tenderReference: string) =>
    get<TenderAuditResponse>(`/tenders/${encodeURIComponent(tenderReference)}/audit`),
  assignManagedAction: (actionId: string, request: TenderActionAssignRequest) =>
    post<ManagedAction>(
      `/tenders/actions/managed/${encodeURIComponent(actionId)}/assign`,
      request
    ),
  acknowledgeManagedAction: (
    actionId: string,
    request: TenderActionAcknowledgeRequest
  ) =>
    post<ManagedAction>(
      `/tenders/actions/managed/${encodeURIComponent(actionId)}/acknowledge`,
      request
    ),
  startManagedAction: (actionId: string) =>
    post<ManagedAction>(`/tenders/actions/managed/${encodeURIComponent(actionId)}/start`),
  resolveManagedAction: (
    actionId: string,
    request: TenderActionResolutionRequest
  ) =>
    post<ManagedAction>(
      `/tenders/actions/managed/${encodeURIComponent(actionId)}/resolve`,
      request
    ),
  dismissManagedAction: (
    actionId: string,
    request: TenderActionResolutionRequest
  ) =>
    post<ManagedAction>(
      `/tenders/actions/managed/${encodeURIComponent(actionId)}/dismiss`,
      request
    )
};
