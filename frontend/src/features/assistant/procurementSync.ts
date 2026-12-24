import { ApiError, evaApi } from "../../api/client";
import { texts } from "../../texts";
import type { ProcurementSession } from "../../types/api";
import { PROCUREMENT_SYNC_KEY, loadProcurementState, type Answer, type Answers } from "./procurementState";

/**
 * Saves interview answers on the server, one request at a time and in order.
 *
 * Every unsaved answer is also kept in the browser until the server confirms
 * it, so an outage or a reload never loses one.
 */

export type SyncPhase =
  | "idle"
  | "saving"
  | "saved"
  /** The last attempt failed; the answers are waiting in this browser. */
  | "error"
  /** The interview was changed elsewhere; the user must choose. */
  | "conflict"
  /** An older draft was never sent; the user must agree before it is. */
  | "local";

export type SyncSnapshot = {
  phase: SyncPhase;
  session: ProcurementSession | null;
  pending: Answers;
  message: string;
};

type SessionPointer = { id: string; revision: number; reference: string };

type Batch = { key: string; expectedRevision: number; answers: Answers };

type StoredSync = {
  createKey: string;
  session: SessionPointer | null;
  pending: Answers;
  /** Request whose outcome is unknown. It is repeated unchanged, with the same key. */
  batch: Batch | null;
};

export type SyncApi = Pick<
  typeof evaApi,
  "createProcurementSession" | "updateProcurementAnswers" | "getProcurementSession"
>;

/** Another interview has answers that only exist in this browser. */
export class UnsentAnswersError extends Error {}

export class ProcurementSync {
  private store: StoredSync = loadStoredSync() ?? emptyStore();
  private snapshot: SyncSnapshot;
  private conflictingSession: ProcurementSession | null = null;
  private listeners = new Set<() => void>();
  private running: Promise<void> | null = null;
  /** Changes when the interview is replaced: late responses are then ignored. */
  private epoch = 0;

