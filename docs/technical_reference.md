# VERA - Technical Reference

Detailed setup, API and integration notes. For an overview of the product, read the [README](../README.md).

VERA is an intelligent procurement agent based on RAG / GraphRAG.

Repository: `eva-procurement-agent`.

The product was first called EVA. The technical names keep this former name on purpose: the repository, the folders, the database `eva.db`, the Docker services and volumes, the `EVA_*` variables, the `/eva/workflows` addresses and the classes of the code.

## Objective

The project aims to assist procurement teams in:
- Preparing specifications documents
- Managing calls for tenders
- Structuring procurement knowledge
- Analyzing supplier responses
- Comparing offers
- Supporting supplier selection decisions

## Knowledge Base Structure

The knowledge base contains:
- Purchasing needs
- Specification templates
- Evaluation criteria
- Administrative clauses
- Technical clauses
- Supplier selection rules
- Supplier responses
- Tender process documentation

## Docker Development Setup

VERA includes a development-friendly Docker setup with:

- `eva-app`: FastAPI backend runtime exposed on `http://localhost:8000`
- `eva-frontend`: React/Vite development server exposed on `http://localhost:5173`
- `neo4j`: Neo4j database for graph storage and import work
- `graph_exports`: Docker volume mounted at `data/graph_exports`
- `eva_data`: Docker volume mounted at `data/` so SQLite data survives container recreation

### 1. Configure Environment

Create a local `.env` file from the example:

```bash
cp .env.example .env
```

Default values:

```env
NEO4J_URI=bolt://neo4j:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=change_me
EVA_DATABASE_PATH=data/eva.db
EVA_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
VITE_EVA_API_BASE_URL=http://localhost:8000
```

For local development, change `NEO4J_PASSWORD` before using Neo4j beyond simple testing.

Every variable is described in `.env.example`. Save `.env` as UTF-8 without BOM, otherwise the first variable is ignored. When the backend runs outside Docker, set `NEO4J_URI=bolt://localhost:7688`.

### 2. Build Services

```bash
docker compose build
```

### 3. Start Services

```bash
docker compose up -d
```

This starts Neo4j, the FastAPI backend, and the Vite frontend. The backend container runs continuously with:

```bash
uvicorn src.api.main:app --host 0.0.0.0 --port 8000
```

Open the backend:

```text
http://localhost:8000
```

Open Swagger:

```text
http://localhost:8000/docs
```

Open the VERA UI:

```text
http://localhost:5173
```

Check container status:

```bash
docker compose ps
docker compose ps -a
docker compose logs eva-app --tail=100
```

After changing the code or switching commits, run both commands. The backend only loads new code when it restarts, and the frontend container watches the files by polling, because Windows file changes are not announced to containers:

```bash
docker compose up -d
docker compose restart eva-app
```

### 4. Run Tests Inside The App Container

```bash
docker compose run --rm eva-app python -m unittest discover
```

Tests are intentionally run as an explicit command. The normal `eva-app` service command starts the FastAPI server and must not be replaced by `python -m unittest discover`.

#### Run All Checks Without Docker

Python 3.11 and Node.js 22 are required. Backend, from the repository root, inside a virtual environment:

```bash
pip install -r requirements-dev.txt -c constraints.txt
python -m unittest discover
```

Frontend:

```bash
cd frontend
npm ci
npm run lint
npm run test
npm run build
```

`.github/workflows/ci.yml` runs the same checks on every push and pull request.

#### Back Up The Local Database

Stop the backend first, then copy the file. `data/backups/` is ignored by Git:

```bash
mkdir -p data/backups
cp data/eva.db data/backups/eva-backup.db
```

With Docker Compose, the database lives in the `eva_data` volume, not in the local `data/` folder.

### 5. Access Neo4j Browser

Open:

```text
http://localhost:7475
```

Use:

- username: value of `NEO4J_USERNAME`
- password: value of `NEO4J_PASSWORD`
- Bolt URI inside Docker: `bolt://neo4j:7687`
- Bolt URI from host tools: `bolt://localhost:7688`

VERA maps Neo4j to development ports `7475` and `7688` on the host to avoid conflicts with another local GraphRAG or Neo4j project using the default `7474` and `7687` ports.

### 6. Import The KB Graph Into Neo4j

Start Neo4j:

```bash
docker compose up -d neo4j
```

Run the importer inside Docker:

```bash
docker compose run --rm eva-app python -m src.graph.neo4j_importer --log-level INFO
```

Run a dry-run import without writing to Neo4j:

```bash
docker compose run --rm eva-app python -m src.graph.neo4j_importer --dry-run
```

To run the importer from the host machine, use the host Bolt port:

```powershell
$env:NEO4J_URI="bolt://localhost:7688"
python -m src.graph.neo4j_importer --log-level INFO
```

### 7. Verify Neo4j

Check service status:

```bash
docker compose ps neo4j
```

Verify counts in Neo4j Browser:

```cypher
MATCH (n:EVAEntity)
RETURN n.entity_type AS entity_type, count(n) AS count
ORDER BY count DESC;
```

```cypher
MATCH ()-[r]->()
RETURN type(r) AS relationship_type, count(r) AS count
ORDER BY count DESC;
```

Inspect one imported node:

```cypher
MATCH (n:EVAEntity {id: "PN1001"})
RETURN n.id, n.entity_type, n.source_path, n.raw_data_json;
```

Inspect outgoing neighbors:

```cypher
MATCH (source:EVAEntity {id: "PN1001"})-[r]->(target:EVAEntity)
RETURN source.id AS source_id, type(r) AS relationship_type, target.id AS target_id
ORDER BY relationship_type, target_id;
```

Find a short graph path:

```cypher
MATCH path = (source:EVAEntity {id: "PN1001"})-[*1..3]->(target:EVAEntity)
RETURN [node IN nodes(path) | node.id] AS node_ids,
       [rel IN relationships(path) | type(rel)] AS relationship_types,
       length(path) AS length
LIMIT 10;
```

### 8. Query The Graph From Python

The `Neo4jGraphRepository` provides reusable read methods for the imported graph:

- `get_node_by_id(node_id)`
- `get_neighbors(node_id)`
- `get_nodes_by_type(entity_type)`
- `get_relationships_by_type(relationship_type)`
- `find_paths(source_id, target_id, max_depth=3)`
- `search_nodes_by_text(query, limit=10)`
- `graph_summary()`

Example from inside Docker:

```bash
docker compose run --rm eva-app python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); repo = Neo4jGraphRepository(client); print(repo.graph_summary()); client.close()"
```

Example from the host machine:

```powershell
$env:NEO4J_URI="bolt://localhost:7688"
python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); repo = Neo4jGraphRepository(client); print(repo.get_node_by_id('PN1001')); client.close()"
```

### 9. Retrieve GraphRAG Context

The `GraphRetriever` combines text matching, graph relationships, and neighboring nodes. It returns structured retrieval data only; it does not call an LLM and does not generate procurement documents.

Example complete procurement context retrieval inside Docker:

```bash
docker compose run --rm eva-app python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.rag.graph_retriever import GraphRetriever; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); retriever = GraphRetriever(Neo4jGraphRepository(client)); result = retriever.retrieve_complete_procurement_context('Need laptops for finance analysts with warranty and fast delivery'); print({'confidence': result.confidence_score, 'sources': result.source_ids[:10], 'evidence': result.supporting_evidence[:3]}); client.close()"
```

Retrieve specific context by category:

```bash
docker compose run --rm eva-app python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.rag.graph_retriever import GraphRetriever; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); retriever = GraphRetriever(Neo4jGraphRepository(client)); result = retriever.retrieve_templates('CAT_IT_EQUIPMENT'); print([(node.entity_id, node.entity_type, node.relevance_score) for node in result.retrieved_nodes[:10]]); client.close()"
```

Equivalent host example:

```powershell
$env:NEO4J_URI="bolt://localhost:7688"
python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.rag.graph_retriever import GraphRetriever; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); retriever = GraphRetriever(Neo4jGraphRepository(client)); print(retriever.retrieve_suppliers('CAT_IT_EQUIPMENT').source_ids[:10]); client.close()"
```

### 10. Assemble Retrieval Context

The `RetrievalContextAssembler` converts one or more `RetrievalResult` objects into a grouped `ContextPackage`. This package is suitable for future prompt construction, but it does not call an LLM and does not generate procurement documents.

Example inside Docker:

```bash
docker compose run --rm eva-app python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.rag.context_assembler import RetrievalContextAssembler; from src.rag.graph_retriever import GraphRetriever; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); retriever = GraphRetriever(Neo4jGraphRepository(client)); result = retriever.retrieve_complete_procurement_context('Need laptops for finance analysts with warranty and fast delivery'); package = RetrievalContextAssembler().assemble(result, max_entities=25); print({'confidence': package.confidence_score, 'sections': [(section.name, len(section.entities)) for section in package.sections], 'sources': package.source_ids[:10]}); client.close()"
```

Example host command:

```powershell
$env:NEO4J_URI="bolt://localhost:7688"
python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.rag.context_assembler import RetrievalContextAssembler; from src.rag.graph_retriever import GraphRetriever; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); retriever = GraphRetriever(Neo4jGraphRepository(client)); package = RetrievalContextAssembler().assemble(retriever.retrieve_templates('CAT_IT_EQUIPMENT'), max_entities=10); print(package); client.close()"
```

### 11. Prepare Prompts

The `PromptBuilder` converts a `ContextPackage` into structured prompt payloads. It supports:

- `purchasing_need_analysis`
- `specification_generation`
- `supplier_comparison`
- `recommendation_generation`

Prompt preparation does not call an LLM, run LangGraph, or generate final procurement documents.

Example inside Docker:

```bash
docker compose run --rm eva-app python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.prompts.prompt_builder import PromptBuilder; from src.rag.context_assembler import RetrievalContextAssembler; from src.rag.graph_retriever import GraphRetriever; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); retriever = GraphRetriever(Neo4jGraphRepository(client)); context = RetrievalContextAssembler().assemble(retriever.retrieve_complete_procurement_context('Need laptops for finance analysts with warranty and fast delivery'), max_entities=25); prompt = PromptBuilder().build_prompt(context, 'specification_generation'); print({'type': prompt.metadata.prompt_type, 'version': prompt.metadata.version, 'sources': prompt.source_ids[:10], 'preview': prompt.full_prompt[:500]}); client.close()"
```

Host example:

```powershell
$env:NEO4J_URI="bolt://localhost:7688"
python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.prompts.prompt_builder import PromptBuilder; from src.rag.context_assembler import RetrievalContextAssembler; from src.rag.graph_retriever import GraphRetriever; client = Neo4jClient.from_env().connect(); client.verify_connectivity(); retriever = GraphRetriever(Neo4jGraphRepository(client)); context = RetrievalContextAssembler().assemble(retriever.retrieve_suppliers('CAT_IT_EQUIPMENT'), max_entities=10); prompt = PromptBuilder().build_supplier_comparison_prompt(context); print(prompt.full_prompt); client.close()"
```

### 12. Configure NVIDIA LLM

VERA uses NVIDIA API as the primary LLM provider through an OpenAI-compatible client.

Add these values to `.env`:

```env
NVIDIA_API_KEY=your_nvidia_api_key
LLM_PROVIDER=nvidia
LLM_BASE_URL=https://integrate.api.nvidia.com/v1
LLM_API_KEY=${NVIDIA_API_KEY}
LLM_MODEL=meta/llama-3.3-70b-instruct
ANSWER_MAX_TOKENS=1200
LLM_TIMEOUT_SECONDS=120
USE_LANGGRAPH_WORKFLOW=false
USE_LANGGRAPH_SPECIFICATION_WORKFLOW=false
USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW=false
USE_LANGGRAPH_RECOMMENDATION_WORKFLOW=false
```

Do not commit `.env` and do not print API keys in logs.

Supported provider names:

- `nvidia`: implemented with OpenAI-compatible chat completions
- `groq`: placeholder for future implementation
- `ollama`: placeholder for future implementation

### 13. Test LLM Integration Without Real API Calls

The test suite uses mock providers and fake OpenAI-compatible clients. It does not call NVIDIA:

```bash
python -m unittest tests.test_llm_client
```

Example mock usage:

```bash
python -c "from src.llm import LLMClient, MockLLMProvider; from src.rag.models import PromptMetadata, PromptPackage; prompt = PromptPackage(PromptMetadata('v1-test','purchasing_need_analysis','2026-07-03T00:00:00+00:00'),'system','context','evidence','constraints','format','full prompt',['PN1'],0.8); client = LLMClient(MockLLMProvider('mock response')); print(client.generate(prompt))"
```

### 14. Run A Real NVIDIA Generation Call

After setting `NVIDIA_API_KEY` in `.env`, build a `PromptPackage` and call the LLM client:

```bash
python -c "from src.llm import LLMClient; from src.prompts.prompt_builder import PromptBuilder; from src.rag.models import ContextPackage, ContextSection, RetrievedEntity; entity = RetrievedEntity('PN1','PurchasingNeed','kb/needs.json',{'title':'Laptop refresh for Finance'},0.9,['example']); context = ContextPackage('Need laptops',[ContextSection('purchasing_need','Purchasing Need',[entity],['PN1'],0.9)],[],['Example evidence'],['PN1'],0.85,1); prompt = PromptBuilder().build_purchasing_need_analysis_prompt(context); client = LLMClient.from_env(); print(client.generate(prompt))"
```

This performs a real API call. Use it only after verifying the API key and model configuration.

If NVIDIA requests time out, increase `LLM_TIMEOUT_SECONDS` in `.env`. The API returns a clean `504` response for LLM timeouts instead of exposing a traceback.

### 15. Run VERA Service

`EVAService` orchestrates retrieval, context assembly, prompt preparation, and LLM generation. It does not use LangGraph, does not expose an API, does not create a UI, and does not write generated files.

Run with a mock LLM provider:

```bash
python -c "from src.llm import LLMClient, MockLLMProvider; from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity; from src.services import EVAService; result = RetrievalResult('Need laptops',[RetrievedEntity('PN_DEMO','PurchasingNeed','kb/demo.json',{'title':'Laptop refresh'},0.9,['demo'])],[EvidencePath('PN_DEMO','ST_DEMO',['USES'],['PN_DEMO','ST_DEMO'],1,'PN_DEMO -[USES]-> ST_DEMO')],['Demo evidence'],['PN_DEMO'],0.8); retriever = type('DemoRetriever', (), {'retrieve_by_need_text': lambda self, text: result, 'retrieve_complete_procurement_context': lambda self, text: result})(); service = EVAService(graph_retriever=retriever, llm_client=LLMClient(MockLLMProvider('Mock VERA service response'))); response = service.analyze_purchasing_need('Need laptops for Finance'); print({'operation': response.metadata.operation, 'text': response.generated_text, 'sources': response.source_ids})"
```

Run with Neo4j retrieval and NVIDIA provider:

```bash
python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.llm import LLMClient; from src.rag.graph_retriever import GraphRetriever; from src.services import EVAService; neo4j = Neo4jClient.from_env().connect(); neo4j.verify_connectivity(); service = EVAService(graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j)), llm_client=LLMClient.from_env()); response = service.analyze_purchasing_need('Need laptops for Finance analysts with warranty and fast delivery'); print({'operation': response.metadata.operation, 'provider': response.llm_response.provider, 'model': response.llm_response.model, 'sources': response.source_ids[:10], 'text': response.generated_text[:500]}); neo4j.close()"
```

The NVIDIA example performs a real API call and requires `NVIDIA_API_KEY` in `.env`.

### 16. Run LangGraph Purchasing Need Workflow

VERA includes a first minimal LangGraph workflow for purchasing need analysis. It runs these nodes:

- `need_intake_node`
- `retrieval_node`
- `context_assembly_node`
- `prompt_building_node`
- `llm_generation_node`
- `response_formatting_node`

The workflow reuses the existing retriever, context assembler, prompt builder, and LLM client. Human validation, UI behavior, and file-based document generation are still outside this workflow.

Mock workflow example:

```bash
python -c "from src.llm import LLMClient, MockLLMProvider; from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity; from src.workflows import EVAPurchasingNeedWorkflow; result = RetrievalResult('Need laptops',[RetrievedEntity('PN_WORKFLOW','PurchasingNeed','kb/demo.json',{'title':'Laptop refresh'},0.9,['demo'])],[EvidencePath('PN_WORKFLOW','CAT_IT_EQUIPMENT',['BELONGS_TO'],['PN_WORKFLOW','CAT_IT_EQUIPMENT'],1,'PN_WORKFLOW -[BELONGS_TO]-> CAT_IT_EQUIPMENT')],['Workflow demo evidence'],['PN_WORKFLOW'],0.8); retriever = type('DemoRetriever', (), {'retrieve_by_need_text': lambda self, text: result})(); workflow = EVAPurchasingNeedWorkflow(graph_retriever=retriever, llm_client=LLMClient(MockLLMProvider('Mock workflow response'))); response = workflow.analyze_purchasing_need('Need laptops for Finance'); print({'operation': response.metadata.operation, 'text': response.generated_text, 'sources': response.source_ids})"
```

Workflow with Neo4j retrieval and configured LLM provider:

```bash
python -c "from src.graph.neo4j_client import Neo4jClient; from src.graph.graph_repository import Neo4jGraphRepository; from src.llm import LLMClient; from src.rag.graph_retriever import GraphRetriever; from src.workflows import EVAPurchasingNeedWorkflow; neo4j = Neo4jClient.from_env().connect(); neo4j.verify_connectivity(); workflow = EVAPurchasingNeedWorkflow(graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j)), llm_client=LLMClient.from_env()); response = workflow.analyze_purchasing_need('Need laptops for Finance analysts with warranty and fast delivery'); print({'operation': response.metadata.operation, 'provider': response.llm_response.provider, 'sources': response.source_ids[:10], 'text': response.generated_text[:500]}); neo4j.close()"
```

