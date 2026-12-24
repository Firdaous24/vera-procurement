import { Bot, CheckCircle2, FileText, Lightbulb, RefreshCw, Send, Sparkles, UserRound } from "lucide-react";
import type { FormEvent } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { ErrorState } from "../../components/ErrorState";
import { texts } from "../../texts";
import type { ProcurementDraft } from "../../types/api";
import {
  adaptiveFollowUps,
  buildOptionalClarifications,
  getQuestion,
  initialQuestionQueue,
  insertFollowUps,
  mandatoryQuestionIds,
  nextUnansweredIndex,
  questionQueueForAnswers,
  stageProgress,
  validateDiscoveryAnswer,
  validateDiscoveryReadiness,
  type DiscoveryAnswers,
  type DiscoveryQuestion,
  type QuestionId
} from "./interviewDiscovery";
import {
  buildConsultantInsights,
  formatConsultantUpdate
} from "./procurementConsultant";
import {
  ProcurementAgentOrchestrator,
  evaluateGenerationGate,
  routeAgents,
  updateSharedState,
  type OrchestrationAction
} from "./agentOrchestrator";
import {
  type AgentExecutionRecord,
  clearProcurementState,
  createInitialProcurementState,
  loadProcurementState,
  saveProcurementState,
  type ProcurementSharedState
} from "./procurementState";
import { hasUnsavedAnswers } from "./procurementSync";
import { ResumeDrafts, SaveStatus } from "./SaveStatus";
import { SpecificationPanel } from "./SpecificationPanel";
import { UnsentAnswersError } from "./procurementSync";
import { useProcurementSync } from "./useProcurementSync";
import { useSpecification } from "./useSpecification";

// Limit enforced by the server for one answer.
const MAX_ANSWER_LENGTH = 20_000;

/** The final note is saved with the answers, so that the server writes from it too. */
const FINAL_NOTE_ID = "final_note";

type ChatMessage = {
  id: string;
  role: "assistant" | "user" | "system";
  text: string;
};

const initialMessages: ChatMessage[] = [
  {
    id: "assistant-welcome",
    role: "assistant",
    text:
      "I will conduct a full procurement discovery interview before drafting the cahier des charges. " +
      "We will cover project overview, current situation, scope, functional and technical requirements, security, operations, commercial terms, execution, evaluation, risks, and final validation. " +
      `${getQuestion(initialQuestionQueue()[0]).question}`
  }
];

