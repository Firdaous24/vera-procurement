# VERA System Boundaries

This document defines what belongs inside VERA and which external systems interact with it. It is architecture documentation only.

## Boundary Principles

- VERA is a procurement decision-support assistant.
- VERA does not replace human approval, legal review, procurement governance, or contract signature authority.
- VERA should keep internal workflow state separate from external systems.
- External communications should require human approval before sending.

## Components Inside VERA

| Component | Boundary Status | Notes |
| --- | --- | --- |
| User Interface | Inside VERA | Implemented React interaction surface for requesters and procurement administrators. |
| LangGraph Orchestrator | Inside VERA | Backend LangGraph workflows exist for core VERA operations; procurement sessions now use a LangGraph-compatible backend orchestrator. |
| Procurement Agent | Inside VERA | Coordinates procurement reasoning, discovery state, and artifact generation. |
| Agent Set | Inside VERA | Specialized agents for intake, retrieval, drafting, extraction, evaluation, recommendation, and audit. |
| Knowledge Base | Inside VERA | Phase 1 JSON and documentation corpus. |
| GraphRAG Layer | Inside VERA | Future retrieval layer built from KB chunks, graph entities, and relationships. |
| Supplier Analysis | Inside VERA | Implemented deterministic Gmail supplier response extraction, normalization, tender-specific evaluation, and scoring support. |
| Recommendation Engine | Inside VERA | Implemented deterministic supplier comparison and decision-support award recommendation; it never performs automatic award execution. |
| Audit Trail | Inside VERA | Implemented for tender actions, supplier pipeline/orchestration history, and procurement sessions. |
| Microsoft 365 Integration Layer | Inside VERA | Implemented modular backend layer for Graph, Outlook, SharePoint, OneDrive, Teams, scheduler hooks, configuration, and external action audit. |

## External Systems

| External System | Interaction With VERA |
| --- | --- |
| Email provider / procurement mailbox | Provides supplier emails, attachments, clarifications, award notices, and rejection communications. |
| LLM provider | Provides generation, extraction assistance, summarization, and reasoning support. |
| Embedding model provider | Supports vector indexing and semantic retrieval for GraphRAG. |
| Graph database | Stores future knowledge graph nodes and relationships if selected as infrastructure. |
| Vector database | Stores future embedded KB chunks if selected as infrastructure. |
| Document storage | Stores tender documents, supplier attachments, draft specifications, and generated reports. |
| Microsoft 365 / Microsoft Graph | Provides Outlook, SharePoint, OneDrive, Teams, subscription, and future identity surfaces. |
| Identity provider / Microsoft Entra ID | Authenticates users and supports role-based access control. |
| ERP / purchasing system | May receive approved purchase requisitions, purchase orders, supplier records, or contract references in future phases. |
| Contract management system | May receive final award outputs, contract metadata, and approved documents in future phases. |
| Human reviewers | External to automation; validate specifications, clarifications, recommendations, and final decisions. |

## Data Crossing The Boundary

| Direction | Data |
| --- | --- |
| Into VERA | Purchasing requests, user answers, supplier emails, attachments, KB files, reviewer comments, decision inputs. |
| Out of VERA | Draft specifications, tender package drafts, clarification drafts, evaluation reports, recommendation reports, approved communications, SharePoint/OneDrive uploads, Teams notifications. |
| Staying inside VERA | Workflow state, retrieval context, graph paths, scoring evidence, audit trail, intermediate LLM outputs. |

## Human Approval Boundary

The following actions must not cross from VERA to an external party without human approval:

- issuing a call for tenders;
- sending supplier clarification requests;
- rejecting a supplier;
- notifying an award decision;
- committing to price, scope, or contractual terms;
- creating a purchase order or contract instruction.

## Current Boundary Status

| Area | Current Status |
| --- | --- |
| KB content | Available inside VERA repository. |
| Architecture documentation | Available inside VERA repository. |
| Workflow documentation | Available inside VERA repository. |
| Runtime orchestration | Implemented for VERA workflows, supplier/tender operations, and backend procurement sessions. |
| Mailbox access | Rule-based sample intake and Gmail OAuth/inbox/PubSub processing are implemented; Google Cloud Pub/Sub infrastructure provisioning remains external. |
| Microsoft 365 integration | First backend integration layer implemented for Microsoft Graph auth/client abstraction, Outlook send/poll, SharePoint/OneDrive upload, Teams notifications, scheduler hooks, non-secret config, and external action audit. |
| LLM integration | NVIDIA-compatible provider abstraction implemented; procurement session agents currently use deterministic typed functions. |
| Graph/vector storage | Neo4j import/query layer and GraphRAG retrieval implemented; vector search is not implemented. |
| Enterprise AI Brain | Implemented for gated generation, structured AI validation, persisted specification versions, learning objects, explainability, quality scoring, and persistent metrics. |
| Authentication / RBAC | Internal accounts (email and Argon2id password), server-side sessions, and three roles: buyer, validator, admin. Every route requires a signed-in user by default. External identity providers are not implemented; `user_identities` is designed to accept them. |
| ERP or contract system integration | Not implemented. |

## Out Of Scope For VERA Core

The following should remain outside the core VERA system unless explicitly scoped in later phases:

- final legal approval of contract terms;
- supplier master data governance;
- payment processing;
- purchase order issuance;
- financial commitment approval;
- public procurement publication portals;
- electronic signature workflows.
