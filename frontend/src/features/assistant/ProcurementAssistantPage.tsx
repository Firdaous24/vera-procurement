import { AlertTriangle, Bot, CheckCircle2, Download, FileText, Lightbulb, RefreshCw, Save, Send, Sparkles, UserRound } from "lucide-react";
import type { FormEvent } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { ErrorState } from "../../components/ErrorState";
import type { AIGenerationJob, AISpecification, AISpecificationSection, EVAAIResponse, GeneratedTenderSaveResponse } from "../../types/api";
import type { ProcurementSession } from "../../types/api";
import { downloadProfessionalDocx, downloadProfessionalPdf } from "./document";
import {
  adaptiveFollowUps,
  buildOptionalClarifications,
  buildCompiledNeed,
  documentTitleFromAnswers,
  getQuestion,
  initialQuestionQueue,
  insertFollowUps,
  mandatoryQuestionIds,
  mapAnswersForDocument,
  nextUnansweredIndex,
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

export function ProcurementAssistantPage() {
  const currentUser = useAuth();
  const restoredState = useMemo(() => loadProcurementState(), []);
  const initialQueue = useMemo(() => {
    const baseQueue = initialQuestionQueue();
    return restoredState?.questionQueue?.length ? sanitizeRestoredQueue(restoredState.questionQueue, baseQueue) : baseQueue;
  }, [restoredState]);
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
  const [followUp, setFollowUp] = useState("");
  const [analysis, setAnalysis] = useState<EVAAIResponse | null>(null);
  const [specification, setSpecification] = useState<EVAAIResponse | null>(null);
  const [aiGenerationJob, setAiGenerationJob] = useState<AIGenerationJob | null>(null);
  const [selectedAISectionId, setSelectedAISectionId] = useState<string | null>(null);
  const [savedTender, setSavedTender] = useState<GeneratedTenderSaveResponse | null>(null);
  const [tenderReference, setTenderReference] = useState(restoredState?.tenderReference ?? defaultTenderReference());
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState<"docx" | "pdf" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState("");
  const [aiInsights, setAiInsights] = useState<ReturnType<typeof buildConsultantInsights> | null>(null);
  const [procurementState, setProcurementState] = useState<ProcurementSharedState>(
    () => restoredState ?? createInitialProcurementState()
  );
  const [backendSession, setBackendSession] = useState<ProcurementSession | null>(null);
  const aiRequestId = useRef(0);
  const orchestratorRef = useRef(new ProcurementAgentOrchestrator());
  const backendSessionRef = useRef<ProcurementSession | null>(null);

  const currentQuestion = questionQueue[currentStepIndex] ? getQuestion(questionQueue[currentStepIndex]) : null;
  const interviewComplete = currentStepIndex >= questionQueue.length;
  const mandatoryComplete = mandatoryQuestionIds.every((questionId) => Boolean(answers[questionId]));
  const optionalQuestions = questionQueue.map(getQuestion).filter((question) => !question.required);
  const optionalRemaining = optionalQuestions.filter((question) => !answers[question.id]);
  const documentAnswers = useMemo(() => mapAnswersForDocument(answers, questionQueue), [answers, questionQueue]);
  const fallbackInsights = useMemo(
    () => buildConsultantInsights(answers, questionQueue, currentQuestion?.id ?? null),
    [answers, questionQueue, currentQuestion?.id]
  );
  const consultantInsights = aiInsights ?? fallbackInsights;
  const generationGate = useMemo(
    () => evaluateGenerationGate(procurementState, answers, questionQueue),
    [procurementState, answers, questionQueue]
  );
  const consultantDocumentAnswers = useMemo<Record<string, string>>(
    () => ({
      ...documentAnswers,
      notes: [documentAnswers.notes, consultantEvidenceText(consultantInsights)].filter(Boolean).join("\n\n")
    }),
    [documentAnswers, consultantInsights]
  );
  const validationIssues = useMemo(() => validateDiscoveryReadiness(answers, questionQueue), [answers, questionQueue]);
  const compiledNeed = useMemo(
    () => `${buildCompiledNeed(answers, questionQueue, followUp)}\n\n${consultantEvidenceText(consultantInsights)}`,
    [answers, questionQueue, followUp, consultantInsights]
  );
  const completionPercent = consultantInsights.readiness;
  const stageCompletion = useMemo(() => stageProgress(questionQueue, answers), [questionQueue, answers]);
  const [summaryPanelOpen, setSummaryPanelOpen] = useState(false);
  const readyForGeneration = mandatoryComplete && validationIssues.length === 0 && generationGate.allowed;
  const latestAnsweredQuestion = latestAnsweredStep(questionQueue, answers);

  useEffect(() => {
    saveProcurementState({ ...procurementState, questionQueue, tenderReference, conversationMessages: messages });
  }, [procurementState, questionQueue, tenderReference, messages]);

  function submitAnswer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!currentQuestion) return;
    const value = draftAnswer.trim();
    const validation = validateDiscoveryAnswer(currentQuestion, value);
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
    setAnswers(nextAnswers);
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
    setAnalysis(null);
    setSpecification(null);
    setSavedTender(null);
    appendAssistant(`Let's revise ${step.label}. ${step.question}`);
  }

  async function generateSpecification(force = false) {
    if (!readyForGeneration && !force) {
      const missing = validationIssues[0];
      if (missing) {
        const index = questionQueue.indexOf(missing.questionId);
        if (index >= 0) setCurrentStepIndex(index);
        appendAssistant(`I need this before drafting the final document: ${missing.message}`);
        return;
      }
      if (!mandatoryComplete) {
        appendAssistant("I can create a rough draft with the information available, but a complete cahier des charges needs the 11 primary topics answered or explicitly skipped.");
        return;
      }
    }
    if (!generationGate.allowed && !force) {
      appendAssistant(`Generation is blocked because: ${generationGate.blockingReasons.slice(0, 3).join(" ")}`);
      return;
    }

    setLoading(true);
    setError(null);
    setAnalysis(null);
    setSpecification(null);
    setAiGenerationJob(null);
    setSelectedAISectionId(null);
    setSavedTender(null);
    appendSystem("EVA is analyzing the purchasing need and preparing specification generation.");

    try {
      const needAnalysis = await evaApi.analyzeNeed(compiledNeed);
      setAnalysis(needAnalysis);
      appendAssistant(needAnalysis.generated_text);

      const session = backendSessionRef.current ?? backendSession;
      if (session) {
        appendSystem("Starting backend AI Brain generation job.");
        const job = await evaApi.startAIGeneration(session.session_id);
        if ("generation_allowed" in job && job.generation_allowed === false) {
          const blockers = job.blocking_reasons.map((item) => item.message);
          appendAssistant(`The backend generation gate is not ready yet, so I will use the standard EVA specification endpoint: ${blockers.slice(0, 3).join(" ")}`);
        }
        if (isAIGenerationJob(job)) {
          setAiGenerationJob(job);
        }
        if (isAIGenerationJob(job) && job.specification) {
          setSelectedAISectionId(job.specification.sections[0]?.section_id ?? null);
          const aiResponse = aiSpecificationToResponse(job.specification);
          setSpecification(aiResponse);
          appendAssistant(`AI Brain generation completed with ${job.specification.quality_dashboard.overall_score}% quality score.`);
          return;
        }
      }

      const specificationDraft = await evaApi.generateSpecification(compiledNeed);
      setSpecification(specificationDraft);
      appendAssistant(specificationDraft.generated_text);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "EVA could not generate the specification. You can adjust the brief and retry."
      );
      appendAssistant(
        "The request failed before the specification could be completed. The interview answers are still available, so you can retry after correcting the issue."
      );
    } finally {
      setLoading(false);
    }
  }

  async function saveAsTender() {
    if (!specification) return;
    const reference = tenderReference.trim();
    if (!reference) {
      setError("Tender reference is required before saving.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const saved = await evaApi.saveGeneratedTender({
        tender_reference: reference,
        title: documentTitleFromAnswers(consultantDocumentAnswers),
        procurement_request: {
          answers,
          document_answers: consultantDocumentAnswers,
          consultant_insights: consultantInsights,
          follow_up: followUp,
          compiled_need: compiledNeed
        },
        specification: {
          generated_text: specification.generated_text,
          metadata: specification.metadata,
          source_ids: specification.source_ids,
          confidence_score: specification.confidence_score
        },
        source_ids: specification.source_ids,
        confidence_score: specification.confidence_score,
        requested_by: consultantDocumentAnswers.business_context || null,
        metadata: { origin: "eva_procurement_assistant" }
      });
      setSavedTender(saved);
      appendSystem(`Saved as tender ${saved.tender_reference}. It is now available in administration views.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to save the tender.");
    } finally {
      setSaving(false);
    }
  }

  async function exportDocument(format: "docx" | "pdf") {
    if (!specification) return;
    setExporting(format);
    try {
      if (format === "docx") {
        await downloadProfessionalDocx({ response: specification, answers: consultantDocumentAnswers, followUp, tenderReference });
      } else {
        await downloadProfessionalPdf({ response: specification, answers: consultantDocumentAnswers, followUp, tenderReference });
      }
    } finally {
      setExporting(null);
    }
  }

  async function reviewAISection(section: AISpecificationSection, decision: "approve" | "request_changes" | "reject") {
    if (!backendSessionRef.current || !aiGenerationJob?.specification) return;
    try {
      const record = await evaApi.reviewAISection(
        backendSessionRef.current.session_id,
        aiGenerationJob.generation_id,
        section.section_id,
        {
          decision,
          comments:
            decision === "approve"
              ? "Section reviewed and approved from the Procurement Assistant."
              : "Section requires procurement reviewer attention.",
          reviewer_id: "local_reviewer"
        }
      );
      appendSystem(`Section ${section.title} review recorded: ${record.decision}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to record the section review decision.");
    }
  }

  function resetInterview() {
    const nextQueue = initialQuestionQueue();
    setMessages(initialMessages);
    setQuestionQueue(nextQueue);
    setAnswers({});
    setCurrentStepIndex(0);
    setDraftAnswer("");
    setFollowUp("");
    setAnalysis(null);
    setSpecification(null);
    setAiGenerationJob(null);
    setSelectedAISectionId(null);
    setSavedTender(null);
    setTenderReference(defaultTenderReference());
    setError(null);
    setFormError("");
    setAiInsights(null);
    clearProcurementState();
    setProcurementState(createInitialProcurementState());
    setBackendSession(null);
    backendSessionRef.current = null;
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
    setAnswers(nextAnswers);
    setQuestionQueue(nextQueue);
    setDraftAnswer("");
    setFormError("");
    setError(null);
    setCurrentStepIndex(nextStepIndex);
    setAnalysis(null);
    setSpecification(null);
    setAiGenerationJob(null);
    setSelectedAISectionId(null);
    setSavedTender(null);
    setAiInsights(null);
    setProcurementState(fallbackStateWithGate);
    void syncBackendProcurementSession(step.id, value, skipped, orchestrationAction);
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

  function appendSystem(text: string) {
    setMessages((items) => [
      ...items,
      { id: `system-${Date.now()}`, role: "system", text }
    ]);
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

  async function syncBackendProcurementSession(
    questionId: QuestionId,
    value: string,
    skipped: boolean,
    action: "answer_submitted" | "answer_edited"
  ) {
    try {
      const session = backendSessionRef.current ?? backendSession ?? (await evaApi.createProcurementSession()).session;
      const result = skipped
        ? await evaApi.skipProcurementQuestion(session.session_id, {
            expected_revision: session.revision_number,
            question_id: questionId,
            idempotency_key: `skip:${session.session_id}:${questionId}:${session.revision_number}`
          })
        : await evaApi.updateProcurementAnswer(session.session_id, {
            expected_revision: session.revision_number,
            changed_question_id: questionId,
            answer: value,
            action,
            idempotency_key: `answer:${session.session_id}:${questionId}:${session.revision_number}:${value}`
          });
      setBackendSession(result.session);
      backendSessionRef.current = result.session;
      setTenderReference(result.session.tender_reference);
    } catch (error) {
      if (error instanceof Error && /stale_procurement_revision/i.test(error.message)) {
        setError("Backend procurement session changed elsewhere. Reload the latest session before continuing.");
        return;
      }
      // Backend sessions are authoritative when available, but local memory keeps the interview usable offline.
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
            <div id="assistant-conversation" className="conversation-recap" aria-label="Conversation" tabIndex={-1}>
              {messages.map((message) => (
                <ChatBubble key={message.id} message={message} />
              ))}
              {!interviewComplete && currentQuestion ? (
                <SmartSuggestions question={currentQuestion} onUseSuggestion={useSuggestion} />
              ) : null}
            </div>

            {error ? <ErrorState message={error} /> : null}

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
                    <>
                      <button type="button" className="secondary-button" onClick={skipRemainingOptional}>
                        Skip remaining optional
                      </button>
                      <button type="button" className="secondary-button" onClick={() => void generateSpecification(true)} disabled={loading}>
                        Generate now
                      </button>
                    </>
                  ) : (
                    <button type="button" className="secondary-button" onClick={() => void generateSpecification(true)} disabled={loading}>
                      Generate with available information
                    </button>
                  )}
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
                <label className="follow-up-field" htmlFor="assistant-follow-up">
                  <span>Final note before generation</span>
                  <textarea
                    id="assistant-follow-up"
                    value={followUp}
                    onChange={(event) => {
                      setFollowUp(event.target.value);
                      setAnalysis(null);
                      setSpecification(null);
                      setSavedTender(null);
                    }}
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
                  <button type="button" onClick={() => void generateSpecification()} disabled={loading || !readyForGeneration}>
                    <FileText size={16} aria-hidden="true" />
                    {loading ? "Generating..." : "Generate specification"}
                  </button>
                  <button type="button" className="secondary-button" onClick={() => void generateSpecification(true)} disabled={loading}>
                    Generate with available information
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

          {loading ? <GenerationScreen /> : null}

          {aiGenerationJob ? (
            <AIGenerationPanel
              job={aiGenerationJob}
              selectedSectionId={selectedAISectionId}
              onSelectSection={setSelectedAISectionId}
              onReviewSection={(section, decision) => void reviewAISection(section, decision)}
            />
          ) : null}

          {analysis ? (
            <div className="assistant-evidence">
              <span>Need analysis</span>
              <strong>{Math.round(analysis.confidence_score * 100)}% confidence</strong>
              <small>{analysis.source_ids.length} source IDs retrieved</small>
            </div>
          ) : null}

          {specification ? (
            <div className="download-panel">
              <h3>Generated Cahier Des Charges</h3>
              <p>Download the current EVA draft or save it as a tender for administration workflows.</p>
              <button type="button" onClick={() => void exportDocument("docx")} disabled={exporting !== null}>
                <Download size={16} aria-hidden="true" />
                {exporting === "docx" ? "Preparing..." : "DOCX"}
              </button>
              <button type="button" onClick={() => void exportDocument("pdf")} disabled={exporting !== null}>
                <Download size={16} aria-hidden="true" />
                {exporting === "pdf" ? "Preparing..." : "PDF"}
              </button>
              <label className="field" htmlFor="tender-reference">
                <span>Tender reference</span>
                <input
                  id="tender-reference"
                  value={tenderReference}
                  onChange={(event) => setTenderReference(event.target.value)}
                />
              </label>
              <button type="button" onClick={() => void saveAsTender()} disabled={saving}>
                <Save size={16} aria-hidden="true" />
                {saving ? "Saving..." : "Save as Tender"}
              </button>
            </div>
          ) : null}

          {savedTender ? (
            <div className="assistant-evidence success">
              <span>Saved tender</span>
              <strong>{savedTender.tender_reference}</strong>
              <small>Pipeline run {savedTender.pipeline_run_id}</small>
              <a
                className="workspace-open-link"
                href={`/admin/tenders/${encodeURIComponent(savedTender.tender_reference)}`}
              >
                Open Tender Workspace
              </a>
            </div>
          ) : null}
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

function GenerationScreen() {
  const steps = [
    "Retrieving GraphRAG knowledge",
    "Generating functional requirements",
    "Running AI review",
    "Building DOCX and PDF-ready structure"
  ];
  return (
    <section className="generation-screen" aria-label="AI generation progress">
      <div>
        <Sparkles size={18} aria-hidden="true" />
        <strong>Generating specification</strong>
        <span>Estimated completion: 35 seconds</span>
      </div>
      {steps.map((step, index) => (
        <div key={step} className="generation-step">
          {index < 2 ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}
          <span>{step}</span>
          <div className="mini-progress" aria-hidden="true">
            <i style={{ width: `${index < 2 ? 100 : 65}%` }} />
          </div>
        </div>
      ))}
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

function AIGenerationPanel({
  job,
  selectedSectionId,
  onSelectSection,
  onReviewSection
}: {
  job: AIGenerationJob;
  selectedSectionId: string | null;
  onSelectSection: (sectionId: string) => void;
  onReviewSection: (section: AISpecificationSection, decision: "approve" | "request_changes" | "reject") => void;
}) {
  const specification = job.specification;
  const selectedSection =
    specification?.sections.find((section) => section.section_id === selectedSectionId) ?? specification?.sections[0] ?? null;

  return (
    <div className="assistant-evidence insight">
      <span>AI Brain generation</span>
      <strong>{generationStatusLabel(job)}</strong>
      <small>
        {job.progress_percent}% complete
        {job.current_section ? ` - ${job.current_section}` : ""}
      </small>
      <div className="progress-track" aria-label="AI generation progress">
        <div style={{ width: `${job.progress_percent}%` }} />
      </div>
      <ul>
        <li>
          Sections: {job.completed_sections}/{job.total_sections}
        </li>
        <li>Last step: {job.last_successful_step ?? "Queued"}</li>
        {job.error_message ? <li>{job.error_message}</li> : null}
      </ul>

      {specification ? (
        <div className="ai-review-panel">
          <strong>Quality score: {specification.quality_dashboard.overall_score}%</strong>
          <small>
            Version {specification.version_number} - {specification.status}
          </small>
          <div className="section-tabs" aria-label="Generated specification sections">
            {specification.sections.map((section) => (
              <button
                key={section.section_id}
                type="button"
                className={selectedSection?.section_id === section.section_id ? "active" : ""}
                onClick={() => onSelectSection(section.section_id)}
              >
                {section.title}
              </button>
            ))}
          </div>

          {selectedSection ? (
            <div className="section-review-card">
              <h4>{selectedSection.title}</h4>
              <small>
                Confidence {Math.round(selectedSection.confidence * 100)}%
                {selectedSection.review ? ` - Review ${selectedSection.review.quality_score}%` : ""}
              </small>
              {selectedSection.paragraphs.map((paragraph) => (
                <p key={paragraph.paragraph_id}>{paragraph.text}</p>
              ))}
              {selectedSection.review?.critic_issues?.length ? (
                <ul>
                  {selectedSection.review.critic_issues.slice(0, 3).map((issue) => (
                    <li key={`${issue.code}-${issue.message}`}>
                      {issue.severity}: {issue.message}
                    </li>
                  ))}
                </ul>
              ) : null}
              {selectedSection.assumptions_used?.length ? (
                <small>Assumptions: {selectedSection.assumptions_used.join("; ")}</small>
              ) : null}
              <div className="button-row">
                <button type="button" onClick={() => onReviewSection(selectedSection, "approve")}>Approve</button>
                <button type="button" onClick={() => onReviewSection(selectedSection, "request_changes")}>Request changes</button>
                <button type="button" onClick={() => onReviewSection(selectedSection, "reject")}>Reject</button>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function generationStatusLabel(job: AIGenerationJob): string {
  const labels: Record<AIGenerationJob["status"], string> = {
    queued: "Queued",
    running: "Generating",
    reviewing: "Reviewing section",
    rewriting: "Rewriting section",
    completed: "Ready for human review",
    failed: "Failed",
    cancelled: "Cancelled",
    paused: "Paused"
  };
  return labels[job.status];
}

function isAIGenerationJob(value: unknown): value is AIGenerationJob {
  return (
    typeof value === "object" &&
    value !== null &&
    "job_id" in value &&
    "generation_id" in value &&
    "status" in value
  );
}

function aiSpecificationToResponse(specification: AISpecification): EVAAIResponse {
  return {
    metadata: {
      request_id: specification.generation_id,
      operation: "ai_brain_generation",
      created_at: specification.generated_at,
      input_text: specification.tender_reference,
      retrieval_method: "graphrag",
      prompt_type: "enterprise_ai_brain_specification"
    },
    generated_text: specification.sections
      .map((section) => `${section.title}\n${section.paragraphs.map((paragraph) => paragraph.text).join("\n\n")}`)
      .join("\n\n"),
    source_ids: specification.evidence.map((item) => item.source_id),
    confidence_score: Math.max(0, Math.min(1, specification.quality_dashboard.overall_score / 100)),
    metadata_extra: {
      generation_id: specification.generation_id,
      version_number: specification.version_number,
      status: specification.status,
      quality_dashboard: specification.quality_dashboard
    }
  };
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

function defaultTenderReference(): string {
  return `RFP-${new Date().getUTCFullYear()}-DRAFT`;
}

function sanitizeRestoredQueue(restoredQueue: QuestionId[], baseQueue: QuestionId[]): QuestionId[] {
  const base = new Set(baseQueue);
  const restoredKnownQuestions = restoredQueue.filter((questionId) => base.has(questionId));
  return restoredKnownQuestions.length ? restoredKnownQuestions : baseQueue;
}

function consultantEvidenceText(insights: ReturnType<typeof buildConsultantInsights>): string {
  return [
    "## EVA Procurement Consultant Intelligence",
    `Inferred category: ${insights.category}`,
    `Overall procurement readiness: ${insights.readiness}%`,
    "### Progressive requirements",
    ...insights.requirements.map((item) => `${item.id}: ${item.statement}`),
    "### Recommended clauses",
    ...insights.clauses.map((item) => `${item.clause}: ${item.rationale}`),
    "### Live risk register",
    ...insights.risks.map(
      (item) =>
        `${item.id}: ${item.title}. Probability: ${item.probability}. Impact: ${item.impact}. Mitigation: ${item.mitigation}. Owner: ${item.owner}.`
    ),
    "### Assumptions",
    ...insights.assumptions.map((item) => `${item.id}: ${item.statement} Reason: ${item.reason}`),
    "### Evaluation matrix",
    ...insights.evaluationMatrix.map((item) => `${item.criterion}: ${item.weight}% (${item.rationale})`),
    "### Procurement review",
    ...insights.review.strengths.map((item) => `Strength: ${item}`),
    ...insights.review.weaknesses.map((item) => `Weakness: ${item}`),
    ...insights.review.missingInformation.map((item) => `Missing information: ${item}`),
    ...insights.review.recommendations.map((item) => `Recommendation: ${item}`)
  ].join("\n");
}