Specification generation workflow with mock dependencies:

```bash
python -c "from src.llm import LLMClient, MockLLMProvider; from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity; from src.workflows import EVASpecificationGenerationWorkflow; result = RetrievalResult('Need laptops',[RetrievedEntity('PN_SPEC','PurchasingNeed','kb/demo.json',{'title':'Laptop refresh'},0.9,['demo'])],[EvidencePath('PN_SPEC','ST_DEMO',['USES'],['PN_SPEC','ST_DEMO'],1,'PN_SPEC -[USES]-> ST_DEMO')],['Specification workflow demo evidence'],['PN_SPEC'],0.8); retriever = type('DemoRetriever', (), {'retrieve_complete_procurement_context': lambda self, text: result})(); workflow = EVASpecificationGenerationWorkflow(graph_retriever=retriever, llm_client=LLMClient(MockLLMProvider('Mock specification workflow response'))); response = workflow.generate_specification_draft('Need laptops for Finance'); print({'operation': response.metadata.operation, 'text': response.generated_text, 'sources': response.source_ids})"
```

Supplier comparison workflow with mock dependencies:

```bash
python -c "from src.llm import LLMClient, MockLLMProvider; from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity; from src.workflows import EVASupplierComparisonWorkflow; result = RetrievalResult('Compare offers',[RetrievedEntity('SR_DEMO','SupplierResponse','kb/demo.json',{'supplier':'Demo Supplier','price':12000},0.9,['demo'])],[EvidencePath('SR_DEMO','TENDER_DEMO',['RESPONDS_TO'],['SR_DEMO','TENDER_DEMO'],1,'SR_DEMO -[RESPONDS_TO]-> TENDER_DEMO')],['Supplier comparison workflow demo evidence'],['SR_DEMO'],0.8); retriever = type('DemoRetriever', (), {'retrieve_complete_procurement_context': lambda self, text: result})(); workflow = EVASupplierComparisonWorkflow(graph_retriever=retriever, llm_client=LLMClient(MockLLMProvider('Mock supplier comparison workflow response'))); response = workflow.compare_suppliers('Compare supplier offers for laptop tender'); print({'operation': response.metadata.operation, 'text': response.generated_text, 'sources': response.source_ids})"
```

Recommendation generation workflow with mock dependencies:

```bash
python -c "from src.llm import LLMClient, MockLLMProvider; from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity; from src.workflows import EVARecommendationWorkflow; result = RetrievalResult('Recommend award',[RetrievedEntity('DEC_DEMO','Decision','kb/demo.json',{'selected_supplier':'Demo Supplier','justification':'Best weighted score'},0.9,['demo'])],[EvidencePath('DEC_DEMO','TENDER_DEMO',['BASED_ON'],['DEC_DEMO','TENDER_DEMO'],1,'DEC_DEMO -[BASED_ON]-> TENDER_DEMO')],['Recommendation workflow demo evidence'],['DEC_DEMO'],0.8); retriever = type('DemoRetriever', (), {'retrieve_complete_procurement_context': lambda self, text: result})(); workflow = EVARecommendationWorkflow(graph_retriever=retriever, llm_client=LLMClient(MockLLMProvider('Mock recommendation workflow response'))); response = workflow.generate_recommendation('Prepare a recommendation for laptop tender'); print({'operation': response.metadata.operation, 'text': response.generated_text, 'sources': response.source_ids})"
```

### 17. Run FastAPI API

The FastAPI layer exposes VERA service methods over HTTP. It can optionally route selected endpoints through LangGraph workflows using feature flags. Every endpoint except `/health` requires a signed-in user (see "Authentication and RBAC" below). The `curl` examples in this document omit authentication for brevity; sign in once and reuse the session:

```bash
curl -c cookies.txt -H "Content-Type: application/json" -d "{\"email\":\"you@example.com\",\"password\":\"...\"}" http://localhost:8000/auth/login
curl -b cookies.txt http://localhost:8000/tenders
curl -b cookies.txt -H "X-CSRF-Token: <csrf_token returned by the login>" -X POST http://localhost:8000/tenders/actions/sync
```

Endpoints:

- `GET /health`
- `POST /eva/run`
- `POST /eva/analyze-need`
- `POST /eva/generate-specification`

Authentication and RBAC:

- `GET /health` is public.
- Every other route requires a signed-in user, including `/docs`. The only exceptions are `POST /auth/login` and the Gmail and Microsoft webhooks, which verify their caller themselves and refuse everything until configured.
- Users sign in with an email and password (Argon2id). The session is stored on the server; the browser holds an HttpOnly cookie. Sessions end after 2 hours without activity or 12 hours in total.
- State-changing requests must send the `X-CSRF-Token` header returned by `POST /auth/login` and `GET /auth/me`.
- There is no public sign-up. Create the first administrator from the command line, then create the other accounts on the Users page:

  ```bash
  docker compose run --rm eva-app python -m src.auth.cli create-admin --email you@example.com --name "Your Name"
  ```

  Without Docker, run `python -m src.auth.cli create-admin ...` from the repository root. `reset-password --email ...` recovers an account when no administrator can sign in. Both print a temporary password that must be changed at first sign-in.
- A user may hold several roles, but can never approve their own request:

  | Role | Rights |
  | --- | --- |
  | `buyer` | Use the assistant, create tenders, manage suppliers, offers, actions, and workflows, request validations |
  | `validator` | Approve or reject validations, specifications, and award decisions |
  | `admin` | Manage accounts and integrations, read the connected mailbox; no purchasing or approval right |

- All signed-in users can read all tenders.
- Open the UI with the same host name as the API (`http://localhost:5173` with `http://localhost:8000`), otherwise the browser does not send the session cookie.
- Actor fields such as assignment, validation decision, and workflow human-action performer are stamped from the authenticated principal on the backend; request-body actor fields are retained only for backward-compatible schemas and are not trusted.
- `POST /eva/compare-suppliers`
- `POST /eva/generate-recommendation`
- `POST /supplier/pipeline`
- `POST /validation/request`
- `POST /validation/{validation_id}/decision`
- `GET /validation/{validation_id}`

For local development with a mock LLM, leave `LLM_PROVIDER` unset. Neo4j still needs to be running for real graph retrieval:

```bash
docker compose up -d neo4j
uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
```

To route `POST /eva/analyze-need` through the LangGraph purchasing need workflow, set:

```env
USE_LANGGRAPH_WORKFLOW=true
```

To route `POST /eva/generate-specification` through the LangGraph specification generation workflow, set:

```env
USE_LANGGRAPH_SPECIFICATION_WORKFLOW=true
```

To route `POST /eva/compare-suppliers` through the LangGraph supplier comparison workflow, set:

```env
USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW=true
```

To route `POST /eva/generate-recommendation` through the LangGraph recommendation workflow, set:

```env
USE_LANGGRAPH_RECOMMENDATION_WORKFLOW=true
```

When these flags are `false`, the endpoints keep the original `EVAService` behavior.

### 17A. Backend Procurement Sessions

VERA now includes persistent backend procurement sessions. These sessions are the backend-owned working memory for procurement discovery interviews and are stored in SQLite through the existing `EVA_DATABASE_PATH` configuration. The Procurement Assistant keeps its browser cache as an offline resilience layer, but confirmed answers are synchronized to the backend when the session API is available.

Session endpoints:

- `POST /procurement/sessions`
- `GET /procurement/sessions`
- `GET /procurement/sessions/{session_id}`
- `PATCH /procurement/sessions/{session_id}/answers`
- `POST /procurement/sessions/{session_id}/skip`
- `POST /procurement/sessions/{session_id}/review`
- `POST /procurement/sessions/{session_id}/confirm-checkpoint`
- `POST /procurement/sessions/{session_id}/generate`
- `POST /procurement/sessions/{session_id}/retry`
- `GET /procurement/sessions/{session_id}/timeline`

Each session stores the session ID, user ID, tender reference, status, current stage, category, complexity, revision, answered and skipped questions, question queue, structured procurement sections, requirement lifecycle records, risk lifecycle records, assumptions, clauses, contradictions, missing information, evidence, quality scores, validation checkpoints, readiness, review status, generation gate state, timestamps, creator, and last modifier.

Create a session:

```bash
curl -X POST http://localhost:8000/procurement/sessions \
  -H "Content-Type: application/json" \
  -d "{\"user_id\":\"buyer_1\",\"tender_reference\":\"RFP-2026-LAPTOPS\"}"
```

Submit or edit an answer with optimistic revision control:

```bash
curl -X PATCH http://localhost:8000/procurement/sessions/{session_id}/answers \
  -H "Content-Type: application/json" \
  -d "{\"expected_revision\":1,\"changed_question_id\":\"products_services\",\"answer\":\"Business laptops and docking stations\",\"action\":\"answer_submitted\",\"idempotency_key\":\"answer-001\"}"
```

Stale updates return `409 Conflict` with the current backend revision:

```json
{
  "detail": {
    "error": "stale_procurement_revision",
    "current_revision": 12,
    "submitted_revision": 10
  }
}
```

Confirm a validation checkpoint:

```bash
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/confirm-checkpoint \
  -H "Content-Type: application/json" \
  -d "{\"expected_revision\":12,\"checkpoint_id\":\"scope_confirmation\",\"confirmed_by\":\"buyer_1\",\"comments\":\"Scope reviewed.\"}"
```

Generate through the backend gate:

```bash
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/generate \
  -H "Content-Type: application/json" \
  -d "{\"expected_revision\":13,\"idempotency_key\":\"generate-001\"}"
```

Blocked generation returns structured blockers:

```json
{
  "generation_allowed": false,
  "blocking_reasons": [
    {
      "code": "ACCEPTANCE_CRITERIA_MISSING",
      "message": "Acceptance criteria are incomplete.",
      "related_question_id": "acceptance_phases"
    }
  ]
}
```

Retrieve the immutable session timeline:

```bash
curl http://localhost:8000/procurement/sessions/{session_id}/timeline
```

The backend orchestration is LangGraph-compatible. It currently runs typed deterministic agent functions for need analysis, knowledge retrieval, clarification planning, requirement writing, risk analysis, evaluation design, clause recommendation, conflict detection, quality review, human validation, specification assembly, persistence, and audit. Routing is dependency-aware, so a budget, security, quantity, warranty, or evaluation edit recomputes only affected session sections and preserves unaffected lifecycle records.

The unified orchestration endpoint routes a request to one of the four LangGraph workflows. It accepts an optional `operation` field:

- `purchasing_need_analysis`
- `specification_generation`
- `supplier_comparison`
- `recommendation_generation`

If `operation` is omitted, VERA uses simple rule-based routing:

- recommendation keywords route to recommendation generation;
- comparison keywords route to supplier comparison;
- specification, RFP, or RFQ keywords route to specification generation;
- other requests default to purchasing need analysis.

Run with Docker:

```bash
docker compose up -d neo4j
docker compose run --rm -p 8000:8000 eva-app uvicorn src.api.main:app --host 0.0.0.0 --port 8000
```

Run with NVIDIA provider:

```env
NVIDIA_API_KEY=your_nvidia_api_key
LLM_PROVIDER=nvidia
LLM_BASE_URL=https://integrate.api.nvidia.com/v1
LLM_API_KEY=${NVIDIA_API_KEY}
LLM_MODEL=meta/llama-3.3-70b-instruct
ANSWER_MAX_TOKENS=1200
```

Health check:

```bash
curl http://localhost:8000/health
```

Run VERA through the orchestrator with an explicit operation:

```bash
curl -X POST http://localhost:8000/eva/run \
  -H "Content-Type: application/json" \
  -d "{\"operation\":\"specification_generation\",\"text\":\"Draft a specification for laptops for Finance analysts\"}"
```

Run VERA through the orchestrator with inferred routing:

```bash
curl -X POST http://localhost:8000/eva/run \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Compare supplier offers for the laptop refresh tender\"}"
```

Run VERA through the orchestrator and require explicit human validation:

```bash
curl -X POST http://localhost:8000/eva/run \
  -H "Content-Type: application/json" \
  -d "{\"operation\":\"recommendation_generation\",\"text\":\"Prepare an award recommendation for the laptop refresh tender\",\"require_validation\":true,\"validation_type\":\"award_recommendation_review\",\"requested_by\":\"procurement\"}"
```

When `require_validation` is `true`, VERA runs the selected workflow, creates a pending validation record, and attaches validation metadata to the response. It does not approve, reject, award, or finalize the decision.

The API runtime persists `/eva/run` orchestration history in SQLite. Each persisted run includes routing details, workflow name, validation linkage when applicable, source IDs, confidence score, status, errors, and ordered audit events. The response includes a `run_id` when history persistence is enabled.

VERA also includes an additive central shared-state orchestrator for the planned multi-agent architecture. It does not replace existing endpoints or duplicate business logic. It carries stable references such as `procurement_project_id`, `tender_reference`, Gmail processing run IDs, supplier response IDs, unresolved supplier response IDs, evaluation IDs, comparison/recommendation IDs, human validation ID/status, warnings, errors, and audit trace IDs. Agent/node execution events are persisted separately for traceability.

Central workflow APIs:

```bash
curl -X POST "http://localhost:8000/eva/workflows" \
  -H "Content-Type: application/json" \
  -d "{\"tender_reference\":\"RFP-2026-IT\",\"metadata\":{\"evaluation_matrix\":{\"matrix_id\":\"rfp-2026-it\",\"matrix_version\":\"v1\"}}}"

curl "http://localhost:8000/eva/workflows/WORKFLOW_ID"

curl "http://localhost:8000/eva/workflows/WORKFLOW_ID/events"

curl -X POST "http://localhost:8000/eva/workflows/WORKFLOW_ID/resume" \
  -H "Content-Type: application/json" \
  -d "{\"updates\":{\"human_validation_status\":\"approved\"},\"human_action\":{\"type\":\"validation_decision\",\"performed_by\":\"buyer\"}}"
```

The central orchestrator maps existing capabilities into explicit agents: Need Analysis, Knowledge Retrieval, Specification Drafting, Tender Support, Mailbox Intake, Supplier Response Extraction, Supplier Evaluation, Recommendation, Human Validation, and Audit. It stops at explicit checkpoints such as `awaiting_tender_assignment`, `awaiting_evaluation_matrix`, and `awaiting_award_validation`. A workflow that is `failed`, `blocked`, `interrupted` by a server stop, or waiting for a matrix or a tender goes on with the `resume` call: the stage concerned is tried again and the completed work is reused. When the server starts, the workflows it left running are marked `interrupted`; nothing restarts by itself. `GET /eva/workflows?status=interrupted` lists them. It never evaluates before supplier-response extraction and tender resolution, never compares across tenders, never recommends from stale/incompatible evaluations, and never creates a final supplier award automatically.

Central workflow source-of-truth mapping:

| Agent | Existing service/repository reused | Stable references written to shared state |
| --- | --- | --- |
| Need Analysis / Knowledge Retrieval | `ProcurementSessionService` backed by `SQLiteProcurementSessionRepository` | `procurement_project_id`, `need_profile_id`, evidence IDs, readiness metadata |
| Specification Drafting | `EnterpriseAIBrainService` backed by `SQLiteAISpecificationRepository` | deterministic `specification_document_id`, requirements revision |
| Tender Support | Tender Registry source of truth backed by `SQLiteSupplierPipelineRepository` generated-tender events | `tender_reference` and generated tender pipeline run events |
| Mailbox Intake | `GmailInboxProcessingService` and `SQLiteGmailInboxProcessingRepository` | `gmail_processing_run_id`, supplier response IDs, current-run evaluation/comparison/recommendation IDs when already persisted |
| Supplier Response Extraction | `SQLiteGmailSupplierResponseRepository` plus `TenderResolutionService` | resolved and unresolved supplier response IDs, canonical tender reference |
| Supplier Evaluation | `SupplierResponseEvaluationService` and `SQLiteGmailSupplierEvaluationRepository` using the tender-specific matrix | deterministic evaluation IDs |
| Comparison / Recommendation | `SupplierComparisonService`, `AwardRecommendationService`, and their SQLite repositories | deterministic comparison and recommendation IDs |
| Human Validation | `ValidationService` backed by validation persistence when configured | pending validation ID/status; approval is read only from the persisted validation record |

Example `/eva/run` response without validation:

```json
{
  "status": "ok",
  "data": {
    "metadata": {
      "operation": "compare_suppliers",
      "prompt_type": "supplier_comparison"
    },
    "generated_text": "...",
    "metadata_extra": {
      "run_id": "generated-run-id",
      "orchestration": {
        "operation": "supplier_comparison",
        "inferred": true,
        "reason": "matched_supplier_comparison_keywords"
      }
    }
  }
}
```

Example `/eva/run` response with validation:

```json
{
  "status": "ok",
  "data": {
    "metadata": {
      "operation": "generate_recommendation",
      "prompt_type": "recommendation_generation"
    },
    "generated_text": "...",
    "metadata_extra": {
      "run_id": "generated-run-id",
      "orchestration": {
        "operation": "recommendation_generation",
        "inferred": false,
        "reason": "operation_provided"
      },
      "validation": {
        "validation_id": "generated-id",
        "status": "pending",
        "request": {
          "target_id": "REQ_API",
          "validation_type": "award_recommendation_review",
          "requested_by": "procurement"
        },
        "decision": null
      }
    }
  }
}
```

Orchestration history endpoints:

