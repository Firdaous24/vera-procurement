# KB Quality Checklist

Use this checklist before ingesting VERA's knowledge base into a RAG or GraphRAG pipeline.

## JSON Validity

- Every `.json` file parses successfully.
- Files use stable IDs and do not rely only on filenames.
- Catalog files use arrays with clear record-level `entity_type` values.
- Numeric values such as prices, scores, and weights are stored as numbers.

## Coverage

- Purchasing categories cover core enterprise procurement areas.
- Purchasing needs cover multiple departments and realistic business contexts.
- Specification templates exist for major procurement families.
- Evaluation grids use weighted criteria and total weight equals 100.
- Scoring criteria are reusable and granular enough for explanations.
- Administrative and technical clauses cover legal, contractual, security, delivery, and acceptance requirements.
- Supplier profiles represent varied market actors and risk levels.
- Tenders are linked to needs, templates, grids, and supplier responses.
- Supplier responses contain price, currency, delivery, warranty, compliance, scores, strengths, weaknesses, missing documents, and risks.
- Decisions include ranking, selected supplier, justification, risks, final recommendation, and human validation requirement.
- Previous specifications and email examples provide realistic precedent material for RAG generation.

## Relationship Coherence

- Each `PurchasingNeed.category_id` exists in the category catalogs.
- Each `PurchasingNeed.template_ids` value exists in the template catalogs.
- Each template's `technical_clause_ids` and `administrative_clause_ids` exist in clause catalogs.
- Each tender references an existing purchasing need.
- Each tender references an existing specification template and evaluation grid.
- Each response references an existing supplier and tender.
- Each tender's `supplier_response_ids` exist in response files.
- Each decision references an existing tender, selected supplier, and selected response.
- Each decision ranking references existing suppliers and responses.

## RAG Usefulness

- Records contain enough narrative text for semantic retrieval.
- Important identifiers are repeated as metadata fields.
- Historical examples include reusable sections and lessons learned.
- Email examples include full subject and body text.
- Risk, weakness, and missing-document fields are populated for realistic evaluation scenarios.

## GraphRAG Usefulness

- Node labels are explicit through `entity_type`.
- Edge intent is explicit through IDs and `graph_relationships`.
- Procurement paths can be traversed from need to category, template, clauses, tender, response, evaluation grid, and decision.
- Criteria and decisions support answer explanations, not only final selections.
- Human validation remains represented as a decision property, not automated away.
