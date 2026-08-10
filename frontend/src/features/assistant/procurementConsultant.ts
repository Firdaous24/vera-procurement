import {
  calculateCompleteness,
  getQuestion,
  stageProgress,
  validateDiscoveryReadiness,
  type DiscoveryAnswers,
  type DiscoveryQuestion,
  type QuestionId,
  type StageId
} from "./interviewDiscovery";

export type ProcurementKnowledgeItem = {
  id: string;
  title: string;
  category: string;
  recommendation: string;
  rationale: string;
};

export type ConsultantIssue = {
  id: string;
  severity: "high" | "medium" | "low";
  title: string;
  why: string;
  impact: string;
  recommendation: string;
  relatedQuestionId?: QuestionId;
};

export type DraftRequirement = {
  id: string;
  title: string;
  statement: string;
  sourceQuestionIds: QuestionId[];
};

export type ProcurementRisk = {
  id: string;
  title: string;
  description: string;
  probability: "low" | "medium" | "high";
  impact: "low" | "medium" | "high";
  mitigation: string;
  owner: string;
};

export type ProcurementAssumption = {
  id: string;
  statement: string;
  reason: string;
  validationNeeded: boolean;
};

export type EvaluationCriterionProposal = {
  criterion: string;
  weight: number;
  rationale: string;
};

export type ClauseRecommendation = {
  clause: string;
  rationale: string;
};

export type QualitySection = {
  stageId: StageId;
  label: string;
  score: number;
  recommendation: string;
};

export type ProcurementReview = {
  ready: boolean;
  strengths: string[];
  weaknesses: string[];
  missingInformation: string[];
  recommendations: string[];
};

export type ConsultantInsights = {
  category: string;
  nextQuestionId: QuestionId | null;
  nextQuestionReason: string;
  knowledge: ProcurementKnowledgeItem[];
  issues: ConsultantIssue[];
  requirements: DraftRequirement[];
  risks: ProcurementRisk[];
  assumptions: ProcurementAssumption[];
  evaluationMatrix: EvaluationCriterionProposal[];
  clauses: ClauseRecommendation[];
  qualitySections: QualitySection[];
  readiness: number;
  review: ProcurementReview;
};

const CATEGORY_KNOWLEDGE: Record<string, ProcurementKnowledgeItem[]> = {
  laptop: [
    {
      id: "KN-LAPTOP-WARRANTY",
      title: "Laptop warranty baseline",
      category: "Laptop Procurement",
      recommendation: "Use a minimum three-year on-site warranty with next-business-day replacement.",
      rationale: "Enterprise laptop fleets usually need predictable lifecycle support and fast replacement to reduce user downtime."
    },
    {
      id: "KN-LAPTOP-ASSET",
      title: "Asset tagging and inventory",
      category: "Laptop Procurement",
      recommendation: "Require asset tagging, serial-number inventory, and delivery notes per site.",
      rationale: "This improves receipt control, insurance tracking, IT asset management, and acceptance evidence."
    },
    {
      id: "KN-LAPTOP-SECURITY",
      title: "Endpoint security baseline",
      category: "Laptop Procurement",
      recommendation: "Require Windows 11 Pro, TPM 2.0, disk encryption readiness, MDM compatibility, and secure disposal options.",
      rationale: "Laptop procurements create endpoint security exposure unless security configuration and lifecycle controls are explicit."
    }
  ],
  cloud: [
    {
      id: "KN-CLOUD-GDPR",
      title: "Cloud data protection",
      category: "Cloud Services",
      recommendation: "Require GDPR/RGPD terms, data residency, processor obligations, encryption, and audit evidence.",
      rationale: "Cloud services may process sensitive or personal data and need contractual controls before onboarding."
    },
    {
      id: "KN-CLOUD-SLA",
      title: "Cloud continuity baseline",
      category: "Cloud Services",
      recommendation: "Require availability SLA, backup, recovery objectives, incident notification, and exit assistance.",
      rationale: "Operational continuity depends on measurable commitments and recoverability evidence."
    }
  ],
  cybersecurity: [
    {
      id: "KN-SEC-IMPLEMENTATION",
      title: "Cybersecurity platform deployment",
      category: "Cybersecurity Software",
      recommendation: "Require implementation planning, administrator training, support SLA, and tuning period.",
      rationale: "Security tools often fail when onboarding, alert tuning, and operating model responsibilities are unclear."
    }
  ],
  consulting: [
    {
      id: "KN-CONSULTING-DELIVERABLES",
      title: "Consulting deliverables",
      category: "Consulting Services",
      recommendation: "Define deliverables, profiles, seniority, acceptance criteria, knowledge transfer, and replacement rules.",
      rationale: "Consulting quality depends on people, methodology, and measurable outputs rather than only daily rates."
    }
  ],
  generic: [
    {
      id: "KN-GEN-EVAL",
      title: "Balanced evaluation model",
      category: "General Procurement",
      recommendation: "Keep price, technical quality, delivery, support, and compliance as separately weighted criteria.",
      rationale: "A balanced model prevents the award decision from being driven by price alone when quality and risk matter."
    }
  ]
};