```bash
curl http://localhost:8000/eva/runs
curl "http://localhost:8000/eva/runs?status=completed"
curl "http://localhost:8000/eva/runs?operation=supplier_comparison"
curl "http://localhost:8000/eva/runs?limit=25&offset=50"
curl "http://localhost:8000/eva/runs?status=completed&start_at=2026-07-01T00:00:00Z&end_at=2026-07-31T23:59:59Z"
curl http://localhost:8000/eva/runs/generated-run-id
curl http://localhost:8000/eva/runs/generated-run-id/events
```

`GET /eva/runs` is paginated by default. The default limit is `50`, the maximum limit is `200`, and the default offset is `0`. A request may combine a date range with either `status` or `operation`, but `status` and `operation` cannot be used together yet.

Example run history response:

```json
{
  "status": "ok",
  "data": {
    "runs": [
      {
        "run_id": "generated-run-id",
        "request_text": "Compare supplier offers for the laptop refresh tender",
        "requested_operation": null,
        "selected_operation": "supplier_comparison",
        "inferred": true,
        "routing_reason": "matched_supplier_comparison_keywords",
        "workflow_name": "EVASupplierComparisonWorkflow",
        "validation_requested": false,
        "validation_id": null,
        "response_request_id": "REQ_API",
        "source_ids": ["PN_API"],
        "confidence_score": 0.9,
        "status": "completed",
        "error_type": null,
        "error_message": null
      }
    ],
    "pagination": {
      "limit": 50,
      "offset": 0,
      "returned": 1,
      "total": 123,
      "has_more": true
    }
  }
}
```

Example run events response:

```json
{
  "status": "ok",
  "data": {
    "events": [
      {"sequence": 1, "event_type": "request_received"},
      {"sequence": 2, "event_type": "operation_selected"},
      {"sequence": 3, "event_type": "workflow_started"},
      {"sequence": 4, "event_type": "workflow_completed"},
      {"sequence": 5, "event_type": "run_completed"}
    ]
  }
}
```

Internal-only orchestration history cleanup:

```bash
curl -X POST http://localhost:8000/eva/runs/cleanup \
  -H "Content-Type: application/json" \
  --data-raw '{
    "older_than_days": 90,
    "statuses": ["completed", "failed"],
    "dry_run": true
  }'
```

Cleanup response:

```json
{
  "status": "ok",
  "data": {
    "cutoff_timestamp": "2026-04-14T12:00:00+00:00",
    "statuses": ["completed", "failed"],
    "dry_run": true,
    "runs_matched": 12,
    "runs_deleted": 0,
    "events_deleted": 48
  }
}
```

To execute cleanup, repeat the same request with `"dry_run": false`. Cleanup is explicit and irreversible when `dry_run=false`; it deletes matching orchestration runs and their linked events. VERA refuses to delete `started` runs through this endpoint.

Analyze a purchasing need:

```bash
curl -X POST http://localhost:8000/eva/analyze-need \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Need laptops for Finance analysts with warranty and fast delivery\"}"
```

Analyze a purchasing need with LangGraph enabled:

```bash
USE_LANGGRAPH_WORKFLOW=true uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
curl -X POST http://localhost:8000/eva/analyze-need \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Need laptops for Finance analysts with warranty and fast delivery\"}"
```

Generate specification support:

```bash
curl -X POST http://localhost:8000/eva/generate-specification \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Need laptops for Finance analysts with warranty and fast delivery\"}"
```

Generate specification support with LangGraph enabled:

```bash
USE_LANGGRAPH_SPECIFICATION_WORKFLOW=true uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
curl -X POST http://localhost:8000/eva/generate-specification \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Need laptops for Finance analysts with warranty and fast delivery\"}"
```

Compare suppliers:

```bash
curl -X POST http://localhost:8000/eva/compare-suppliers \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Compare supplier offers for the laptop refresh tender\"}"
```

Compare suppliers with LangGraph enabled:

```bash
USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW=true uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
curl -X POST http://localhost:8000/eva/compare-suppliers \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Compare supplier offers for the laptop refresh tender\"}"
```

Generate recommendation support:

```bash
curl -X POST http://localhost:8000/eva/generate-recommendation \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Prepare a decision-support recommendation for the laptop refresh tender\"}"
```

Generate recommendation support with LangGraph enabled:

```bash
USE_LANGGRAPH_RECOMMENDATION_WORKFLOW=true uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
curl -X POST http://localhost:8000/eva/generate-recommendation \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"Prepare a decision-support recommendation for the laptop refresh tender\"}"
```

### 18. Human Validation Layer

VERA includes a first in-memory human validation layer. It is intentionally explicit: VERA does not automatically approve, reject, award, or block a procurement decision. A validation record starts as `pending`, and a human decision must be submitted through the validation endpoint.

Validation statuses:

- `pending`
- `approved`
- `changes_requested`
- `rejected`

Create a validation request:

```bash
curl -X POST http://localhost:8000/validation/request \
  -H "Content-Type: application/json" \
  -d "{\"target_id\":\"REQ_API\",\"validation_type\":\"recommendation_generation\",\"requested_by\":\"procurement\",\"summary\":\"Validate recommendation before award\",\"metadata\":{\"workflow\":\"recommendation_generation\"}}"
```

Example response:

```json
{
  "status": "ok",
  "data": {
    "validation_id": "generated-id",
    "status": "pending",
    "request": {
      "target_id": "REQ_API",
      "validation_type": "recommendation_generation"
    }
  }
}
```

Record a human decision:

```bash
curl -X POST http://localhost:8000/validation/generated-id/decision \
  -H "Content-Type: application/json" \
  -d "{\"status\":\"changes_requested\",\"decided_by\":\"procurement_manager\",\"comments\":\"Clarify implementation risk before award\",\"changes_requested\":[\"Add risk mitigation conditions\"]}"
```

Retrieve a validation record:

```bash
curl http://localhost:8000/validation/generated-id
```

### 19. Procurement Mailbox Intake

VERA includes a first rule-based procurement mailbox intake module. It prepares the mailbox layer for future integration, but it does not connect to Microsoft Graph, Gmail, IMAP, Exchange, or any live mailbox yet.

The mailbox intake layer can:

- normalize raw email data into `EmailMessage` objects;
- classify procurement-related emails;
- detect tender references such as `RFP-2026-IT` or `RFQ-2601`;
- infer supplier names from sender metadata;
- detect supplier submissions using subject/body keywords and attachments;
- return procurement emails, detected supplier submissions, and ignored emails.

Example local usage:

```bash
python -c "from src.mailbox import EmailAttachment, EmailMessage, ProcurementMailboxService; email = EmailMessage(message_id='MSG-001', sender='Acme Cloud <sales@acme-cloud.com>', recipients=['procurement@example.com'], subject='Technical and financial offer for RFP-2026-IT', body='Please find attached our proposal for RFP-2026-IT.', attachments=[EmailAttachment(filename='technical_offer.pdf', content_type='application/pdf', size_bytes=2048)]); result = ProcurementMailboxService().scan([email]); submission = result.detected_supplier_submissions[0]; print({'supplier': submission.supplier_name, 'tender_reference': submission.tender_reference, 'confidence': submission.confidence_score, 'reasons': submission.detection_reasons})"
```

Example parsed procurement submission:

```json
{
  "message_id": "MSG-001",
  "supplier_name": "Acme Cloud",
  "supplier_email": "sales@acme-cloud.com",
  "tender_reference": "RFP-2026-IT",
  "confidence_score": 1.0,
  "detection_reasons": [
    "tender_reference_detected",
    "attachments_present",
    "submission_keywords_detected",
    "supplier_detected"
  ]
}
```

### 20. Supplier Response Extraction

VERA includes a first rule-based supplier response extraction module. It converts detected `SupplierSubmission` objects into structured draft response records. It does not call an LLM, run LangGraph, perform OCR, parse PDF contents, or connect to a mailbox.

The extraction layer can detect, when available:

- supplier name and supplier email;
- tender reference;
- proposed price and currency;
- delivery time;
- warranty;
- attachment filenames;
- missing information;
- extraction reasons and confidence score.

Example local usage:

```bash
python -c "from src.mailbox import EmailAttachment, EmailMessage, SupplierSubmission; from src.supplier_response import SupplierResponseExtractionService; submission = SupplierSubmission(message_id='MSG-001', supplier_name='Acme Cloud', supplier_email='sales@acme-cloud.com', tender_reference='RFP-2026-IT', subject='Technical and financial offer for RFP-2026-IT', attachments=[EmailAttachment(filename='Acme_Technical_Offer.pdf'), EmailAttachment(filename='Acme_Financial_Offer.xlsx')], confidence_score=1.0); email = EmailMessage(message_id='MSG-001', sender='Acme Cloud <sales@acme-cloud.com>', recipients=['procurement@example.com'], subject=submission.subject, body='Our total proposed price is 48,500 USD. Delivery time is 14 days. Warranty period: 36 months.', attachments=submission.attachments); draft = SupplierResponseExtractionService().extract(submission, email=email).draft; print({'supplier': draft.supplier_name, 'price': draft.commercial_info.proposed_price, 'currency': draft.commercial_info.currency, 'delivery': draft.commercial_info.delivery_time, 'warranty': draft.commercial_info.warranty, 'missing': draft.missing_information})"
```

Example extraction output:

```json
{
  "supplier_name": "Acme Cloud",
  "supplier_email": "sales@acme-cloud.com",
  "tender_reference": "RFP-2026-IT",
  "commercial_info": {
    "proposed_price": 48500.0,
    "currency": "USD",
    "delivery_time": "14 days",
    "warranty": "36 months"
  },
  "technical_info": {
    "attachment_filenames": [
      "Acme_Technical_Offer.pdf",
      "Acme_Financial_Offer.xlsx"
    ]
  },
  "missing_information": [],
  "confidence_score": 1.0
}
```

### 21. Supplier Evaluation

VERA includes a first rule-based supplier evaluation module. It evaluates `SupplierResponseDraft` objects produced by the extraction layer. It does not call an LLM, run LangGraph, parse PDFs, or apply final procurement governance rules.

The evaluation layer checks:

- price availability;
- currency availability;
- delivery time availability;
- warranty availability;
- attachments availability;
- missing information penalty;
- extraction confidence.

It returns technical, commercial, compliance, and overall scores, plus strengths, weaknesses, risks, and a recommendation hint.

Example local usage:

```bash
python -c "from src.evaluation import SupplierEvaluationService; from src.supplier_response import ExtractedCommercialInfo, ExtractedTechnicalInfo, SupplierResponseDraft; draft = SupplierResponseDraft(message_id='MSG-001', supplier_name='Acme Cloud', supplier_email='sales@acme-cloud.com', tender_reference='RFP-2026-IT', commercial_info=ExtractedCommercialInfo(proposed_price=48500.0, currency='USD', delivery_time='14 days', warranty='36 months'), technical_info=ExtractedTechnicalInfo(attachment_filenames=['technical_offer.pdf','financial_offer.xlsx'], technical_documents=['technical_offer.pdf'], financial_documents=['financial_offer.xlsx']), missing_information=[], confidence_score=0.9); result = SupplierEvaluationService().evaluate(draft); print({'supplier': result.supplier_name, 'technical_score': result.technical_score, 'commercial_score': result.commercial_score, 'compliance_score': result.compliance_score, 'overall_score': result.overall_score, 'recommendation_hint': result.recommendation_hint})"
```

Example evaluation output:

```json
{
  "supplier_name": "Acme Cloud",
  "technical_score": 96.67,
  "commercial_score": 100.0,
  "compliance_score": 95.0,
  "overall_score": 99.0,
  "strengths": [
    "Proposed price is available.",
    "Currency is available.",
    "Delivery time is available.",
    "Warranty information is available.",
    "Supplier provided attachments."
  ],
  "weaknesses": [],
  "risks": [],
  "recommendation_hint": "Strong candidate for detailed evaluation."
}
```

### 22. Supplier Pipeline API

The supplier pipeline endpoint exposes the current rule-based supplier intake flow over FastAPI. It accepts sample email data and returns mailbox intake results, extracted supplier response drafts, supplier evaluation results, ranking results, and a rule-based award recommendation.

This endpoint does not connect to a real mailbox, call an LLM, run LangGraph, use OCR, or parse PDF contents.

Set `require_validation` to `true` to create a pending human validation record for the ranking result and award recommendation. VERA never approves, rejects, or awards automatically; a human decision is still mandatory before any supplier award.

Example request:

```bash
curl -X POST http://localhost:8000/supplier/pipeline \
  -H "Content-Type: application/json" \
  --data-raw '{
    "emails": [
      {
        "message_id": "MSG-ACME",
        "sender": "Acme Cloud <sales@acme-cloud.com>",
        "recipients": ["procurement@example.com"],
        "subject": "Technical and financial offer for RFP-2026-IT",
        "body": "Our total proposed price is 48,500 USD. Delivery time is 14 days. Warranty period: 36 months.",
        "attachments": [
          {
            "filename": "Acme_Technical_Offer_RFP-2026-IT.pdf",
            "content_type": "application/pdf",
            "size_bytes": 2048
          },
          {
            "filename": "Acme_Financial_Offer_RFP-2026-IT.xlsx",
            "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "size_bytes": 1024
          }
        ]
      },
      {
        "message_id": "MSG-BRAVO",
        "sender": "Bravo IT <bid@bravo-it.com>",
        "recipients": ["procurement@example.com"],
        "subject": "Commercial offer for RFP-2026-IT",
        "body": "Our total proposed price is 52,000 USD.",
        "attachments": [
          {
            "filename": "Bravo_Commercial_Offer_RFP-2026-IT.pdf",
            "content_type": "application/pdf",
            "size_bytes": 1536
          }
        ]
      }
    ]
  }'
```

Example response shape:

```json
{
  "status": "ok",
  "data": {
    "pipeline_run_id": "generated-pipeline-run-id",
    "mailbox_intake": {
      "procurement_email_count": 2,
      "detected_submission_count": 2,
      "ignored_email_count": 0
    },
    "supplier_pipeline": [
      {
        "response_draft": {
          "supplier_name": "Acme Cloud",
          "tender_reference": "RFP-2026-IT",
          "commercial_info": {
            "proposed_price": 48500.0,
            "currency": "USD",
            "delivery_time": "14 days",
            "warranty": "36 months"
          }
        },
        "evaluation": {
          "technical_score": 100.0,
          "commercial_score": 100.0,
          "compliance_score": 100.0,
          "overall_score": 100.0,
          "recommendation_hint": "Strong candidate for detailed evaluation."
        }
      },
      {
        "response_draft": {
          "supplier_name": "Bravo IT",
          "tender_reference": "RFP-2026-IT",
          "commercial_info": {
            "proposed_price": 52000.0,
            "currency": "USD",
            "delivery_time": null,
            "warranty": null
          }
        },
        "evaluation": {
          "technical_score": 92.33,
          "commercial_score": 50.0,
          "compliance_score": 73.5,
          "overall_score": 64.7,
          "recommendation_hint": "Incomplete or moderate response; clarification is recommended."
        }
      }
    ],
    "ranking_result": {
      "ranking": [
        {
          "position": 1,
          "supplier_name": "Acme Cloud",
          "supplier_email": "sales@acme-cloud.com",
          "overall_score": 100.0,
          "score_difference_from_leader": 0.0,
          "is_tied": false
        },
        {
          "position": 2,
          "supplier_name": "Bravo IT",
          "supplier_email": "bid@bravo-it.com",
          "overall_score": 64.7,
          "score_difference_from_leader": 35.3,
          "is_tied": false
        }
      ],
      "best_supplier": {
        "supplier_name": "Acme Cloud",
        "supplier_email": "sales@acme-cloud.com",
        "overall_score": 100.0
      },
      "score_difference": 35.3,
      "ties_detected": false
    },
    "award_recommendation": {
      "recommended_supplier_name": "Acme Cloud",
      "recommendation_summary": "Recommend Acme Cloud for shortlist review.",
      "human_validation_required": true
    }
  }
}
```

Supplier pipeline history endpoints:

```bash
curl http://localhost:8000/supplier/pipeline-runs
curl "http://localhost:8000/supplier/pipeline-runs?status=completed"
curl "http://localhost:8000/supplier/pipeline-runs?tender_reference=RFP-2026-IT"
curl "http://localhost:8000/supplier/pipeline-runs?limit=25&offset=50"
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id/events
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id/trace
```

Example supplier pipeline history response:

```json
{
  "status": "ok",
  "data": {
    "runs": [
      {
        "pipeline_run_id": "generated-pipeline-run-id",
        "email_count": 2,
        "procurement_email_count": 2,
        "detected_submission_count": 2,
        "ignored_email_count": 0,
        "supplier_count": 2,
        "best_supplier_name": "Acme Cloud",
        "best_supplier_email": "sales@acme-cloud.com",
        "tender_reference": "RFP-2026-IT",
        "validation_requested": false,
        "validation_id": null,
        "final_decision_id": null,
        "final_decision_status": null,
        "selected_supplier_name": null,
        "decided_by": null,
        "status": "completed",
        "error_type": null,
        "error_message": null
      }
    ],
    "pagination": {
      "limit": 50,
      "offset": 0,
      "returned": 1,
      "total": 1,
      "has_more": false
    }
  }
}
```

Example supplier pipeline events response:

```json
{
  "status": "ok",
  "data": {
    "events": [
      {"sequence": 1, "event_type": "pipeline_received"},
      {"sequence": 2, "event_type": "mailbox_scan_completed"},
      {"sequence": 3, "event_type": "submission_detected"},
      {"sequence": 4, "event_type": "extraction_completed"},
      {"sequence": 5, "event_type": "evaluation_completed"},
      {"sequence": 6, "event_type": "ranking_completed"},
      {"sequence": 7, "event_type": "pipeline_completed"}
    ]
  }
}
```