  constructor(
    private readonly knownAnswers: () => Answers,
    private readonly onAnswersLoaded: (answers: Answers) => void,
    private readonly api: SyncApi = evaApi
  ) {
    this.snapshot = { phase: "idle", session: null, pending: this.store.pending, message: "" };
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getSnapshot = (): SyncSnapshot => this.snapshot;

  /** Reference assigned by the server, known even before the session is loaded again. */
  get reference(): string {
    return this.store.session?.reference ?? "";
  }

  /** Bring the interview up to date with the server when the page opens. */
  async start(): Promise<void> {
    this.replaceEpoch();
    const epoch = this.epoch;
    if (!this.store.session && !hasAnswers(this.store.pending)) {
      if (hasAnswers(this.knownAnswers())) this.publish("local");
      return;
    }
    if (hasAnswers(this.store.pending)) {
      await this.flush();
      if (epoch !== this.epoch || this.snapshot.phase !== "saved") return;
    }
    await this.reload();
  }

  /** Stop listening to requests in progress. Unsaved answers stay in the browser. */
  dispose(): void {
    this.replaceEpoch();
  }

  /** Record answers in the browser, then send them. */
  save(answers: Answers): void {
    this.store.pending = { ...this.store.pending, ...answers };
    this.persist();
    if (this.snapshot.phase === "conflict" || this.snapshot.phase === "local") {
      this.publish(this.snapshot.phase);
      return;
    }
    void this.flush();
  }

  /** Send a draft that only existed in this browser, after the user agreed. */
  sendLocalDraft(): void {
    this.publish("idle");
    this.save(this.knownAnswers());
  }

  async retry(): Promise<void> {
    if (hasAnswers(this.store.pending)) await this.flush();
    else await this.reload();
  }

  /** Wait for the answers to be sent. True when nothing is left unsaved. */
  async settled(): Promise<boolean> {
    if (this.snapshot.phase === "conflict" || this.snapshot.phase === "local") return false;
    if (hasAnswers(this.store.pending)) await this.flush();
    if (this.store.session && !this.snapshot.session) await this.reload();
    return !hasAnswers(this.store.pending) && Boolean(this.snapshot.session) === Boolean(this.store.session);
  }

  /**
   * Show another interview. Answers the server does not have are sent first;
   * if that fails, the current interview stays open and nothing is dropped.
   */
  async open(sessionId: string): Promise<void> {
    if (this.store.session?.id === sessionId) return this.start();
    if (hasAnswers(this.store.pending)) {
      await this.start();
      if (hasAnswers(this.store.pending)) throw new UnsentAnswersError();
    } else if (!this.store.session && hasAnswers(this.knownAnswers())) {
      this.publish("local");
      throw new UnsentAnswersError();
    }
    this.replaceEpoch();
    const epoch = this.epoch;
    const session = await this.api.getProcurementSession(sessionId);
    if (epoch !== this.epoch) return;
    this.store = emptyStore();
    this.adopt(session);
  }

  /** Conflict: keep the server version and drop the unsaved answers. */
  loadServerVersion(): void {
    if (!this.conflictingSession) return;
    this.store.pending = {};
    this.adopt(this.conflictingSession);
  }

  /** Conflict: put the unsaved answers on top of the server version. */
  keepLocalAnswers(): void {
    if (!this.conflictingSession) return;
    this.adopt(this.conflictingSession);
    void this.flush();
  }

  /** Forget the interview in this browser. The server keeps what was saved. */
  reset(): void {
    this.replaceEpoch();
    this.store = emptyStore();
    this.conflictingSession = null;
    this.persist();
    this.snapshot = { phase: "idle", session: null, pending: {}, message: "" };
    this.notify();
  }

  private flush(): Promise<void> {
    if (!this.running) {
      const epoch = this.epoch;
      const run = this.send(epoch)
        .catch((error: unknown) => {
          if (epoch === this.epoch) this.publish("error", describe(error));
        })
        .finally(() => {
          if (this.running === run) this.running = null;
        });
      this.running = run;
    }
    return this.running;
  }

  private async send(epoch: number): Promise<void> {
    let recreated = false;
    this.publish("saving");
    while (hasAnswers(this.store.pending) || this.store.batch) {
      if (!this.store.session) {
        const created = await this.createSession();
        if (epoch !== this.epoch) return;
        this.remember(created);
      }
      const pointer = this.store.session as SessionPointer;
      const batch: Batch = this.store.batch ?? {
        key: crypto.randomUUID(),
        expectedRevision: pointer.revision,
        answers: this.store.pending
      };
      this.store.batch = batch;
      this.persist();
      try {
        const { session } = await this.api.updateProcurementAnswers(pointer.id, {
          expected_revision: batch.expectedRevision,
          answers: Object.entries(batch.answers).map(([question_id, answer]) => ({
            question_id,
            answer: answer.value,
            skipped: answer.skipped,
            data: answer.data ?? undefined
          })),
          idempotency_key: batch.key
        });
        if (epoch !== this.epoch) return;
        this.store.batch = null;
        this.store.pending = withoutSaved(this.store.pending, batch.answers);
        this.remember(session);
      } catch (error) {
        if (epoch !== this.epoch) return;
        const status = error instanceof ApiError ? error.status : 0;
        // Without a clear refusal the answers may have been stored: repeat the same request.
        if (status >= 400 && status < 500 && status !== 401) {
          this.store.batch = null;
          this.persist();
        }
        if (status === 409) {
          const latest = await this.api.getProcurementSession(pointer.id);
          if (epoch !== this.epoch) return;
          this.store.pending = withoutSaved(this.store.pending, latest.answered_questions);
          if (hasAnswers(this.store.pending)) {
            this.conflictingSession = latest;
            this.persist();
            this.publish("conflict");
            return;
          }
          this.adopt(latest);
          return;
        }
        if (status === 404 && !recreated) {
          // The server no longer has this interview: save it again in full.
          recreated = true;
          this.store = { ...emptyStore(), pending: { ...this.knownAnswers(), ...this.store.pending } };
          this.persist();
          continue;
        }
        throw error;
      }
    }
    this.publish("saved");
  }

  private async createSession(): Promise<ProcurementSession> {
    try {
      return (await this.api.createProcurementSession({ idempotency_key: this.store.createKey })).session;
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) {
        this.store.createKey = crypto.randomUUID();
        this.persist();
      }
      throw error;
    }
  }

