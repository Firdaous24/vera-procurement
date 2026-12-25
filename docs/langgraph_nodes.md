# Future LangGraph Nodes

This document describes the future LangGraph nodes for VERA. It is documentation only; no LangGraph implementation exists yet.

## Node Overview

| Node | Purpose |
| --- | --- |
| `NeedIntakeNode` | Capture and normalize the purchasing need. |
| `ClarificationQuestionNode` | Ask missing or ambiguous need questions. |
| `NeedValidationNode` | Pause for human validation of the structured need. |
| `KnowledgeRetrievalNode` | Retrieve templates, clauses, grids, and previous specifications. |
| `RequirementSuggestionNode` | Suggest procurement requirements and response structure. |
| `SpecificationDraftingNode` | Draft the specification document. |
| `SpecificationReviewNode` | Pause for human specification review. |
| `TenderLaunchPreparationNode` | Prepare tender launch package and metadata. |
| `MailboxMonitoringNode` | Monitor mailbox for supplier responses. |
| `SupplierResponseExtractionNode` | Extract supplier response data. |
| `ComplianceScreeningNode` | Check mandatory compliance and missing documents. |
| `ClarificationDraftingNode` | Draft clarification requests when needed. |
| `OfferEvaluationNode` | Apply scoring criteria and evaluation grids. |
| `SupplierRankingNode` | Rank suppliers based on evaluation results. |
| `RecommendationGenerationNode` | Generate justified recommendation. |
| `RecommendationReviewNode` | Pause for human recommendation review. |
| `FinalDecisionNode` | Record final human decision. |
| `AuditTrailNode` | Persist evidence, events, and traceability metadata. |
| `EndNode` | Finish workflow. |

## Node Details

### `NeedIntakeNode`

| Aspect | Description |
| --- | --- |
| Purpose | Convert the user's free-text request into an initial structured purchasing need. |
| Inputs | `raw_need_text`, `requesting_user_id`, `requesting_department`. |
| Outputs | `need_title`, `need_description`, `category_id`, `estimated_budget`, `constraints`, `success_metrics`. |
| Next possible nodes | `ClarificationQuestionNode`, `NeedValidationNode`, `AuditTrailNode`. |

### `ClarificationQuestionNode`

| Aspect | Description |
| --- | --- |
| Purpose | Ask targeted questions when the need is incomplete or ambiguous. |
| Inputs | Structured need fields, missing fields, category requirements. |
| Outputs | `clarification_questions`, updated `need_completeness_status`. |
| Next possible nodes | `NeedIntakeNode`, `NeedValidationNode`. |

### `NeedValidationNode`

| Aspect | Description |
| --- | --- |
| Purpose | Pause for human review of the structured purchasing need. |
| Inputs | Completed need profile and clarification answers. |
| Outputs | Human approval, requested changes, or rejection. |
| Next possible nodes | `KnowledgeRetrievalNode`, `ClarificationQuestionNode`, `EndNode`. |

### `KnowledgeRetrievalNode`

| Aspect | Description |
| --- | --- |
| Purpose | Retrieve relevant KB and GraphRAG context. |
| Inputs | Validated need, category, scope, constraints. |
| Outputs | `retrieved_context`, `graph_paths`, selected candidate templates, clauses, grids, previous specifications. |
| Next possible nodes | `RequirementSuggestionNode`, `AuditTrailNode`. |

### `RequirementSuggestionNode`

| Aspect | Description |
| --- | --- |
| Purpose | Suggest required administrative clauses, technical clauses, supplier response fields, and evaluation criteria. |
| Inputs | Retrieved KB context and purchasing need profile. |
| Outputs | `selected_template_ids`, `selected_technical_clause_ids`, `selected_administrative_clause_ids`, `selected_evaluation_grid_id`. |
| Next possible nodes | `SpecificationDraftingNode`, `ClarificationQuestionNode`. |

### `SpecificationDraftingNode`

| Aspect | Description |
| --- | --- |
| Purpose | Generate a draft specification document. |
| Inputs | Need profile, selected templates, clauses, evaluation grid, previous specifications. |
| Outputs | `specification_draft`, `specification_assumptions`, `specification_missing_inputs`. |
| Next possible nodes | `SpecificationReviewNode`, `ClarificationQuestionNode`, `AuditTrailNode`. |

### `SpecificationReviewNode`

| Aspect | Description |
| --- | --- |
| Purpose | Pause for human review of the draft specification. |
| Inputs | Draft specification and reviewer checklist. |
| Outputs | `specification_validation_status`, `specification_reviewer_comments`, `approved_specification`. |
| Next possible nodes | `TenderLaunchPreparationNode`, `SpecificationDraftingNode`, `EndNode`. |

### `TenderLaunchPreparationNode`

