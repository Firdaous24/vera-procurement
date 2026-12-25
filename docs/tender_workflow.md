# Tender Workflow

This document describes the procurement workflow represented by the VERA knowledge base. It is documentation only; no LangGraph workflow or automation logic is implemented in this phase.

## 1. Need Intake

The process starts with a `PurchasingNeed` record. The need captures the requesting department, category, business objective, budget, expected delivery timing, constraints, and success metrics.

Key KB artifacts:

- `kb/purchasing_needs/`
- `kb/categories/`

Graph relationships:

- `PurchasingNeed BELONGS_TO PurchasingCategory`
- `PurchasingNeed USES SpecificationTemplate`

## 2. Specification Preparation

The buyer selects the relevant `SpecificationTemplate`, then attaches required administrative and technical clauses. The template defines the expected tender sections, supplier inputs, attachments, and evaluation model.

Key KB artifacts:

- `kb/specification_templates/`
- `kb/technical_clauses/`
- `kb/administrative_clauses/`

Graph relationships:

- `SpecificationTemplate REQUIRES TechnicalClause`
- `SpecificationTemplate REQUIRES AdministrativeClause`

## 3. Tender Creation

A `Tender` is generated from the approved purchasing need. The tender references the chosen template, clauses, evaluation grid, process documentation, and expected supplier response structure.

Key KB artifacts:

- `kb/tenders/`
- `kb/tender_process_docs/`

Graph relationship:

- `Tender GENERATED_FROM PurchasingNeed`

## 4. Supplier Response Collection

Suppliers submit structured responses. Each `SupplierResponse` identifies the supplier, tender, offered items, price, delivery time, warranty, compliance status, technical quality, supporting documents, reservations, and risks.

Key KB artifacts:

- `kb/suppliers/`
- `kb/supplier_responses/`

Graph relationships:

- `Supplier SUBMITS SupplierResponse`
- `SupplierResponse RESPONDS_TO Tender`

## 5. Evaluation And Scoring

Responses are evaluated using the assigned `EvaluationGrid` and its `ScoringCriterion` nodes. Mandatory prerequisites are checked first, then weighted scoring is applied.

Key KB artifacts:

- `kb/evaluation_criteria/`
- `kb/scoring_criteria/`
- `kb/supplier_selection_rules/`

Graph relationship:

- `SupplierResponse EVALUATED_BY EvaluationGrid`

## 6. Recommendation And Decision

A `Decision` record summarizes evaluated responses, criterion scores, risks, selected supplier, selected response, and the recommendation rationale. Human approval remains outside the KB and future automation must preserve that validation step.

Key KB artifacts:

- `kb/decisions/`

Graph relationships:

- `Decision SELECTS Supplier`
- `Decision BASED_ON EvaluationGrid`
