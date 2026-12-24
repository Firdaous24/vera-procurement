/** One answer as the server keeps it: a sentence, and the values it was written from. */
export type Answer = { value: string; skipped: boolean; data?: Record<string, unknown> | null };
export type Answers = Record<string, Answer>;

/** What the browser keeps of the interview, so that a closed tab loses nothing. */
export type StoredInterview = {
  answeredQuestions: Answers;
  /** What was being typed, and not confirmed yet. */
  typing?: { question: string; fields: unknown } | null;
};

const STORAGE_KEY = "eva.procurementAssistant.state.v1";
export const PROCUREMENT_SYNC_KEY = "eva.procurementAssistant.sync.v1";
export const PROCUREMENT_STORAGE_KEYS = [STORAGE_KEY, PROCUREMENT_SYNC_KEY];

export function saveProcurementState(state: StoredInterview): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Storage is best-effort; the in-memory interview remains usable.
  }
}

export function loadProcurementState(): StoredInterview | null {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null") as StoredInterview | null;
    return parsed?.answeredQuestions ? parsed : null;
  } catch {
    return null;
  }
}

export function clearProcurementState(): void {
  try {
    PROCUREMENT_STORAGE_KEYS.forEach((key) => localStorage.removeItem(key));
  } catch {
    // Ignore unavailable storage.
  }
}