Example request with human validation:

```bash
curl -X POST http://localhost:8000/supplier/pipeline \
  -H "Content-Type: application/json" \
  --data-raw '{
    "require_validation": true,
    "validation_type": "supplier_award_recommendation",
    "requested_by": "procurement",
    "emails": [
      {
        "message_id": "MSG-ACME",
        "sender": "Acme Cloud <sales@acme-cloud.com>",
        "recipients": ["procurement@example.com"],
        "subject": "Technical and financial offer for RFP-2026-IT",
        "body": "Our total proposed price is 48,500 USD. Delivery time is 14 days. Warranty period: 36 months.",
        "attachments": [
          {"filename": "Acme_Technical_Offer_RFP-2026-IT.pdf"},
          {"filename": "Acme_Financial_Offer_RFP-2026-IT.xlsx"}
        ]
      }
    ]
  }'
```

Example validation metadata in the response:

```json
{
  "validation": {
    "validation_id": "generated-id",
    "status": "pending",
    "request": {
      "target_id": "supplier:Acme Cloud",
      "validation_type": "supplier_award_recommendation",
      "requested_by": "procurement",
      "eva_response": {
        "ranking_result": {
          "best_supplier": {
            "supplier_name": "Acme Cloud",
            "overall_score": 100.0
          }
        },
        "award_recommendation": {
          "recommended_supplier_name": "Acme Cloud",
          "human_validation_required": true
        }
      }
    },
    "decision": null
  }
}
```

Complete human-controlled award flow:

1. Run `POST /supplier/pipeline` with `require_validation=true`.
2. Review the returned ranking and award recommendation.
3. Approve the validation record with `POST /validation/{validation_id}/decision`.
4. Record the final human decision with `POST /supplier/award-decision`, including `pipeline_run_id` when the decision comes from a persisted supplier pipeline run.

Approve the validation record:

```bash
curl -X POST http://localhost:8000/validation/generated-id/decision \
  -H "Content-Type: application/json" \
  --data-raw '{
    "status": "approved",
    "decided_by": "procurement_manager",
    "comments": "Recommendation reviewed and approved for final award decision."
  }'
```

Record the final supplier award decision:

```bash
curl -X POST http://localhost:8000/supplier/award-decision \
  -H "Content-Type: application/json" \
  --data-raw '{
    "validation_id": "generated-id",
    "pipeline_run_id": "generated-pipeline-run-id",
    "selected_supplier_name": "Acme Cloud",
    "selected_supplier_email": "sales@acme-cloud.com",
    "tender_reference": "RFP-2026-IT",
    "decided_by": "procurement_director",
    "decision_status": "awarded",
    "comments": "Final award decision recorded after approved validation.",
    "metadata": {
      "committee": "procurement"
    }
  }'
```

Final decision lifecycle rules:

- only one active final decision can exist for a validation record;
- resubmitting the exact same final decision returns the existing record;
- submitting a different final decision for the same validation record returns `409 Conflict`;
- `awarded` and `negotiation_required` require a selected supplier name and email;
- `rejected`, `tender_relaunched`, and `cancelled` may omit selected supplier details;
- if the validation snapshot contains a tender reference, VERA preserves it on the final decision record;
- when `pipeline_run_id` is provided, VERA verifies that the validation record was created from the same supplier pipeline run.

Example final decision response:

```json
{
  "status": "ok",
  "data": {
    "decision_id": "generated-decision-id",
    "validation_id": "generated-id",
    "pipeline_run_id": "generated-pipeline-run-id",
    "selected_supplier_name": "Acme Cloud",
    "selected_supplier_email": "sales@acme-cloud.com",
    "tender_reference": "RFP-2026-IT",
    "decision_status": "awarded",
    "decided_by": "procurement_director",
    "comments": "Final award decision recorded after approved validation.",
    "validation_snapshot": {
      "status": "approved"
    },
    "recommendation_snapshot": {
      "recommended_supplier_name": "Acme Cloud",
      "human_validation_required": true
    }
  }
}
```

Final supplier decisions can be retrieved with:

```bash
curl http://localhost:8000/supplier/award-decisions
curl "http://localhost:8000/supplier/award-decisions?tender_reference=RFP-2026-IT"
curl http://localhost:8000/supplier/award-decisions/by-validation/generated-id
curl http://localhost:8000/supplier/award-decisions/by-pipeline-run/generated-pipeline-run-id
curl http://localhost:8000/supplier/award-decisions/generated-decision-id
```

Example supplier pipeline trace response:

```json
{
  "status": "ok",
  "data": {
    "supplier_pipeline_run": {
      "pipeline_run_id": "generated-pipeline-run-id",
      "status": "completed",
      "validation_id": "generated-id",
      "final_decision_id": "generated-decision-id",
      "final_decision_status": "awarded",
      "selected_supplier_name": "Acme Cloud",
      "decided_by": "procurement_director"
    },
    "pipeline_events": [
      {"sequence": 1, "event_type": "pipeline_received"},
      {"sequence": 2, "event_type": "mailbox_scan_completed"},
      {"sequence": 3, "event_type": "pipeline_completed"}
    ],
    "ranking_snapshot": {
      "best_supplier": {
        "supplier_name": "Acme Cloud",
        "overall_score": 100.0
      }
    },
    "award_recommendation_snapshot": {
      "recommended_supplier_name": "Acme Cloud",
      "human_validation_required": true
    },
    "validation_record": {
      "validation_id": "generated-id",
      "status": "approved"
    },
    "validation_decision": {
      "status": "approved",
      "decided_by": "procurement_manager"
    },
    "final_award_decision": {
      "decision_id": "generated-decision-id",
      "pipeline_run_id": "generated-pipeline-run-id",
      "decision_status": "awarded"
    }
  }
}
```

Idempotent retry example:

```bash
curl -X POST http://localhost:8000/supplier/award-decision \
  -H "Content-Type: application/json" \
  --data-raw '{
    "validation_id": "generated-id",
    "selected_supplier_name": "Acme Cloud",
    "selected_supplier_email": "sales@acme-cloud.com",
    "tender_reference": "RFP-2026-IT",
    "decided_by": "procurement_director",
    "decision_status": "awarded",
    "comments": "Final award decision recorded after approved validation."
  }'
```

If the payload is identical to the first accepted decision for that validation ID, VERA returns the existing decision record. If the payload differs, VERA returns:

```json
{
  "detail": "A different final award decision already exists for this validation."
}
```

VERA does not automatically select the supplier. The human decision-maker must explicitly provide the selected supplier, and the final decision is blocked unless the validation record is approved.

Tender lifecycle aggregate view:

VERA exposes a read-only tender lifecycle aggregate that summarizes the current state of a tender across supplier pipeline runs, ranking snapshots, validation records, and final award decisions.

Lifecycle statuses:

| Status | Meaning |
| --- | --- |
| `intake_started` | A supplier pipeline run exists but has not completed yet. |
| `responses_received` | The pipeline completed, but no suppliers or ranking snapshot are available. |
| `evaluated` | Supplier submissions were evaluated but no recommendation snapshot is available. |
| `recommendation_ready` | A completed pipeline has ranking and recommendation data. |
| `pending_validation` | A human validation record exists and is pending. |
| `changes_requested` | Human validation requested changes. |
| `validation_rejected` | Human validation rejected the recommendation, or a final rejected decision is recorded. |
| `approved_for_decision` | Human validation is approved and no final decision has been recorded yet. |
| `awarded` | A final human award decision was recorded. |
| `negotiation_required` | A final human decision requires supplier negotiation. |
| `tender_relaunched` | A final human decision relaunched the tender. |
| `cancelled` | A final human decision cancelled the tender. |
| `failed` | The latest supplier pipeline run failed. |

Lifecycle endpoints:

```bash
curl http://localhost:8000/tenders
curl "http://localhost:8000/tenders?lifecycle_status=pending_validation"
curl "http://localhost:8000/tenders?search=RFP-2026&limit=25&offset=0"
curl "http://localhost:8000/tenders?start_at=2026-07-01T00:00:00%2B00:00&end_at=2026-07-31T23:59:59%2B00:00"
curl http://localhost:8000/tenders/summary
curl http://localhost:8000/tenders/RFP-2026-IT/lifecycle
curl http://localhost:8000/tenders/RFP-2026-IT/trace
```

The tender registry is a read-only aggregate. It discovers tenders from persisted supplier pipeline runs and does not create, edit, or launch tenders.

When `lifecycle_status` is not provided, registry pagination is applied before lifecycle summaries are resolved. When `lifecycle_status` is provided, VERA resolves matching tender references first and then filters by derived lifecycle status in memory, because tender lifecycle status is not the same as raw supplier pipeline status.

`total_supplier_responses` in the portfolio summary is the sum of `supplier_count` across all persisted supplier pipeline runs. If the same tender is processed multiple times, those supplier responses are counted again by design so the metric reflects pipeline execution history rather than unique suppliers.

Tender action queue:

The tender action queue is a read-only operational queue. It contains only tenders that require attention or human action. VERA does not automatically execute these actions, send notifications, approve decisions, or change procurement state.

Action types:

| Action type | Trigger |
| --- | --- |
| `review_validation` | Tender lifecycle is `pending_validation`. |
| `review_requested_changes` | Tender lifecycle is `changes_requested`. |
| `record_final_decision` | Tender lifecycle is `approved_for_decision`. |
| `investigate_failed_pipeline` | Tender lifecycle is `failed`. |
| `review_warning` | Tender lifecycle has one or more warnings. |
| `resume_started_pipeline` | Tender lifecycle is `intake_started`. |

Priority rules:

| Priority | Actions |
| --- | --- |
| `critical` | `record_final_decision`, `investigate_failed_pipeline` |
| `high` | `review_validation`, `review_requested_changes` |
| `medium` | `review_warning`, `resume_started_pipeline` |
| `low` | Reserved for future non-urgent actions |

Action queue examples:

```bash
curl http://localhost:8000/tenders/actions
curl "http://localhost:8000/tenders/actions?action_type=record_final_decision"
curl "http://localhost:8000/tenders/actions?priority=critical"
curl "http://localhost:8000/tenders/actions?lifecycle_status=pending_validation"
curl "http://localhost:8000/tenders/actions?search=RFP-2026&limit=25&offset=0"
curl http://localhost:8000/tenders/actions/summary
```

Example action queue response:

```json
{
  "status": "ok",
  "data": {
    "actions": [
      {
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "action_type": "record_final_decision",
        "priority": "critical",
        "lifecycle_status": "approved_for_decision",
        "latest_pipeline_run_id": "generated-pipeline-run-id",
        "validation_id": "generated-id",
        "validation_status": "approved",
        "final_decision_status": null,
        "best_supplier_name": "Acme Cloud",
        "warning_count": 0,
        "reason": "Validation is approved and a final decision must be recorded.",
        "created_at": "2026-07-13T10:00:00+00:00",
        "updated_at": "2026-07-13T10:30:00+00:00"
      }
    ],
    "pagination": {
      "limit": 50,
      "offset": 0,
      "returned": 1,
      "total": 1,
      "has_more": false
    }
  }
}
```

Example action summary response:

```json
{
  "status": "ok",
  "data": {
    "total_actions": 3,
    "counts_by_action_type": {
      "review_validation": 1,
      "review_requested_changes": 0,
      "record_final_decision": 1,
      "investigate_failed_pipeline": 1,
      "review_warning": 0,
      "resume_started_pipeline": 0
    },
    "counts_by_priority": {
      "critical": 2,
      "high": 1,
      "medium": 0,
      "low": 0
    },
    "critical_actions": 2,
    "high_priority_actions": 1,
    "tenders_requiring_validation": 1,
    "tenders_ready_for_final_decision": 1,
    "failed_tenders": 1,
    "tenders_with_warnings": 0
  }
}
```

Managed tender actions:

The generated queue from `GET /tenders/actions` remains the read-only source of actions that are currently required by lifecycle state. The managed queue stores operational handling state such as assignment, acknowledgement, in-progress work, resolution, and dismissal. Managing an action does not execute the procurement action, approve a validation, award a supplier, send a notification, or change the underlying tender lifecycle state.

`POST /tenders/actions/sync` creates managed records for newly generated action IDs and refreshes metadata for existing open actions. If a previously managed action is no longer present in the generated queue, VERA leaves the managed record and history unchanged. Sync does not automatically delete, resolve, dismiss, or reopen actions.

Partial reassignment preserves omitted assignment fields. For example, assigning only `assigned_role` keeps the existing `assigned_to` value. VERA does not support clearing assignment fields through reassignment; at least one assignment field must remain present.

State transitions:

| From | Allowed transition |
| --- | --- |
| `open` | `acknowledged`, `in_progress`, `resolved`, `dismissed` |
| `acknowledged` | `in_progress`, `resolved`, `dismissed` |
| `in_progress` | `resolved`, `dismissed` |
| `resolved` | `open` only through explicit reopen |
| `dismissed` | `open` only through explicit reopen |

Managed action endpoints:

```bash
curl -X POST http://localhost:8000/tenders/actions/sync
curl http://localhost:8000/tenders/actions/managed
curl http://localhost:8000/tenders/actions/managed/dashboard
curl "http://localhost:8000/tenders/actions/managed?state=open&assigned_role=buyer"
curl http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision
curl http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/events
```

Managed action dashboard:

`GET /tenders/actions/managed/dashboard` is a read-only operational dashboard over persisted managed actions. It does not sync generated actions, change assignments, acknowledge work, close actions, or modify tender lifecycle state.

Returned metrics include:

- total managed actions;
- open, acknowledged, completed, and dismissed actions;
- overdue actions;
- actions grouped by priority, action category, assignee, role, and tender reference;
- upcoming due actions.

Action category means the managed action type, such as `review_validation`, `record_final_decision`, or `investigate_failed_pipeline`. Assignee and role groupings use `unassigned` for records without an assignment. Overdue and upcoming due actions use an optional ISO-8601 `due_at` value stored in action metadata. Records with missing or invalid `due_at` values are ignored for due-date metrics. Resolved and dismissed actions are excluded from overdue and upcoming due-action calculations.

Example dashboard response:

```json
{
  "status": "ok",
  "data": {
    "total_managed_actions": 3,
    "open_actions": 1,
    "acknowledged_actions": 1,
    "completed_actions": 1,
    "dismissed_actions": 0,
    "overdue_actions": 1,
    "actions_by_priority": {
      "critical": 1,
      "high": 1,
      "medium": 1,
      "low": 0
    },
    "actions_by_category": {
      "review_validation": 1,
      "review_requested_changes": 0,
      "record_final_decision": 1,
      "investigate_failed_pipeline": 1,
      "review_warning": 0,
      "resume_started_pipeline": 0
    },
    "actions_by_assignee": {
      "buyer_1": 1,
      "unassigned": 2
    },
    "actions_by_role": {
      "procurement_buyer": 1,
      "unassigned": 2
    },
    "actions_by_tender": {
      "RFP-2026-IT": 2,
      "RFP-2026-FAC": 1
    },
    "upcoming_due_actions": [
      {
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "action_type": "record_final_decision",
        "priority": "critical",
        "state": "acknowledged",
        "assigned_to": "buyer_1",
        "assigned_role": "procurement_buyer",
        "due_at": "2026-07-18T09:00:00+00:00",
        "updated_at": "2026-07-17T10:00:00+00:00"
      }
    ]
  }
}
```

Managed action operational reports:

`GET /tenders/actions/managed/report` creates a read-only operational report from the current dashboard metrics. It does not recalculate lifecycle state, sync generated actions, persist a report, or modify managed actions.

Supported formats:

```bash
curl http://localhost:8000/tenders/actions/managed/report
curl "http://localhost:8000/tenders/actions/managed/report?format=json"
curl "http://localhost:8000/tenders/actions/managed/report?format=csv"
```

The JSON report uses the standard API wrapper and contains:

- `generated_at`
- `dashboard_summary`
- `action_state_summary`
- `priority_summary`
- `category_summary`
- `assignee_summary`
- `role_summary`
- `tender_summary`
- `overdue_summary`
- `upcoming_due_actions`

Example JSON report:

```json
{
  "status": "ok",
  "data": {
    "generated_at": "2026-07-17T10:30:00+00:00",
    "dashboard_summary": {
      "total_managed_actions": 3,
      "open_actions": 1,
      "acknowledged_actions": 1,
      "completed_actions": 1,
      "dismissed_actions": 0,
      "overdue_actions": 1
    },
    "action_state_summary": {
      "open": 1,
      "acknowledged": 1,
      "resolved": 1,
      "dismissed": 0
    },
    "priority_summary": {
      "critical": 1,
      "high": 1,
      "medium": 1,
      "low": 0
    },
    "category_summary": {
      "review_validation": 1,
      "review_requested_changes": 0,
      "record_final_decision": 1,
      "investigate_failed_pipeline": 1,
      "review_warning": 0,
      "resume_started_pipeline": 0
    },
    "assignee_summary": {
      "buyer_1": 1,
      "unassigned": 2
    },
    "role_summary": {
      "procurement_buyer": 1,
      "unassigned": 2
    },
    "tender_summary": {
      "RFP-2026-FAC": 1,
      "RFP-2026-IT": 2
    },
    "overdue_summary": {
      "overdue_actions": 1
    },
    "upcoming_due_actions": [
      {
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "action_type": "record_final_decision",
        "priority": "critical",
        "state": "acknowledged",
        "assigned_to": "buyer_1",
        "assigned_role": "procurement_buyer",
        "due_at": "2026-07-18T09:00:00+00:00",
        "updated_at": "2026-07-17T10:00:00+00:00"
      }
    ]
  }
}
```

