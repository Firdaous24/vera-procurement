export type StageId =
  | "project_overview"
  | "current_situation"
  | "scope"
  | "functional"
  | "technical"
  | "security"
  | "operations"
  | "commercial"
  | "execution"
  | "evaluation"
  | "risks"
  | "final_validation";

export type QuestionId = string;

export type DiscoveryQuestion = {
  id: QuestionId;
  stageId: StageId;
  stageLabel: string;
  label: string;
  required: boolean;
  question: string;
  placeholder: string;
  weight: number;
  field:
    | "business_context"
    | "category"
    | "scope"
    | "requirements"
    | "budget"
    | "timeline"
    | "governance"
    | "evaluation"
    | "notes";
  validator?: "quantity" | "budget" | "timeline" | "evaluationWeights";
};

export type DiscoveryAnswer = {
  value: string;
  skipped: boolean;
};

export type DiscoveryAnswers = Record<QuestionId, DiscoveryAnswer>;

export type ValidationIssue = {
  questionId: QuestionId;
  message: string;
};

const stages: Array<[StageId, string]> = [
  ["project_overview", "Project overview"],
  ["current_situation", "Current situation"],
  ["scope", "Scope"],
  ["functional", "Functional requirements"],
  ["technical", "Technical requirements"],
  ["security", "Security"],
  ["operations", "Operations"],
  ["commercial", "Commercial"],
  ["execution", "Project execution"],
  ["evaluation", "Supplier evaluation"],
  ["risks", "Risks"]
];

const stageLabel = (stageId: StageId) => stages.find(([id]) => id === stageId)?.[1] ?? stageId;

export const baseDiscoveryQuestions: DiscoveryQuestion[] = [
  q("project_overview_primary", "project_overview", "Project overview", true, "To start, tell me about the project: its working title, requesting department, owner, sponsor, strategic objective, business problem, and expected value.", "Example: Finance laptop renewal led by IT, sponsored by Finance, to improve analyst productivity and reduce device failure risk.", 1, "business_context"),
  q("current_situation_primary", "current_situation", "Current situation", true, "What is happening today, and why does something need to change?", "Current solution, limitations, replacement reason, lessons learned, previous tenders, incumbent suppliers.", 1, "notes"),
  q("scope_primary", "scope", "Scope", true, "What exactly should suppliers provide, and where will it be used?", "Products/services, quantities, users, locations, deployment model, contract duration, exclusions.", 1, "scope", "quantity"),
  q("functional_requirements_primary", "functional", "Functional requirements", true, "What should the solution enable people to do in practical business terms?", "Key workflows, use cases, mandatory capabilities, optional features, reporting, usability, languages.", 1, "requirements"),
  q("technical_requirements_primary", "technical", "Technical requirements", true, "What technical constraints or performance expectations should suppliers respect?", "Infrastructure, interoperability, APIs, integrations, performance, scalability, availability, backup, recovery.", 1, "requirements"),
  q("security_primary", "security", "Security", true, "What security and compliance requirements must be included?", "Authentication, authorization, encryption, audit logs, certifications, GDPR/RGPD, hosting, data residency.", 1, "governance"),
  q("operations_primary", "operations", "Operations", true, "How should the solution be supported after delivery?", "Maintenance, SLA, support hours, channels, escalation, monitoring, training, documentation.", 1, "requirements"),
  q("commercial_primary", "commercial", "Commercial", true, "What commercial constraints should the tender reflect?", "Budget, pricing model, payment terms, warranty, penalties, taxes, optional quantities, renewal terms.", 1, "budget", "budget"),
  q("project_execution_primary", "execution", "Project execution", true, "How should implementation and acceptance be organized?", "Milestones, deadlines, delivery phases, deployment strategy, acceptance tests, dependencies, go-live date.", 1, "timeline", "timeline"),
  q("supplier_evaluation_primary", "evaluation", "Supplier evaluation", true, "How should offers be evaluated and what should eliminate a non-compliant supplier?", "Mandatory criteria, eliminatory criteria, references, certifications, experience, and weighted scoring if already known.", 1, "evaluation", "evaluationWeights"),
  q("risks_primary", "risks", "Risks", true, "What risks should we anticipate and make suppliers address?", "Business, technical, procurement, supplier, schedule, security, budget, and mitigation expectations.", 1, "notes")
];

export const mandatoryQuestionIds: QuestionId[] = baseDiscoveryQuestions.map((question) => question.id);

let activeDiscoveryQuestions: DiscoveryQuestion[] = [...baseDiscoveryQuestions];

export function initialQuestionQueue(): QuestionId[] {
  activeDiscoveryQuestions = [...baseDiscoveryQuestions];
  return baseDiscoveryQuestions.map((question) => question.id);
}

export function getQuestion(questionId: QuestionId): DiscoveryQuestion {
  const question = activeDiscoveryQuestions.find((item) => item.id === questionId);
  if (!question) {
    throw new Error(`Unknown discovery question: ${questionId}`);
  }
  return question;
}