  private async reload(): Promise<void> {
    const pointer = this.store.session;
    if (!pointer) return;
    const epoch = this.epoch;
    this.publish("saving");
    try {
      const session = await this.api.getProcurementSession(pointer.id);
      // An answer given meanwhile is being sent, and reports its own result.
      if (epoch !== this.epoch || this.running || hasAnswers(this.store.pending)) return;
      this.adopt(session);
    } catch (error) {
      if (epoch !== this.epoch || this.running || hasAnswers(this.store.pending)) return;
      if (error instanceof ApiError && error.status === 404) {
        this.store = emptyStore();
        this.persist();
        this.publish(hasAnswers(this.knownAnswers()) ? "local" : "idle");
        return;
      }
      this.publish("error", describe(error));
    }
  }

  private adopt(session: ProcurementSession): void {
    this.conflictingSession = null;
    this.store.batch = null;
    this.remember(session);
    this.publish("saved");
    this.onAnswersLoaded({ ...toAnswers(session), ...this.store.pending });
  }

  private remember(session: ProcurementSession): void {
    this.store.session = {
      id: session.session_id,
      revision: session.revision_number,
      reference: session.tender_reference
    };
    this.snapshot = { ...this.snapshot, session };
    this.persist();
  }

  private replaceEpoch(): void {
    this.epoch += 1;
    this.running = null;
  }

  private publish(phase: SyncPhase, message = ""): void {
    this.snapshot = { ...this.snapshot, phase, message, pending: this.store.pending };
    this.notify();
  }

  private notify(): void {
    this.listeners.forEach((listener) => listener());
  }

  private persist(): void {
    try {
      localStorage.setItem(PROCUREMENT_SYNC_KEY, JSON.stringify(this.store));
    } catch {
      // Storage can be full or unavailable: the answers stay in memory.
    }
  }
}

/** Tell whether this browser holds answers the server does not have. */
export function hasUnsavedAnswers(): boolean {
  const stored = loadStoredSync();
  if (stored && hasAnswers(stored.pending)) return true;
  return !stored?.session && hasAnswers(loadProcurementState()?.answeredQuestions ?? {});
}

function emptyStore(): StoredSync {
  return { createKey: crypto.randomUUID(), session: null, pending: {}, batch: null };
}

function loadStoredSync(): StoredSync | null {
  try {
    const parsed = JSON.parse(localStorage.getItem(PROCUREMENT_SYNC_KEY) ?? "null") as StoredSync | null;
    return parsed?.createKey && parsed.pending ? parsed : null;
  } catch {
    return null;
  }
}

function hasAnswers(answers: Answers): boolean {
  return Object.keys(answers).length > 0;
}

function toAnswers(session: ProcurementSession): Answers {
  return Object.fromEntries(
    Object.entries(session.answered_questions).map(([id, answer]) => [
      id,
      { value: answer.value, skipped: answer.skipped, ...(answer.data ? { data: answer.data } : {}) }
    ])
  );
}

export function sameAnswers(left: Answers, right: Answers): boolean {
  const ids = Object.keys(left);
  return ids.length === Object.keys(right).length && ids.every((id) => sameAnswer(left[id], right[id]));
}

function sameAnswer(left: Answer, right: Answer | undefined): boolean {
  return Boolean(
    right &&
      left.value.trim() === right.value.trim() &&
      left.skipped === right.skipped &&
      sameData(left.data, right.data)
  );
}

/** Remove the answers the server already holds with the same content. */
function withoutSaved(pending: Answers, saved: Answers): Answers {
  return Object.fromEntries(
    Object.entries(pending).filter(([id, answer]) => !sameAnswer(answer, saved[id]))
  );
}

/** The server may return the same values with their names in another order. */
function sameData(left: unknown, right: unknown): boolean {
  const ordered = (_: string, value: unknown) =>
    value && typeof value === "object" && !Array.isArray(value)
      ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)))
      : value;
  return JSON.stringify(left ?? null, ordered) === JSON.stringify(right ?? null, ordered);
}

function describe(error: unknown): string {
  if (error instanceof ApiError && error.status < 500) return texts.save.refused(error.status);
  return texts.common.offline;
}
