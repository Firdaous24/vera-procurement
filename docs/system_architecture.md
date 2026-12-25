# VERA System Architecture

## 1. Overall Architecture Overview

VERA is designed as an intelligent procurement decision-support system. Its purpose is to help procurement teams transform purchasing needs into specifications, retrieve relevant procurement knowledge, analyze supplier responses, rank offers, and generate justified recommendations for human validation.

The current project already contains the Phase 1 Knowledge Base, workflow documentation, backend services, GraphRAG retrieval infrastructure, LangGraph workflows, procurement sessions, tender management, and the first Enterprise AI Brain layer.

At a high level, VERA will follow this architecture:

- a user interacts with VERA through a user interface;
- the LangGraph orchestrator manages the workflow state and routes tasks;
- the procurement agent coordinates need intake, drafting, retrieval, evaluation, and recommendation;
- the Knowledge Base provides structured procurement content;
- GraphRAG retrieves and connects relevant procurement entities;
- the LLM generates questions, summaries, specifications, extraction drafts, and recommendations;
- mailbox integration collects supplier submissions;
- supplier analysis normalizes and scores supplier responses;
- the recommendation engine prepares ranked, justified decision support;
- Microsoft 365 integrations connect VERA to Outlook, SharePoint, OneDrive, Teams, Microsoft Graph, and future Entra ID identity mapping;
- humans validate specifications, supplier evaluation, recommendations, and final decisions.

## 2. Architecture Diagram

```mermaid
flowchart TD
    UI[User Interface] --> LG[LangGraph Orchestrator]
    LG --> PA[Procurement Agent]

    PA --> KB[Knowledge Base]
    PA --> GR[GraphRAG]
    PA --> LLM[LLM]

    GR --> KB
    GR --> KG[(Future Knowledge Graph)]
    GR --> VS[(Future Vector Index)]

    MI[Mailbox Integration] --> SA[Supplier Analysis]
    SA --> KB
    SA --> GR
    SA --> LLM

    PA --> SD[Specification Drafting]
    PA --> RE[Recommendation Engine]
    SA --> RE
    GR --> RE
    LLM --> RE

    SD --> HV1{Human Specification Validation}
    RE --> HV2{Human Award Decision}

    HV1 --> TL[Tender Launch]
    TL --> MI
    HV2 --> OUT[Final Procurement Decision]

    M365[Microsoft 365 Integration Layer] --> MI
    M365 --> SP[SharePoint / OneDrive]
    M365 --> TEAMS[Microsoft Teams]
    M365 --> AUDIT[External Action Audit]
```

## 3. Main Components

| Component | Current Status |
| --- | --- |
| User Interface | Future implementation |
| LangGraph Orchestrator | Future implementation |
| Procurement Agent | Future implementation |
| Knowledge Base | Available from Phase 1 |
| GraphRAG | Future implementation |
| LLM | Future integration |
| Mailbox Integration | Future implementation |
| Supplier Analysis | Future implementation |
| Recommendation Engine | Future implementation |
| Microsoft 365 Integration Layer | Implemented first modular backend layer |

### Enterprise AI Brain

| Aspect | Description |
| --- | --- |
| Responsibility | Builds dynamic prompts from procurement memory and GraphRAG evidence, writes specifications section by section, reviews and rewrites weak sections, explains generated objects, stores learning objects outside the KB, and exposes quality/reporting metrics. |
| Inputs | Procurement sessions, answered questions, risks, assumptions, clauses, GraphRAG retrieval results, optional LLM responses, validation checkpoint state. |
| Outputs | Multi-pass specification drafts, evidence-aware paragraphs, quality dashboard scores, explanations, learning objects, enterprise reports, execution metrics. |
| Dependencies | Procurement session service, GraphRAG retriever when available, LLM client when configured, SQLite procurement learning repository. |

See [enterprise_ai_brain.md](enterprise_ai_brain.md) for the implemented AI pipeline, evidence flow, review workflow, and learning workflow.

### Microsoft 365 Integration Layer

| Aspect | Description |
| --- | --- |
| Responsibility | Provides Microsoft Graph OAuth/token handling, Graph client retry/rate-limit handling, Outlook procurement emails, incoming mailbox polling/classification, SharePoint/OneDrive uploads, Teams notifications, explicit scheduler hooks, non-secret integration configuration, and immutable external action audit records. |
| Inputs | Microsoft tenant/app environment variables, non-secret configuration records, procurement email requests, file upload payloads, Teams notification requests, scheduler job definitions. |
| Outputs | Sent email results, classified incoming messages, uploaded document metadata, Teams notification results, scheduler run results, external audit events. |
| Dependencies | Microsoft Graph API, Microsoft identity platform, SQLite configuration/audit tables, future vault-backed secret storage, future Entra ID RBAC mapping. |