export function buildConsultantInsights(
  answers: DiscoveryAnswers,
  queue: QuestionId[],
  currentQuestionId: QuestionId | null
): ConsultantInsights {
  const category = inferProcurementCategory(answers, queue);
  const knowledge = retrieveProcurementKnowledge(category);
  const issues = detectReasoningIssues(answers, queue, category);
  const requirements = draftProgressiveRequirements(answers, queue, category, knowledge);
  const risks = buildRiskRegister(answers, queue, category, issues);
  const assumptions = buildAssumptions(answers, queue);
  const evaluationMatrix = suggestEvaluationMatrix(answers, queue, category);
  const clauses = recommendClauses(category);
  const qualitySections = buildQualityDashboard(answers, queue);
  const readiness = calculateReadiness(qualitySections, issues);
  const review = reviewProcurementBrief(answers, queue, qualitySections, issues, risks, assumptions);
  const next = selectNextBestQuestion(answers, queue, currentQuestionId, qualitySections, issues);

  return {
    category,
    nextQuestionId: next.questionId,
    nextQuestionReason: next.reason,
    knowledge,
    issues,
    requirements,
    risks,
    assumptions,
    evaluationMatrix,
    clauses,
    qualitySections,
    readiness,
    review
  };
}

export function selectNextBestQuestion(
  answers: DiscoveryAnswers,
  queue: QuestionId[],
  currentQuestionId: QuestionId | null,
  qualitySections: QualitySection[],
  issues: ConsultantIssue[]
): { questionId: QuestionId | null; reason: string } {
  const unanswered = queue.filter((questionId) => !answers[questionId]);
  if (!unanswered.length) return { questionId: null, reason: "All discovery questions have been addressed." };

  const issueTarget = issues.find((issue) => issue.relatedQuestionId && unanswered.includes(issue.relatedQuestionId));
  if (issueTarget?.relatedQuestionId) {
    return {
      questionId: issueTarget.relatedQuestionId,
      reason: `Highest value question because it resolves: ${issueTarget.title}.`
    };
  }

  const weakStage = [...qualitySections]
    .filter((section) => section.score < 90)
    .sort((a, b) => a.score - b.score)[0];
  const stageCandidate = weakStage
    ? unanswered.find((questionId) => getQuestion(questionId).stageId === weakStage.stageId)
    : null;
  if (stageCandidate) {
    return {
      questionId: stageCandidate,
      reason: `Highest value question because ${weakStage.label} is currently the weakest section.`
    };
  }

  const currentIndex = currentQuestionId ? queue.indexOf(currentQuestionId) : -1;
  const nextSequential = queue.find((questionId, index) => index > currentIndex && !answers[questionId]) ?? unanswered[0];
  return { questionId: nextSequential, reason: "Next unanswered question with the best remaining information value." };
}