CSV reports use `text/csv` and flatten the same report into this stable column structure:

```text
section,key,value,action_id,tender_reference,action_type,priority,state,assigned_to,assigned_role,due_at,updated_at
report,generated_at,2026-07-17T10:30:00+00:00,,,,,,,,,
dashboard_summary,total_managed_actions,3,,,,,,,,,
priority_summary,critical,1,,,,,,,,,
upcoming_due_actions,1,,RFP-2026-IT:record_final_decision,RFP-2026-IT,record_final_decision,critical,acknowledged,buyer_1,procurement_buyer,2026-07-18T09:00:00+00:00,2026-07-17T10:00:00+00:00
```

Managed action reminders:

Tender action reminders are internal operational records generated from managed actions with `metadata.due_at`. They do not send emails, Slack messages, Teams messages, webhooks, or any external notification. External delivery can be added later behind a provider layer.

Reminder states:

| State | Meaning |
| --- | --- |
| `active` | The reminder has been generated and still requires attention. |
| `acknowledged` | A human acknowledged the reminder. |
| `dismissed` | A human dismissed the reminder with an optional reason. |

Reminder types:

| Type | Rule |
| --- | --- |
| `overdue` | The managed action due date is before the sync timestamp. |
| `upcoming_due` | The managed action due date is between the sync timestamp and the upcoming reminder window. |

Generation rules:

- reminders are generated only for managed actions with a valid ISO-8601 `metadata.due_at`;
- resolved and dismissed managed actions do not generate active reminders;
- the default upcoming reminder window is 24 hours;
- `upcoming_window_hours` can be configured per sync request;
- overdue reminder priority is escalated from the managed action priority;
- upcoming reminder priority follows the managed action priority;
- reminder messages include action ID, tender reference, action type, current state, assignee, assigned role, due date, and overdue or remaining duration.

Idempotency behavior:

- reminder IDs are deterministic from action ID, reminder type, and due date;
- repeated sync for the same action and due-date condition does not create duplicates;
- acknowledged and dismissed reminders are not reopened by sync;
- if a managed action due date changes, VERA creates a separate deterministic reminder for the new due-date condition and preserves existing reminder history.

Reminder endpoints:

```bash
curl -X POST http://localhost:8000/tenders/actions/managed/reminders/sync \
  -H "Content-Type: application/json" \
  --data-raw '{"upcoming_window_hours":24}'

curl http://localhost:8000/tenders/actions/managed/reminders
curl "http://localhost:8000/tenders/actions/managed/reminders?state=active&reminder_type=overdue"
curl "http://localhost:8000/tenders/actions/managed/reminders?tender_reference=RFP-2026-IT&assigned_role=buyer"
curl http://localhost:8000/tenders/actions/managed/reminders/RFP-2026-IT:record_final_decision:overdue:2026-07-18T09:00:00+00:00
curl http://localhost:8000/tenders/actions/managed/reminders/RFP-2026-IT:record_final_decision:overdue:2026-07-18T09:00:00+00:00/events
```

Example reminder sync response:

```json
{
  "status": "ok",
  "data": {
    "created": 1,
    "updated": 0,
    "unchanged": 0,
    "reminders": [
      {
        "reminder_id": "RFP-2026-IT:record_final_decision:overdue:2026-07-18T09:00:00+00:00",
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "reminder_type": "overdue",
        "state": "active",
        "priority": "critical",
        "action_priority": "critical",
        "action_type": "record_final_decision",
        "action_state": "acknowledged",
        "assigned_to": "buyer_1",
        "assigned_role": "procurement_buyer",
        "due_at": "2026-07-18T09:00:00+00:00",
        "message": "Action RFP-2026-IT:record_final_decision for tender RFP-2026-IT (record_final_decision) is overdue by 2h 0m. Current state: acknowledged. Assignee: buyer_1. Role: procurement_buyer. Due date: 2026-07-18T09:00:00+00:00.",
        "acknowledged_by": null,
        "acknowledged_at": null,
        "dismissed_by": null,
        "dismissed_at": null,
        "dismissal_reason": "",
        "created_at": "2026-07-18T11:00:00+00:00",
        "updated_at": "2026-07-18T11:00:00+00:00",
        "metadata": {
          "source_due_at": "2026-07-18T09:00:00+00:00"
        }
      }
    ]
  }
}
```

Acknowledge or dismiss a reminder:

```bash
curl -X POST http://localhost:8000/tenders/actions/managed/reminders/RFP-2026-IT:record_final_decision:overdue:2026-07-18T09:00:00+00:00/acknowledge \
  -H "Content-Type: application/json" \
  --data-raw '{"acknowledged_by":"buyer_1"}'

curl -X POST http://localhost:8000/tenders/actions/managed/reminders/RFP-2026-IT:record_final_decision:overdue:2026-07-18T09:00:00+00:00/dismiss \
  -H "Content-Type: application/json" \
  --data-raw '{"dismissed_by":"manager_1","reason":"Action was handled offline."}'
```

Acknowledgement is idempotent for the same `acknowledged_by` value and returns `409` if a different identity tries to acknowledge the same reminder. Dismissal stores `dismissed_by`, `dismissed_at`, and the optional reason. Repeated dismissal by the same identity is idempotent; a different identity receives `409`.

Managed action analytics:

Tender Action Analytics provides read-only operational performance indicators based on persisted managed actions and internal reminder records. It does not send external notifications and does not modify action, reminder, lifecycle, validation, or decision state.

Analytics endpoints:

```bash
curl http://localhost:8000/tenders/actions/managed/analytics
curl "http://localhost:8000/tenders/actions/managed/analytics?tender_reference=RFP-2026-IT&state=open&assigned_role=buyer"
curl "http://localhost:8000/tenders/actions/managed/analytics?created_from=2026-07-01T00:00:00Z&created_to=2026-07-31T23:59:59Z"
curl "http://localhost:8000/tenders/actions/managed/analytics/trends?start_date=2026-07-01&end_date=2026-07-31"
```

Summary metrics include:

- total actions;
- open, in-progress, resolved, and dismissed actions;
- overdue actions;
- upcoming due actions;
- non-closed actions without a valid due date;
- active, acknowledged, and dismissed reminders;
- resolution rate;
- overdue rate;
- average resolution time in hours.

Breakdowns are returned for:

- action state;
- action priority;
- action type;
- assignee;
- assigned role.

Missing assignee and role values are grouped as `unassigned`. Breakdown rows are sorted by count descending, then key ascending, so results remain deterministic.

Example analytics response:

```json
{
  "status": "ok",
  "data": {
    "summary": {
      "generated_at": "2026-07-20T09:30:00+00:00",
      "total_actions": 5,
      "open_actions": 2,
      "in_progress_actions": 1,
      "resolved_actions": 1,
      "dismissed_actions": 1,
      "overdue_actions": 1,
      "upcoming_due_actions": 1,
      "actions_without_due_date": 1,
      "active_reminders": 1,
      "acknowledged_reminders": 1,
      "dismissed_reminders": 0,
      "resolution_rate": 20.0,
      "overdue_rate": 33.33,
      "average_resolution_time_hours": 48.0
    },
    "by_state": [
      {
        "key": "open",
        "count": 2,
        "percentage": 40.0
      }
    ],
    "by_priority": [],
    "by_action_type": [],
    "by_assignee": [],
    "by_role": []
  }
}
```

Trend endpoint:

```bash
curl "http://localhost:8000/tenders/actions/managed/analytics/trends?start_date=2026-07-10&end_date=2026-07-13&interval=day"
```

Example trend response:

```json
{
  "status": "ok",
  "data": {
    "start_date": "2026-07-10",
    "end_date": "2026-07-13",
    "interval": "day",
    "points": [
      {
        "date": "2026-07-10",
        "created": 2,
        "resolved": 0,
        "dismissed": 0,
        "overdue": 0
      },
      {
        "date": "2026-07-11",
        "created": 2,
        "resolved": 0,
        "dismissed": 0,
        "overdue": 0
      }
    ]
  }
}
```

Analytics formulas and assumptions:

- closed actions are `resolved` and `dismissed`;
- overdue actions are non-closed actions with a valid `metadata.due_at` earlier than the effective current time;
- upcoming due actions are non-closed actions with a due date between now and `now + upcoming_window_hours`;
- actions without due date are non-closed actions with missing or invalid `metadata.due_at`;
- resolution rate is `resolved_actions / total_actions * 100`;
- overdue rate is `overdue_actions / non_closed_actions * 100`;
- average resolution time uses `created_at` and the current `updated_at` of resolved action records;
- daily trend points are measured at the end of each UTC day;
- a trend action is overdue for a day when the action has been created by the end of that UTC day, is currently non-closed, and `metadata.due_at` is earlier than the end of that day.

Trend limitation: VERA currently stores the current managed action record and action history events, not a full state snapshot per day. Trend `resolved` and `dismissed` counts use the current action state with `updated_at`; overdue trend counts use current non-closed actions, action creation timestamps, and due dates. This is suitable for an initial operational read model but is not a full historical event-sourced analytics ledger.

Managed action audit and traceability:

Tender Action Audit provides an immutable, append-only audit trail for important operations performed on managed tender actions. It does not replace reminder events or managed action history events. Reminder events remain the low-level history for reminder records; audit events provide a higher-level trace across managed actions and reminder operations.

Supported audit event types:

- `action_generated`
- `action_assigned`
- `action_reassigned`
- `action_acknowledged`
- `action_resolved`
- `action_dismissed`
- `reminder_created`
- `reminder_acknowledged`
- `reminder_dismissed`
- `metadata_updated`
- `priority_changed`
- `state_changed`
- `sla_created`
- `sla_completed`
- `sla_breached`
- `sla_escalated`

Audit endpoints:

```bash
curl http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/audit
curl http://localhost:8000/tenders/RFP-2026-IT/audit
```

Example action audit response:

```json
{
  "status": "ok",
  "data": {
    "action_id": "RFP-2026-IT:record_final_decision",
    "tender_reference": "RFP-2026-IT",
    "events": [
      {
        "audit_event_id": "generated-id",
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "event_type": "action_assigned",
        "performed_by": "buyer_1",
        "performed_role": "procurement_buyer",
        "created_at": "2026-07-20T10:00:00+00:00",
        "sequence": 2,
        "payload": {
          "assigned_to": "buyer_1",
          "assigned_role": "procurement_buyer"
        }
      }
    ]
  }
}
```

Example tender audit response:

```json
{
  "status": "ok",
  "data": {
    "tender_reference": "RFP-2026-IT",
    "timelines": [
      {
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "events": []
      }
    ]
  }
}
```

Audit behavior:

- audit events are append-only and are never updated;
- event ordering is deterministic by `sequence`, `created_at`, then event ID;
- audit sequence values are unique per managed action;
- automatic sequence allocation is performed inside a SQLite write transaction;
- system-generated operations use `performed_by: "system"` and `performed_role: "system"`;
- idempotent acknowledgement and dismissal calls do not create duplicate audit events;
- tender-level audit timelines include every managed action in the tender, even when an action has no audit events yet;
- audit events are used for traceability and can support analytics interpretation, but analytics calculations continue to use the persisted managed action and reminder read models.

Audit emission rules:

| Operation | Audit events |
| --- | --- |
| First managed action sync for a new action | `action_generated` |
| Repeated sync with no meaningful changes | No new audit event |
| Sync changes action metadata such as reason, warning count, or best supplier | `metadata_updated` |
| Sync changes action priority | `priority_changed` with `old_priority` and `new_priority` |
| First assignment | `action_assigned` |
| Reassignment | `action_reassigned` |
| Acknowledgement | `action_acknowledged` and `state_changed` |
| Resolution | `action_resolved` and `state_changed` |
| Dismissal | `action_dismissed` and `state_changed` |
| Start or reopen transitions | `state_changed` |
| Reminder creation | `reminder_created` |
| Reminder acknowledgement | `reminder_acknowledged` |
| Reminder dismissal | `reminder_dismissed` |
| SLA creation | `sla_created` |
| SLA completion | `sla_completed` |
| SLA breach detection | `sla_breached` |
| SLA escalation | `sla_escalated` |

Specialized events such as `action_resolved` and `action_dismissed` are emitted in addition to `state_changed` so the audit trail preserves both business intent and the generic state transition. `state_changed` payloads use `old_state` and `new_state`.

Managed action SLA and escalation:

Tender Action SLA Management provides synchronous internal SLA tracking for persisted managed actions. It does not send emails, Slack messages, Teams messages, SMS, webhooks, or any external notification. SLA status is recalculated when relevant API or service methods are called.

Default SLA policies:

| Priority | Target | Warning Window | Max Escalation Level |
| --- | --- | --- | --- |
| `critical` | 4 hours | 1 hour before due | 3 |
| `high` | 24 hours | 4 hours before due | 3 |
| `medium` | 72 hours | 12 hours before due | 2 |
| `low` | 120 hours | 24 hours before due | 1 |

SLA lifecycle:

- a new managed action receives an SLA record automatically during action sync;
- `metadata.due_at` is used when present and valid; otherwise the due date is calculated from action creation time plus the matched SLA policy target;
- `healthy` means the action is open and outside the warning window;
- `warning` means the action is open and within the policy warning window;
- `breached` means the action is open and past its due date;
- `completed` means the managed action is resolved or dismissed;
- overdue actions create escalation events according to deterministic threshold levels;
- repeated synchronous evaluations do not create duplicate escalation events;
- SLA history is internal and append-only through escalation records plus audit events.

SLA list filtering and summary behavior:

- `GET /tenders/actions/managed/sla` accepts `tender_reference`, `priority`, `status`, `overdue_only`, `warning_only`, `assigned_to`, and `assigned_role`;
- the `summary` block uses the exact same filters as the returned SLA list;
- pagination affects only the `slas` page, not the `summary`;
- empty filtered results return zero counts, `null` averages, and highest escalation level `0`.

Escalation thresholds:

| Level | Rule |
| --- | --- |
| 1 | Created when the SLA first breaches. |
| 2 | Created when overdue duration reaches 50% of the policy target duration. |
| 3 | Created when overdue duration reaches 100% of the policy target duration. |

Only levels supported by the selected policy are created. If a synchronous evaluation jumps directly from healthy to far overdue, VERA backfills every missing escalation level in order. For example, a high-priority action evaluated 30 hours after its due date creates levels `1`, `2`, and `3` in a single atomic persistence transaction. Escalation uniqueness is guarded by a SQLite uniqueness constraint on action ID and escalation level.

SLA recalculation rules:

- priority changes select the new matching SLA policy and recalculate due date when no valid explicit `metadata.due_at` exists;
- valid `metadata.due_at` overrides the policy-derived due date;
- replacing an invalid due date with a valid one recalculates the SLA due date;
- moving a breached SLA to a later due date may return it to `healthy` or `warning`, but existing escalation history is preserved;
- escalation level is never reduced by recalculation;
- `breached_at` preserves the first breach timestamp and is not silently replaced;
- `completed_at` remains stable after completion;
- completed actions remain completed and never escalate.

SLA persistence and audit behavior:

- SLA record updates and new escalation events are persisted in one SQLite transaction;
- audit events are appended only after the SLA transaction succeeds;
- resolving or dismissing an action creates exactly one `sla_completed` audit event;
- completion remains idempotent when the SLA record already exists or is created during completion;
- SLA evaluation is synchronous and occurs when SLA APIs or SLA-aware services are called. VERA does not run background SLA workers.

SLA endpoints:

```bash
curl http://localhost:8000/tenders/actions/managed/sla
curl "http://localhost:8000/tenders/actions/managed/sla?tender_reference=RFP-2026-IT&status=breached"
curl "http://localhost:8000/tenders/actions/managed/sla?overdue_only=true&assigned_role=buyer"
curl http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/sla
curl http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/sla/escalations
```

Example SLA list response:

```json
{
  "status": "ok",
  "data": {
    "slas": [
      {
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "priority": "critical",
        "action_type": "record_final_decision",
        "sla_policy_id": "SLA_DEFAULT_CRITICAL",
        "created_at": "2026-07-20T09:00:00+00:00",
        "due_at": "2026-07-20T13:00:00+00:00",
        "status": "warning",
        "breached_at": null,
        "completed_at": null,
        "remaining_seconds": 1800,
        "elapsed_seconds": 12600,
        "escalation_level": 0
      }
    ],
    "summary": {
      "total_sla_records": 1,
      "healthy": 0,
      "warning": 1,
      "breached": 0,
      "completed": 0,
      "average_remaining_hours": 0.5,
      "average_overdue_hours": null,
      "highest_escalation_level": 0
    },
    "pagination": {
      "limit": 50,
      "offset": 0,
      "returned": 1,
      "total": 1,
      "has_more": false
    }
  }
}
```

Example escalation response:

```json
{
  "status": "ok",
  "data": {
    "escalations": [
      {
        "event_id": "generated-id",
        "action_id": "RFP-2026-IT:record_final_decision",
        "tender_reference": "RFP-2026-IT",
        "previous_level": 0,
        "new_level": 1,
        "reason": "SLA breached.",
        "created_at": "2026-07-20T14:00:00+00:00",
        "performed_by": "system"
      }
    ]
  }
}
```

Assign an action:

```bash
curl -X POST http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/assign \
  -H "Content-Type: application/json" \
  --data-raw '{
    "assigned_to": "buyer_1",
    "assigned_role": "procurement_buyer"
  }'
```

Acknowledge an action:

```bash
curl -X POST http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/acknowledge \
  -H "Content-Type: application/json" \
  --data-raw '{
    "acknowledged_by": "buyer_1"
  }'
```

