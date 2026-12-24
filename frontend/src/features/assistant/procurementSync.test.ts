import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { ProcurementSession, ProcurementSessionResult } from "../../types/api";
import type { DiscoveryAnswers } from "./interviewDiscovery";
import { clearProcurementState } from "./procurementState";
import { ProcurementSync, UnsentAnswersError, hasUnsavedAnswers, type SyncApi } from "./procurementSync";

const a = (value: string) => ({ value, skipped: false });

/** Small server with the same revision and repeated-request rules as the real one. */
class FakeServer implements SyncApi {
  sessions = new Map<string, ProcurementSession>();
  replies = new Map<string, ProcurementSessionResult>();
  offline = false;
  /** Store the change, but lose the reply. */
  loseNextReply = false;
  active = 0;
  mostActive = 0;

  createProcurementSession: SyncApi["createProcurementSession"] = (body) =>
    this.handle(body?.idempotency_key, () => {
      const number = this.sessions.size + 1;
      return this.store({
        session_id: `S${number}`,
        tender_reference: `AO-2026-00${number}`,
        revision_number: 1,
        answered_questions: {}
      } as unknown as ProcurementSession);
    });

  updateProcurementAnswers: SyncApi["updateProcurementAnswers"] = (id, body) =>
    this.handle(body.idempotency_key, () => {
      const session = this.find(id);
      if (session.revision_number !== body.expected_revision) throw new ApiError("stale", 409);
      return this.change(
        id,
        Object.fromEntries(body.answers.map((item) => [item.question_id, { value: item.answer, skipped: item.skipped }]))
      );
    });

  getProcurementSession: SyncApi["getProcurementSession"] = async (id) => {
    await Promise.resolve();
    if (this.offline) throw new TypeError("Failed to fetch");
    return this.find(id);
  };

  change(id: string, answers: DiscoveryAnswers): ProcurementSession {
    const session = this.find(id);
    return this.store({
      ...session,
      revision_number: session.revision_number + 1,
      answered_questions: { ...session.answered_questions, ...answers }
    });
  }

  private find(id: string): ProcurementSession {
    const session = this.sessions.get(id);
    if (!session) throw new ApiError("missing", 404);
    return session;
  }

  private store(session: ProcurementSession): ProcurementSession {
    this.sessions.set(session.session_id, session);
    return session;
  }

  private async handle(key = "", action: () => ProcurementSession): Promise<ProcurementSessionResult> {
    this.active += 1;
    this.mostActive = Math.max(this.mostActive, this.active);
    try {
      await new Promise((resolve) => setTimeout(resolve, 1));
      if (this.offline) throw new TypeError("Failed to fetch");
      const reply = this.replies.get(key) ?? ({ session: action() } as ProcurementSessionResult);
      this.replies.set(key, reply);
      if (this.loseNextReply) {
        this.loseNextReply = false;
        throw new TypeError("Failed to fetch");
      }
      return reply;
    } finally {
      this.active -= 1;
    }
  }
}

