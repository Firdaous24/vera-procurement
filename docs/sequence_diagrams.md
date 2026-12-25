# VERA Sequence Diagrams

This document provides Mermaid sequence diagrams for VERA workflows. Some diagrams remain conceptual for future integrations, while the procurement session workflow now reflects the implemented backend session API.

## Backend Procurement Session Workflow

```mermaid
sequenceDiagram
    actor User as Requesting Department
    participant UI as Procurement Assistant
    participant API as FastAPI Session API
    participant WF as Backend Procurement Orchestrator
    participant DB as SQLite Persistence
    participant Audit as Session Audit Timeline

    User->>UI: Submit or edit answer
    UI->>API: PATCH /procurement/sessions/{id}/answers with expected_revision
    API->>WF: Load session and verify revision
    WF->>WF: Route affected agents
    WF->>WF: Update requirements, risks, evidence, quality, and gate
    WF->>DB: Persist session snapshot
    WF->>Audit: Append answer and agent events
    API-->>UI: Return updated session, next question, agents_run
    alt stale revision
        API-->>UI: 409 stale_procurement_revision
        UI->>API: GET latest session
    end
```

## Enterprise AI Specification Generation

```mermaid
sequenceDiagram
    actor Reviewer as Procurement Reviewer
    participant API as FastAPI AI Brain API
    participant Gate as Generation Gate
    participant Brain as Enterprise AI Brain
    participant GR as GraphRAG Retriever
    participant LLM as LLM Provider
    participant Critic as AI Critic
    participant DB as SQLite Persistence

    Reviewer->>API: POST /procurement/sessions/{id}/ai/generate-specification
    API->>Gate: Evaluate readiness, mandatory fields, weights, checkpoints, risks
    alt blocked
        Gate-->>API: blocking_reasons
        API-->>Reviewer: generation_allowed=false
    else allowed
        API->>Brain: Start generation version
        Brain->>DB: Save ai_specification_run in_progress
        loop each section
            Brain->>GR: Retrieve focused evidence
            GR-->>Brain: Evidence summaries and source IDs
            Brain->>LLM: Request structured section JSON
            alt malformed output
                Brain->>LLM: Repair prompt once
            end
            Brain->>Critic: Structured review
            alt rewrite required
                Brain->>LLM: Rewrite section with critic issues and evidence
                Brain->>Critic: Review rewritten section
            end
            Brain->>DB: Persist section, review, evidence, metrics
        end
        Brain->>Brain: Run global cross-section review
        Brain->>DB: Persist generated or review_required version
        API-->>Reviewer: generation_allowed=true and generation_id
    end
```

## Purchasing Need Workflow

```mermaid
sequenceDiagram
    actor User as Requesting Department
    participant UI as User Interface
    participant LG as LangGraph Orchestrator
    participant NIA as Need Intake Agent
    participant KRA as Knowledge Retrieval Agent
    participant LLM as LLM
    participant GR as GraphRAG
    participant KB as Knowledge Base
    participant HVA as Human Validation Agent

    User->>UI: Submit purchasing need
    UI->>LG: Create workflow state
    LG->>NIA: Normalize need
    NIA->>LLM: Generate clarification questions
    LLM-->>NIA: Questions
    NIA-->>UI: Ask questions
    User->>UI: Provide answers
    UI->>LG: Update state
    LG->>KRA: Retrieve procurement context
    KRA->>GR: Query category, templates, clauses, grids
    GR->>KB: Retrieve relevant records
    KB-->>GR: KB records
    GR-->>KRA: Retrieval package and graph paths
    KRA-->>LG: Context package
    LG->>HVA: Request need validation
    HVA-->>UI: Present structured need
    User->>UI: Approve or request changes
    UI-->>LG: Validation decision
```

## Supplier Response Workflow

```mermaid
sequenceDiagram
    participant Mail as Procurement Mailbox
    participant MIA as Mailbox Intake Agent
    participant SREA as Supplier Response Extraction Agent
    participant LLM as LLM
    participant KB as Knowledge Base
    participant CPN as Compliance Screening Node
    participant HVA as Human Validation Agent
    actor Buyer as Procurement Team

    Mail->>MIA: New supplier email and attachments
    MIA->>MIA: Classify tender reference and supplier
    MIA->>SREA: Send email thread and attachments
    SREA->>LLM: Extract response fields
    LLM-->>SREA: Draft structured extraction
    SREA->>KB: Resolve supplier and tender IDs
    KB-->>SREA: Reference records
    SREA-->>CPN: Structured supplier response
    CPN->>CPN: Check mandatory documents and compliance
    alt Missing or ambiguous information
        CPN->>HVA: Request approval for clarification
        HVA-->>Buyer: Present clarification draft
        Buyer-->>HVA: Approve or revise
    else Complete response
        CPN-->>SREA: Mark ready for evaluation
    end
```

## Recommendation Workflow

```mermaid
sequenceDiagram
    participant OEN as Offer Evaluation Node
    participant SRN as Supplier Ranking Node
    participant REN as Recommendation Engine
    participant GR as GraphRAG
    participant LLM as LLM
    participant HVA as Human Validation Agent
    actor DecisionMaker as Human Decision-Maker

    OEN->>OEN: Apply evaluation grid and scoring criteria
    OEN-->>SRN: Scores, compliance findings, risks
    SRN->>SRN: Rank supplier responses
    SRN-->>REN: Ranking and evaluation evidence
    REN->>GR: Retrieve supporting graph evidence
    GR-->>REN: Relevant clauses, criteria, responses, decisions
    REN->>LLM: Draft recommendation narrative
    LLM-->>REN: Recommendation draft
    REN->>HVA: Submit recommendation for review
    HVA-->>DecisionMaker: Present ranking, rationale, risks
    DecisionMaker-->>HVA: Approve, override, negotiate, retender, or reject
    HVA-->>REN: Final human decision
```