export function generateConsultantPrompt(question: DiscoveryQuestion, insights: ConsultantInsights): string {
  const knowledge = insights.knowledge[0];
  if (question.id === "supplier_evaluation_primary" && insights.evaluationMatrix.length) {
    const proposal = insights.evaluationMatrix.map((item) => `${item.criterion} ${item.weight}%`).join(", ");
    return `Based on this procurement category, I recommend this evaluation matrix: ${proposal}. Should we use it or adjust the weights?`;
  }
  if (knowledge && question.id === "operations_primary") {
    return `${knowledge.recommendation} Would you like to use this warranty baseline, adapt it, or specify another warranty requirement?`;
  }
  if (knowledge && question.id === "supplier_evaluation_primary") {
    return `${knowledge.recommendation} Which mandatory criteria should eliminate non-compliant offers?`;
  }
  if (insights.nextQuestionReason.includes(question.stageLabel)) {
    return `${question.question} I am asking this now because ${insights.nextQuestionReason.toLowerCase()}`;
  }
  return question.question;
}

export function formatConsultantUpdate(insights: ConsultantInsights): string {
  const parts: string[] = [];
  if (insights.issues.length) {
    parts.push(`I detected ${insights.issues.length} procurement issue(s), including: ${insights.issues[0].title}.`);
  }
  if (insights.requirements.length) {
    parts.push(`I have drafted ${insights.requirements.length} requirement(s) progressively.`);
  }
  if (insights.risks.length) {
    parts.push(`The live risk register contains ${insights.risks.length} risk(s).`);
  }
  if (insights.assumptions.length) {
    parts.push(`${insights.assumptions.length} assumption(s) are being tracked for review.`);
  }
  return parts.join(" ");
}

function inferProcurementCategory(answers: DiscoveryAnswers, queue: QuestionId[]): string {
  const text = allAnsweredText(answers, queue);
  if (/\blaptops?\b|notebook|ordinateurs?|pc\b/i.test(text)) return "laptop";
  if (/\bcloud|saas|subscription|hosting|azure|aws\b/i.test(text)) return "cloud";
  if (/\bcyber|security|soc|siem|endpoint|firewall|edr\b/i.test(text)) return "cybersecurity";
  if (/\bconsulting|audit|advisory|training|expert\b/i.test(text)) return "consulting";
  return "generic";
}

function retrieveProcurementKnowledge(category: string): ProcurementKnowledgeItem[] {
  return [...(CATEGORY_KNOWLEDGE[category] ?? []), ...CATEGORY_KNOWLEDGE.generic].slice(0, 4);
}

function detectReasoningIssues(
  answers: DiscoveryAnswers,
  queue: QuestionId[],
  category: string
): ConsultantIssue[] {
  const issues: ConsultantIssue[] = validateDiscoveryReadiness(answers, queue).slice(0, 4).map((issue, index) => ({
    id: `ISS-MISSING-${index + 1}`,
    severity: "high",
    title: issue.message,
    why: "A mandatory procurement input is missing or invalid.",
    impact: "The specification may be incomplete, difficult to evaluate, or vulnerable to supplier clarification disputes.",
    recommendation: "Collect this information before generation.",
    relatedQuestionId: issue.questionId
  }));
  const quantity = valueFor("scope_primary", answers);
  const budget = valueFor("commercial_primary", answers);
  const deadline = valueFor("project_execution_primary", answers);
  if (category === "laptop" && quantity && budget) {
    const units = firstNumber(quantity);
    const amount = firstNumber(budget);
    if (units && amount && amount / units < 4000) {
      issues.push({
        id: "ISS-BUDGET-LAPTOP",
        severity: "high",
        title: "Budget may be unrealistic for enterprise laptops.",
        why: "The estimated unit budget appears low for business-grade laptops with warranty and accessories.",
        impact: "Suppliers may submit non-compliant devices or the tender may fail due to insufficient budget.",
        recommendation: "Confirm the budget ceiling, exclude taxes clearly, or reduce scope/options.",
        relatedQuestionId: "commercial_primary"
      });
    }
  }
  if (deadline && /\b([1-9]|1[0-4])\s*(days?|jours?)\b/i.test(deadline)) {
    issues.push({
      id: "ISS-SHORT-DEADLINE",
      severity: "medium",
      title: "Delivery timeline may be too short.",
      why: "Very short deadlines reduce competition and increase non-compliance risk.",
      impact: "The organization may receive fewer offers or pay a premium for urgent delivery.",
      recommendation: "Confirm whether partial delivery, phased rollout, or stock availability evidence is acceptable.",
      relatedQuestionId: "project_execution_primary"
    });
  }
  const scoring = valueFor("supplier_evaluation_primary", answers);
  if (scoring && /price\s*[:=]?\s*(5[5-9]|[6-9]\d)%/i.test(scoring)) {
    issues.push({
      id: "ISS-PRICE-OVERWEIGHT",
      severity: "medium",
      title: "Evaluation model may overweight price.",
      why: "A price-dominant matrix can underweight quality, warranty, delivery, and risk.",
      impact: "The selected supplier may be cheaper but weaker operationally.",
      recommendation: "Consider a balanced model with technical, support, delivery, and sustainability criteria.",
      relatedQuestionId: "supplier_evaluation_primary"
    });
  }
  return uniqueById(issues);
}