describe("ProcurementSync", () => {
  let server: FakeServer;

  beforeEach(() => {
    clearProcurementState();
    server = new FakeServer();
  });

  function openPage(known: DiscoveryAnswers = {}) {
    const loaded = vi.fn();
    const sync = new ProcurementSync(() => known, loaded, server);
    const phase = () => sync.getSnapshot().phase;
    return { sync, loaded, phase, reaches: (expected: string) => vi.waitFor(() => expect(phase()).toBe(expected)) };
  }

  it("sends quick answers one request at a time, to a single interview", async () => {
    const { sync, reaches } = openPage();
    sync.save({ one: a("1") });
    sync.save({ two: a("2") });
    sync.save({ one: a("1 edited") });
    await reaches("saved");

    expect(server.mostActive).toBe(1);
    expect(server.sessions.size).toBe(1);
    expect(server.sessions.get("S1")?.answered_questions).toEqual({ one: a("1 edited"), two: a("2") });
    expect(hasUnsavedAnswers()).toBe(false);
  });

  it("keeps an answer edited while its first version is being sent", async () => {
    const { sync, reaches } = openPage();
    sync.save({ one: a("1") });
    await vi.waitFor(() => expect(server.sessions.size).toBe(1));
    sync.save({ one: a("1 edited") });
    await reaches("saved");

    expect(server.sessions.get("S1")?.answered_questions.one).toEqual(a("1 edited"));
  });

  it("does not create another interview after a failed first save", async () => {
    const { sync, reaches } = openPage();
    server.loseNextReply = true;
    sync.save({ one: a("1") });
    await reaches("error");
    expect(hasUnsavedAnswers()).toBe(true);
    await sync.retry();
    await reaches("saved");

    expect(server.sessions.size).toBe(1);
  });

  it("sees no conflict when only the reply of a save was lost", async () => {
    const { sync, reaches } = openPage();
    sync.save({ one: a("1") });
    await reaches("saved");
    server.loseNextReply = true;
    sync.save({ two: a("2") });
    await reaches("error");
    sync.save({ three: a("3") });
    await reaches("saved");

    expect(server.sessions.get("S1")?.answered_questions).toEqual({ one: a("1"), two: a("2"), three: a("3") });
  });

  it("sends the waiting answers after a reload", async () => {
    server.offline = true;
    const before = openPage();
    before.sync.save({ one: a("1") });
    await before.reaches("error");
    before.sync.dispose();
    server.offline = false;
    const after = openPage({ one: a("1") });
    await after.sync.start();

    expect(after.phase()).toBe("saved");
    expect(server.sessions.get("S1")?.answered_questions).toEqual({ one: a("1") });
  });

  it("loads the answers saved elsewhere when the page opens again", async () => {
    const before = openPage();
    before.sync.save({ one: a("1") });
    await before.reaches("saved");
    server.change("S1", { two: a("from elsewhere") });
    const after = openPage({ one: a("1") });
    await after.sync.start();

    expect(after.loaded).toHaveBeenCalledWith({ one: a("1"), two: a("from elsewhere") });
  });

  it("overwrites nothing when the interview was changed in another tab", async () => {
    const { sync, reaches, loaded } = openPage();
    sync.save({ one: a("1") });
    await reaches("saved");
    server.change("S1", { one: a("other tab") });
    sync.save({ one: a("mine") });
    await reaches("conflict");
    expect(server.sessions.get("S1")?.answered_questions.one).toEqual(a("other tab"));
    expect(sync.getSnapshot().pending).toEqual({ one: a("mine") });
    expect(await sync.settled()).toBe(false);

    sync.keepLocalAnswers();
    await reaches("saved");
    expect(server.sessions.get("S1")?.answered_questions.one).toEqual(a("mine"));

    server.change("S1", { one: a("other tab again") });
    sync.save({ one: a("mine again") });
    await reaches("conflict");
    sync.loadServerVersion();
    expect(loaded).toHaveBeenLastCalledWith({ one: a("other tab again") });
    expect(hasUnsavedAnswers()).toBe(false);
  });

  it("waits for agreement before sending an old browser draft", async () => {
    const known = { one: a("1"), two: a("2") };
    const { sync, phase, reaches } = openPage(known);
    await sync.start();
    expect(phase()).toBe("local");
    sync.save({ two: a("2") });
    expect(server.sessions.size).toBe(0);
    sync.sendLocalDraft();
    await reaches("saved");

    expect(server.sessions.get("S1")?.answered_questions).toEqual(known);
  });

  it("saves the whole interview again when the server no longer has it", async () => {
    const known: DiscoveryAnswers = { one: a("1") };
    const { sync, reaches } = openPage(known);
    sync.save({ one: a("1") });
    await reaches("saved");
    server.sessions.clear();
    known.two = a("2");
    sync.save({ two: a("2") });
    await reaches("saved");

    expect(server.sessions.get("S1")?.answered_questions).toEqual(known);
  });

  it("ignores a late reply after the interview was reset", async () => {
    const { sync, phase } = openPage();
    sync.save({ one: a("1") });
    sync.reset();
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(phase()).toBe("idle");
    expect(sync.reference).toBe("");
  });

  it("sends unsaved answers before it opens another interview", async () => {
    const { sync, loaded, reaches } = openPage();
    const { session: other } = await server.createProcurementSession({ idempotency_key: "other" });
    server.change(other.session_id, { one: a("other") });
    sync.save({ one: a("mine") });
    await sync.open(other.session_id);
    await reaches("saved");

    expect(server.sessions.get("S2")?.answered_questions).toEqual({ one: a("mine") });
    expect(loaded).toHaveBeenLastCalledWith({ one: a("other") });
  });

  it("keeps the current interview when its answers cannot be sent", async () => {
    const { sync, reaches } = openPage();
    const { session: other } = await server.createProcurementSession({ idempotency_key: "other" });
    server.offline = true;
    sync.save({ one: a("mine") });
    await reaches("error");
    await expect(sync.open(other.session_id)).rejects.toBeInstanceOf(UnsentAnswersError);
    expect(sync.getSnapshot().pending).toEqual({ one: a("mine") });
    expect(hasUnsavedAnswers()).toBe(true);
  });

  it("never replaces a draft that only exists in this browser", async () => {
    const { sync, loaded, phase } = openPage({ one: a("draft") });
    await expect(sync.open("S1")).rejects.toBeInstanceOf(UnsentAnswersError);
    expect(phase()).toBe("local");
    expect(loaded).not.toHaveBeenCalled();
  });
});