export function ProcurementAssistantPage({ openSessionId = null }: { openSessionId?: string | null }) {
  const currentUser = useAuth();
  const restoredState = useMemo(() => loadProcurementState(), []);
  const initialQueue = useMemo(
    () => questionQueueForAnswers(restoredState?.answeredQuestions ?? {}),
    [restoredState]
  );
  const [messages, setMessages] = useState<ChatMessage[]>(() =>
    restoredState?.conversationMessages?.length
      ? restoredState.conversationMessages
      : restoredState
        ? [
            initialMessages[0],
            {
              id: "assistant-restored",
              role: "system",
              text: `Restored procurement memory revision ${restoredState.revisionNumber}. Previously answered questions will not be repeated.`
            }
          ]
      : initialMessages
  );
  const [questionQueue, setQuestionQueue] = useState<QuestionId[]>(initialQueue);
  const [answers, setAnswers] = useState<DiscoveryAnswers>(restoredState?.answeredQuestions ?? {});
  const [currentStepIndex, setCurrentStepIndex] = useState(() =>
    nextUnansweredIndex(initialQueue, restoredState?.answeredQuestions ?? {}, 0)
  );
  const [draftAnswer, setDraftAnswer] = useState("");
  const [followUp, setFollowUp] = useState(() => answers[FINAL_NOTE_ID]?.value ?? "");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState("");
  const [aiInsights, setAiInsights] = useState<ReturnType<typeof buildConsultantInsights> | null>(null);
  const [procurementState, setProcurementState] = useState<ProcurementSharedState>(
    () => restoredState ?? createInitialProcurementState()
  );
  const [drafts, setDrafts] = useState<ProcurementDraft[]>([]);
  const aiRequestId = useRef(0);
  const orchestratorRef = useRef(new ProcurementAgentOrchestrator());
  const answersRef = useRef(answers);
  const { sync, status: syncStatus } = useProcurementSync(() => answersRef.current, showSavedAnswers);
  const tenderReference = sync.reference;
  const specification = useSpecification(syncStatus.session?.session_id ?? null);

  const currentQuestion = questionQueue[currentStepIndex] ? getQuestion(questionQueue[currentStepIndex]) : null;
  const interviewComplete = currentStepIndex >= questionQueue.length;
  const mandatoryComplete = mandatoryQuestionIds.every((questionId) => Boolean(answers[questionId]));
  const optionalQuestions = questionQueue.map(getQuestion).filter((question) => !question.required);
  const optionalRemaining = optionalQuestions.filter((question) => !answers[question.id]);
  const fallbackInsights = useMemo(
    () => buildConsultantInsights(answers, questionQueue, currentQuestion?.id ?? null),
    [answers, questionQueue, currentQuestion?.id]
  );
  const consultantInsights = aiInsights ?? fallbackInsights;
  const generationGate = useMemo(
    () => evaluateGenerationGate(procurementState, answers, questionQueue),
    [procurementState, answers, questionQueue]
  );
  const validationIssues = useMemo(() => validateDiscoveryReadiness(answers, questionQueue), [answers, questionQueue]);
  const completionPercent = consultantInsights.readiness;
  const stageCompletion = useMemo(() => stageProgress(questionQueue, answers), [questionQueue, answers]);
  const [summaryPanelOpen, setSummaryPanelOpen] = useState(false);
  const readyForGeneration = mandatoryComplete && validationIssues.length === 0 && generationGate.allowed;
  const latestAnsweredQuestion = latestAnsweredStep(questionQueue, answers);

  useEffect(() => {
    saveProcurementState({ ...procurementState, questionQueue, tenderReference, conversationMessages: messages });
  }, [procurementState, questionQueue, tenderReference, messages]);

  const loadDrafts = useCallback(async () => {
    try {
      const { drafts: saved } = await evaApi.getProcurementDrafts();
      if (!Object.keys(answersRef.current).length) setDrafts(saved);
    } catch {
      // Resuming is optional: a new interview can always be started.
    }
  }, []);

  useEffect(() => {
    if (openSessionId) {
      sync
        .open(openSessionId)
        .catch((reason: unknown) =>
          setError(
            reason instanceof UnsentAnswersError
              ? texts.assistant.unsentFirst
              : "This interview could not be loaded. Try again."
          )
        );
    } else if (!Object.keys(answersRef.current).length && !sync.reference) void loadDrafts();
  }, [loadDrafts, openSessionId, sync]);

  function updateAnswers(nextAnswers: DiscoveryAnswers) {
    answersRef.current = nextAnswers;
    setAnswers(nextAnswers);
  }

  /** Show the answers held by the server when they differ from the page. */
  function showSavedAnswers(savedAnswers: DiscoveryAnswers) {
    if (sameAnswers(savedAnswers, answersRef.current)) return;
    aiRequestId.current += 1;
    const queue = questionQueueForAnswers(savedAnswers);
    const nextIndex = nextUnansweredIndex(queue, savedAnswers, 0);
    const insights = buildConsultantInsights(savedAnswers, queue, null);
    const previous = createInitialProcurementState();
    const state = updateSharedState({
      previous,
      answers: savedAnswers,
      queue,
      changedQuestionId: null,
      insights,
      agents: routeAgents(null, "review_requested"),
      executionRecord: makeLocalExecutionRecord(previous.sessionId, "restored")
    });
    const gate = evaluateGenerationGate(state, savedAnswers, queue);
    updateAnswers(savedAnswers);
    setQuestionQueue(queue);
    setCurrentStepIndex(nextIndex);
    setProcurementState({ ...state, generationAllowed: gate.allowed, reviewStatus: gate.allowed ? "passed" : "blocked" });
    setFollowUp(savedAnswers[FINAL_NOTE_ID]?.value ?? "");
    setAiInsights(null);
    setFormError("");
    setError(null);
    setMessages([
      { id: "system-restored", role: "system", text: "Interview loaded from the server." },
      ...queue
        .filter((questionId) => savedAnswers[questionId])
        .flatMap((questionId): ChatMessage[] => [
          { id: `assistant-saved-${questionId}`, role: "assistant", text: getQuestion(questionId).question },
          {
            id: `user-saved-${questionId}`,
            role: "user",
            text: savedAnswers[questionId].skipped ? "Skipped" : savedAnswers[questionId].value
          }
        ]),
      assistantMessage(
        nextIndex < queue.length
          ? conversationalQuestion(getQuestion(queue[nextIndex]))
          : "The primary discovery is complete. You can generate the cahier des charges or edit an answer."
      )
    ]);
  }

  async function resumeDraft(sessionId: string) {
    setError(null);
    try {
      await sync.open(sessionId);
      setDrafts([]);
    } catch {
      setError("This interview could not be loaded. Try again.");
    }
  }

  function submitAnswer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!currentQuestion) return;
    const value = draftAnswer.trim();
    const validation =
      value.length > MAX_ANSWER_LENGTH
        ? `Please shorten this answer to ${MAX_ANSWER_LENGTH} characters at most.`
        : validateDiscoveryAnswer(currentQuestion, value);
    if (validation) {
      setFormError(validation);
      appendAssistant(`I need one clarification before moving on: ${validation}`);
      return;
    }
    recordAnswer(currentQuestion, value, false);
  }

  function skipCurrentStep() {
    if (!currentQuestion) return;
    recordAnswer(currentQuestion, "", true);
  }

  function skipRemainingOptional() {
    if (!optionalRemaining.length) return;
    const nextAnswers = { ...answers };
    for (const question of optionalRemaining) {
      nextAnswers[question.id] = { value: "", skipped: true };
    }
    const nextInsights = buildConsultantInsights(nextAnswers, questionQueue, null);
    const nextState = updateSharedState({
      previous: procurementState,
      answers: nextAnswers,
      queue: questionQueue,
      changedQuestionId: null,
      insights: nextInsights,
      agents: routeAgents(null, "review_requested"),
      executionRecord: makeLocalExecutionRecord(procurementState.sessionId, "fallback")
    });
    const nextGate = evaluateGenerationGate(nextState, nextAnswers, questionQueue);
    updateAnswers(nextAnswers);
    sync.save(Object.fromEntries(optionalRemaining.map((question) => [question.id, nextAnswers[question.id]])));
    setCurrentStepIndex(questionQueue.length);
    setProcurementState({ ...nextState, generationAllowed: nextGate.allowed, reviewStatus: nextGate.allowed ? "passed" : "blocked" });
    appendAssistant("No problem. I have skipped the remaining optional clarifications and kept them as open points for review.");
  }

  function editStep(step: DiscoveryQuestion) {
    const index = questionQueue.findIndex((item) => item === step.id);
    setCurrentStepIndex(index);
    setDraftAnswer(answers[step.id]?.value ?? "");
    setFormError("");
    setError(null);
    appendAssistant(`Let's revise ${step.label}. ${step.question}`);
  }

  /** Save the final note, wait for every answer to be stored, then start the writing. */
  async function generateSpecification() {
    setError(null);
    const note = followUp.trim();
    if (note.length > MAX_ANSWER_LENGTH) {
      setError(`Please shorten the final note to ${MAX_ANSWER_LENGTH} characters at most.`);
      return;
    }
    setStarting(true);
    try {
      if (note !== (answers[FINAL_NOTE_ID]?.value ?? "")) {
        const answer = { value: note, skipped: !note };
        updateAnswers({ ...answers, [FINAL_NOTE_ID]: answer });
        sync.save({ [FINAL_NOTE_ID]: answer });
      }
      if (!(await sync.settled())) {
        setError("Some answers are not saved on the server yet. Save them before generating the specification.");
        return;
      }
      await specification.start();
    } finally {
      setStarting(false);
    }
  }

  function resetInterview() {
    if (
      hasUnsavedAnswers() &&
      !window.confirm("Some answers are not saved on the server. Start over and lose them?")
    ) {
      return;
    }
    aiRequestId.current += 1;
    const nextQueue = initialQuestionQueue();
    setMessages(initialMessages);
    setQuestionQueue(nextQueue);
    updateAnswers({});
    setCurrentStepIndex(0);
    setDraftAnswer("");
    setFollowUp("");
    setError(null);
    setFormError("");
    setAiInsights(null);
    clearProcurementState();
    setProcurementState(createInitialProcurementState());
    sync.reset();
    void loadDrafts();
  }

  function useSuggestion(value: string) {
    setDraftAnswer((current) => (current.trim() ? `${current.trim()}\n${value}` : value));
  }

  function recordAnswer(step: DiscoveryQuestion, value: string, skipped: boolean) {
    const orchestrationAction: OrchestrationAction = answers[step.id] ? "answer_edited" : "answer_submitted";
    const nextAnswers = { ...answers, [step.id]: { value, skipped } };
    const mandatoryWasComplete = mandatoryQuestionIds.every((questionId) => Boolean(answers[questionId]));
    const mandatoryNowComplete = mandatoryQuestionIds.every((questionId) => Boolean(nextAnswers[questionId]));
    const newClarifications =
      mandatoryNowComplete && !mandatoryWasComplete
        ? buildOptionalClarifications(nextAnswers, questionQueue)
        : mandatoryNowComplete && !step.required && !skipped
          ? adaptiveFollowUps(step, value)
          : [];
    const nextQueue = mandatoryNowComplete && newClarifications.length
      ? insertFollowUps(questionQueue, step.id, newClarifications)
      : questionQueue;
    const nextInsights = buildConsultantInsights(nextAnswers, nextQueue, step.id);
    const nextQuestionId = nextInsights.nextQuestionId;
    const nextStepIndex = nextQuestionId ? nextQueue.indexOf(nextQuestionId) : nextQueue.length;
    const consultantUpdate = formatConsultantUpdate(nextInsights);
    const fallbackState = updateSharedState({
      previous: procurementState,
      answers: nextAnswers,
      queue: nextQueue,
      changedQuestionId: step.id,
      insights: nextInsights,
      agents: routeAgents(step.id, orchestrationAction),
      executionRecord: makeLocalExecutionRecord(procurementState.sessionId, "fallback")
    });
    const fallbackGate = evaluateGenerationGate(fallbackState, nextAnswers, nextQueue);
    const fallbackStateWithGate: ProcurementSharedState = {
      ...fallbackState,
      generationAllowed: fallbackGate.allowed,
      reviewStatus: fallbackGate.allowed ? "passed" : "blocked"
    };
    updateAnswers(nextAnswers);
    setDrafts([]);
    setQuestionQueue(nextQueue);
    setDraftAnswer("");
    setFormError("");
    setError(null);
    setCurrentStepIndex(nextStepIndex);
    setAiInsights(null);
    setProcurementState(fallbackStateWithGate);
    sync.save({ [step.id]: nextAnswers[step.id] });
    void refreshAIConsultant(nextAnswers, nextQueue, nextQuestionId, step.id, fallbackStateWithGate, orchestrationAction);
    setMessages((items) => [
      ...items,
      {
        id: `user-${step.id}-${Date.now()}`,
        role: "user",
        text: skipped ? "Skipped" : value
      },
      ...(consultantUpdate ? [assistantMessage(`Consultant review: ${consultantUpdate}`)] : []),
      nextStepIndex < nextQueue.length
        ? assistantMessage(`Thanks. ${conversationalQuestion(getQuestion(nextQueue[nextStepIndex]))}`)
        : assistantMessage(
            mandatoryNowComplete
              ? "Thanks, the primary discovery is complete. I can generate the cahier des charges now, or we can handle a few optional clarifications first."
              : "Thanks. You can still edit an answer or add a final note before generation."
          )
    ]);
  }

  function appendAssistant(text: string) {
    setMessages((items) => [...items, assistantMessage(text)]);
  }

  async function refreshAIConsultant(
    nextAnswers: DiscoveryAnswers,
    nextQueue: QuestionId[],
    nextQuestionId: QuestionId | null,
    changedQuestionId: QuestionId | null,
    baseState: ProcurementSharedState,
    action: OrchestrationAction
  ) {
    const requestId = aiRequestId.current + 1;
    aiRequestId.current = requestId;
    try {
      const result = await orchestratorRef.current.run({
        state: baseState,
        answers: nextAnswers,
        queue: nextQueue,
        changedQuestionId,
        action,
        currentQuestionId: nextQuestionId,
        analyzeNeed: evaApi.analyzeNeed
      });
      if (aiRequestId.current !== requestId) return;
      setProcurementState(result.state);
      if (result.llmSource !== "llm") {
        return;
      }
      setAiInsights(result.insights);
      if (result.insights.nextQuestionId && !nextAnswers[result.insights.nextQuestionId]) {
        const aiIndex = nextQueue.indexOf(result.insights.nextQuestionId);
        if (aiIndex >= 0 && aiIndex !== currentStepIndex) {
          setCurrentStepIndex(aiIndex);
          appendAssistant(
            `I suggest we clarify this next because it will improve the specification: ${conversationalQuestion(getQuestion(result.insights.nextQuestionId))}`
          );
        }
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        return;
      }
      return;
    }
  }

  return (
    <>
      <header className="assistant-hero">
        <span>EVA Procurement Assistant</span>
        <h1>Hi {currentUser.display_name}, I'm EVA.</h1>
        <p>Let's work together to prepare a complete procurement specification.</p>
      </header>

      <section className="assistant-workspace" aria-label="Procurement assistant conversation">
        <div className="wizard-main">
          <div className="wizard-card chat-session">
            {drafts.length ? (
              <ResumeDrafts
                drafts={drafts}
                onResume={(sessionId) => void resumeDraft(sessionId)}
                onDismiss={() => setDrafts([])}
              />
            ) : null}

            <div id="assistant-conversation" className="conversation-recap" aria-label="Conversation" tabIndex={-1}>
              {messages.map((message) => (
                <ChatBubble key={message.id} message={message} />
              ))}
              {!interviewComplete && currentQuestion ? (
                <SmartSuggestions question={currentQuestion} onUseSuggestion={useSuggestion} />
              ) : null}
            </div>

            {error ? <ErrorState message={error} /> : null}

            <SaveStatus status={syncStatus} reference={tenderReference} sync={sync} />

            {!interviewComplete && currentQuestion ? (
              <form className="wizard-question" onSubmit={submitAnswer}>
                <div className="assistant-composer">
                  <Sparkles size={18} aria-hidden="true" />
                  <label htmlFor="assistant-answer" className="sr-only">
                    Message EVA
                  </label>
                  <textarea
                    id="assistant-answer"
                    value={draftAnswer}
                    onChange={(event) => setDraftAnswer(event.target.value)}
                    placeholder="Message EVA..."
                    rows={4}
                  />
                  <button type="submit" className="send-button" aria-label="Continue to next question">
                    <Send size={17} aria-hidden="true" />
                  </button>
                </div>
                {formError ? (
                  <p className="form-error" role="alert">
                    {formError}
                  </p>
                ) : null}
                <div className="composer-secondary-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    aria-label={currentQuestion.required ? "Skip this primary question" : "Skip optional question"}
                    onClick={skipCurrentStep}
                  >
                    {currentQuestion.required ? "Skip and mark unknown" : "Skip this"}
                  </button>
                  {mandatoryComplete ? (
                    <button type="button" className="secondary-button" onClick={skipRemainingOptional}>
                      Skip remaining optional
                    </button>
                  ) : null}
                  <button type="button" className="secondary-button" onClick={resetInterview}>
                    <RefreshCw size={16} aria-hidden="true" />
                    Reset
                  </button>
                </div>
              </form>
            ) : (
              <div className="generation-ready-panel">
                <div>
                  <span>{readyForGeneration ? "Ready to draft" : "One more clarification"}</span>
                  <strong>
                    {readyForGeneration
                      ? "I can now prepare a first version for your review."
                      : "Answer the remaining clarification and I will continue."}
                  </strong>
                </div>
                {readyForGeneration ? null : (
                  <ul className="generation-blockers" aria-label="Missing before generation">
                    {validationIssues.map((issue) => (
                      <li key={`${issue.questionId}-${issue.message}`}>
                        <span>{issue.message}</span>
                        <button type="button" className="link-button" onClick={() => editStep(getQuestion(issue.questionId))}>
                          Answer
                        </button>
                      </li>
                    ))}
                    {generationGate.blockingReasons
                      .filter((reason) => !validationIssues.some((issue) => issue.message === reason))
                      .map((reason) => (
                        <li key={reason}>{reason}</li>
                      ))}
                  </ul>
                )}
                <label className="follow-up-field" htmlFor="assistant-follow-up">
                  <span>Final note before generation</span>
                  <textarea
                    id="assistant-follow-up"
                    value={followUp}
                    onChange={(event) => setFollowUp(event.target.value)}
                    placeholder="Add final exclusions, assumptions, constraints, or reviewer instructions."
                    rows={4}
                  />
                </label>
                <div className="assistant-actions">
                  {optionalRemaining.length ? (
                    <button type="button" className="secondary-button" onClick={skipRemainingOptional}>
                      Skip remaining optional
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => void generateSpecification()}
                    disabled={starting || specification.busy || specification.active || !readyForGeneration}
                  >
                    <FileText size={16} aria-hidden="true" />
                    {starting || specification.active ? "Generating..." : "Generate specification"}
                  </button>
                  <button type="button" className="secondary-button" onClick={resetInterview}>
                    <RefreshCw size={16} aria-hidden="true" />
                    Start over
                  </button>
                </div>
              </div>
            )}
            {latestAnsweredQuestion ? (
              <div className="recent-answer-edit">
                <span>Need to revise the last answer?</span>
                <button type="button" className="link-button" onClick={() => editStep(latestAnsweredQuestion)}>
                  Edit
                </button>
              </div>
            ) : null}
          </div>

          <SpecificationPanel
            specification={specification}
            sessionRevision={syncStatus.session?.revision_number ?? null}
          />
        </div>

        <button
          type="button"
          className="summary-drawer-toggle"
          aria-expanded={summaryPanelOpen}
          onClick={() => setSummaryPanelOpen((value) => !value)}
        >
          {summaryPanelOpen ? "Hide procurement summary" : "Show procurement summary"}
        </button>

        <aside
          className={`assistant-command-panel ${summaryPanelOpen ? "open" : ""}`}
          aria-label="AI readiness and procurement brief"
        >
          <ProcurementSummaryPanel
            completionPercent={completionPercent}
            stageCompletion={stageCompletion}
            ready={readyForGeneration}
            insights={consultantInsights}
          />
        </aside>
      </section>
    </>
  );
}