See [microsoft365_integrations.md](microsoft365_integrations.md) for endpoint and deployment details.

## 4. Component Responsibilities

### User Interface

| Aspect | Description |
| --- | --- |
| Responsibility | Provides the interaction layer for users to express purchasing needs, answer VERA's clarification questions, review generated specifications, inspect supplier analysis, and validate recommendations. |
| Inputs | Free-text purchasing needs, user answers, reviewer comments, validation decisions, final approval or rejection decisions. |
| Outputs | Structured user inputs, validation status, human feedback, decision records. |
| Dependencies | LangGraph Orchestrator, authentication and authorization layer, future document preview or editor. |

### LangGraph Orchestrator

| Aspect | Description |
| --- | --- |
| Responsibility | Manages workflow state, routes tasks between nodes, handles human-in-the-loop pauses, and ensures the procurement process follows the defined workflow. |
| Inputs | User requests, workflow state, retrieved KB content, supplier response data, validation decisions. |
| Outputs | Next workflow action, agent state updates, generated artifacts, pending human validation tasks. |
| Dependencies | Procurement Agent, GraphRAG, LLM, mailbox integration, persistence layer. |

### Procurement Agent

| Aspect | Description |
| --- | --- |
| Responsibility | Coordinates procurement reasoning across the workflow. It clarifies needs, selects templates, proposes clauses and criteria, drafts specifications, interprets supplier information, and prepares recommendation narratives. |
| Inputs | Purchasing need profile, KB retrieval results, user answers, supplier analysis outputs, scoring outputs. |
| Outputs | Clarification questions, suggested procurement package, draft specifications, evaluation summaries, recommendation drafts. |
| Dependencies | LangGraph Orchestrator, Knowledge Base, GraphRAG, LLM, Recommendation Engine. |

### Knowledge Base

| Aspect | Description |
| --- | --- |
| Responsibility | Stores structured procurement knowledge prepared in Phase 1, including categories, needs, templates, clauses, grids, scoring criteria, suppliers, tenders, supplier responses, decisions, previous specifications, and email examples. |
| Inputs | Curated JSON and documentation files. Future versions may receive validated new procurement artifacts. |
| Outputs | Source records for retrieval, graph construction, examples, clauses, templates, scoring rules, and recommendation evidence. |
| Dependencies | File storage now; future vector index and graph database ingestion. |

### GraphRAG

| Aspect | Description |
| --- | --- |
| Responsibility | Retrieves relevant procurement knowledge using both semantic search and graph relationships. It helps VERA answer questions such as which template applies, which clauses are required, which criteria govern evaluation, and which prior specifications are reusable. |
| Inputs | User need profile, tender context, supplier response context, graph node IDs, semantic queries. |
| Outputs | Relevant KB chunks, graph paths, related entities, evidence packages for drafting and recommendations. |
| Dependencies | Knowledge Base, future vector index, future knowledge graph, embedding model. |

### LLM

| Aspect | Description |
| --- | --- |
| Responsibility | Generates natural-language outputs and assists with reasoning tasks under orchestration. It may draft clarification questions, specifications, summaries, supplier comparison narratives, and recommendation reports. |
| Inputs | Prompts, workflow state, retrieved KB context, supplier response extracts, scoring outputs, human feedback. |
| Outputs | Questions, drafts, summaries, extraction suggestions, comparison narratives, recommendation text. |
| Dependencies | LangGraph Orchestrator, Procurement Agent, GraphRAG context, guardrails and validation logic. |

### Mailbox Integration

| Aspect | Description |
| --- | --- |
| Responsibility | Monitors the procurement mailbox for tender-related supplier emails, attachments, clarifications, late submissions, and award/rejection communications. |
| Inputs | Procurement mailbox messages, tender references, supplier email metadata, attachments. |
| Outputs | Response intake log, supplier submission package, email classification, attachment references. |
| Dependencies | Email provider API, tender metadata, Supplier Analysis component, access controls. |

### Supplier Analysis

| Aspect | Description |
| --- | --- |
| Responsibility | Converts supplier submissions into structured data and performs initial compliance and quality analysis. It extracts price, currency, delivery time, warranty, compliance level, technical score inputs, missing documents, strengths, weaknesses, and risks. |
| Inputs | Supplier emails, attachments, tender requirements, evaluation grid, scoring criteria. |
| Outputs | Structured supplier response records, compliance findings, missing document list, risk flags, scoring inputs. |
| Dependencies | Mailbox Integration, GraphRAG, LLM, Knowledge Base, document parsing tools. |

