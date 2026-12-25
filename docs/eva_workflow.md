# VERA Workflow

## 1. Objective Of The Workflow

The VERA workflow describes how an intelligent procurement assistant supports the full procurement cycle, from the first expression of a purchasing need to the final human award decision.

VERA is designed to help users structure purchasing needs, retrieve relevant Knowledge Base content, draft specification documents, analyze supplier responses, compare offers, and prepare justified recommendations. VERA remains a decision-support assistant. It does not replace the procurement team, legal reviewers, technical reviewers, or the final human decision-maker.

## 2. Main Actors

| Actor | Role |
| --- | --- |
| Requesting department | Expresses the business need, provides context, validates functional requirements, and confirms whether the specification reflects the need. |
| Procurement team | Manages the procurement process, reviews tender documents, launches calls for tenders, coordinates suppliers, and prepares the award process. |
| VERA agent | Asks structured questions, retrieves relevant KB content, drafts procurement artifacts, extracts supplier response data, evaluates offers, ranks suppliers, and prepares recommendations. |
| Suppliers | Receive tender invitations, submit technical and financial responses, answer clarification requests, and provide required documents. |
| Human decision-maker | Reviews VERA's recommendation, validates risks and trade-offs, and makes the final procurement decision. |

## 3. End-To-End Workflow Steps

| Step | Description | Main Inputs | Main Outputs |
| --- | --- | --- | --- |
| 1. User expresses a purchasing need | The requesting department describes what must be purchased, why it is needed, expected timing, budget, and constraints. | Business need, department, budget, timeline, category hints | Initial purchasing need draft |
| 2. VERA asks interactive questions | VERA asks follow-up questions to clarify scope, quantities, users, locations, technical constraints, service expectations, and success criteria. | Initial need draft, missing fields | Completed purchasing need profile |
| 3. VERA retrieves relevant templates from the Knowledge Base | VERA searches the KB for matching categories, previous specifications, specification templates, clauses, evaluation grids, and tender process references. | Purchasing need profile, KB records | Candidate templates, clauses, grids, and references |
| 4. VERA suggests required elements | VERA proposes mandatory and recommended requirements, administrative clauses, technical clauses, supplier response format, attachments, and evaluation criteria. | Retrieved KB content, purchasing need profile | Suggested tender structure and requirements |
| 5. VERA generates the specifications document | VERA drafts a structured specifications document using the selected template, requirements, clauses, and evaluation model. | Validated need profile, selected template, selected clauses | Draft specifications document |
| 6. Human validates the specifications document | The requesting department, procurement team, and relevant reviewers check the draft for correctness, completeness, feasibility, and compliance. | Draft specifications document | Approved or revised specifications document |
| 7. Procurement team launches the call for tenders | The procurement team publishes or sends the tender package to selected suppliers according to the procurement process. | Approved specifications, supplier list, tender instructions | Launched call for tenders |
| 8. Supplier responses are received by email | Suppliers submit technical offers, financial offers, compliance matrices, certificates, and supporting documents through the procurement mailbox. | Tender invitation, supplier submissions | Supplier response emails and attachments |
| 9. VERA monitors the procurement mailbox | VERA identifies tender-related emails, detects supplier submissions, tracks deadlines, and flags missing or late responses. | Procurement mailbox, tender metadata | Organized response intake log |
| 10. VERA extracts key information from supplier responses | VERA extracts supplier ID, tender ID, price, currency, delivery time, warranty, compliance level, documents, strengths, weaknesses, missing documents, and risks. | Supplier emails, attachments, tender requirements | Structured supplier response records |
| 11. VERA evaluates offers using criteria | VERA applies the relevant evaluation grid and scoring criteria, checks mandatory requirements, and highlights non-compliance or clarification needs. | Supplier response records, evaluation grid, scoring criteria | Evaluation results and evidence |
| 12. VERA ranks suppliers | VERA compares technical scores, financial scores, compliance status, delivery, warranty, risks, and missing documents. | Evaluation results | Supplier ranking |
| 13. VERA generates a justified recommendation | VERA prepares a recommendation explaining the preferred supplier, ranking logic, trade-offs, risks, missing documents, and conditions for award. | Supplier ranking, evaluation evidence, selection rules | Draft recommendation report |
| 14. Human makes the final decision | The decision-maker reviews VERA's analysis, may request clarifications, and approves, rejects, negotiates, or relaunches the tender. | Draft recommendation, risks, procurement governance | Final human decision |

## 4. Human Validation Points

Human validation is required at several points:

- before finalizing the purchasing need;
- before approving the specifications document;
- before launching the call for tenders;
- before rejecting a supplier for non-compliance;
- before sending clarification requests where the answer may affect fairness or scope;
- before accepting VERA's scoring and ranking;
- before issuing an award notification or rejection email;
- before signing any contract or purchase order.

## 5. Inputs And Outputs By Workflow Stage

| Stage | Inputs | Outputs |
| --- | --- | --- |
| Need intake | Free-text request, department, budget, expected timeline, constraints | Structured purchasing need |
| Clarification | VERA questions, user answers, missing need fields | Complete need profile |
| KB retrieval | Need profile, categories, templates, clauses, evaluation grids, previous specifications | Relevant procurement knowledge package |
| Specification drafting | Knowledge package, selected template, requirements | Draft specifications document |
| Specification validation | Draft document, reviewer comments | Approved specifications document |
| Tender launch | Approved specifications, supplier list, process rules | Tender invitation and tender package |
| Response intake | Supplier emails, attachments, submission deadline | Response register |
| Information extraction | Supplier response documents, tender requirements | Structured supplier response data |
| Evaluation | Response data, scoring criteria, selection rules | Scored offers and compliance findings |
| Recommendation | Scores, risks, ranking, missing documents | Justified recommendation |
| Final decision | Recommendation, governance rules, human judgment | Award, negotiation, rejection, or relaunch decision |

## 6. Future LangGraph Nodes

The workflow can later be represented as LangGraph nodes. These nodes are conceptual only and are not implemented in this phase.

| Future Node | Purpose |
| --- | --- |
| `NeedIntakeNode` | Capture the initial purchasing need and normalize it into a structured format. |
| `ClarificationQuestionNode` | Ask interactive questions to complete missing or ambiguous need information. |
| `KnowledgeRetrievalNode` | Retrieve relevant categories, templates, clauses, evaluation grids, previous specifications, and email examples from the KB. |
| `RequirementSuggestionNode` | Suggest administrative, technical, commercial, and evaluation elements. |
| `SpecificationDraftingNode` | Generate the draft specifications document. |
| `SpecificationReviewNode` | Route the draft to human validation and collect review decisions. |
| `TenderLaunchSupportNode` | Prepare tender package metadata for procurement team launch. |
| `MailboxMonitoringNode` | Monitor the procurement mailbox for tender-related supplier emails. |
| `SupplierResponseExtractionNode` | Extract structured offer data from emails and attachments. |
| `ComplianceScreeningNode` | Check mandatory requirements and missing documents. |
| `OfferEvaluationNode` | Apply evaluation grids and scoring criteria. |
| `SupplierRankingNode` | Rank supplier responses using evaluation results. |
| `RecommendationGenerationNode` | Generate a justified recommendation with risks and conditions. |
| `HumanDecisionNode` | Pause automation and record the final human decision. |

## 7. Decision-Support Principle

VERA supports procurement decisions by improving structure, retrieval, drafting, extraction, comparison, and explanation. It must not independently award contracts, reject suppliers, approve specifications, or send legally significant communications without human validation.

Final authority remains with the appropriate human decision-maker and the organization's procurement governance process.