Start, resolve, dismiss, or reopen:

```bash
curl -X POST http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/start
curl -X POST http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/resolve \
  -H "Content-Type: application/json" \
  --data-raw '{"resolution_note":"Final decision has been recorded by the procurement director."}'
curl -X POST http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/dismiss \
  -H "Content-Type: application/json" \
  --data-raw '{"resolution_note":"Action is no longer relevant."}'
curl -X POST http://localhost:8000/tenders/actions/managed/RFP-2026-IT:record_final_decision/reopen
```

Example managed action response:

```json
{
  "status": "ok",
  "data": {
    "action_id": "RFP-2026-IT:record_final_decision",
    "tender_reference": "RFP-2026-IT",
    "action_type": "record_final_decision",
    "priority": "critical",
    "lifecycle_status": "approved_for_decision",
    "state": "acknowledged",
    "assigned_to": "buyer_1",
    "assigned_role": "procurement_buyer",
    "acknowledged_by": "buyer_1",
    "acknowledged_at": "2026-07-13T10:35:00+00:00",
    "resolution_note": "",
    "source_pipeline_run_id": "generated-pipeline-run-id",
    "validation_id": "generated-id",
    "metadata": {
      "reason": "Validation is approved and a final decision must be recorded."
    }
  }
}
```

Example tender registry response:

```json
{
  "status": "ok",
  "data": {
    "tenders": [
      {
        "tender_reference": "RFP-2026-IT",
        "lifecycle_status": "pending_validation",
        "latest_pipeline_run_id": "generated-pipeline-run-id",
        "pipeline_run_count": 1,
        "supplier_count": 2,
        "best_supplier_name": "Acme Cloud",
        "validation_status": "pending",
        "final_decision_status": null,
        "selected_supplier_name": null,
        "created_at": "2026-07-13T10:00:00+00:00",
        "updated_at": "2026-07-13T10:10:00+00:00",
        "warning_count": 0
      }
    ],
    "pagination": {
      "limit": 50,
      "offset": 0,
      "returned": 1,
      "total": 1,
      "has_more": false
    }
  }
}
```

Example portfolio summary response:

```json
{
  "status": "ok",
  "data": {
    "total_tenders": 3,
    "counts_by_lifecycle_status": {
      "intake_started": 0,
      "responses_received": 0,
      "evaluated": 0,
      "recommendation_ready": 1,
      "pending_validation": 1,
      "changes_requested": 0,
      "validation_rejected": 0,
      "approved_for_decision": 0,
      "awarded": 1,
      "negotiation_required": 0,
      "tender_relaunched": 0,
      "cancelled": 0,
      "failed": 0
    },
    "tenders_pending_validation": 1,
    "tenders_approved_for_decision": 0,
    "awarded_tenders": 1,
    "failed_tenders": 0,
    "tenders_with_warnings": 0,
    "total_pipeline_runs": 3,
    "total_supplier_responses": 6
  }
}
```

Example lifecycle response:

```json
{
  "status": "ok",
  "data": {
    "tender_reference": "RFP-2026-IT",
    "lifecycle_status": "awarded",
    "latest_pipeline_run_id": "generated-pipeline-run-id",
    "pipeline_run_count": 1,
    "supplier_count": 2,
    "best_supplier_name": "Acme Cloud",
    "validation_id": "generated-id",
    "validation_status": "approved",
    "final_decision_id": "generated-decision-id",
    "final_decision_status": "awarded",
    "selected_supplier_name": "Acme Cloud",
    "created_at": "2026-07-13T10:00:00+00:00",
    "updated_at": "2026-07-13T10:30:00+00:00",
    "warnings": []
  }
}
```

Example tender trace response:

```json
{
  "status": "ok",
  "data": {
    "summary": {
      "tender_reference": "RFP-2026-IT",
      "lifecycle_status": "awarded",
      "latest_pipeline_run_id": "generated-pipeline-run-id",
      "pipeline_run_count": 1,
      "supplier_count": 2,
      "best_supplier_name": "Acme Cloud",
      "validation_id": "generated-id",
      "validation_status": "approved",
      "final_decision_id": "generated-decision-id",
      "final_decision_status": "awarded",
      "selected_supplier_name": "Acme Cloud",
      "warnings": []
    },
    "pipeline_runs": [
      {
        "pipeline_run_id": "generated-pipeline-run-id",
        "status": "completed",
        "tender_reference": "RFP-2026-IT"
      }
    ],
    "pipeline_events": [
      {"sequence": 1, "event_type": "pipeline_received"},
      {"sequence": 2, "event_type": "pipeline_completed"}
    ],
    "ranking_snapshot": {
      "best_supplier": {
        "supplier_name": "Acme Cloud"
      }
    },
    "award_recommendation_snapshot": {
      "recommended_supplier_name": "Acme Cloud",
      "human_validation_required": true
    },
    "validation_record": {
      "validation_id": "generated-id",
      "status": "approved"
    },
    "final_decision": {
      "decision_id": "generated-decision-id",
      "decision_status": "awarded",
      "selected_supplier_name": "Acme Cloud"
    }
  }
}
```

Full tender journey:

1. Run `POST /supplier/pipeline` for supplier email intake.
2. Review the ranking and recommendation snapshots.
3. Request and record human validation.
4. Record the final supplier award decision.
5. Use `GET /tenders/{tender_reference}/lifecycle` for the current tender state.
6. Use `GET /tenders/{tender_reference}/trace` for the full audit view.

SQLite persistence:

VERA persists human validation records, final supplier award decisions, orchestration run history, and supplier pipeline history using the Python standard library `sqlite3`. The database path is configured with `EVA_DATABASE_PATH`; if the variable is not set, VERA uses `data/eva.db`. The runtime creates the database directory and tables automatically.

The schema follows numbered changes, listed in `MIGRATIONS` (`src/persistence/database.py`) and recorded in the `schema_migrations` table. To change it, add a migration at the end of the list; never edit an applied one. Before a change, the server copies the existing database to a `backups` folder next to it. If the copy or the change fails, the database stays as it was and the server says why. These copies are never deleted automatically; they hold the same confidential data as the database. An older version of the application refuses a database updated by a more recent one.

Schema summary:

- `validation_records`: stores `validation_id`, current status, validation request JSON, validation decision JSON, creation timestamp, and update timestamp.
- `award_decisions`: stores `decision_id`, unique `validation_id`, optional unique `pipeline_run_id`, decision status, tender reference, full award decision JSON snapshot, and creation timestamp.
- `orchestration_runs`: stores `run_id`, request text, requested and selected operation, inferred flag, routing reason, workflow name, request metadata, validation linkage, response request ID, source IDs, confidence score, status, error details, and timestamps.
- `orchestration_events`: stores ordered event records for each run, including event type, sequence, timestamp, and payload JSON.
- `eva_workflow_states`: stores the central multi-agent shared state, including stable references to procurement project, tender, Gmail processing, supplier responses, evaluations, comparison, recommendation, validation, warnings, errors, and timestamps.
- `eva_workflow_events`: stores immutable ordered agent/node execution events for the central shared-state workflow.
- `supplier_pipeline_runs`: stores `pipeline_run_id`, mailbox counts, supplier counts, best supplier, tender reference, ranking snapshot JSON, award recommendation snapshot JSON, validation linkage, status, error details, and timestamps.
- `supplier_pipeline_events`: stores ordered supplier pipeline audit events including mailbox scan, submission detection, extraction, evaluation, ranking, validation linkage, completion, and failure events.

Restart persistence check:

```bash
# 1. Start the API and create a validation record/final decision.
# 2. Stop and restart the API.
# 3. Retrieve the persisted records:
curl http://localhost:8000/validation/generated-id
curl http://localhost:8000/supplier/award-decisions/by-validation/generated-id
curl http://localhost:8000/eva/runs/generated-run-id
curl http://localhost:8000/eva/runs/generated-run-id/events
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id/events
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id/trace
```

Local SQLite files are ignored by Git through `data/*.db` and `data/*.db-*`.

Docker persistence verification:

```bash
docker compose up -d neo4j
docker compose run --rm -p 8000:8000 eva-app uvicorn src.api.main:app --host 0.0.0.0 --port 8000
```

In another terminal, create a validation record and final decision using the supplier pipeline, validation, and award-decision endpoints shown above. Then stop and recreate containers without deleting volumes:

```bash
docker compose down
docker compose up -d neo4j
docker compose run --rm -p 8000:8000 eva-app uvicorn src.api.main:app --host 0.0.0.0 --port 8000
```

In another terminal, retrieve the same records:

```bash
curl http://localhost:8000/validation/generated-id
curl http://localhost:8000/supplier/award-decisions/by-validation/generated-id
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id/events
curl http://localhost:8000/supplier/pipeline-runs/generated-pipeline-run-id/trace
```

The SQLite database is stored in the `eva_data` Docker volume at `/app/data/eva.db`. Do not use `docker compose down -v` for this verification, because `-v` removes named volumes.

### 23. Supplier Ranking And Award Recommendation

VERA includes a first rule-based supplier ranking module. It compares evaluated supplier responses and produces a ranked shortlist with a recommended supplier. It does not call an LLM, run LangGraph, apply real procurement governance rules, or perform human approval.

The ranking layer sorts suppliers by:

- overall score;
- compliance score;
- commercial score;
- technical score.

It also detects ties, reports score differences, summarizes the winning supplier's strengths and risks, and marks human validation as required.

Example local usage:

```bash
python -c "from src.evaluation import SupplierEvaluationResult; from src.ranking import SupplierRankingService; a = SupplierEvaluationResult('MSG-1','Acme Cloud','sales@acme-cloud.com','RFP-2026-IT',96.67,100.0,95.0,99.0,[],['Complete response.'],[],[],'Strong candidate'); b = SupplierEvaluationResult('MSG-2','Bravo IT','bid@bravo.example','RFP-2026-IT',88.0,90.0,90.0,91.0,[],['Good compliance.'],[],['Clarification required.'],'Review risks'); result = SupplierRankingService().rank([b, a]); print({'best_supplier': result.best_supplier.supplier_name, 'score_difference': result.score_difference, 'ranking': [(item.position, item.supplier_name, item.overall_score) for item in result.ranking], 'summary': result.recommendation.recommendation_summary})"
```

Example ranking output:

```json
{
  "ranking": [
    {
      "position": 1,
      "supplier_name": "Acme Cloud",
      "overall_score": 99.0,
      "score_difference_from_leader": 0.0
    },
    {
      "position": 2,
      "supplier_name": "Bravo IT",
      "overall_score": 91.0,
      "score_difference_from_leader": 8.0
    }
  ],
  "best_supplier": "Acme Cloud",
  "score_difference": 8.0,
  "ties_detected": false,
  "recommendation": {
    "recommended_supplier_name": "Acme Cloud",
    "recommendation_summary": "Recommend Acme Cloud for shortlist review.",
    "human_validation_required": true
  }
}
```

### 24. Frontend UI

The VERA frontend lives in `frontend/`. It is a Vite, React, and TypeScript application with the Procurement Assistant as the primary end-user homepage and Tender Management screens available under the administration section.

Frontend stack:

- Framework: React with TypeScript
- Build tool: Vite
- Routing: React Router
- Styling: plain CSS in `frontend/src/styles.css`
- Icons: `lucide-react`
- Document export: browser-side DOCX and PDF generation through the Professional Procurement Document Engine V2
- Tests: Vitest and React Testing Library
- API base URL: `VITE_EVA_API_BASE_URL`

Install and run:

```bash
cd frontend
npm install
npm run dev
```

On Windows PowerShell, the local development server normally prints a Vite URL. Use:

```text
http://localhost:5173
```

The frontend reads the backend URL from `VITE_EVA_API_BASE_URL`. For local Docker backend development, use:

```env
VITE_EVA_API_BASE_URL=http://localhost:8000
```

The Docker Compose frontend service uses the same value and runs:

```bash
npm run dev -- --host 0.0.0.0
```

Build, lint, and test:

```bash
cd frontend
npm run lint
npm run test
npm run build
```

