# VERA

**An assistant that guides a procurement team from a need to a supplier decision.**

VERA interviews the buyer, drafts the specification document, collects and scores the supplier offers, and leaves every decision to a person.

> **The interface and the generated documents are in French.** The code, the API and this documentation are in English.

| Light theme | Dark theme |
| --- | --- |
| ![Home page, light theme](docs/screenshots/home-light.png) | ![Home page, dark theme](docs/screenshots/home-dark.png) |

*Home: the next thing to do, the tasks of the day and the files by stage. All the data in the screenshots is fictitious.*

## What VERA does

1. **Describe the need.** The assistant asks short questions about quantities, uses, security, budget, schedule, scoring and risks.
2. **Write the specification.** A language model drafts it section by section from the answers. Passages to check are highlighted.
3. **Approve it.** A validator approves the document or sends it back with a reason.
4. **Collect the offers.** Supplier emails and their attachments are read and linked to the right tender.
5. **Score the offers.** Each offer is scored with the points set in the specification, and the calculation is shown.
6. **Decide.** The buyer asks for a decision, a validator gives it, then the award is recorded.

VERA never awards a contract by itself.

## User roles

| Role | Can do |
| --- | --- |
| **Buyer** | Write specifications, create tenders, manage offers and actions, ask for approvals |
| **Validator** | Approve or reject specifications and supplier choices |
| **Administrator** | Manage accounts and connections, with no purchasing or approval right |

One person may hold several roles, but nobody can approve their own request. Every signed-in user can read all tenders. The server checks these rights, not only the screens.

## Main features

- **Guided interview**: saved as you go; a question can be left for later or answered from another browser.
- **Specification**: numbered versions, manual corrections, approval, Word and PDF export.
- **Reuse**: answers from approved files can be read and used again.
- **Offers**: text extraction from PDF, Word, Excel, CSV and text attachments. Prices, delivery times and warranties are found with fixed rules, not by the language model.
- **Scoring**: price and delivery points are calculated; the marks for criteria that need judgment are entered by a person, with a reason.
- **Follow-up**: tender register with filters and CSV export, actions, due dates, reminders inside the application and an activity log.
- **Resumable processing**: an interrupted workflow continues from the stage concerned, only when someone asks for it.
- **Comfort**: light and dark themes, phone layout, keyboard navigation.

### The assistant

| Light theme | Dark theme |
| --- | --- |
| ![Assistant interview, light theme](docs/screenshots/assistant-light.png) | ![Assistant interview, dark theme](docs/screenshots/assistant-dark.png) |

### The tender register

| Light theme | Dark theme |
| --- | --- |
| ![Tender register, light theme](docs/screenshots/registry-light.png) | ![Tender register, dark theme](docs/screenshots/registry-dark.png) |

### The comparison of offers

| Light theme | Dark theme |
| --- | --- |
| ![Comparison of offers, light theme](docs/screenshots/comparison-light.png) | ![Comparison of offers, dark theme](docs/screenshots/comparison-dark.png) |

## Tech stack

| Part | Technologies |
| --- | --- |
| Frontend | React 18, TypeScript, React Router, Vite |
| Backend | Python 3.11, FastAPI, Pydantic |
| AI | Any model served through a standard chat-completions API, LangGraph workflows |
| Data | SQLite for the application, Neo4j for the knowledge graph |
| Tests | unittest, Vitest, Testing Library, Playwright |
| Tooling | Docker Compose, ESLint, GitHub Actions |

## Architecture

```mermaid
flowchart LR
    UI["React interface"] -->|"HTTP, session cookie"| API["FastAPI routes<br/>sign-in and role checks"]
    Mail["Gmail"] -->|"messages and notifications"| API
    API --> Interview["Interview and<br/>specification writing"]
    API --> Offers["Offer reading<br/>and scoring"]
    API --> Decisions["Approvals, awards<br/>and actions"]
    Interview --> LLM["Language model"]
    Interview --> Graph[("Neo4j<br/>knowledge graph")]
    Interview --> DB[("SQLite")]
    Offers --> DB
    Decisions --> DB
```

- **Retrieval:** a sample knowledge base in `kb/` can be imported into Neo4j to give the model context (GraphRAG). It is optional: without it, VERA relies on the buyer's answers.
- **Security:** Argon2id passwords, server-side sessions with HttpOnly cookies, CSRF protection, limited sign-in attempts, and an encrypted Gmail authorization.
- **Database changes:** numbered migrations, with an automatic copy of an existing database before it is changed.

| Folder | Content |
| --- | --- |
| `frontend/` | Interface, and browser tests in `frontend/e2e/` |
| `src/api/` | HTTP routes, one file per subject |
| `src/ai_brain/`, `src/procurement/` | Writing of the specification, interview |
| `src/tender/`, `src/validation/` | Tenders, scoring, actions, approvals |
| `src/integrations/` | Mailbox and office suite connectors |
| `src/orchestrator/`, `src/workflows/` | Multi-step processing |
| `src/persistence/` | SQLite repositories and migrations |
| `kb/`, `docs/`, `tests/` | Knowledge base, documentation, server tests |

The product was first called EVA. Technical names such as `eva.db`, `EVA_*`, the Docker services and `/eva/*` keep the former name on purpose.

## Run it

You need Git and Docker with Compose.

1. Copy the settings file:

   ```bash
   cp .env.example .env
   ```

2. Edit `.env`. Change `NEO4J_PASSWORD`. To start without a language model, leave `LLM_PROVIDER` empty; otherwise fill in the `LLM_*` values. Never commit this file.

3. Build and start:

   ```bash
   docker compose build
   docker compose up -d
   ```

4. Create the first administrator. The command prints a temporary password, to be changed at the first sign-in:

   ```bash
   docker compose exec eva-app python -m src.auth.cli create-admin --email you@example.com --name "Your Name"
   ```

5. Open <http://localhost:5173> and sign in. On the users page, create a buyer account and a validator account: the administrator role alone cannot write or approve anything.

The API documentation is at <http://localhost:8000/docs>, once signed in.

Gmail is optional and needs its own setup: see the [Gmail guide](docs/gmail_oauth_integration.md). Everything else is described in the [technical reference](docs/technical_reference.md).

## Run the tests

With Python 3.11 and Node.js 22 (22.22.2 or later), from the root of the project:

```bash
pip install -r requirements-dev.txt -c constraints.txt
python -m unittest discover

cd frontend
npm ci
npm run lint
npm run test
npm run build
npm run test:browser
```

The browser tests use the Edge browser installed on the computer; set `EVA_E2E_BROWSER=chrome` to use Chrome. They start their own server with a disposable database and invented accounts.

The suites contain 880 server tests, 226 interface tests and 25 browser tests. GitHub Actions is configured to run the first two, not the browser tests.

## What is simulated or untested

VERA is a work in progress, not a production service.

**Simulated**

- Without a language model, specifications are produced by fixed rules and marked as texts to check.
- The automated tests never call a real language model, mailbox or office suite: they use simulated answers and invented messages.
- The knowledge base contains sample data.

**Not tested or not measured**

- The quality of the generated texts and the accuracy of the data read from offers have not been measured.
- The latest Gmail reading and retry logic has only been tested with simulated messages.
- No load test has been done, and the browser tests cover one browser engine only.

**Incomplete**

- The Outlook connector cannot retrieve incoming messages yet. The Outlook, SharePoint and Teams functions are covered by simulated tests only.
- A Gmail attachment that fails to download is reported, but not retried.
- The Docker setup is for development: the interface runs on the Vite development server, and HTTPS needs a separate proxy.