### Recommendation Engine

| Aspect | Description |
| --- | --- |
| Responsibility | Produces ranked supplier recommendations based on evaluation grids, scoring criteria, supplier analysis, mandatory gates, risks, and procurement selection rules. |
| Inputs | Structured supplier responses, scoring criteria, evaluation grids, selection rules, GraphRAG evidence, human review comments. |
| Outputs | Supplier ranking, recommendation rationale, risk summary, award conditions, final recommendation draft. |
| Dependencies | Supplier Analysis, Knowledge Base, GraphRAG, LLM, human validation workflow. |

## 5. Information Flow Between Components

1. The user enters a purchasing need in the User Interface.
2. The User Interface sends the request to the LangGraph Orchestrator.
3. The LangGraph Orchestrator routes the request to the Procurement Agent.
4. The Procurement Agent uses the LLM to ask clarification questions and structure the need.
5. The Procurement Agent queries GraphRAG for relevant categories, templates, clauses, previous specifications, and evaluation grids.
6. GraphRAG retrieves evidence from the Knowledge Base and future graph/vector stores.
7. The Procurement Agent uses retrieved context and the LLM to draft a specifications document.
8. A human validates or revises the specifications document.
9. The procurement team launches the tender outside or through future VERA support.
10. Mailbox Integration receives supplier responses.
11. Supplier Analysis extracts and structures response data.
12. Supplier Analysis uses GraphRAG and the LLM to compare responses against tender requirements.
13. The Recommendation Engine applies criteria, ranks suppliers, and generates a justified recommendation.
14. A human decision-maker reviews the recommendation and makes the final decision.

## 6. Human Validation Points

Human validation is required at these points:

- after purchasing need structuring;
- before specifications are approved;
- before the call for tenders is launched;
- before supplier clarifications are sent;
- before supplier rejection for non-compliance;
- before final scoring is accepted;
- before award, negotiation, retendering, or rejection decisions;
- before any external legally significant communication is sent.

VERA should pause at these points and preserve the validation decision in workflow state.

## 7. Where GraphRAG Is Used

GraphRAG is used wherever VERA needs both semantic retrieval and relationship-aware reasoning:

- matching purchasing needs to categories;
- selecting specification templates;
- identifying required administrative and technical clauses;
- retrieving relevant evaluation grids and scoring criteria;
- finding previous specifications that can be reused;
- connecting supplier responses to tenders, suppliers, criteria, and decisions;
- supporting recommendation explanations with evidence paths.

Example path:

`PurchasingNeed -> PurchasingCategory -> SpecificationTemplate -> TechnicalClause -> Tender -> SupplierResponse -> EvaluationGrid -> Decision`

## 8. Where The LLM Is Used

The LLM is used for language-heavy and reasoning-assisted tasks:

- generating clarification questions;
- summarizing purchasing needs;
- drafting specifications from templates and clauses;
- extracting structured information from supplier emails and attachments;
- explaining compliance gaps;
- drafting clarification, rejection, and award emails;
- generating supplier comparison narratives;
- producing recommendation reports.

The LLM should not be the sole authority for scoring, compliance, or final decisions. Structured rules, evaluation grids, and human validation must govern those steps.

## 9. Current Vs Future Implementation

| Component | Status | Notes |
| --- | --- | --- |
| Knowledge Base | Available | Phase 1 JSON and documentation are complete and GraphRAG-ready. |
| Workflow documentation | Available | `docs/eva_workflow.md` describes the procurement workflow. |
| System architecture documentation | Available | This document defines the target architecture. |
| User Interface | Future | No UI implementation yet. |
| LangGraph Orchestrator | Future | No LangGraph graph, nodes, or state implementation yet. |
| Procurement Agent | Future | No agent code yet. |
| GraphRAG | Future | No vector index, graph database, embeddings, or retrieval pipeline yet. |
| LLM Integration | Future | No model integration or prompts implemented yet. |
| Mailbox Integration | Future | No mailbox connector implemented yet. |
| Supplier Analysis | Future | No parser, extraction pipeline, or scoring engine implemented yet. |
| Recommendation Engine | Future | Recommendation examples exist in the KB, but no runtime engine is implemented. |

## 10. Architecture Summary

VERA's target architecture separates procurement knowledge, workflow orchestration, retrieval, generation, supplier analysis, and decision support. The Knowledge Base is already available and provides the foundation for future GraphRAG. The remaining components should be implemented in later phases, starting with retrieval and orchestration design before adding mailbox integration and automated supplier analysis.

The system must remain human-in-the-loop. VERA can structure, retrieve, draft, compare, and recommend, but final procurement authority remains with human reviewers and decision-makers.