export function calculateCompleteness(answers: DiscoveryAnswers, queue: QuestionId[]): number {
  const mandatoryQuestions = queue.map(getQuestion).filter((question) => question.required);
  const completed = mandatoryQuestions.filter((question) => isAnsweredOrSkipped(answers[question.id])).length;
  return mandatoryQuestions.length > 0 ? Math.round((completed / mandatoryQuestions.length) * 100) : 0;
}

export function validateDiscoveryAnswer(question: DiscoveryQuestion, rawValue: string): string | null {
  const value = rawValue.trim();
  if (question.required && !value) {
    return `I need at least a short answer for ${question.label.toLowerCase()}, or you can explicitly skip it so I mark it as an open point.`;
  }
  if (!value) return null;
  if (question.validator === "quantity" && !/\d/.test(value) && !isUnknown(value)) {
    return "Please include a quantity, user count, volume, site count, duration, or say that quantities are not known yet.";
  }
  if (question.validator === "budget" && !hasCurrencyAmount(value) && !isUnknown(value)) {
    return "Please include a budget amount and currency, or say that the budget is not known yet.";
  }
  if (question.validator === "timeline" && !hasTimelineSignal(value) && !isUnknown(value)) {
    return "Please include a date, duration, deadline, phase, delivery window, or say that timing is not known yet.";
  }
  if (question.validator === "evaluationWeights") {
    const total = evaluationWeightTotal(value);
    if (total === null) return null;
    if (total !== 100) return `Evaluation weights currently total ${total}%. They must total 100%.`;
  }
  return null;
}

export function validateDiscoveryReadiness(answers: DiscoveryAnswers, queue: QuestionId[]): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  for (const questionId of queue) {
    const question = getQuestion(questionId);
    const answer = answers[questionId];
    if (question.required && !isAnsweredOrSkipped(answer)) {
      issues.push({ questionId, message: `${question.label} is still required.` });
      continue;
    }
    const validation = validateDiscoveryAnswer(question, answer?.value ?? "");
    if (validation) issues.push({ questionId, message: validation });
  }
  return issues;
}

export function adaptiveFollowUps(question: DiscoveryQuestion, value: string): DiscoveryQuestion[] {
  const trimmed = value.trim();
  if (!trimmed || trimmed.toLowerCase() === "skipped") return [];
  if (question.label.includes("clarification")) return [];
  const followUps: DiscoveryQuestion[] = [];
  if (isVague(trimmed)) {
    followUps.push(
      makeFollowUp(question, "precision", `Please make "${question.label}" more precise. What concrete facts, figures, constraints, or examples should be included?`)
    );
  }
  if (question.id === "scope_primary" && /\blaptops?\b|ordinateurs?|pc\b/i.test(trimmed)) {
    followUps.push(
      makeFollowUp(question, "laptop_os", "For the laptops, which operating system, office suite, VPN, endpoint security, and asset-management requirements apply?"),
      makeFollowUp(question, "laptop_accessories", "Which accessories are required: docking stations, screens, keyboards, mice, headsets, bags, privacy filters, or spare chargers?"),
      makeFollowUp(question, "laptop_lifetime", "What expected lifecycle, warranty level, delivery sites, and replacement process should suppliers commit to?")
    );
  }
  if (question.id === "functional_requirements_primary" && trimmed.split(/[,;\n]/).length < 3) {
    followUps.push(
      makeFollowUp(question, "feature_depth", "Please list additional mandatory capabilities, minimum performance levels, compatibility constraints, and acceptance evidence.")
    );
  }
  if (question.stageId === "security" && /gdpr|rgpd|data|donn/i.test(trimmed)) {
    followUps.push(
      makeFollowUp(question, "data_controls", "Which data categories, retention rules, residency constraints, and processor obligations should be imposed?")
    );
  }
  return followUps.slice(0, 3);
}

export function buildOptionalClarifications(answers: DiscoveryAnswers, queue: QuestionId[]): DiscoveryQuestion[] {
  const candidates: DiscoveryQuestion[] = [];
  for (const questionId of queue) {
    const question = getQuestion(questionId);
    const answer = answers[questionId];
    if (!answer || answer.skipped) continue;
    candidates.push(...adaptiveFollowUps(question, answer.value));
  }
  return deduplicateQuestions(candidates).slice(0, 12);
}

export function insertFollowUps(queue: QuestionId[], afterId: QuestionId, followUps: DiscoveryQuestion[]): QuestionId[] {
  if (!followUps.length) return queue;
  const existing = new Set(queue);
  const additions = followUps.filter((question) => !existing.has(question.id));
  if (!additions.length) return queue;
  activeDiscoveryQuestions = [...activeDiscoveryQuestions, ...additions];
  const index = queue.indexOf(afterId);
  return [...queue.slice(0, index + 1), ...additions.map((question) => question.id), ...queue.slice(index + 1)];
}