Browser journeys, on a disposable database with an invented AI (they never touch the
application's data). They use the installed Microsoft Edge and the Python environment
that holds the server's dependencies:

```bash
cd frontend
npm run test:browser
```

Environment configuration:

```bash
cd frontend
cp .env.example .env
```

Default frontend environment:

```env
VITE_EVA_API_BASE_URL=http://localhost:8000
```

Implemented routes:

| Route | Screen |
| --- | --- |
| `/` | VERA Procurement Assistant |
| `/assistant` | Redirects to `/` |
| `/admin/dashboard` | Administration dashboard |
| `/admin/tenders` | Tender registry list |
| `/admin/actions` | Managed Actions page |
| `/admin/actions/:actionId` | Managed Action Detail and lifecycle operations |
| `/admin/sla` | SLA Management page |
| `/admin/audit` | Audit & Timeline screen |
| legacy `/dashboard`, `/tenders`, `/actions`, `/sla`, `/audit` | Redirect to the matching `/admin/...` route |
| `*` | 404 page |

Integrated backend endpoints:

- `POST /eva/analyze-need`
- `POST /eva/generate-specification`
- `POST /tenders/generated-specification`
- `GET /tenders`
- `GET /tenders/actions/managed/dashboard`
- `GET /tenders/actions/managed`
- `GET /tenders/actions/managed/{action_id}`
- `GET /tenders/actions/managed/sla`
- `GET /tenders/actions/managed/{action_id}/sla`
- `GET /tenders/actions/managed/{action_id}/audit`
- `POST /tenders/actions/managed/{action_id}/assign`
- `POST /tenders/actions/managed/{action_id}/acknowledge`
- `POST /tenders/actions/managed/{action_id}/start`
- `POST /tenders/actions/managed/{action_id}/resolve`
- `POST /tenders/actions/managed/{action_id}/dismiss`
- `GET /tenders/{tender_reference}/audit`

The Procurement Assistant is the default homepage and conducts a conversation-first procurement discovery interview rather than a static form. VERA now asks 11 broad primary questions, one for each procurement section: project overview, current situation, scope, functional requirements, technical requirements, security, operations, commercial terms, project execution, supplier evaluation, and risks. Each question is phrased as a natural consultant prompt and invites the user to provide all known details in one answer.

The primary 11 questions can be answered or explicitly skipped. A skipped primary answer is treated as a documented open point, not as a hidden automatic assumption. After the primary discovery is complete, VERA may ask optional targeted clarifications one at a time. Optional clarifications can be skipped individually, or the user can skip all remaining optional clarifications and generate with the information already available. For example, a laptop request can trigger optional clarification about operating system, office suite, VPN, endpoint security, asset management, accessories, delivery sites, lifecycle, warranty, and replacement commitments.

The assistant now includes an internal multi-agent Procurement Consultant layer. The UI remains the same, but VERA updates a shared procurement memory after each confirmed answer, routes only the affected specialist agents, and selects the next highest-value question based on missing information, weak sections, contradictions, category signals, procurement risk, and quality review results. The original discovery stages remain as governance structure, while the question order can adapt to the current procurement brief.

The frontend intelligence layer is split into reusable modules:

- `consultantPrompts.ts` contains the multi-agent prompt templates and structured JSON contract.
- `consultantAgents.ts` calls the existing GraphRAG-backed `POST /eva/analyze-need` endpoint, parses structured JSON, and maps it into stable consultant DTOs.
- `agentOrchestrator.ts` owns dependency-based routing, stale-response protection, cancellation, generation gate checks, and shared-state updates for the internal agents.
- `procurementState.ts` defines the versioned procurement working memory, requirement lifecycle, risk lifecycle, evidence metadata, validation checkpoints, and local persistence helpers.
- `procurementConsultant.ts` remains as the local resilience fallback when the LLM is unavailable, times out, or returns unstructured text.

This preserves the existing backend API contract while allowing LLM-powered reasoning during discovery. The LLM prompt instructs VERA to use GraphRAG retrieval from the backend for previous tenders, templates, clauses, evaluation grids, technical specifications, prior procurements, and procurement standards. The frontend validates and renders structured AI output when available, keeps valid deterministic sections when parsing fails, and falls back safely when the provider is unavailable or returns unstructured text.

The consultant layer continuously produces:

- reasoning issues with impact and recommendations;
- progressive requirement drafts such as `REQ-001`, `REQ-002`, and `REQ-003`;
- a live risk register with probability, impact, mitigation, and owner;
- explicit assumptions for missing or skipped information;
- suggested evaluation matrices by procurement category;
- recommended clauses with rationale;
- a procurement review containing strengths, weaknesses, missing information, and recommendations.

The shared procurement memory persists in browser storage so a user can refresh, navigate away, recover from a temporary network failure, or retry after an LLM failure without losing confirmed answers or the visible conversation timeline. Confirmed answers are also synchronized to backend procurement sessions when available, so the backend keeps the durable session, audit timeline, revision history, structured sections, drafted requirements, risks, assumptions, clauses, contradictions, missing information, evidence metadata, quality scores, validation checkpoints, and generation gate state. If a restored question queue contains obsolete generated follow-up IDs after a deployment, VERA safely resumes from the known primary discovery queue.

The internal orchestrator uses dependency-aware routing. For example, budget changes trigger need analysis, risk analysis, evaluation, clause recommendation, and quality review; security answers trigger knowledge retrieval, requirement writing, risk analysis, clause recommendation, and quality review; scope changes trigger need analysis, retrieval, requirement writing, risk analysis, evaluation, and quality review. Each confirmed answer gets a deterministic local update immediately, then an abortable GraphRAG-backed LLM refinement may improve the state if its response is still current. Older delayed responses are ignored and cannot overwrite newer answers.

Requirements and risks are managed as lifecycle records instead of flat regenerated lists. Requirements include ID, title, statement, category, priority, mandatory flag, status, source question IDs, source IDs, confidence, revision, creation agent, timestamps, and evidence. Risks include category, cause, consequence, probability, impact, severity, mitigation, owner, status, revision, and evidence. Duplicate items are merged by normalized meaning and edited answers create new revisions while preserving unaffected records.

Before final generation, the assistant verifies that the 11 primary topics have been answered or explicitly skipped and that deterministic validations pass. Evaluation weights are checked when percentages are provided and must total 100%. Budget, quantity, and timeline answers are validated when the user gives concrete values, while unknown values can be recorded as open points. The user may also choose `Generate with available information` before the primary discovery is complete; VERA then preserves the missing information as review context instead of fabricating details.

When the user explicitly requests generation, the assistant calls:

- `POST /eva/analyze-need`
- `POST /eva/generate-specification`

The responses are displayed in the conversation with returned source IDs and confidence metadata. Provider errors, timeouts, or missing LLM configuration errors are shown to the user while preserving the interview answers so the request can be retried.

The assistant exports a professional `cahier des charges` rather than a plain text dump. The export layer is separated from the React page under `frontend/src/features/assistant/document/`:

- `contentMapper.ts` maps interview answers and AI output into a professional procurement document model.
- `documentTypes.ts` defines distinct section and block types such as narrative paragraphs, requirement checklists, evaluation matrices, risk matrices, milestone tables, RACI tables, process diagrams, and signature blocks.
- `docxRenderer.ts` renders Word headings, document control tables, revision history, section-specific layouts, repeated table headers, page breaks, headers, footers, and page numbers.
- `pdfRenderer.ts` renders the same information architecture with consistent spacing, page continuation for tables, headers, footers, page numbering, and French character support.
- `exportUtils.ts` centralizes client-facing filenames and browser download behavior.

Client-facing DOCX and PDF exports include a cover page, document control, table-of-contents style section list, executive summary, introduction, business context, objectives, scope, governance, functional and technical requirements, security and compliance requirements, service levels, deliverables, planning, acceptance criteria, risk register, commercial requirements, weighted evaluation matrix, submission instructions, conclusion, approval/signature page, and a glossary appendix.

Internal traceability is intentionally separated from the client document. Request IDs, source IDs, confidence score, model/provider, retrieval method, and prompt type remain available to the application and audit trail, but they are not rendered inside the exported DOCX/PDF. DOCX and PDF libraries are lazy-loaded only when the user downloads an export, keeping the initial application bundle smaller.

After successful generation, the assistant exposes `Save as Tender`. This calls `POST /tenders/generated-specification`, persists the generated request through the existing supplier pipeline/tender lifecycle storage, appends pipeline events containing the procurement request and generated specification snapshots, and syncs managed tender actions. The saved tender becomes visible in the Admin Tender Registry, Dashboard metrics, and Audit & Timeline through the existing lifecycle and audit read models.

The administration section contains the current dashboard, registry, managed action, SLA, and audit screens. These screens remain operational tools for procurement administrators and are no longer the default landing experience.

The Managed Actions page reads SLA decoration fields directly from `GET /tenders/actions/managed`: `sla_status`, `escalation_level`, and `due_at`. It does not download the full SLA collection to decorate the current page. The backend enriches the returned action page with one bulk SLA lookup for the page's action IDs, avoiding per-row SLA queries and avoiding unrelated SLA records. The SLA Management page remains the dedicated consumer of `GET /tenders/actions/managed/sla`, where pagination applies to SLA records and the summary reflects active SLA filters.

The Managed Action Detail screen exposes only lifecycle operations already supported by the backend:

| Current state | Available UI operations |
| --- | --- |
| `open` | assign or reassign, acknowledge, start progress, resolve, dismiss |
| `acknowledged` | assign or reassign, start progress, resolve, dismiss |
| `in_progress` | assign or reassign, resolve, dismiss |
| `resolved` | none from this UI |
| `dismissed` | none from this UI |

Assignment requires an assigned user or assigned role. Acknowledgement requires an acknowledging user. Resolution and dismissal require a note or dismissal reason in the UI before submission. After a successful mutation, the screen reloads the managed action, related SLA record when available, and audit timeline so the backend remains the source of truth. The backend also exposes `POST /tenders/actions/managed/{action_id}/reopen`, but the first detail UI pass intentionally does not expose reopening.

The Audit & Timeline screen is read-only. It can load a tender-level audit history or a single managed action timeline from the existing audit endpoints, preserves event ordering from the backend, and displays event payload snapshots for traceability.

The frontend does not fabricate production data. Empty screens render empty states until the backend has persisted tender, action, SLA, or audit records. Tests mock API responses and do not require a live backend.

### Enterprise AI Brain

VERA now includes a backend Enterprise AI Brain layer for procurement-session intelligence. It is additive to the existing procurement session workflow and does not modify Knowledge Base files.

The AI Brain provides:

- evidence-aware GraphRAG context retrieval with deterministic fallback when graph services are unavailable;
- dynamic prompts built from procurement session memory, retrieved evidence, risks, assumptions, and clauses;
- section-by-section multi-pass specification drafting;
- independent self-review with rewrite passes for weak or vague sections;
- quality dashboard scoring across completeness, consistency, technical, security, commercial, evaluation, legal, risk, and AI review dimensions;
- explainability for generated requirements, risks, clauses, and other session objects;
- reusable learning objects persisted in SQLite, separate from the source Knowledge Base;
- enterprise reporting over procurement sessions and in-process AI execution metrics.

AI Brain endpoints:

```bash
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/generate-specification
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/generations
curl http://localhost:8000/procurement/sessions/{session_id}/ai/generations/{job_id}
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/generations/{job_id}/cancel
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/generations/{job_id}/retry
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/generations/{job_id}/resume
curl http://localhost:8000/procurement/sessions/{session_id}/ai/quality-dashboard
curl "http://localhost:8000/procurement/sessions/{session_id}/ai/explain?object_type=requirement&object_id=REQ-001"
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/learn
curl http://localhost:8000/procurement/enterprise/report
curl http://localhost:8000/procurement/enterprise/metrics
```

Example multi-pass specification response shape:

```json
{
  "status": "ok",
  "data": {
    "session_id": "SESSION-ID",
    "tender_reference": "RFP-2026-LAPTOPS",
    "sections": [
      {
        "section_type": "technical_requirements",
        "title": "Technical Requirements",
        "paragraphs": [
          {
            "text": "Technical procurement obligations...",
            "evidence_ids": ["EVIDENCE-ID"],
            "confidence": 0.86
          }
        ],
        "review": {
          "quality_score": 96,
          "rewrite_required": false
        }
      }
    ],
    "quality_dashboard": {
      "overall_score": 84
    },
    "evidence": [],
    "metrics": {
      "generation_allowed": true,
      "blocker_count": 0
    }
  }
}
```

Learning objects are stored in the `procurement_learning_objects` SQLite table and are intended for future reuse by retrieval and reporting layers. They are not written back into `kb/`.

AI generated specifications are persisted and versioned in SQLite. Successful generation creates records in `ai_specification_runs`, `ai_specification_sections`, `ai_section_reviews`, `ai_generation_evidence`, and `ai_execution_metrics`. Older versions are not overwritten.

AI generation jobs are persisted in `ai_generation_jobs`. A job records status, current section, completed sections, total sections, progress percentage, retry count, cancellation flag, last successful step, errors, and the generated specification snapshot when complete. The current implementation runs generation in-process, but the persisted job contract is designed so a future worker queue can take over without changing API consumers.

Before generation, the backend AI endpoint enforces the authoritative procurement generation gate. If a session is not ready, the response contains `generation_allowed: false` and structured blocking reasons. In that case VERA does not retrieve GraphRAG context, call the LLM, or generate sections.

Persisted AI specification endpoints:

```bash
curl http://localhost:8000/procurement/sessions/{session_id}/ai/specifications
curl http://localhost:8000/procurement/sessions/{session_id}/ai/specifications/{generation_id}
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/specifications/{generation_id}/approve
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/ai/specifications/{generation_id}/sections/{section_id}/review \
  -H "Content-Type: application/json" \
  -d "{\"decision\":\"approve\",\"reviewer_id\":\"reviewer\",\"comments\":\"Section approved.\"}"
curl http://localhost:8000/procurement/sessions/{session_id}/ai/specifications/{generation_id}/section-reviews
```

Section review decisions are persisted in `ai_section_review_decisions` with `approve`, `request_changes`, or `reject`. VERA does not auto-approve sections.

Learning governance endpoints:

```bash
curl http://localhost:8000/procurement/learning-objects
curl http://localhost:8000/procurement/learning-objects/{learning_id}
curl -X POST http://localhost:8000/procurement/learning-objects/{learning_id}/approve?reviewed_by=manager
curl -X POST http://localhost:8000/procurement/learning-objects/{learning_id}/reject \
  -H "Content-Type: application/json" \
  -d "{\"reviewed_by\":\"manager\",\"rejection_reason\":\"Not reusable enough.\"}"
curl -X POST http://localhost:8000/procurement/learning-objects/{learning_id}/archive
```

Persistent AI metrics endpoint:

```bash
curl "http://localhost:8000/procurement/enterprise/metrics?session_id={session_id}&fallback_used=true"
```

New AI Brain configuration variables are available in `.env.example`, including section quality threshold, confidence threshold, evidence-source limit, prompt-size limit, learning approval requirement, and future generation job timeout.

Human approval remains explicit. Partial approval for requirements, risks, evaluation, commercial clauses, and final specification review continues to use the procurement session checkpoint endpoint:

```bash
curl -X POST http://localhost:8000/procurement/sessions/{session_id}/confirm-checkpoint \
  -H "Content-Type: application/json" \
  -d "{\"checkpoint_id\":\"scope_confirmation\",\"expected_revision\":3,\"confirmed_by\":\"procurement_manager\",\"comments\":\"Scope reviewed.\"}"
```

Current limitations:

- Entra ID SSO, enterprise group mapping, and organization mapping are not implemented yet; the current RBAC layer uses a development-compatible authenticated principal abstraction;
- Enterprise AI Brain generation jobs are persisted with progress, retry, resume, and cancellation endpoints, but execution is still in-process rather than a separate background worker queue;
- targeted section regeneration remains future hardening work;
- assign, acknowledge, start, resolve, and dismiss are exposed in the Managed Action Detail screen, while reopen remains backend-only in this UI pass;
- frontend dependency installation and build require Node.js and npm on the developer machine.

### Microsoft 365 Integrations

VERA includes a modular Microsoft 365 integration layer under `src/integrations/microsoft365`. It is additive to the existing AI Brain, Procurement Assistant, GraphRAG retrieval, tender lifecycle, managed action, SLA, and audit workflows.

The layer provides:

- OAuth2 token acquisition and refresh through Microsoft identity platform;
- a reusable Microsoft Graph client with retry, timeout, `401` refresh, and rate-limit handling;
- Outlook procurement email sending with HTML content and attachments;
- incoming Outlook mailbox polling and rule-based procurement email classification;
- Microsoft Graph webhook intake for supplier email change notifications;
- SharePoint and OneDrive document upload through Graph drive APIs;
- Teams channel notifications;
- explicit scheduler hooks for reminders, SLA checks, deadlines, reviews, and learning approvals;
- immutable external action audit events;
- SQLite persistence for non-secret Microsoft 365 configuration.

Environment variables:

```env
MICROSOFT_TENANT_ID=
MICROSOFT_CLIENT_ID=
MICROSOFT_CLIENT_SECRET=
MICROSOFT_GRAPH_CLIENT_STATE=change_me
MICROSOFT_GRAPH_NOTIFICATION_URL=
MICROSOFT_GRAPH_BASE_URL=https://graph.microsoft.com/v1.0
MICROSOFT_GRAPH_TIMEOUT_SECONDS=30
MICROSOFT_GRAPH_MAX_RETRIES=3
MICROSOFT_OUTLOOK_SENDER_USER_ID=me
MICROSOFT_OUTLOOK_MAILBOX_USER_ID=me
```

Do not commit Microsoft secrets. The current token storage is in-memory for local development and tests; production should use a vault-backed or encrypted token store.

Microsoft 365 endpoints:

```bash
curl http://localhost:8000/integrations/microsoft365/configuration
curl -X POST http://localhost:8000/integrations/microsoft365/configuration \
  -H "Content-Type: application/json" \
  -d "{\"tenant_id\":\"TENANT-ID\",\"client_id\":\"CLIENT-ID\",\"default_sender\":\"procurement@example.com\"}"

curl -X POST http://localhost:8000/integrations/microsoft365/outlook/send-email \
  -H "Content-Type: application/json" \
  -d "{\"to\":[\"supplier@example.com\"],\"subject\":\"Invitation RFP-2026-IT\",\"html_body\":\"<p>Please submit your offer.</p>\",\"tender_reference\":\"RFP-2026-IT\"}"

curl -X POST http://localhost:8000/integrations/microsoft365/outlook/sync-inbox \
  -H "Content-Type: application/json" \
  -d "{\"top\":25}"

curl -X POST "http://localhost:8000/integrations/microsoft365/graph/notifications?validationToken=sample%20token"

curl -X POST http://localhost:8000/integrations/microsoft365/graph/notifications \
  -H "Content-Type: application/json" \
  -d "{\"value\":[{\"subscriptionId\":\"SUBSCRIPTION-ID\",\"clientState\":\"change_me\",\"changeType\":\"created\",\"resource\":\"users/procurement@example.com/messages/MESSAGE-ID\",\"resourceData\":{\"id\":\"MESSAGE-ID\",\"@odata.type\":\"#Microsoft.Graph.Message\"}}]}"

curl -X POST http://localhost:8000/integrations/microsoft365/sharepoint/upload \
  -H "Content-Type: application/json" \
  -d "{\"drive_id\":\"DRIVE-ID\",\"folder_path\":\"Tenders/RFP-2026-IT\",\"filename\":\"specification.pdf\",\"content_base64\":\"BASE64\",\"content_type\":\"application/pdf\",\"tender_reference\":\"RFP-2026-IT\"}"

curl -X POST http://localhost:8000/integrations/microsoft365/teams/notify \
  -H "Content-Type: application/json" \
  -d "{\"team_id\":\"TEAM-ID\",\"channel_id\":\"CHANNEL-ID\",\"title\":\"Review requested\",\"message\":\"A specification is ready for review.\",\"tender_reference\":\"RFP-2026-IT\"}"

curl -X POST http://localhost:8000/integrations/microsoft365/scheduler/jobs \
  -H "Content-Type: application/json" \
  -d "{\"job_id\":\"sla-monitoring\",\"job_type\":\"sla_monitoring\",\"schedule\":\"*/15 * * * *\"}"
curl -X POST http://localhost:8000/integrations/microsoft365/scheduler/run
curl http://localhost:8000/integrations/microsoft365/audit
```

Persistence tables:

- `microsoft365_configurations`: non-secret tenant, sender, SharePoint, Teams, template, and notification settings;
- `external_integration_audit_events`: immutable audit records for token refresh, email sent/received, file upload, Teams notification, Graph subscription, scheduler execution, and configuration update.
- `incoming_supplier_email_notifications`: placeholder records for Microsoft Graph supplier email change notifications awaiting future message retrieval.

More detail is available in [microsoft365_integrations.md](microsoft365_integrations.md).
Webhook-specific setup is documented in [microsoft_graph_supplier_email_ingestion.md](microsoft_graph_supplier_email_ingestion.md).

### Gmail OAuth Integration

VERA includes a backend-owned Gmail integration for OAuth authorization, read-only inbox metadata retrieval, full message content parsing, deterministic supplier-email detection, secure explicit attachment download, deterministic document text extraction, deterministic supplier-response extraction persistence, deterministic single-response supplier evaluation, deterministic supplier comparison/ranking from persisted evaluations, deterministic award recommendation from persisted comparisons, manual deterministic Gmail inbox processing, authenticated Gmail Pub/Sub-triggered automatic processing, in-process pending-notification recovery, and in-process Gmail watch renewal. The backend stores the refresh token, refreshes access tokens automatically, and keeps Google secrets out of the browser. This phase does not provision Google Cloud Pub/Sub infrastructure, execute automatic supplier awards, or invoke AI analysis.

Environment variables:

```env
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GMAIL_OAUTH_REDIRECT_URI=http://localhost:8000/integrations/gmail/oauth/callback
GMAIL_OAUTH_STATE_TTL_MINUTES=30
GMAIL_SUPPLIER_KEYWORDS=rfp,rfq,tender,proposal,quotation,quote,offer,bid,clarification,submission,cahier des charges,appel d'offres,offre,devis
GMAIL_SUPPLIER_ATTACHMENT_KEYWORDS=proposal,quotation,quote,offer,bid,technical,commercial,financial,devis,offre
GMAIL_SUPPLIER_DOMAINS=
GMAIL_MAX_ATTACHMENT_SIZE_MB=15
GMAIL_MAX_EXTRACTED_TEXT_CHARS=500000
GMAIL_MAX_PDF_PAGES=500
GMAIL_MAX_XLSX_SHEETS=20
GMAIL_MAX_XLSX_ROWS_PER_SHEET=5000
GMAIL_MAX_XLSX_COLUMNS=200
GMAIL_MAX_ATTACHMENTS_PER_RESPONSE=10
GMAIL_MAX_EVIDENCE_CHARS=500
GMAIL_MAX_EVALUATION_CRITERIA=50
GMAIL_MAX_EVALUATION_EXPLANATION_CHARS=500
GMAIL_MAX_PROCESSING_MESSAGES=100
GMAIL_PROCESSING_QUERY_MAX_CHARS=500
GMAIL_PROCESSING_ERROR_MAX_CHARS=500
GMAIL_PROCESSING_PIPELINE_VERSION=v1
GMAIL_PROCESSING_ACCOUNT_IDENTITY=gmail-default
GMAIL_PUBSUB_TOPIC_NAME=projects/your-google-project/topics/eva-gmail-supplier-intake
GMAIL_PUBSUB_SUBSCRIPTION_NAME=projects/your-google-project/subscriptions/eva-gmail-supplier-intake-push
GMAIL_PUBSUB_WEBHOOK_URL=https://your-public-host.example.com/integrations/gmail/pubsub/notifications
GMAIL_PUBSUB_OIDC_AUDIENCE=https://your-public-host.example.com/integrations/gmail/pubsub/notifications
GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL=eva-pubsub-push@your-google-project.iam.gserviceaccount.com
GMAIL_PUBSUB_RECOVERY_ENABLED=true
GMAIL_PUBSUB_RECOVERY_INTERVAL_SECONDS=60
GMAIL_PUBSUB_RECOVERY_BATCH_SIZE=25
GMAIL_PUBSUB_NOTIFICATION_MAX_ATTEMPTS=5
GMAIL_WATCH_LABEL_IDS=INBOX
GMAIL_WATCH_RENEWAL_LEAD_HOURS=24
GMAIL_WATCH_AUTO_RENEW_ENABLED=true
GMAIL_WATCH_RENEW_CHECK_INTERVAL_SECONDS=3600
GMAIL_WATCH_RENEW_BEFORE_SECONDS=86400
GMAIL_HISTORY_MAX_MESSAGES=100
```

Gmail OAuth endpoints:

```bash
curl -I http://localhost:8000/integrations/gmail/oauth/authorize

curl "http://localhost:8000/integrations/gmail/oauth/callback?code=AUTHORIZATION_CODE&state=RETURNED_STATE"
```

Read recent Gmail inbox metadata after OAuth authorization:

```bash
curl "http://localhost:8000/integrations/gmail/inbox?limit=10"
```

Read one full Gmail message by ID:

```bash
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID"
```

Classify one Gmail message with deterministic supplier-email rules:

```bash
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/classification"
```

Download one Gmail attachment explicitly:

```bash
curl -OJ "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/attachments/ATTACHMENT_ID"
```

Extract deterministic text from a supported Gmail attachment:

```bash
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/attachments/ATTACHMENT_ID/extract"
```

Extract and persist a deterministic supplier response from one Gmail message:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/supplier-response/extract"
```

List persisted Gmail supplier responses:

```bash
curl "http://localhost:8000/integrations/gmail/supplier-responses?limit=50&offset=0"
```

Example response:

```json
{
  "status": "ok",
  "data": {
    "count": 1,
    "messages": [
      {
        "message_id": "18fc...",
        "thread_id": "18fc...",
        "sender": "Supplier <supplier@example.com>",
        "subject": "Offer for RFP-2026-IT",
        "received_date": "2026-08-06T12:00:00+00:00",
        "snippet": "Bonjour, veuillez trouver notre offre..."
      }
    ]
  }
}
```

Register this local redirect URI in Google Cloud:

```text
http://localhost:8000/integrations/gmail/oauth/callback
```

The OAuth callback is implemented in the FastAPI backend so the Google client secret and refresh token never need to be handled by the browser. Authorized JavaScript origins are not required for this backend authorization-code flow.

If `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, or `GMAIL_OAUTH_REDIRECT_URI` is missing or empty, the authorize endpoint returns HTTP `500` with a clear configuration error naming the missing variable.

`GMAIL_OAUTH_STATE_TTL_MINUTES=30` is recommended for local Docker testing so the state does not expire while completing the browser consent screen.

`GET /integrations/gmail/inbox` uses the latest stored refresh token to obtain a short-lived access token and calls Gmail `users.messages.list` with `labelIds=INBOX` plus `users.messages.get` with metadata format only. Attachments are not downloaded yet.

`GET /integrations/gmail/messages/{message_id}` calls Gmail `users.messages.get` with `format=full` and parses plain text, HTML, multipart/alternative, multipart/mixed, nested MIME parts, and URL-safe base64 body content. Attachment contents are not downloaded; only metadata such as attachment ID, filename, MIME type, and estimated size is returned.

`GET /integrations/gmail/messages/{message_id}/classification` reuses the full message retrieval pipeline and applies deterministic rules to sender domain, subject, snippet, and attachment metadata. It returns `is_supplier_email`, `confidence`, `matched_rules`, and `matched_keywords`. Optional comma-separated configuration values are `GMAIL_SUPPLIER_KEYWORDS`, `GMAIL_SUPPLIER_ATTACHMENT_KEYWORDS`, and `GMAIL_SUPPLIER_DOMAINS`.

Configured supplier-domain matches are strong trusted evidence and are sufficient on their own. Keyword matching is boundary-aware, case-insensitive, supports multi-word phrases, and avoids matching short keywords inside unrelated words.

`GET /integrations/gmail/messages/{message_id}/attachments/{attachment_id}` validates that the attachment ID belongs to the parsed message metadata, enforces `GMAIL_MAX_ATTACHMENT_SIZE_MB`, decodes Gmail URL-safe base64 safely, sanitizes the download filename, and returns bytes with the resolved MIME type. The default size limit is `15 MB`; allowed values are `1` through `25 MB`.

`GET /integrations/gmail/messages/{message_id}/attachments/{attachment_id}/extract` reuses the secure attachment download path and extracts deterministic text from PDF, DOCX, XLSX, TXT, and CSV files. PDF extraction reads embedded text only and does not use OCR. DOCX extraction reads paragraphs and tables. XLSX extraction reads stored visible values in worksheet row order and never evaluates formulas. TXT and CSV extraction preserve line or row order with UTF-8 first and safe fallback encodings. Unsupported or malformed files return explicit `unsupported` or `failed` extraction statuses with safe warnings.

Document extraction limits are `GMAIL_MAX_EXTRACTED_TEXT_CHARS` default `500000` (`1` through `5000000`), `GMAIL_MAX_PDF_PAGES` default `500` (`1` through `5000`), `GMAIL_MAX_XLSX_SHEETS` default `20` (`1` through `100`), `GMAIL_MAX_XLSX_ROWS_PER_SHEET` default `5000` (`1` through `100000`), and `GMAIL_MAX_XLSX_COLUMNS` default `200` (`1` through `1000`). Extraction stops as soon as the character or PDF page budget is reached.

Supplier-response extraction uses deterministic English and French labels for fields such as supplier identity, tender and quotation references, currency, totals, VAT/TVA, delivery lead time, offer validity, payment terms, warranty, country of origin, Incoterm, contact name, and phone number. Missing or ambiguous values remain absent and are listed in `missing_fields`; no LLM or AI extraction is used. Persistence is idempotent by Gmail message ID and stores normalized fields plus evidence snippets, never attachment bytes or OAuth credentials. Limits are `GMAIL_MAX_ATTACHMENTS_PER_RESPONSE` default `10` (`1` through `50`) and `GMAIL_MAX_EVIDENCE_CHARS` default `500` (`50` through `2000`).

Deterministic Gmail supplier evaluation operates only on persisted normalized supplier responses; it does not re-read Gmail or re-download attachments. Evaluate one response with:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-responses/RESPONSE_ID/evaluate" \
  -H "Content-Type: application/json" \
  -d "{\"budget\":12000,\"currency\":\"EUR\",\"maximum_delivery_days\":30,\"minimum_warranty_months\":12}"
```

Read evaluations with:

```bash
curl "http://localhost:8000/integrations/gmail/supplier-evaluations?limit=50&offset=0"
curl "http://localhost:8000/integrations/gmail/supplier-responses/RESPONSE_ID/evaluation"
```

The default local matrix scores total price, attachment evidence presence, delivery lead time, warranty, payment terms, offer validity, and response completeness. Attachment evidence presence confirms response evidence exists; it does not establish technical compliance. Price scoring is conservative for a single response: without `budget` or `maximum_price`, price receives presence/completeness credit only and is not treated as competitive. Evaluation IDs are deterministic from response ID plus matrix configuration, so repeated identical requests preserve `created_at` while different inputs create distinct records. Limits are `GMAIL_MAX_EVALUATION_CRITERIA` default `50` (`1` through `100`) and `GMAIL_MAX_EVALUATION_EXPLANATION_CHARS` default `500` (`100` through `2000`).

Compare persisted Gmail supplier evaluations for a tender:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-comparisons" \
  -H "Content-Type: application/json" \
  -d "{\"tender_reference\":\"RFP-2026-IT\"}"
```

Or compare explicit evaluations:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-comparisons" \
  -H "Content-Type: application/json" \
  -d "{\"evaluation_ids\":[\"EVALUATION-ID-1\",\"EVALUATION-ID-2\"]}"
```

Read comparisons with:

```bash
curl "http://localhost:8000/integrations/gmail/supplier-comparisons?limit=50&offset=0"
curl "http://localhost:8000/integrations/gmail/supplier-comparisons/COMPARISON_ID"
```

The comparison engine reads only persisted evaluation records. Selected evaluations must belong to the same tender and use the same `matrix_id`, `matrix_version`, and `configuration_hash`; evaluations with missing tender references are rejected conservatively. It ranks mandatory-pass suppliers above mandatory failures, then fewer mandatory failures, normalized score, comparable same-currency non-negative price, delivery, warranty, response completeness, and stable supplier/evaluation identifiers. It emits one price-comparability warning when price or currency signals are missing, invalid, or mixed. A single-supplier comparison is informational only, and deterministic comparison is not an automatic award recommendation.

Generate deterministic Gmail award recommendation support from a persisted comparison:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/award-recommendations" \
  -H "Content-Type: application/json" \
  -d "{\"comparison_id\":\"COMPARISON_ID\"}"
```

Read award recommendations:

```bash
curl "http://localhost:8000/integrations/gmail/award-recommendations?limit=50&offset=0"
curl "http://localhost:8000/integrations/gmail/award-recommendations/RECOMMENDATION_ID"
curl "http://localhost:8000/integrations/gmail/supplier-comparisons/COMPARISON_ID/recommendation"
```

Award recommendation is deterministic decision support only. VERA recommends a supplier only when the comparison is valid, the ranked supplier snapshot still matches the persisted evaluations, at least two suppliers are compared, the first-ranked supplier has no mandatory failures, its evaluation status is `completed` or `completed_with_warnings`, and no blocking validation errors exist. Supplier identity must match between the ranked snapshot and linked persisted evaluation; the displayed recommended supplier is sourced from the persisted evaluation after validation. Single-supplier comparisons return `recommendation_status="insufficient_data"` because competitive evidence is unavailable. Each comparison is bound to the exact evaluation source state used to create it. If evaluations are changed or regenerated, create a new supplier comparison before requesting a recommendation; stale comparison/evaluation combinations and legacy comparisons without an evaluation-source hash are rejected. Recommendation IDs include deterministic hashes of the persisted comparison snapshot and exact linked evaluation state, so changing recommendation-relevant source data creates a distinct recommendation record instead of overwriting history. Rank-1 evaluation warnings propagate to `recommendation_warnings` and produce `supported_with_warnings` unless the recommendation is blocked or insufficient. Every recommendation has `requires_human_validation=true`; VERA never approves, accepts, or awards a supplier automatically.

Manual deterministic Gmail inbox processing remains available for dry-runs, backfills, retrying failed messages, or explicitly forcing deterministic reprocessing:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/inbox-processing-runs" \
  -H "Content-Type: application/json" \
  -d "{\"query\":\"newer_than:7d\",\"max_messages\":50,\"dry_run\":true}"
```

For each candidate message, the processor records stages for metadata, supplier classification, full message retrieval, attachment handling, document extraction, supplier-response extraction, and supplier evaluation. The canonical tender identity is the existing persisted `tender_reference` used by the Procurement Assistant `Save as Tender` bridge, Tender Registry, supplier pipeline history, Gmail supplier response, evaluation, comparison, recommendation, and Human Validation records. Gmail supplier responses are resolved only to tenders already present in the Tender Registry; VERA does not treat a free-text supplier reference as proof that a tender exists.

When a supplier response contains an exact existing tender reference, VERA links the response to that tender and loads the tender-specific evaluation matrix from the generated tender metadata before evaluation. If the tender cannot be resolved, or if multiple existing tenders match, the supplier response is persisted with `requires_human_tender_assignment=true` and evaluation is skipped safely. If a resolved tender has no usable evaluation matrix, evaluation is also skipped with a clear warning instead of falling back to demo/default percentages. After message processing, VERA groups successful current-run evaluations by tender reference and attempts deterministic comparison plus decision-support award recommendation from that exact current-run evaluation set only. Previously persisted evaluations for the same tender are not silently combined into a new processing run; process those messages again with `force_reprocess=true` when they should participate in a fresh comparison. `dry_run=true` performs metadata discovery and classification only; it does not download attachments, extract documents, persist supplier responses, create evaluations, comparisons, or recommendations. Reprocessing is idempotent by Gmail account identity, message ID, and `GMAIL_PROCESSING_PIPELINE_VERSION`; completed messages are skipped unless `force_reprocess=true`, and downstream deterministic IDs still prevent duplicate supplier records. Message failures are isolated and returned as safe errors while unrelated messages continue.

Tender-scoped Gmail views:

```bash
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/supplier-responses"
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/supplier-evaluations"
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/latest-comparison"
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/recommendation"
```

Manual assignment for unresolved or ambiguous supplier responses is explicit and traceable:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-responses/RESPONSE_ID/assign-tender" \
  -H "Content-Type: application/json" \
  -d "{\"tender_reference\":\"RFP-2026-IT\",\"assigned_by\":\"buyer\",\"reason\":\"Supplier confirmed the reference.\"}"
```

Read processing history:

```bash
curl "http://localhost:8000/integrations/gmail/inbox-processing-runs?limit=50&offset=0"
curl "http://localhost:8000/integrations/gmail/inbox-processing-runs/PROCESSING_RUN_ID"
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/processing-history"
```

Register or renew the Gmail Pub/Sub watch:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/watch"
curl -X POST "http://localhost:8000/integrations/gmail/watch/renew"
```

Configure Google Cloud Pub/Sub push delivery to:

```text
https://your-public-host.example.com/integrations/gmail/pubsub/notifications
```

The Pub/Sub endpoint validates authenticated push OIDC tokens when `GMAIL_PUBSUB_OIDC_AUDIENCE` is configured, validates the push envelope, requires the incoming `subscription` to exactly match `GMAIL_PUBSUB_SUBSCRIPTION_NAME`, requires the notification `emailAddress` to match the Gmail account bound during watch registration, decodes the Gmail history notification, deduplicates by Gmail account identity, Pub/Sub message ID, and Gmail history ID, acknowledges valid notifications quickly, then processes new Gmail messages through the existing deterministic inbox-processing service. The Gmail history cursor is advanced only after safe processing or when there are no relevant new messages. If Gmail reports that the history cursor has expired, renew the watch and run a manual backfill.

Accepted notifications are persisted before the HTTP `200` acknowledgement. FastAPI can start lightweight in-process maintenance loops that recover persisted `pending` or retryable `failed` notifications after restart and renew Gmail watches before expiration. Retryable failures use bounded backoff; terminal failures such as expired Gmail history cursors require watch renewal and manual backfill.

Safe operational status:

```bash
curl "http://localhost:8000/integrations/gmail/pubsub/status"
```

Processing persistence tables are `gmail_inbox_processing_runs`, `gmail_inbox_processing_messages`, `gmail_inbox_processing_stages`, `gmail_watch_states`, and `gmail_pubsub_notifications`.

More detail is available in [gmail_oauth_integration.md](gmail_oauth_integration.md). For a live Gmail and Google Cloud Pub/Sub smoke test, use [eva_smoke_test_checklist.md](eva_smoke_test_checklist.md). Before release, use [release_readiness_checklist.md](release_readiness_checklist.md).

Troubleshooting `ERR_CONNECTION_REFUSED` on `http://localhost:8000/docs`:

1. Confirm the backend container is running, not exited:

   ```powershell
   docker compose ps
   docker compose ps -a
   ```

2. Inspect the backend logs:

   ```powershell
   docker compose logs eva-app --tail=100
   ```

3. Confirm the service exposes port `8000`:

   ```powershell
   docker compose port eva-app 8000
   ```

4. Restart the runtime services:

   ```powershell
   docker compose down
   docker compose up -d --build
   ```

5. Validate the API:

   ```powershell
   curl http://localhost:8000/health
   curl http://localhost:8000/openapi.json
   ```

Docker build diagnostics:

- The backend Docker build context is intentionally small and excludes frontend assets, local browser profiles, databases, generated documents, caches, logs, virtual environments, and other runtime artifacts.
- If a Windows build fails with `error from sender: context canceled`, first run the safe diagnostic script:

   ```powershell
   .\scripts\diagnose-docker-build.ps1
   ```

- The diagnostic script does not delete Docker images, volumes, containers, or application data.
- If Docker Desktop or Buildx appears corrupted, use the project-specific builder reset helper:

   ```powershell
   .\scripts\reset-docker-builder.ps1
   ```

- The reset helper runs `docker compose down` and recreates only an `eva-builder` Buildx builder. It does not prune persistent volumes.

### 25. Stop Services

```bash
docker compose down
```

To remove Docker volumes as well:

```bash
docker compose down -v
```

The Docker setup starts the application runtime by default. Tests, graph import, and retrieval commands can be run explicitly with `docker compose run` as shown above.
