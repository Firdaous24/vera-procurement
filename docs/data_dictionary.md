# Data Dictionary

This dictionary describes the fields used across VERA's JSON knowledge base. Not every field appears in every file; fields are included where relevant to the entity type.

## Common Fields

| Field | Meaning |
| --- | --- |
| `dataset_id` | Stable identifier for a catalog file containing multiple records. |
| `entity_type` | Entity label for graph ingestion, such as `PurchasingNeed`, `SupplierResponse`, or `Decision`. |
| `title` | Human-readable name of the record. |
| `description` | Business or procurement explanation of the record. |
| `graph_relationships` | Explicit relationship hints for future graph ingestion. |
| `type` | Relationship type, such as `CONTAINS`, `USES`, `REQUIRES`, or `SELECTS`. |
| `target_type` | Target graph node label for a relationship. |
| `target_ids` | IDs of target nodes for a relationship. |

## Procurement Structure

| Field | Meaning |
| --- | --- |
| `category_id` | ID of one purchasing category. |
| `category_ids` | IDs of multiple purchasing categories. |
| `categories` | Category IDs associated with a supplier or catalog record. |
| `parent_category_id` | Parent taxonomy node. |
| `template_id` | ID of one specification template. |
| `template_ids` | Specification templates linked to a need, clause, category, or grid. |
| `specification_template_id` | Template used by a tender. |
| `evaluation_grid_id` | Evaluation grid used for scoring. |
| `grid_id` | Primary ID for an evaluation grid. |
| `criterion_id` | Primary ID for a scoring criterion. |
| `clause_id` | Primary ID for an administrative or technical clause. |
| `technical_clause_ids` | Technical clauses required by a need, template, tender, or response. |
| `administrative_clause_ids` | Administrative clauses required by a need, template, tender, or response. |
| `required_clauses` | Object grouping required technical and administrative clause IDs. |

## Purchasing Needs

| Field | Meaning |
| --- | --- |
| `need_id` | Primary ID for a purchasing need. |
| `department` / `requesting_department` | Department requesting the purchase. |
| `business_owner` | Person or role accountable for the need. |
| `estimated_budget` | Expected budget before tendering. |
| `currency` | Currency code for budget or price. |
| `priority` | Business urgency. |
| `expected_delivery_time` | Requested lead time. |
| `expected_contract_start_date` | Target contract start date. |
| `main_requirements` | Key business or technical requirements. |
| `constraints` | Restrictions or mandatory conditions. |
| `success_metrics` | Measures of successful procurement or implementation. |
| `tender_ids` | Tenders generated from the need. |

## Tenders And Responses

| Field | Meaning |
| --- | --- |
| `tender_id` | Primary ID for a tender. |
| `purchasing_need_id` | Need from which the tender was generated. |
| `supplier_response_ids` | Responses submitted for the tender. |
| `response_id` | Primary ID for a supplier response. |
| `supplier_id` | Supplier that submitted the response. |
| `supplier_name` | Human-readable supplier name. |
| `price` | Total evaluated offer price. |
| `unit_price` | Price per unit when applicable. |
| `total_price` | Total item or offer price when item-level data is used. |
| `delivery_time` | Supplier proposed delivery or mobilization timeline. |
| `warranty` | Warranty, guarantee, or service-credit commitment. |
| `compliance_level` | Overall compliance rating such as `High`, `Medium`, or `Low`. |
| `technical_score` | Technical score for a response. |
| `financial_score` | Financial or price score for a response. |
| `strengths` | Positive differentiators in the response. |
| `weaknesses` | Weaknesses or gaps in the response. |
| `missing_documents` | Required documents not submitted. |
| `risks` | Evaluation risks, delivery risks, or contractual risks. |
| `offered_items` | Item-level details for goods, services, or subscriptions. |
| `documents_provided` | Documents supplied by the bidder. |
| `compliance_summary` | Structured summary of compliance evidence and reservations. |

## Suppliers

| Field | Meaning |
| --- | --- |
| `supplier_id` | Primary ID for a supplier. |
| `legal_name` | Supplier legal name. |
| `supplier_type` | Supplier profile, such as reseller, cloud provider, consulting firm, or maintenance company. |
| `countries_of_operation` | Countries where the supplier operates. |
| `certifications` | Supplier certifications or authorizations. |
| `risk_level` | Procurement risk rating. |
| `submitted_response_ids` | Responses submitted by the supplier. |

## Evaluation And Decisions

| Field | Meaning |
| --- | --- |
| `criteria` | Weighted criteria inside an evaluation grid. |
| `weight` | Percentage weight of a criterion. |
| `total_weight` | Sum of evaluation grid weights, normally 100. |
| `scale` | Scoring scale for a criterion. |
| `mandatory_prerequisites` | Pass/fail requirements before scoring. |
| `decision_id` | Primary ID for a decision or recommendation. |
| `decision_rule_example_id` | Primary ID for a decision-rule example. |
| `selected_supplier_id` | Supplier selected or recommended. |
| `selected_response_id` | Response selected or recommended. |
| `ranking` | Ordered list of evaluated responses and scores. |
| `justification` | Narrative explanation of the recommendation. |
| `final_recommendation` | Final recommended procurement action. |
| `human_validation_required` | Boolean flag showing that human review is required. |

## Previous Specifications And Emails

| Field | Meaning |
| --- | --- |
| `previous_spec_id` | Primary ID for a historical specification reference. |
| `source_tender_id` | Tender from which the historical specification came. |
| `reusable_sections` | Sections useful for future tender drafting. |
| `lessons_learned` | Practical improvements from previous procurement activity. |
| `reuse_recommendation` | Guidance on when to reuse the previous specification. |
| `email_id` | Primary ID for an email example. |
| `email_type` | Type of email, such as invitation, response, clarification, rejection, or award notification. |
| `subject` | Email subject line. |
| `body` | Example email text for RAG-based drafting. |
| `related_tender_id` | Tender linked to the email. |
| `related_response_id` | Supplier response linked to the email. |
| `related_decision_id` | Decision linked to the email. |
