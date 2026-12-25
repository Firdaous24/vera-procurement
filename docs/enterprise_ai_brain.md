# VERA Enterprise AI Brain

This document describes the first backend implementation of VERA's Enterprise AI Brain. It is a design and runtime layer on top of procurement sessions, GraphRAG retrieval, prompt preparation, LLM integration, and SQLite persistence.

## Purpose

The Enterprise AI Brain improves procurement-session intelligence without changing the Knowledge Base architecture. It provides evidence-aware drafting, self-review, explainability, learning objects, quality scoring, reporting, and execution metrics.

## Main Capabilities

| Capability | Description |
| --- | --- |
| Contextual GraphRAG retrieval | Retrieves procurement evidence for a whole session or a specific specification section. |
| Dynamic prompt building | Builds prompts from session memory, retrieved evidence, risks, assumptions, clauses, and readiness status. |
| Persisted generation jobs | Tracks AI generation as a resumable job with status, progress, current section, retry count, cancellation flag, and last successful step. |
| Section-by-section writing | Generates a multi-section procurement specification rather than one unstructured block. |
| Multi-pass review | Reviews each section and rewrites weak sections when quality is below threshold. |
| Evidence-aware writing | Each paragraph keeps evidence IDs and confidence metadata. |
| Section review decisions | Persists human section decisions: approve, request changes, and reject. |
| Explainability | Explains generated objects with supporting evidence and confidence. |
| Learning objects | Persists reusable insights in SQLite outside the Knowledge Base files. |
| Enterprise reporting | Aggregates readiness, blockers, risks, clauses, GraphRAG usage, fallback usage, and success rate. |
| Observability | Persists execution metrics for retrieval, writing, critic, and rewrite nodes. |

## Specification Sections

The first implementation generates these section types:

- project context;
- business need;
- functional requirements;
- technical requirements;
- security and compliance;
- acceptance criteria;
- supplier evaluation;
- commercial clauses;
- annexes.

## GraphRAG Usage

When a retriever is configured, the AI Brain calls `retrieve_complete_procurement_context()` using session-aware queries. Focused retrieval is performed for individual sections such as `technical_requirements`, `security`, or `evaluation`.

If GraphRAG is unavailable, the service uses deterministic procurement-session memory as a fallback. Fallback use is recorded in persistent execution metrics.

## LLM Usage

When an `LLMClient` is configured, the AI Brain sends a `PromptPackage` to the provider. Section generation and critic responses are validated with structured Pydantic schemas before use. If the provider fails, returns malformed JSON, or the repair attempt fails, section drafting falls back to deterministic professional procurement text based on session memory.

## Authoritative Generation Gate

The AI Brain enforces the backend procurement generation gate before any GraphRAG retrieval or LLM call. Blocked sessions return a structured response containing `generation_allowed: false` and the gate blockers. Generation is blocked when readiness, mandatory answers, evaluation weights, scope, measurable quantities, timeline, acceptance criteria, validation checkpoints, assumptions, critical risk mitigations, or final review status are incomplete.

## Structured Review And Rewrite

Each generated section is reviewed by a structured AI critic when an LLM is available. The critic evaluates quality dimensions such as completeness, clarity, measurability, consistency, procurement language quality, evidence support, security coverage, commercial balance, legal risk, and evaluation quality.

If the critic flags high-severity issues or the section score is below threshold, VERA attempts a rewrite using the original section, critic issues, procurement memory, and evidence. The deterministic rewrite fallback replaces the affected content professionally and does not append generic correction notes.

After all sections are generated, VERA runs a global cross-section consistency review. Specifications with unresolved high-severity global conflicts are marked `review_required` rather than ready.

## Specification Persistence And Versioning

Every successful AI generation is persisted. The first version is `version_number: 1`; later generations for the same session receive incrementing versions. Older versions are not overwritten.

Persistence tables:

- `ai_generation_jobs`
- `ai_specification_runs`
- `ai_specification_sections`
- `ai_section_reviews`
- `ai_section_review_decisions`
- `ai_generation_evidence`
- `ai_execution_metrics`

Generation jobs persist progress after safe workflow steps such as retrieval completion, section draft completion, critic completion, rewrite completion, section persistence, global review completion, and final version persistence. The first implementation uses an in-process runner, but the job model is intentionally separated so execution can later move to Celery, RQ, or another worker without changing the API contract.

## Learning Persistence

Learning objects are stored in SQLite in the `procurement_learning_objects` table. They are not written into `kb/`, preserving the Knowledge Base as the curated source corpus.

Stored fields:

- `learning_id`
- `session_id`
- `tender_reference`
- `learning_type`
- `title`
- `summary`
- `metadata_json`
- `status`
- `confidence`
- `source_session_id`
- `approved_by`
- `approved_at`
- `rejection_reason`
- `version`
- `quality_score`
- `allowed_for_retrieval`
- `created_at`

