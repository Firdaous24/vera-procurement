import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, evaApi } from "../../api/client";
import type {
  AIGenerationJob,
  AIGenerationStartResponse,
  AISpecificationRun,
  AISpecificationSummary,
  PassageChange,
  ValidationRecord
} from "../../types/api";

const POLL_INTERVAL_MS = 2000;

type State = {
  job: AIGenerationJob | null;
  /** Readable versions, newest first. */
  versions: AISpecificationSummary[];
  run: AISpecificationRun | null;
  /** The request about `run`, with its decision once taken. */
  validation: ValidationRecord | null;
  busy: boolean;
  /** The writing goes on, but its progress cannot be read for now. */
  connectionLost: boolean;
  error: string;
};

const empty: State = { job: null, versions: [], run: null, validation: null, busy: false, connectionLost: false, error: "" };

export function isActive(job: AIGenerationJob | null): boolean {
  return job !== null && ["queued", "running", "reviewing", "rewriting"].includes(job.status);
}

async function readVersion(sessionId: string, generationId: string) {
  const run = await evaApi.getSpecification(sessionId, generationId);
  return { run, validation: run.validation_id ? await evaApi.getValidationRecord(run.validation_id) : null };
}

/** Follow the writing of a specification and its versions, all kept by the server. */
export function useSpecification(sessionId: string | null) {
  const [state, setState] = useState<State>(empty);
  // Changes with the interview: replies about a previous one are ignored.
  const current = useRef(0);
  // An older reply must not replace a newer one.
  const loads = useRef(0);
  const latestSessionId = useRef(sessionId);
  useEffect(() => {
    latestSessionId.current = sessionId;
  }, [sessionId]);

  const load = useCallback(async (id: string, token: number) => {
    const request = ++loads.current;
    const [{ job }, { specifications }] = await Promise.all([
      evaApi.getLatestAIGenerationJob(id),
      evaApi.getSpecificationVersions(id)
    ]);
    const versions = specifications.filter((item) => !["in_progress", "failed"].includes(item.status));
    const shown = versions[0] ? await readVersion(id, versions[0].generation_id) : null;
    if (token === current.current && request === loads.current) setState({ ...empty, job, versions, ...shown });
  }, []);

  /** Run one action at a time and show its failure. True when it succeeded. */
  const perform = useCallback(
    async (action: (id: string, token: number) => Promise<void>): Promise<boolean> => {
      const id = latestSessionId.current;
      if (!id) return false;
      const token = current.current;
      setState((value) => ({ ...value, busy: true, error: "" }));
      try {
        await action(id, token);
        return true;
      } catch (error) {
        if (token === current.current) setState((value) => ({ ...value, error: describe(error) }));
        return false;
      } finally {
        if (token === current.current) setState((value) => ({ ...value, busy: false }));
      }
    },
    []
  );

  const reload = useCallback(() => perform(load), [perform, load]);

  useEffect(() => {
    current.current += 1;
    setState(empty);
    void reload();
    return () => {
      current.current += 1;
    };
  }, [sessionId, reload]);

  const active = isActive(state.job);
  const jobId = state.job?.job_id;
  useEffect(() => {
    if (!active || !jobId || !sessionId) return;
    const token = current.current;
    let timer: number;
    const poll = async () => {
      try {
        const job = await evaApi.getAIGenerationJob(sessionId, jobId);
        if (token !== current.current) return;
        if (isActive(job)) setState((value) => ({ ...value, job, connectionLost: false }));
        else {
          await load(sessionId, token);
          return;
        }
      } catch {
        if (token !== current.current) return;
        setState((value) => ({ ...value, connectionLost: true }));
      }
      timer = window.setTimeout(() => void poll(), POLL_INTERVAL_MS);
    };
    timer = window.setTimeout(() => void poll(), POLL_INTERVAL_MS);
    return () => window.clearTimeout(timer);
  }, [active, jobId, sessionId, load]);

  const follow = async (id: string, token: number, reply: AIGenerationStartResponse) => {
    if ("generation_allowed" in reply) {
      throw new Error(reply.blocking_reasons.map((item) => item.message).join(" "));
    }
    await load(id, token);
  };

  return {
    ...state,
    active,
    reload,
    start: () => perform(async (id, token) => follow(id, token, await evaApi.startAIGeneration(id))),
    retry: () =>
      perform(async (id, token) => {
        if (jobId) await follow(id, token, await evaApi.retryAIGenerationJob(id, jobId));
      }),
    cancel: () =>
      perform(async (id, token) => {
        if (jobId) await evaApi.cancelAIGenerationJob(id, jobId);
        await load(id, token);
      }),
    select: (generationId: string) =>
      perform(async (id, token) => {
        const shown = await readVersion(id, generationId);
        if (token === current.current) setState((value) => ({ ...value, ...shown }));
      }),
    submit: (generationId: string) =>
      perform(async (id, token) => {
        await evaApi.submitSpecification(id, generationId);
        await load(id, token);
      }),
    revise: (generationId: string, changes: PassageChange[]) =>
      perform(async (id, token) => {
        try {
          await evaApi.reviseSpecification(id, generationId, changes);
        } catch (error) {
          if (error instanceof ApiError && error.status === 409) {
            throw new Error(
              "Your change is not saved: this document was changed in another tab or browser. " +
                "Copy your text if needed, then load the latest version."
            );
          }
          throw error;
        }
        await load(id, token);
      })
  };
}

export type SpecificationState = ReturnType<typeof useSpecification>;

function describe(error: unknown): string {
  if (error instanceof ApiError || !(error instanceof TypeError)) {
    return error instanceof Error ? error.message : "The request failed.";
  }
  return "The server cannot be reached. Try again.";
}
