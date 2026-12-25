# VERA Agents Architecture

This document describes VERA's agent architecture. The backend LangGraph workflows remain the authoritative API workflows, while the Procurement Assistant frontend now includes a first internal multi-agent discovery orchestrator for stateful procurement interviews. That frontend orchestrator is designed to migrate cleanly to LangGraph later.

## Agent Overview

VERA can be implemented as a coordinated set of specialized agents under a LangGraph orchestrator. Each agent has a narrow procurement responsibility and exchanges structured state with the workflow.

| Agent | Primary Role |
| --- | --- |
| Need Intake Agent | Structures purchasing needs and asks clarification questions. |
| Knowledge Retrieval Agent | Retrieves relevant KB, graph, and precedent information. |
| Specification Drafting Agent | Drafts specification documents from templates, clauses, and need context. |
| Tender Support Agent | Prepares tender launch support material and communication drafts. |
| Mailbox Intake Agent | Monitors procurement mailbox and classifies tender-related emails. |
| Supplier Response Extraction Agent | Extracts structured supplier response data from emails and attachments. |
| Supplier Evaluation Agent | Checks compliance and applies evaluation criteria. |
| Recommendation Agent | Produces supplier ranking and justified recommendations. |
| Human Validation Agent | Manages human review checkpoints and validation outcomes. |
| Audit And Traceability Agent | Records evidence, decisions, graph references, and explainability metadata. |
| Enterprise AI Brain | Coordinates contextual retrieval, dynamic prompt construction, section-by-section writing, AI critic review, learning objects, explainability, quality scoring, and reporting. |

## Implemented Enterprise AI Brain

The backend Enterprise AI Brain is implemented under `src/ai_brain/`. It complements the procurement session orchestrator by adding AI-facing procurement intelligence:

| Function | Responsibility |
| --- | --- |
| Contextual retrieval | Runs GraphRAG retrieval for whole-session or focused section queries, with deterministic fallback when unavailable. |
| Dynamic prompt builder | Builds prompts from session memory, evidence, risks, assumptions, requirements, clauses, and readiness. |
| Specification writer | Generates project context, business need, functional, technical, security, acceptance, evaluation, commercial, and annex sections independently. |
| AI critic | Reviews each section for vague language, missing detail, weak evaluation, and procurement quality. |
| Learning service | Stores structured learning objects in SQLite without modifying Knowledge Base files. |
| Explainability | Explains generated requirements, risks, clauses, or recommendations with evidence references and confidence. |
| Quality dashboard | Scores completeness, consistency, technical, security, commercial, evaluation, legal, risk, and AI review quality. |

## Implemented Procurement Assistant Orchestrator

The first end-user assistant uses `frontend/src/features/assistant/agentOrchestrator.ts` to coordinate specialized internal procurement agents after each confirmed answer. It keeps the existing backend API stable by calling the GraphRAG-backed `POST /eva/analyze-need` endpoint for structured LLM intelligence, while preserving deterministic local fallback through `procurementConsultant.ts`.

Implemented internal agents:

| Agent | Current Responsibility |
| --- | --- |
| `need_analysis` | Updates procurement category, complexity, business context, and completeness signals. |
| `knowledge_retrieval` | Tracks GraphRAG-supported evidence returned by the existing VERA analysis endpoint. |
| `clarification` | Selects the next high-value discovery question and records missing information. |
| `requirement_writer` | Maintains progressive requirement lifecycle records. |
| `risk_analysis` | Maintains the live risk register and risk lifecycle records. |
| `evaluation` | Checks supplier evaluation model quality, including evaluation weight totals. |
| `clause_recommendation` | Maintains recommended procurement clauses with evidence metadata. |
| `quality_review` | Detects blockers, contradictions, readiness gaps, and review status. |
| `specification_assembly` | Represents the final generation gate before document drafting. |

The current dependency graph is:

```mermaid
graph TD
  Need[need_analysis] --> Retrieval[knowledge_retrieval]
  Need --> Clarification[clarification]
  Retrieval --> Clarification
  Need --> Writer[requirement_writer]
  Retrieval --> Writer
  Writer --> Risk[risk_analysis]
  Need --> Risk
  Risk --> Evaluation[evaluation]
  Risk --> Clauses[clause_recommendation]
  Retrieval --> Clauses
  Writer --> Review[quality_review]
  Risk --> Review
  Evaluation --> Review
  Clauses --> Review
  Review --> Assembly[specification_assembly]
```