/** Rebuild the question list of an interview from its answers alone. */
export function questionQueueForAnswers(answers: DiscoveryAnswers): QuestionId[] {
  const queue = [...mandatoryQuestionIds];
  if (!mandatoryQuestionIds.every((questionId) => Boolean(answers[questionId]))) return queue;
  return insertFollowUps(queue, queue[queue.length - 1], buildOptionalClarifications(answers, queue));
}

export function buildCompiledNeed(answers: DiscoveryAnswers, queue: QuestionId[], followUp: string): string {
  const byStage = new Map<StageId, string[]>();
  for (const questionId of queue) {
    const question = getQuestion(questionId);
    const answer = answers[questionId];
    const value = answer?.skipped ? "Not applicable / skipped" : answer?.value || "Not specified";
    const lines = byStage.get(question.stageId) ?? [];
    lines.push(`${question.label}: ${value}`);
    byStage.set(question.stageId, lines);
  }
  const text = stages
    .map(([stageId, label]) => {
      const lines = byStage.get(stageId);
      return lines?.length ? `## ${label}\n${lines.join("\n")}` : "";
    })
    .filter(Boolean)
    .join("\n\n");
  return followUp.trim() ? `${text}\n\n## Free-form final note\n${followUp.trim()}` : text;
}

export function mapAnswersForDocument(answers: DiscoveryAnswers, queue: QuestionId[]): Record<string, string> {
  const mapped: Record<string, string[]> = {
    business_context: [],
    category: [],
    scope: [],
    requirements: [],
    budget: [],
    timeline: [],
    governance: [],
    evaluation: [],
    notes: []
  };
  for (const questionId of queue) {
    const question = getQuestion(questionId);
    const answer = answers[questionId];
    if (!answer || answer.skipped || !answer.value.trim()) continue;
    mapped[question.field].push(`${question.label}: ${answer.value.trim()}`);
  }
  return Object.fromEntries(Object.entries(mapped).map(([key, values]) => [key, values.join("\n")]));
}

export function nextUnansweredIndex(queue: QuestionId[], answers: DiscoveryAnswers, startIndex: number): number {
  for (let index = startIndex; index < queue.length; index += 1) {
    if (!answers[queue[index]]) return index;
  }
  return queue.length;
}

export function stageProgress(queue: QuestionId[], answers: DiscoveryAnswers): Array<{ stageId: StageId; label: string; answered: number; total: number }> {
  return stages.map(([stageId, label]) => {
    const stageQuestions = queue.filter((id) => getQuestion(id).stageId === stageId);
    const answered = stageQuestions.filter((id) => Boolean(answers[id])).length;
    return { stageId, label, answered, total: stageQuestions.length };
  });
}

export function documentTitleFromAnswers(documentAnswers: Record<string, string>): string {
  const category = documentAnswers.category?.split("\n")[0]?.replace(/^.*?:\s*/, "") || "Procurement";
  return `Cahier des charges - ${category}`;
}

function q(
  id: QuestionId,
  stageId: StageId,
  label: string,
  required: boolean,
  question: string,
  placeholder: string,
  weight: number,
  field: DiscoveryQuestion["field"],
  validator?: DiscoveryQuestion["validator"]
): DiscoveryQuestion {
  return { id, stageId, stageLabel: stageLabel(stageId), label, required, question, placeholder, weight, field, validator };
}

function makeFollowUp(parent: DiscoveryQuestion, suffix: string, question: string): DiscoveryQuestion {
  return q(`${parent.id}_${suffix}`, parent.stageId, `${parent.label} clarification`, false, question, "Provide concrete details, constraints, figures, examples, and acceptance evidence.", 0, parent.field, parent.validator);
}

function isAnsweredOrSkipped(answer: DiscoveryAnswer | undefined): boolean {
  return Boolean(answer && (answer.skipped || answer.value.trim()));
}

function deduplicateQuestions(questions: DiscoveryQuestion[]): DiscoveryQuestion[] {
  const seen = new Set<QuestionId>();
  return questions.filter((question) => {
    if (seen.has(question.id)) return false;
    seen.add(question.id);
    return true;
  });
}

function isVague(value: string): boolean {
  return value.length < 24 || /^(yes|no|n\/a|unknown|to be confirmed|not sure|maybe|ok)$/i.test(value);
}

function hasCurrencyAmount(value: string): boolean {
  return /\d/.test(value) && /\b(MAD|USD|EUR|GBP|dollars?|euros?|dirhams?)\b/i.test(value);
}

function hasTimelineSignal(value: string): boolean {
  return /\d/.test(value) || /\b(before|after|within|days?|weeks?|months?|year|quarter|Q[1-4]|deadline|milestone)\b/i.test(value);
}

function evaluationWeightTotal(value: string): number | null {
  const matches = [...value.matchAll(/(\d+(?:\.\d+)?)\s*%/g)];
  if (!matches.length) return null;
  return Math.round(matches.reduce((total, item) => total + Number(item[1]), 0));
}

function isUnknown(value: string): boolean {
  return /\b(unknown|not known|not confirmed|to be confirmed|tbd|not available|not defined|a confirmer|inconnu)\b/i.test(value);
}