function draftProgressiveRequirements(
  answers: DiscoveryAnswers,
  queue: QuestionId[],
  category: string,
  knowledge: ProcurementKnowledgeItem[]
): DraftRequirement[] {
  const text = allAnsweredText(answers, queue);
  const requirements: DraftRequirement[] = [];
  if (/windows\s*11|windows/i.test(text)) {
    requirements.push(req("REQ-001", "Operating system", "The supplier shall provide devices delivered with Windows 11 Pro pre-installed and properly licensed.", ["functional_requirements_primary", "scope_primary"]));
  }
  if (/dock|station/i.test(text)) {
    requirements.push(req("REQ-002", "Docking stations", "Each laptop shall include one compatible docking station suitable for enterprise desk use.", ["scope_primary", "scope_primary_laptop_accessories"]));
  }
  if (/warranty|garantie|3[-\s]?year|three-year|next business day/i.test(text) || category === "laptop") {
    requirements.push(req("REQ-003", "Warranty", "The supplier shall provide a minimum three-year warranty with next-business-day support or replacement commitment.", ["operations_primary", "commercial_primary"]));
  }
  if (/vpn|endpoint|encryption|tpm|security|mfa|sso/i.test(text)) {
    requirements.push(req("REQ-004", "Security baseline", "The proposed solution shall support enterprise security controls, including encryption, authentication, endpoint protection, and auditability where applicable.", ["security_primary", "technical_requirements_primary"]));
  }
  if (/delivery|site|Casablanca|Rabat|location/i.test(text)) {
    requirements.push(req("REQ-005", "Delivery and acceptance", "The supplier shall deliver to all specified sites and provide delivery notes, serial numbers, and acceptance evidence.", ["scope_primary", "project_execution_primary"]));
  }
  for (const item of knowledge.slice(0, 2)) {
    requirements.push(req(`REQ-KN-${requirements.length + 1}`, item.title, item.recommendation, []));
  }
  return uniqueById(requirements).slice(0, 8);
}

function buildRiskRegister(
  answers: DiscoveryAnswers,
  queue: QuestionId[],
  category: string,
  issues: ConsultantIssue[]
): ProcurementRisk[] {
  const text = allAnsweredText(answers, queue);
  const risks: ProcurementRisk[] = issues.map((issue, index) => ({
    id: `RISK-ISS-${index + 1}`,
    title: issue.title,
    description: issue.impact,
    probability: issue.severity === "high" ? "high" : "medium",
    impact: issue.severity === "low" ? "medium" : "high",
    mitigation: issue.recommendation,
    owner: "Procurement team"
  }));
  if (/single supplier|incumbent|one supplier/i.test(text)) {
    risks.push(risk("RISK-SINGLE-SUPPLIER", "Single supplier dependency", "The procurement may depend on one supplier or incumbent knowledge.", "medium", "high", "Invite alternative suppliers and require comparable references.", "Procurement team"));
  }
  if (category === "cloud" || /gdpr|rgpd|personal data|sensitive data|data residency/i.test(text)) {
    risks.push(risk("RISK-DATA", "Data protection risk", "The purchase may involve sensitive or personal data processing.", "medium", "high", "Require GDPR clauses, data residency, encryption, audit logs, and processor commitments.", "Legal and security teams"));
  }
  if (/deadline|within\s+\d+\s+days|30 days|urgent|as soon/i.test(text)) {
    risks.push(risk("RISK-DELIVERY", "Delivery risk", "The requested timeline may constrain supplier competition or stock availability.", "medium", "medium", "Ask suppliers for stock evidence, delivery plan, and partial-delivery options.", "Procurement team"));
  }
  return uniqueById(risks).slice(0, 8);
}