Routing is incremental. A budget or pricing change reruns commercial/risk/evaluation/review work; a security change reruns retrieval, requirements, risks, clauses, and review; a scope change reruns need analysis, retrieval, requirements, risks, evaluation, and review. Unaffected requirement and risk records are preserved and revised only when their normalized meaning changes.

The frontend shared state is persisted in browser storage as a versioned procurement memory. It survives refresh, navigation, temporary network failure, and retry after provider failure. Each confirmed answer receives an immediate deterministic state update; an abortable LLM refinement may update the same state only if the request version is still current.

The generation gate requires at least 90% readiness, valid mandatory fields, no unresolved high-severity contradictions, evaluation weights totaling 100%, documented scope, timeline and acceptance criteria, confirmed or documented assumptions, and a passed quality review. Blocking reasons are returned explicitly.

## Backend Procurement Session Orchestrator

The backend now includes a persistent, LangGraph-compatible procurement session orchestration layer under `src/procurement/`. It does not replace the existing `/eva/*` LLM workflows; it provides the enterprise session memory, revision control, audit timeline, and authoritative generation gate that the frontend can synchronize with.

Backend session nodes:

| Node | Responsibility |
| --- | --- |
| Session Load Node | Load the persisted session and verify the submitted revision. |
| Need Analysis Node | Infer category, complexity, missing information, and readiness signals. |
| Knowledge Retrieval Node | Attach internal procurement evidence placeholders compatible with future GraphRAG citations. |
| Clarification Planning Node | Identify the next missing question from the backend question queue. |
| Requirement Writer Node | Create or modify requirement lifecycle records without replacing unaffected records. |
| Risk Analysis Node | Create or update risk lifecycle records and preserve previous risk IDs. |
| Evaluation Design Node | Validate supplier evaluation weights and commercial model readiness. |
| Clause Recommendation Node | Recommend administrative and commercial clauses with evidence links. |
| Conflict Detection Node | Detect contradictions such as unrealistic budget versus quantity. |
| Quality Review Node | Update section scores, readiness, missing information, and review status. |
| Human Validation Node | Persist validation checkpoint confirmations with actor, comments, revision, and timestamp. |
| Specification Assembly Node | Assemble a backend specification snapshot only after the generation gate passes. |
| Persistence Node | Persist the full session JSON snapshot and indexed session metadata to SQLite. |
| Audit Node | Append immutable session audit events for answers, skips, agents, checkpoints, blockers, and generation. |

The backend route planner mirrors the frontend routing rules. A stale update is rejected with `409 Conflict` and the current revision; idempotency keys prevent duplicate effects during retries. The current implementation uses deterministic agent functions and validated Pydantic models. Future work can replace individual deterministic agent functions with LLM-backed nodes while keeping the same state and repository contracts.

## Need Intake Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Convert a free-text purchasing request into a structured need profile; identify missing information; ask procurement-specific clarification questions. |
| Inputs | User request, department, budget, timeline, category hints, prior conversation. |
| Outputs | Structured purchasing need, clarification questions, completeness status. |
| Tools | LLM, field validation rules, department/category lookup, future UI form helper. |
| Interactions | Sends structured need to Knowledge Retrieval Agent; receives human answers through the User Interface; pauses through Human Validation Agent when need approval is required. |

## Knowledge Retrieval Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Retrieve relevant categories, templates, clauses, evaluation grids, scoring criteria, previous specifications, supplier examples, and email examples. |
| Inputs | Structured purchasing need, category, keywords, tender context, supplier response context. |
| Outputs | Retrieval package with KB records, graph paths, citations, and relevance notes. |
| Tools | GraphRAG retriever, vector search, graph query interface, JSON KB reader. |
| Interactions | Provides evidence to Specification Drafting Agent, Supplier Evaluation Agent, and Recommendation Agent. |