function ChatBubble({ message }: { message: ChatMessage }) {
  const Icon = message.role === "user" ? UserRound : Bot;
  return (
    <article className={`chat-bubble ${message.role}`}>
      <div className="chat-avatar" aria-hidden="true">
        <Icon size={18} />
      </div>
      <div className="chat-message-body">
        <p>{message.text}</p>
        <time dateTime={new Date().toISOString()}>{message.role === "user" ? "You" : "EVA"} · just now</time>
      </div>
    </article>
  );
}

function SmartSuggestions({
  question,
  onUseSuggestion
}: {
  question: DiscoveryQuestion;
  onUseSuggestion: (value: string) => void;
}) {
  const suggestions = suggestionForQuestion(question);
  return (
    <section className="smart-suggestions" aria-label="Smart suggestions">
      <div>
        <Lightbulb size={16} aria-hidden="true" />
        <span>EVA recommendations</span>
      </div>
      <div className="suggestion-actions">
        {suggestions.map((suggestion) => (
          <button key={suggestion.label} type="button" onClick={() => onUseSuggestion(suggestion.value)}>
            + {suggestion.label}
          </button>
        ))}
      </div>
    </section>
  );
}

function ProcurementSummaryPanel({
  completionPercent,
  stageCompletion,
  ready,
  insights
}: {
  completionPercent: number;
  stageCompletion: Array<{ stageId: string; label: string; answered: number; total: number }>;
  ready: boolean;
  insights: ReturnType<typeof buildConsultantInsights>;
}) {
  const currentStageId =
    stageCompletion.find((stage) => {
      const percent = stage.total ? Math.round((stage.answered / stage.total) * 100) : 0;
      return percent < 100;
    })?.stageId ?? stageCompletion[stageCompletion.length - 1]?.stageId;

  return (
    <section className="procurement-summary-panel" aria-label="Compact procurement summary">
      <h2>Procurement Brief</h2>
      <div className={`readiness-dashboard compact ${ready ? "ready" : ""}`}>
        <span>Overall procurement readiness</span>
        <strong>{completionPercent}%</strong>
        <p>
          {ready
            ? "Ready for specification generation and human review."
            : "Continue the guided interview to improve completeness."}
        </p>
      </div>

      <div className="brief-fact">
        <span>Inferred category</span>
        <strong>{insights.category}</strong>
      </div>

      <div className="brief-fact">
        <span>Highest value question</span>
        <strong>{insights.nextQuestionReason}</strong>
      </div>

      <div
        id="procurement-brief-progress"
        className="stage-progress-list"
        role="list"
        aria-label="Stage progress"
        tabIndex={-1}
      >
        {stageCompletion.map((stage) => {
          const percent = stage.total ? Math.round((stage.answered / stage.total) * 100) : 0;
          const status = percent >= 100 ? "completed" : stage.stageId === currentStageId ? "current" : "future";
          return (
            <div
              key={stage.stageId}
              role="listitem"
              className={`stage-progress-row ${status}`}
              aria-label={`${stage.label}: ${percent}% ${status}`}
              aria-current={status === "current" ? "step" : undefined}
            >
              <span className="stage-progress-icon" aria-hidden="true">
                {status === "completed" ? <CheckCircle2 size={14} /> : null}
              </span>
              <span className="stage-progress-label">{stage.label}</span>
              <span className="stage-progress-percent">{percent}%</span>
              <i style={{ width: `${percent}%` }} aria-hidden="true" />
            </div>
          );
        })}
      </div>
    </section>
  );
}