Learning objects default to `pending_review` and `allowed_for_retrieval: false`. Runtime learning is not injected into retrieval until explicitly approved in a future governance workflow.

## Human Approval

The Enterprise AI Brain does not approve procurement content automatically. Partial human approval is represented by existing procurement session validation checkpoints and the existing endpoint:

`POST /procurement/sessions/{session_id}/confirm-checkpoint`

Reviewers can also record section-level decisions against generated specifications. Final authority remains with the human reviewer and procurement governance.

## API Endpoints

| Endpoint | Purpose |
| --- | --- |
| `POST /procurement/sessions/{session_id}/ai/generate-specification` | Generate an evidence-aware multi-pass specification draft. |
| `POST /procurement/sessions/{session_id}/ai/generations` | Start a persisted generation job and return its progress/result. |
| `GET /procurement/sessions/{session_id}/ai/generations/{job_id}` | Retrieve generation job progress. |
| `POST /procurement/sessions/{session_id}/ai/generations/{job_id}/cancel` | Cancel a generation job at a safe boundary when its state allows it. |
| `POST /procurement/sessions/{session_id}/ai/generations/{job_id}/retry` | Retry a failed, cancelled, or paused generation job. |
| `POST /procurement/sessions/{session_id}/ai/generations/{job_id}/resume` | Resume a paused, failed, or cancelled generation job. |
| `GET /procurement/sessions/{session_id}/ai/specifications` | List persisted AI specification versions. |
| `GET /procurement/sessions/{session_id}/ai/specifications/{generation_id}` | Retrieve a persisted AI specification version. |
| `POST /procurement/sessions/{session_id}/ai/specifications/{generation_id}/approve` | Approve a generated specification version when no review-required status blocks it. |
| `POST /procurement/sessions/{session_id}/ai/specifications/{generation_id}/sections/{section_id}/review` | Persist a section-level decision. |
| `GET /procurement/sessions/{session_id}/ai/specifications/{generation_id}/section-reviews` | List section-level decisions for a generated specification. |
| `GET /procurement/sessions/{session_id}/ai/quality-dashboard` | Return AI quality scoring for a session. |
| `GET /procurement/sessions/{session_id}/ai/explain` | Explain a generated object using evidence. |
| `POST /procurement/sessions/{session_id}/ai/learn` | Persist reusable learning objects. |
| `GET /procurement/learning-objects` | List governed learning objects. |
| `GET /procurement/learning-objects/{learning_id}` | Retrieve a governed learning object. |
| `POST /procurement/learning-objects/{learning_id}/approve` | Mark a learning object approved and eligible for retrieval. |
| `POST /procurement/learning-objects/{learning_id}/reject` | Reject a learning object and keep it out of retrieval. |
| `POST /procurement/learning-objects/{learning_id}/archive` | Archive a learning object. |
| `GET /procurement/enterprise/report` | Return aggregate enterprise procurement intelligence. |
| `GET /procurement/enterprise/metrics` | Return persistent AI Brain metrics with optional filters. |

Metrics filters:

- `session_id`
- `agent_name`
- `provider`
- `model`
- `fallback_used`
- `status`
- `start_at`
- `end_at`

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `AI_BRAIN_MAX_REVIEW_PASSES` | `2` | Maximum section review/rewrite passes. |
| `AI_BRAIN_MIN_SECTION_QUALITY_SCORE` | `80` | Minimum section score before rewrite is skipped. |
| `AI_BRAIN_MIN_OVERALL_QUALITY_SCORE` | `80` | Target overall specification quality score. |
| `AI_BRAIN_MIN_CONFIDENCE` | `0.7` | Target minimum confidence for generated content. |
| `AI_BRAIN_MAX_EVIDENCE_SOURCES` | `8` | Maximum evidence sources to include in prompts. |
| `AI_BRAIN_MAX_PROMPT_SIZE` | `12000` | Prompt size guardrail for future prompt trimming. |
| `AI_BRAIN_LEARNING_APPROVAL_REQUIRED` | `true` | Keeps runtime learning in review by default. |
| `AI_BRAIN_GENERATION_JOB_TIMEOUT_SECONDS` | `900` | Placeholder timeout for future background generation jobs. |

## Current Limitations

- Learning objects are persisted, but not yet consumed by a dedicated retrieval index.
- Generation jobs are persisted with progress, cancellation, retry, and resume endpoints, but the first runner is still in-process and synchronous rather than a separate queue worker.
- Cancellation is supported at persisted safe boundaries; long-running provider calls cannot be interrupted mid-request.
- Targeted section regeneration remains future work.
- Role-based authentication and session ownership enforcement remain future hardening work.
- GraphRAG and LLM dependencies are optional at runtime for resilience.
- The service does not modify Knowledge Base JSON files.