function buildAssumptions(answers: DiscoveryAnswers, queue: QuestionId[]): ProcurementAssumption[] {
  const assumptions: ProcurementAssumption[] = [];
  for (const questionId of queue) {
    const question = getQuestion(questionId);
    const answer = answers[questionId];
    if (!answer?.skipped) continue;
    assumptions.push({
      id: `ASM-${questionId.toUpperCase()}`,
      statement: `${question.label} will be confirmed before tender publication or treated as supplier-proposed.`,
      reason: "The user skipped this optional information during discovery.",
      validationNeeded: true
    });
  }
  if (!valueFor("commercial_primary", answers)) {
    assumptions.push({
      id: "ASM-BUDGET",
      statement: "Budget will be confirmed before tender publication.",
      reason: "No approved budget ceiling has been provided yet.",
      validationNeeded: true
    });
  }
  if (!valueFor("scope_primary", answers)) {
    assumptions.push({
      id: "ASM-DEPLOYMENT",
      statement: "The supplier shall propose a deployment methodology compatible with the stated scope and timeline.",
      reason: "Deployment model is not yet fully specified.",
      validationNeeded: true
    });
  }
  return uniqueById(assumptions).slice(0, 8);
}

function suggestEvaluationMatrix(
  answers: DiscoveryAnswers,
  queue: QuestionId[],
  category: string
): EvaluationCriterionProposal[] {
  const scoring = valueFor("supplier_evaluation_primary", answers);
  if (scoring) {
    const parsed = parseEvaluationWeights(scoring);
    if (parsed.length) return parsed;
  }
  if (category === "laptop") {
    return [
      { criterion: "Technical quality", weight: 40, rationale: "Device performance, security baseline, compatibility, and conformity." },
      { criterion: "Price", weight: 30, rationale: "Total acquisition cost including options and delivery." },
      { criterion: "Warranty", weight: 15, rationale: "Lifecycle support and replacement commitment." },
      { criterion: "Delivery", weight: 10, rationale: "Stock availability and site delivery reliability." },
      { criterion: "Sustainability", weight: 5, rationale: "Energy efficiency, packaging, and lifecycle considerations." }
    ];
  }
  if (category === "cloud") {
    return [
      { criterion: "Security and compliance", weight: 30, rationale: "Data protection, certifications, and auditability." },
      { criterion: "Functional fit", weight: 25, rationale: "Coverage of business use cases." },
      { criterion: "SLA and continuity", weight: 20, rationale: "Availability, backup, recovery, and support." },
      { criterion: "Price", weight: 20, rationale: "Subscription and total cost transparency." },
      { criterion: "Scalability", weight: 5, rationale: "Ability to grow with usage." }
    ];
  }
  return [
    { criterion: "Technical quality", weight: 35, rationale: "Compliance with specification and quality of approach." },
    { criterion: "Price", weight: 30, rationale: "Total cost and pricing transparency." },
    { criterion: "Supplier experience", weight: 15, rationale: "Comparable references and delivery capability." },
    { criterion: "Delivery and planning", weight: 10, rationale: "Realistic schedule and implementation plan." },
    { criterion: "Support and risk", weight: 10, rationale: "Support model, warranty, and risk mitigation." }
  ];
}

function recommendClauses(category: string): ClauseRecommendation[] {
  const common = [
    clause("Submission compliance", "Ensures suppliers provide a complete, comparable, and auditable offer."),
    clause("Acceptance testing", "Defines how conformity will be verified before payment or go-live."),
    clause("Confidentiality", "Protects procurement, commercial, and operational information.")
  ];
  if (category === "laptop") {
    return [
      clause("Warranty and replacement", "Enterprise hardware requires clear support and replacement commitments."),
      clause("Asset tagging", "Serial-number traceability supports inventory control and acceptance."),
      clause("Secure data wiping", "Lifecycle operations must protect organizational data."),
      clause("Software licensing", "Pre-installed software must be properly licensed and auditable."),
      ...common
    ];
  }
  if (category === "cloud") {
    return [
      clause("GDPR and data residency", "Cloud processing requires legal and location controls."),
      clause("Availability SLA", "Service continuity must be measurable."),
      clause("Backup and disaster recovery", "Recovery obligations must be explicit."),
      clause("Exit assistance", "Prevents lock-in at contract end."),
      ...common
    ];
  }
  return common;
}

