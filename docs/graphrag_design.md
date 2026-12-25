# GraphRAG Design For VERA

This document describes the future GraphRAG pipeline for VERA. It is design documentation only. No GraphRAG code, graph database, embeddings, vector index, or LangGraph implementation is created in this phase.

## 1. Purpose Of GraphRAG In VERA

GraphRAG will allow VERA to retrieve procurement knowledge using both semantic similarity and explicit relationships between procurement entities. VERA's Knowledge Base contains structured records such as purchasing needs, categories, templates, clauses, evaluation grids, supplier responses, and decisions. GraphRAG will turn those records into a connected retrieval layer.

The goal is to help VERA answer procurement questions with context that is both relevant and traceable. For example, when a user asks for a specification for a cloud service, VERA should retrieve not only text that mentions cloud services, but also the related category, templates, required clauses, evaluation grid, previous specifications, and similar tenders.

The implemented Enterprise AI Brain now consumes this retrieval layer through session-aware and section-aware queries. For example, a warranty answer can retrieve warranty-related clauses and prior specifications, while a security section can retrieve security clauses, certification criteria, and data-protection evidence.

## 2. Why GraphRAG Is Preferred Over Traditional RAG

Traditional RAG retrieves chunks based mainly on semantic similarity. That is useful, but procurement tasks often require relationship-aware reasoning:

- a purchasing need belongs to a category;
- a category uses specific templates and clauses;
- a tender is generated from a need;
- a supplier response answers a tender;
- a decision is based on evaluation results and selects a supplier.

GraphRAG is preferred because it can combine:

- semantic retrieval for finding relevant text;
- graph traversal for finding related entities;
- traceability from recommendation back to evidence;
- structured reasoning over procurement relationships;
- better context assembly for complex workflows such as supplier comparison and award recommendation.

Traditional RAG may retrieve a relevant clause or template in isolation. GraphRAG can retrieve the full procurement context around that clause or template.

## 3. Procurement Graph Nodes

The following Knowledge Base entities will become graph nodes:

| Node | Source Data | Primary ID |
| --- | --- | --- |
| `PurchasingNeed` | `kb/purchasing_needs/` | `need_id` |
| `PurchasingCategory` | `kb/categories/` | `category_id` |
| `SpecificationTemplate` | `kb/specification_templates/` | `template_id` |
| `AdministrativeClause` | `kb/administrative_clauses/` | `clause_id` |
| `TechnicalClause` | `kb/technical_clauses/` | `clause_id` |
| `EvaluationGrid` | `kb/evaluation_criteria/` | `grid_id` |
| `ScoringCriterion` | `kb/scoring_criteria/` | `criterion_id` |
| `Tender` | `kb/tenders/` | `tender_id` |
| `Supplier` | `kb/suppliers/` | `supplier_id` |
| `SupplierResponse` | `kb/supplier_responses/` | `response_id` |
| `Decision` | `kb/decisions/` | `decision_id` |
| `PreviousSpecification` | `kb/previous_specifications/` | `previous_spec_id` |

## 4. Entity Relationships

Core relationships:

| Source | Relationship | Target | Purpose |
| --- | --- | --- | --- |
| `PurchasingNeed` | `BELONGS_TO` | `PurchasingCategory` | Classifies the need. |
| `PurchasingNeed` | `USES` | `SpecificationTemplate` | Links the need to relevant templates. |
| `PurchasingNeed` | `EVALUATED_BY` | `EvaluationGrid` | Identifies the evaluation model for future offers. |
| `SpecificationTemplate` | `REQUIRES` | `AdministrativeClause` | Connects templates to required administrative clauses. |
| `SpecificationTemplate` | `REQUIRES` | `TechnicalClause` | Connects templates to required technical clauses. |
| `EvaluationGrid` | `CONTAINS` | `ScoringCriterion` | Links grids to weighted scoring criteria. |
| `Tender` | `GENERATED_FROM` | `PurchasingNeed` | Links a tender to the need that created it. |
| `Tender` | `USES` | `SpecificationTemplate` | Identifies the tender specification template. |
| `Tender` | `EVALUATED_BY` | `EvaluationGrid` | Identifies the grid used for evaluation. |
| `Supplier` | `SUBMITS` | `SupplierResponse` | Links suppliers to their offers. |
| `SupplierResponse` | `RESPONDS_TO` | `Tender` | Links an offer to the tender. |
| `SupplierResponse` | `EVALUATED_BY` | `EvaluationGrid` | Links a response to the scoring model. |
| `Decision` | `SELECTS` | `Supplier` | Identifies the recommended or selected supplier. |
| `Decision` | `RECOMMENDS` | `SupplierResponse` | Identifies the selected offer. |
| `Decision` | `BASED_ON` | `EvaluationGrid` | Connects the decision to evaluation evidence. |
| `PreviousSpecification` | `REUSES_CONTEXT_FROM` | `Tender` | Links historical specifications to their tender origin. |

