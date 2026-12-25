# Knowledge Base Overview

VERA's knowledge base is a procurement-domain corpus prepared for future RAG and GraphRAG ingestion. This phase contains only curated source content: no LangGraph workflow, vector index, graph database loader, or agent orchestration logic is implemented.

## Directory Structure

| Directory | Purpose | Main entities |
| --- | --- | --- |
| `kb/categories/` | Purchasing taxonomy used to classify needs, suppliers, templates, clauses, and evaluation grids. | `PurchasingCategory` |
| `kb/purchasing_needs/` | Realistic internal procurement requests with budget, requester, constraints, required clauses, templates, grids, and tenders. | `PurchasingNeed` |
| `kb/specification_templates/` | Reusable tender specification structures for hardware, cybersecurity, cloud, consulting, training, facility, supplies, software, fleet, and audit purchases. | `SpecificationTemplate` |
| `kb/evaluation_criteria/` | Weighted evaluation grids and mandatory prerequisites. | `EvaluationGrid` |
| `kb/scoring_criteria/` | Standalone scoring criteria extracted from grids for criterion-level graph nodes and recommendation explanations. | `ScoringCriterion` |
| `kb/administrative_clauses/` | General and category-specific administrative, contractual, confidentiality, and subscription clauses. | `AdministrativeClause` |
| `kb/technical_clauses/` | Category-specific technical requirements and acceptance tests. | `TechnicalClause` |
| `kb/supplier_selection_rules/` | Rule sets for rejection, clarification, ranking, tie-breaking, and recommendation. | `SupplierSelectionRuleSet` |
| `kb/decision_rules/` | Decision-rule examples that show how selection rules can produce recommendation logic. | `DecisionRule` |
| `kb/tender_process_docs/` | Process documentation and step-by-step procurement workflows. | `TenderProcess` |
| `kb/tenders/` | Sample tender events generated from purchasing needs. | `Tender` |
| `kb/suppliers/` | Supplier catalog with categories, certifications, risk level, and submitted responses. | `Supplier` |
| `kb/supplier_responses/` | Sample offers containing supplier, tender, offered items, price, compliance, delivery, warranty, risks, and technical quality. | `SupplierResponse` |
| `kb/decisions/` | Recommendation examples linking evaluated responses, scoring results, selected suppliers, and final rationale. | `Decision` |
| `kb/previous_specifications/` | Historical specification examples that can be reused by RAG for drafting and precedent retrieval. | `PreviousSpecification` |
| `kb/email_examples/` | Tender invitation, supplier response, clarification, rejection, and award notification email examples. | `EmailExample` |

## Completed Example Paths

The KB now includes complete procurement chains that can be used for retrieval, graph traversal, comparison, and recommendation tests:

- IT equipment: `PN001 -> TENDER-IT-001 -> SR001/SR004 -> EC001 -> DEC_IT_001`
- Cloud security platform: `PN002 -> TENDER-CSPM-2026-001 -> SR002/SR005 -> EC002 -> DEC_CSPM_001`
- Fleet maintenance services: `PN003 -> TENDER-FLEET-2026-002 -> SR003/SR006 -> EC003 -> DEC_FLEET_001`

## RAG Readiness

Each JSON artifact is structured as a focused procurement document. Future ingestion can chunk records by category, need, template section, clause item, criterion, process step, supplier response, or decision rationale.

Recommended metadata for vector chunks:

- `entity_type`
- primary entity ID, such as `need_id`, `template_id`, `grid_id`, `criterion_id`, `clause_id`, `tender_id`, `supplier_id`, `response_id`, or `decision_id`
- `category_id` or `category_ids`
- related template, tender, supplier, response, clause, grid, previous specification, and email IDs
- procurement phase, such as intake, specification, tendering, evaluation, or recommendation

## GraphRAG Readiness

The KB uses explicit IDs and relationship fields so a future graph loader can create nodes and edges without guessing. Reference fields such as `category_id`, `template_ids`, `evaluation_grid_id`, `technical_clause_ids`, `administrative_clause_ids`, `tender_id`, `supplier_id`, `response_id`, and `decision_id` are also mirrored by `graph_relationships` arrays where useful.

The graph can support questions such as:

- Which template and clauses should be used for a new cybersecurity purchasing need?
- Which supplier responses comply with a tender's mandatory requirements?
- Why was a supplier recommended over another supplier?
- Which scoring criteria drove the final decision?
- Which suppliers are linked to a category, tender, and decision history?

## Content Boundaries

This KB is intentionally limited to procurement source knowledge. It does not contain LangGraph state machines, Python application logic, database schemas, embeddings, or runtime agent behavior.