## Specification Drafting Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Draft specifications using selected templates, clauses, requirements, acceptance criteria, and evaluation logic. |
| Inputs | Structured need, retrieval package, selected template, required clauses, evaluation grid. |
| Outputs | Draft specification document, assumptions list, missing inputs, reviewer checklist. |
| Tools | LLM, template renderer, clause assembler, document formatter, retrieval citations. |
| Interactions | Receives evidence from Knowledge Retrieval Agent; sends drafts to Human Validation Agent; may ask Need Intake Agent for missing details. |

## Tender Support Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Support procurement team preparation for tender launch, including tender package checklist and draft supplier communications. |
| Inputs | Approved specification document, supplier shortlist, tender instructions, procurement process rules. |
| Outputs | Tender launch checklist, invitation email draft, supplier response instructions, deadline metadata. |
| Tools | LLM, email template retrieval, tender process rules, calendar/deadline helper. |
| Interactions | Uses approved specifications from Human Validation Agent; provides tender metadata to Mailbox Intake Agent. |

## Mailbox Intake Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Monitor procurement mailbox, classify emails, detect tender references, track submissions, and identify late or incomplete supplier responses. |
| Inputs | Mailbox messages, attachments, sender metadata, tender ID, deadline metadata. |
| Outputs | Response intake log, classified emails, attachment references, late/missing response flags. |
| Tools | Email provider connector, attachment metadata reader, classification LLM prompt, tender ID matcher. |
| Interactions | Sends supplier submissions to Supplier Response Extraction Agent; escalates ambiguous messages to Human Validation Agent. |

## Supplier Response Extraction Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Extract supplier ID, tender ID, price, currency, delivery time, warranty, compliance level, strengths, weaknesses, missing documents, and risks. |
| Inputs | Supplier emails, attachments, tender requirements, response instructions. |
| Outputs | Structured supplier response record, extraction confidence, missing document list, clarification candidates. |
| Tools | Document parser, LLM extraction prompt, OCR if needed, schema validator, supplier lookup. |
| Interactions | Receives emails from Mailbox Intake Agent; sends structured responses to Supplier Evaluation Agent; routes uncertain extraction to Human Validation Agent. |

## Supplier Evaluation Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Apply mandatory gates, evaluation grids, scoring criteria, compliance checks, and procurement risk analysis. |
| Inputs | Structured supplier responses, tender requirements, evaluation grid, scoring criteria, selection rules. |
| Outputs | Compliance findings, technical score, financial score, weighted score, risk summary, clarification recommendations. |
| Tools | Rule engine, scoring calculator, GraphRAG evidence retrieval, LLM summarizer. |
| Interactions | Receives extracted responses; asks Knowledge Retrieval Agent for relevant criteria and clauses; sends results to Recommendation Agent. |

## Recommendation Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Rank suppliers, explain trade-offs, identify award conditions, and generate justified recommendation reports. |
| Inputs | Evaluation results, supplier rankings, risks, missing documents, selection rules, graph evidence. |
| Outputs | Ranked supplier list, recommendation rationale, award conditions, residual risks, final recommendation draft. |
| Tools | Ranking logic, LLM narrative generator, GraphRAG evidence package, decision template. |
| Interactions | Receives evaluation output from Supplier Evaluation Agent; sends recommendation to Human Validation Agent. |

## Human Validation Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Pause automation at required checkpoints, present artifacts for review, collect human approval/rejection/revision decisions, and update workflow state. |
| Inputs | Draft specifications, clarification requests, evaluation results, recommendation drafts, validation comments. |
| Outputs | Human validation status, reviewer comments, approved artifacts, rejected artifacts, requested changes. |
| Tools | UI review workflow, approval form, audit log writer, notification system. |
| Interactions | Interacts with all agents when human approval is required. |

## Audit And Traceability Agent

| Aspect | Description |
| --- | --- |
| Responsibilities | Maintain traceability between user input, KB records, graph paths, supplier documents, scores, recommendations, and human decisions. |
| Inputs | Workflow state, retrieval citations, extracted records, scoring results, validation decisions. |
| Outputs | Audit trail, evidence map, decision log, graph reference metadata. |
| Tools | State persistence, graph ID logger, document reference store, audit report generator. |
| Interactions | Observes outputs from all agents and supports explainability for human reviewers. |