Additional derived relationships may be created during ingestion:

- `PurchasingCategory PARENT_OF PurchasingCategory`
- `Supplier ACTIVE_IN PurchasingCategory`
- `AdministrativeClause APPLIES_TO PurchasingCategory`
- `TechnicalClause APPLIES_TO PurchasingCategory`
- `ScoringCriterion APPLIES_TO PurchasingCategory`
- `Decision EVALUATES SupplierResponse`

## 5. Graph Construction Pipeline

The future graph construction pipeline will transform the Knowledge Base into a graph and vector retrieval layer.

### Step 1. KB JSON

The source data is the Phase 1 Knowledge Base stored as JSON files under `kb/`. Each record already includes stable IDs and typed fields such as `entity_type`, `category_id`, `template_ids`, `clause_id`, `tender_id`, `supplier_id`, and `response_id`.

### Step 2. Entity Extraction

The ingestion process will read each JSON file and extract graph nodes from:

- top-level objects with stable IDs;
- nested catalog arrays such as `purchasing_needs`, `templates`, `clauses`, `suppliers`, and `supplier_responses`;
- entity labels from `entity_type`;
- primary IDs from fields such as `need_id`, `template_id`, `clause_id`, and `response_id`.

### Step 3. Relationship Creation

Relationships will be created from:

- explicit `graph_relationships` arrays;
- typed reference fields such as `category_id`, `template_ids`, `technical_clause_ids`, `administrative_clause_ids`, `evaluation_grid_id`, `tender_id`, `supplier_id`, and `selected_supplier_id`;
- derived relationships based on catalog fields, such as supplier categories and category parent IDs.

### Step 4. Graph Database

A future graph database, such as Neo4j, can store nodes and relationships. The graph database will support traversal queries such as:

- find all clauses required by a template;
- find previous specifications linked to a similar category;
- find all supplier responses for a tender;
- find decisions that selected a supplier in similar procurements.

### Step 5. Vector Index

A vector index will store embedded text chunks from the KB. Chunk sources may include:

- specification sections;
- clause descriptions;
- scoring criterion guidance;
- supplier response summaries;
- previous specification context;
- decision rationales;
- email examples.

Each chunk should preserve metadata such as `entity_type`, primary ID, category, source file, and related graph node IDs.

### Step 6. Retrieval

The retrieval layer will combine graph traversal and vector search. Graph traversal will provide structured relationships, while vector search will provide semantically similar text.

## 6. Retrieval Pipeline

The future retrieval pipeline will work as follows:

### Step 1. User Query

The user asks VERA a question or submits a purchasing need, such as:

`We need a cloud backup solution for critical workloads with EU data residency.`

### Step 2. Entity Detection

VERA detects procurement entities and concepts in the query:

- likely category: `CAT_CLOUD_SERVICES`;
- possible templates: cloud subscription templates;
- likely clauses: cloud availability, encryption, data residency, exit assistance;
- likely evaluation criteria: SLA, security, scalability, data protection, price.

### Step 3. Graph Traversal

GraphRAG traverses graph relationships:

- category to templates;
- templates to clauses;
- category to evaluation grids;
- evaluation grids to scoring criteria;
- category to previous specifications;
- previous tenders to supplier responses and decisions.

### Step 4. Semantic Search

The vector index retrieves chunks that are semantically related to the query, including:

- cloud service specification examples;
- data protection clauses;
- previous cloud backup specification references;
- supplier response examples with SLA and data residency language.

### Step 5. Context Assembly

VERA assembles a context package containing:

- graph paths;
- relevant records;
- retrieved text chunks;
- source IDs;
- confidence or relevance scores;
- missing information that should be clarified.

### Step 6. LLM Generation

The LLM uses the assembled context to generate:

- clarification questions;
- specification drafts;
- clause recommendations;
- supplier comparison summaries;
- justified recommendations.

The LLM output should cite or preserve source IDs so that users can trace recommendations back to the KB.

