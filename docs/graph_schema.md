# Graph Schema

This document describes the future knowledge graph for VERA. The current repository stores plain JSON source files only; graph loading and GraphRAG runtime logic are intentionally out of scope for this phase.

## Node Types

| Node | Description | Primary ID |
| --- | --- | --- |
| `PurchasingNeed` | Internal business request that initiates procurement. | `need_id` |
| `PurchasingCategory` | Procurement taxonomy node used to classify needs, templates, clauses, suppliers, and tenders. | `category_id` |
| `SpecificationTemplate` | Reusable structure for preparing tender specifications. | `template_id` |
| `EvaluationGrid` | Weighted scoring grid used to evaluate supplier responses. | `grid_id` |
| `ScoringCriterion` | Individual weighted criterion used inside an evaluation grid. | `criterion_id` |
| `AdministrativeClause` | Legal, procedural, administrative, confidentiality, or contractual condition. | `clause_id` |
| `TechnicalClause` | Technical requirements and acceptance controls. | `clause_id` |
| `Tender` | Procurement event generated from an approved purchasing need. | `tender_id` |
| `Supplier` | Supplier organization that may submit offers. | `supplier_id` |
| `SupplierResponse` | Supplier offer submitted for a tender. | `response_id` |
| `Decision` | Recommendation or award decision based on evaluation evidence. | `decision_id` |
| `DecisionRule` | Example decision logic derived from supplier selection rules and evaluation evidence. | `decision_rule_example_id` |
| `PreviousSpecification` | Historical specification reference reusable for tender drafting. | `previous_spec_id` |
| `EmailExample` | Procurement email example for invitation, response, clarification, rejection, or award notification. | `email_id` |

## Required Relationships

| Source | Relationship | Target | Meaning |
| --- | --- | --- | --- |
| `PurchasingNeed` | `BELONGS_TO` | `PurchasingCategory` | The need is classified under a procurement category. |
| `PurchasingNeed` | `USES` | `SpecificationTemplate` | The need should be converted into specifications using the template. |
| `SpecificationTemplate` | `REQUIRES` | `TechnicalClause` | The template requires one or more technical clause sets. |
| `SpecificationTemplate` | `REQUIRES` | `AdministrativeClause` | The template requires one or more administrative clause sets. |
| `Tender` | `GENERATED_FROM` | `PurchasingNeed` | The tender was created from the approved purchasing need. |
| `Supplier` | `SUBMITS` | `SupplierResponse` | The supplier submitted an offer. |
| `SupplierResponse` | `RESPONDS_TO` | `Tender` | The response belongs to a tender. |
| `SupplierResponse` | `EVALUATED_BY` | `EvaluationGrid` | The response is scored using an evaluation grid. |
| `Decision` | `SELECTS` | `Supplier` | The decision recommends or selects a supplier. |
| `Decision` | `BASED_ON` | `EvaluationGrid` | The decision is justified by a scoring model. |

## Additional Useful Relationships

| Source | Relationship | Target | Meaning |
| --- | --- | --- | --- |
| `EvaluationGrid` | `CONTAINS` | `ScoringCriterion` | The grid contains weighted scoring criteria. |
| `PurchasingCategory` | `USES` | `SpecificationTemplate` | The category typically uses a template. |
| `PurchasingCategory` | `REQUIRES` | `AdministrativeClause` or `TechnicalClause` | The category typically requires specific clauses. |
| `Decision` | `EVALUATES` | `SupplierResponse` | The decision compares one or more supplier responses. |
| `Decision` | `RECOMMENDS` | `SupplierResponse` | The decision recommends a specific response for award. |
| `PreviousSpecification` | `REUSES_CONTEXT_FROM` | `Tender` | A previous specification is linked to the tender that generated it. |
| `EmailExample` | `RELATES_TO` | `Tender` | An email example is associated with a tender process. |

## Ingestion Guidance

Each JSON file should be treated as source data for graph extraction. Top-level IDs identify primary nodes; nested arrays can create additional nodes where they have stable IDs.

Recommended extraction rules:

- Convert `entity_type` into the graph label.
- Preserve IDs as stable node keys.
- Convert `graph_relationships` arrays into edges directly.
- Also derive edges from typed reference fields such as `category_id`, `parent_category_id`, `template_ids`, `evaluation_grid_id`, `technical_clause_ids`, `administrative_clause_ids`, `supplier_id`, `tender_id`, `response_id`, `decision_id`, `previous_spec_id`, and `email_id`.
- Keep long text fields available for vector chunks with the graph node ID stored as metadata.

## Example Graph Paths

`PurchasingNeed(PN002) -> BELONGS_TO -> PurchasingCategory(CAT_CYBERSECURITY_SOFTWARE)`

`PurchasingNeed(PN002) -> USES -> SpecificationTemplate(ST002) -> REQUIRES -> TechnicalClause(TC002)`

`Tender(TENDER-CSPM-2026-001) -> GENERATED_FROM -> PurchasingNeed(PN002)`

`Supplier(SUP_SECURECLOUD_ANALYTICS) -> SUBMITS -> SupplierResponse(SR002) -> EVALUATED_BY -> EvaluationGrid(EC002)`

`Decision(DEC_CSPM_001) -> SELECTS -> Supplier(SUP_SECURECLOUD_ANALYTICS)`

`Decision(DEC_CSPM_001) -> BASED_ON -> EvaluationGrid(EC002)`