| Aspect | Description |
| --- | --- |
| Purpose | Prepare tender launch metadata and supplier communication drafts. |
| Inputs | Approved specification, supplier shortlist, tender process rules. |
| Outputs | `tender_package`, `supplier_shortlist`, `submission_deadline`, draft invitation email. |
| Next possible nodes | `MailboxMonitoringNode`, `AuditTrailNode`. |

### `MailboxMonitoringNode`

| Aspect | Description |
| --- | --- |
| Purpose | Monitor the procurement mailbox for tender-related messages and attachments. |
| Inputs | `tender_id`, mailbox folder, supplier shortlist, deadline. |
| Outputs | `email_intake_log`, `supplier_email_threads`, `attachments_index`. |
| Next possible nodes | `SupplierResponseExtractionNode`, `EndNode`. |

### `SupplierResponseExtractionNode`

| Aspect | Description |
| --- | --- |
| Purpose | Extract structured supplier response data from emails and attachments. |
| Inputs | Email threads, attachments, tender response requirements. |
| Outputs | `supplier_responses_structured`, `extraction_confidence`, `missing_documents_by_supplier`. |
| Next possible nodes | `ComplianceScreeningNode`, `ClarificationDraftingNode`, `AuditTrailNode`. |

### `ComplianceScreeningNode`

| Aspect | Description |
| --- | --- |
| Purpose | Check mandatory requirements before scoring. |
| Inputs | Structured responses, administrative clauses, technical clauses, mandatory prerequisites. |
| Outputs | `mandatory_compliance_results`, missing document flags, non-compliance findings. |
| Next possible nodes | `ClarificationDraftingNode`, `OfferEvaluationNode`, `RecommendationGenerationNode`. |

### `ClarificationDraftingNode`

| Aspect | Description |
| --- | --- |
| Purpose | Draft clarification requests when information is missing or ambiguous. |
| Inputs | Compliance findings, extraction uncertainties, missing document list. |
| Outputs | `clarification_requests`, `clarification_validation_status`. |
| Next possible nodes | `MailboxMonitoringNode`, `SupplierResponseExtractionNode`, `AuditTrailNode`. |

### `OfferEvaluationNode`

| Aspect | Description |
| --- | --- |
| Purpose | Apply evaluation grid, scoring criteria, and weighted scoring. |
| Inputs | Structured responses, evaluation grid, scoring criteria, compliance results. |
| Outputs | `technical_scores`, `financial_scores`, `weighted_scores`, `evaluation_evidence`. |
| Next possible nodes | `SupplierRankingNode`, `AuditTrailNode`. |

### `SupplierRankingNode`

| Aspect | Description |
| --- | --- |
| Purpose | Rank suppliers and identify trade-offs. |
| Inputs | Weighted scores, compliance results, risks, strengths, weaknesses. |
| Outputs | `supplier_ranking`, `supplier_risks`, `supplier_strengths`, `supplier_weaknesses`. |
| Next possible nodes | `RecommendationGenerationNode`, `AuditTrailNode`. |

### `RecommendationGenerationNode`

| Aspect | Description |
| --- | --- |
| Purpose | Generate a justified recommendation with evidence, ranking logic, conditions, and risks. |
| Inputs | Supplier ranking, evaluation evidence, selection rules, GraphRAG citations. |
| Outputs | `recommendation_draft`, `recommendation_rationale`, `award_conditions`, `residual_risks`. |
| Next possible nodes | `RecommendationReviewNode`, `AuditTrailNode`. |

### `RecommendationReviewNode`

| Aspect | Description |
| --- | --- |
| Purpose | Pause for human review of VERA's recommendation. |
| Inputs | Recommendation draft, ranking, risks, evidence. |
| Outputs | `recommendation_validation_status`, reviewer comments. |
| Next possible nodes | `FinalDecisionNode`, `RecommendationGenerationNode`, `EndNode`. |

### `FinalDecisionNode`

| Aspect | Description |
| --- | --- |
| Purpose | Record the final human decision. |
| Inputs | Approved recommendation or human override. |
| Outputs | `final_decision`, `selected_supplier_id`, `selected_response_id`, `human_decision_notes`, `decision_id`. |
| Next possible nodes | `AuditTrailNode`, `EndNode`. |

### `AuditTrailNode`

| Aspect | Description |
| --- | --- |
| Purpose | Persist traceability data for retrieval, scoring, recommendations, and human decisions. |
| Inputs | Current workflow state and event metadata. |
| Outputs | Updated `audit_trail`, retrieval citations, decision log. |
| Next possible nodes | Return to originating node, `EndNode`. |

### `EndNode`

| Aspect | Description |
| --- | --- |
| Purpose | Close the workflow instance. |
| Inputs | Final state or cancellation reason. |
| Outputs | Completed workflow record. |
| Next possible nodes | None. |