## 7. How GraphRAG Helps VERA

### Specification Generation

GraphRAG helps VERA generate specifications by retrieving the full connected package for a purchasing need:

- category;
- relevant templates;
- required administrative clauses;
- required technical clauses;
- evaluation grids;
- previous specifications.

This reduces the risk of drafting a specification that is missing mandatory clauses, acceptance controls, or category-specific requirements.

### Clause Selection

GraphRAG helps clause selection by following relationships from:

`PurchasingNeed -> PurchasingCategory -> SpecificationTemplate -> Required Clauses`

It can also retrieve similar previous specifications to check which clauses were used in comparable tenders.

### Supplier Comparison

GraphRAG helps compare suppliers by connecting:

`Tender -> SupplierResponse -> Supplier -> EvaluationGrid -> ScoringCriterion`

This allows VERA to compare offers not only by text similarity, but by structured criteria such as price, compliance, delivery time, warranty, technical quality, missing documents, and risks.

### Recommendation Generation

GraphRAG helps generate recommendations by retrieving:

- evaluation criteria and scoring weights;
- supplier response evidence;
- previous decisions;
- risks and missing documents;
- relevant clauses and tender requirements.

The recommendation can therefore explain why one supplier is preferred, what risks remain, and which conditions should be validated before award.

## 8. Graph Construction Diagram

```mermaid
flowchart TD
    KB[KB JSON Files] --> Reader[JSON Reader]
    Reader --> EntityExtraction[Entity Extraction]
    Reader --> Chunking[Text Chunking]

    EntityExtraction --> Nodes[Graph Nodes]
    EntityExtraction --> RelationshipCreation[Relationship Creation]
    RelationshipCreation --> Edges[Graph Edges]

    Nodes --> GraphDB[(Graph Database)]
    Edges --> GraphDB

    Chunking --> Embeddings[Embeddings]
    Embeddings --> VectorDB[(Vector Database)]

    GraphDB --> RetrievalLayer[GraphRAG Retrieval Layer]
    VectorDB --> RetrievalLayer
```

## 9. Retrieval Pipeline Diagram

```mermaid
flowchart TD
    Query[User Query Or Purchasing Need] --> EntityDetection[Entity Detection]
    EntityDetection --> GraphTraversal[Graph Traversal]
    EntityDetection --> SemanticSearch[Semantic Search]

    GraphTraversal --> GraphDB[(Graph Database)]
    SemanticSearch --> VectorDB[(Vector Database)]

    GraphDB --> GraphResults[Related Entities And Paths]
    VectorDB --> VectorResults[Relevant Text Chunks]

    GraphResults --> ContextAssembly[Context Assembly]
    VectorResults --> ContextAssembly

    ContextAssembly --> LLM[LLM Generation]
    LLM --> Output[Draft, Answer, Comparison, Or Recommendation]
```

## 10. Future Technologies

The following technologies are candidates for future implementation:

| Technology | Role |
| --- | --- |
| Neo4j | Graph database for procurement entities and relationships. |
| Vector Database | Stores embedded KB chunks for semantic search. |
| Embeddings | Converts KB text chunks and user queries into vector representations. |
| LLM | Generates questions, drafts, summaries, comparisons, and recommendations using retrieved context. |
| LangGraph | Orchestrates the end-to-end procurement workflow and human validation points. |

Technology selection remains future work. This design does not require a specific database or model provider at this stage.

## 11. Current Status Vs Future Implementation

| Area | Current Status | Future Implementation |
| --- | --- | --- |
| Knowledge Base JSON | Available | Continue using as source data for ingestion. |
| Graph schema documentation | Available | Convert schema into graph loader rules. |
| Graph database | Not implemented | Create nodes and relationships in Neo4j or another graph store. |
| Vector index | Not implemented | Chunk and embed KB content. |
| Embeddings | Not implemented | Select embedding model and metadata strategy. |
| GraphRAG retrieval | Not implemented | Combine graph traversal and vector search. |
| LLM generation | Not implemented | Use retrieved context to generate procurement artifacts. |
| LangGraph orchestration | Not implemented | Route GraphRAG calls through workflow nodes. |

## 12. Design Summary

GraphRAG will be the retrieval backbone of VERA. It will connect procurement entities, preserve traceability, and provide structured evidence for specification drafting, clause selection, supplier comparison, and recommendation generation.

The current Knowledge Base is ready to serve as source material, but GraphRAG itself remains a future implementation phase.