function buildQualityDashboard(answers: DiscoveryAnswers, queue: QuestionId[]): QualitySection[] {
  return stageProgress(queue, answers).map((stage) => {
    const stageQuestionIds = queue.filter((id) => getQuestion(id).stageId === stage.stageId);
    const score = calculateCompleteness(answers, stageQuestionIds);
    return {
      stageId: stage.stageId,
      label: stage.label,
      score,
      recommendation:
        score >= 90
          ? "Strong enough for drafting."
          : score >= 70
            ? "Add detail to improve tender precision."
            : "Needs targeted clarification before generation."
    };
  });
}

function calculateReadiness(qualitySections: QualitySection[], issues: ConsultantIssue[]): number {
  const average = qualitySections.length
    ? Math.round(qualitySections.reduce((total, section) => total + section.score, 0) / qualitySections.length)
    : 0;
  const penalty = Math.min(20, issues.filter((issue) => issue.severity === "high").length * 5);
  return Math.max(0, Math.min(100, average - penalty));
}

function reviewProcurementBrief(
  answers: DiscoveryAnswers,
  queue: QuestionId[],
  qualitySections: QualitySection[],
  issues: ConsultantIssue[],
  risks: ProcurementRisk[],
  assumptions: ProcurementAssumption[]
): ProcurementReview {
  const strengths = qualitySections
    .filter((section) => section.score >= 90)
    .slice(0, 4)
    .map((section) => `${section.label} is well covered.`);
  const weaknesses = qualitySections
    .filter((section) => section.score < 80)
    .slice(0, 4)
    .map((section) => `${section.label} needs more detail.`);
  const missingInformation = validateDiscoveryReadiness(answers, queue).map((issue) => issue.message);
  const recommendations = [
    ...issues.slice(0, 3).map((issue) => issue.recommendation),
    ...risks.slice(0, 2).map((riskItem) => riskItem.mitigation),
    ...assumptions.slice(0, 2).map((assumption) => `Validate assumption: ${assumption.statement}`)
  ];
  return {
    ready: missingInformation.length === 0 && qualitySections.every((section) => section.score >= 70),
    strengths: strengths.length ? strengths : ["The discovery is progressively structuring the procurement need."],
    weaknesses,
    missingInformation,
    recommendations: uniqueStrings(recommendations).slice(0, 6)
  };
}

function allAnsweredText(answers: DiscoveryAnswers, queue: QuestionId[]): string {
  return queue.map((id) => answers[id]?.value ?? "").join("\n");
}

function valueFor(questionId: QuestionId, answers: DiscoveryAnswers): string {
  return answers[questionId]?.value ?? "";
}

function firstNumber(text: string): number | null {
  const match = text.replace(/,/g, "").match(/\d+(?:\.\d+)?/);
  return match ? Number(match[0]) : null;
}

function req(id: string, title: string, statement: string, sourceQuestionIds: QuestionId[]): DraftRequirement {
  return { id, title, statement, sourceQuestionIds };
}

function risk(
  id: string,
  title: string,
  description: string,
  probability: ProcurementRisk["probability"],
  impact: ProcurementRisk["impact"],
  mitigation: string,
  owner: string
): ProcurementRisk {
  return { id, title, description, probability, impact, mitigation, owner };
}

function clause(clauseTitle: string, rationale: string): ClauseRecommendation {
  return { clause: clauseTitle, rationale };
}

function parseEvaluationWeights(value: string): EvaluationCriterionProposal[] {
  const matches = [...value.matchAll(/([A-Za-zÀ-ÿ\s-]+?)\s*(\d+(?:\.\d+)?)\s*%/g)];
  return matches.map((match) => ({
    criterion: match[1].replace(/[,;]$/, "").trim() || "Criterion",
    weight: Number(match[2]),
    rationale: "User-provided evaluation weighting."
  }));
}

function uniqueById<T extends { id: string }>(items: T[]): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    if (seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  });
}

function uniqueStrings(items: string[]): string[] {
  return [...new Set(items.filter(Boolean))];
}