function latestAnsweredStep(queue: QuestionId[], answers: DiscoveryAnswers): DiscoveryQuestion | null {
  const questionId = [...queue].reverse().find((id) => answers[id]);
  return questionId ? getQuestion(questionId) : null;
}

function conversationalQuestion(question: DiscoveryQuestion): string {
  const note = question.required ? "" : " You can skip this if it does not apply.";
  return `${question.question}${note}`;
}

function suggestionForQuestion(question: DiscoveryQuestion): Array<{ label: string; value: string }> {
  if (question.validator === "quantity") {
    return [
      { label: "Volumes", value: "25 units for 25 named users, with a 10% optional quantity for new hires." },
      { label: "Sites", value: "Delivery to Casablanca headquarters and Rabat branch office, with asset tags by location." }
    ];
  }
  if (question.validator === "budget") {
    return [
      { label: "Budget ceiling", value: "Estimated ceiling: 450,000 MAD excluding taxes, including delivery and warranty." },
      { label: "Unknown budget", value: "Budget is not confirmed yet and should be requested as a priced supplier schedule." }
    ];
  }
  if (question.validator === "timeline") {
    return [
      { label: "Fast delivery", value: "Delivery and acceptance must be completed within 30 calendar days after purchase order." },
      { label: "Phased rollout", value: "Pilot in week 1, main delivery in weeks 2-3, final acceptance by week 4." }
    ];
  }
  if (question.validator === "evaluationWeights") {
    return [
      { label: "Balanced", value: "40% technical quality, 30% price, 15% delivery time, 15% support and warranty." },
      { label: "Quality-led", value: "50% technical quality, 25% price, 15% support, 10% delivery and implementation." }
    ];
  }
  if (question.stageId === "security") {
    return [
      { label: "Security baseline", value: "MFA, role-based access, encryption in transit and at rest, audit logs, and ISO 27001 evidence." },
      { label: "Data residency", value: "Supplier must document hosting location, subprocessors, GDPR/RGPD controls, and retention rules." }
    ];
  }
  if (question.stageId === "commercial") {
    return [
      { label: "Commercial terms", value: "Provide itemized pricing, tax treatment, optional services, warranty, payment milestones, and penalties." },
      { label: "Warranty", value: "Minimum three-year warranty with next-business-day response and clear replacement procedure." }
    ];
  }
  if (question.stageId === "scope") {
    return [
      { label: "Scope detail", value: "Include equipment, accessories, delivery, installation, documentation, support, and acceptance evidence." },
      { label: "Exclusions", value: "Exclude internal network changes, user data migration, and services not explicitly listed." }
    ];
  }
  return [
    { label: "Add evidence", value: "Include measurable facts, constraints, assumptions, owner, acceptance evidence, and expected supplier response." },
    { label: "Make precise", value: "Specify who is affected, what must change, where it applies, by when, and how success will be measured." }
  ];
}

function assistantMessage(text: string): ChatMessage {
  return { id: `assistant-${Date.now()}-${Math.random()}`, role: "assistant", text };
}

function makeLocalExecutionRecord(sessionId: string, source: "fallback" | "restored"): AgentExecutionRecord {
  const now = new Date().toISOString();
  return {
    executionId: crypto.randomUUID(),
    sessionId,
    agentName: "quality_review",
    startedAt: now,
    completedAt: now,
    durationMs: 0,
    status: "completed",
    fallbackUsed: source === "fallback",
    sourceCount: 0,
    validationErrors: []
  };
}

function sameAnswers(left: DiscoveryAnswers, right: DiscoveryAnswers): boolean {
  const ids = Object.keys(left);
  return (
    ids.length === Object.keys(right).length &&
    ids.every((id) => right[id]?.value === left[id].value && right[id].skipped === left[id].skipped)
  );
}
