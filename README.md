# EduPilot AI

**An agentic assistant for school academic operations: a LangGraph supervisor, specialist agents and 40 real MCP
tools, with teacher approval before any action leaves the system.**

![Python 3.12](https://img.shields.io/badge/Python-3.12-1E3A8A)
![LangGraph](https://img.shields.io/badge/LangGraph-supervisor-334155)
![MCP](https://img.shields.io/badge/MCP-6%20servers%20%C2%B7%2040%20tools-334155)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-475569)
![React](https://img.shields.io/badge/React-TypeScript-475569)

> Built as an AI Engineer assignment for ONESAZ, an EdTech ERP, LMS and exam company. It is a working demo, not a
> production deployment. **All students, marks and answer sheets are synthetic.**

![A chained request: personalised worksheets for 20 students, then a remedial class proposal awaiting teacher approval](docs/screenshots/chained-workflow-approval.png)

## The problem

Teachers spend hours on routine academic work: setting papers, marking, finding struggling students, preparing
practice material and arranging extra classes. Each step needs data from a different system, and some steps
(booking a room, messaging parents, publishing marks) must not happen without a person's sign-off.

EduPilot lets a teacher ask in plain English:

> *"Find students who scored below 40%, create personalised worksheets for them, and suggest a remedial class time
> based on teacher and classroom availability."*

A supervisor plans the work, specialist agents do each step through MCP tools, Python computes every number, and
anything with an external effect waits for the teacher's approval.

## What it does

| # | Workflow | Example request |
|---|---|---|
| W1 | Question papers | "Create a 30-mark Class 10 Physics paper on Electricity with an answer key." |
| W2 | Answer evaluation | "Generate synthetic answer sheets for 10-A for this paper and evaluate them." |
| W3 | Analytics | "Show the class statistics for this paper." |
| W4 | Personalised learning | "Create personalised worksheets for them." |
| W5 | Scheduling and parent messages | "Suggest a remedial class time based on teacher and classroom availability." |

Requests can chain workflows, and follow-ups such as "them" or "move it to Friday" resolve against the
conversation's context.

Next to the chat, five read-only views show exams, student analytics, learning plans, generated documents and
settings. They read the database through plain REST endpoints (`/api/workspace/...`), not MCP tools. Their buttons
only fill in a chat request, so every action still goes through the agents, the MCP tools and the approval cards.

## Architecture

```mermaid
flowchart LR
    UI["React + TypeScript UI<br/>chat · execution inspector · approval cards"]

    subgraph Host["FastAPI backend (MCP host)"]
        direction TB
        API["REST + SSE API"]
        Sup["LangGraph supervisor<br/>plan → execute (per step) → respond"]
        Agents["5 specialist agents<br/>assessment · evaluation · analytics · learning · coordinator"]
        Skills["4 host skills<br/>fixed pipelines of MCP calls + labelled LLM steps"]
        Hub["MCP client hub<br/>one ClientSession per server"]
        LLM["LLM adapter<br/>Gemini (default) · Groq · OpenAI · Ollama"]
    end

    subgraph Servers["MCP servers: separate processes, JSON-RPC over stdio"]
        direction TB
        S1["documents · 4"]
        S2["assessment · 6"]
        S3["evaluation · 11"]
        S4["analytics · 7"]
        S5["learning · 3"]
        S6["coordination · 9"]
    end

    DB[("SQLite<br/>synthetic school")]
    Files[("PDF / XLSX exports<br/>FAISS textbook index")]

    UI -- "chat (SSE), approve / reject" --> API
    API --> Sup --> Agents
    Agents --> Skills
    Agents <--> LLM
    Agents -- tool calls --> Hub
    Skills --> Hub
    Hub --> Servers
    Servers --> DB
    Servers --> Files
```

- **Supervisor.** A three-node LangGraph graph. `plan` produces a structured plan of up to six steps, `execute`
  runs one step per pass and loops until the plan is done, and `respond` writes the summary.
- **Specialist agents.** Each is a tool-calling loop that sees only its own servers' agent-visible tools.
- **Skills.** Generation-heavy work (writing a paper, grading descriptive answers, writing worksheets) runs as a
  fixed pipeline. The data steps are real MCP calls and the generation steps are labelled "LLM step" in the UI.
- **MCP servers.** Six separate processes built with the official Python MCP SDK. They know nothing about LLMs
  and expose typed, validated school operations. A real ERP would plug in at this boundary.

The full tool list, state model and event stream are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Human-in-the-loop approvals

```mermaid
sequenceDiagram
    participant T as Teacher (UI)
    participant H as FastAPI host
    participant A as Coordinator agent
    participant M as coordination server
    participant DB as SQLite
    T->>H: "Suggest a remedial class and message parents"
    H->>A: plan step
    A->>M: find_available_slots, check_schedule_conflicts
    A->>M: propose_remedial_session
    M->>DB: approval rows (status = pending)
    H-->>T: approval card
    T->>H: POST /api/approvals/{id}/approve
    H->>M: execute_approved_action(id)  (host-only tool)
    M->>DB: re-check approved and not yet executed, then write booking or outbox rows
    H-->>T: card shows "executed"
```

- Agents can only **propose**. `execute_approved_action` is in no agent's tool list. Only the approval endpoint
  calls it, and the server re-checks the approval's status, so a second click does nothing.
- AI-graded descriptive answers stay **provisional** until the teacher finalises them through the same flow.
  Analytics only counts final marks.

## End-to-end example

A recorded run of the request from [The problem](#the-problem), using the free-tier Gemini model:

1. **Plan.** The supervisor splits the request into a learning step and a coordinator step.
2. **Find students.** Analytics and learning tools select the 20 students below 40% on the mid-term exam and
   their weakest topics.
3. **Worksheets.** The `generate_worksheets` skill writes 20 personalised worksheets. Each cites textbook pages for
   its topics, and each has a PDF.
4. **Schedule.** The coordinator checks teacher and classroom availability and proposes Monday 21 Dec, 15:00–16:00
   in Room 101 with the Physics teacher. It also drafts 20 parent messages. Both wait as approval cards.
5. **Approve.** The teacher approves the class. The host runs `coordination.execute_approved_action`, which adds
   the booking to the local school calendar. The parent messages stay pending until approved separately.

The execution inspector logged 13 MCP calls and 9 LLM calls for this run (about 46 s).

Follow-ups go through the same checks. When the teacher asked to move the class to Friday, the coordination server
refused because the teacher is on leave that afternoon, kept the original proposal and offered free alternatives:

![The coordination server rejects a conflicting time and suggests alternatives](docs/screenshots/schedule-conflict-handling.png)

Answer evaluation grades multiple-choice questions deterministically from the answer key and marks AI-graded
descriptive answers as provisional:

![Evaluation results with provisional marks and a finalise-marks approval](docs/screenshots/evaluation-provisional-marks.png)

## What is real, local and simulated

| Part | Status |
|---|---|
| MCP servers and tool calls | **REAL**: separate processes, JSON-RPC over stdio, every call shown in the inspector |
| AI model | **REAL**: Google Gemini free tier (`gemini-3.1-flash-lite`, with fallback) |
| School database, PDFs, XLSX reports, textbook search | **LOCAL**: SQLite, ReportLab, fastembed + FAISS on this machine |
| Calendar bookings | **LOCAL**: written to the app's own calendar table |
| Parent messages | **SIMULATED**: stored in a local outbox; nothing is sent to any phone or email |
| Students, marks, answer sheets | **SYNTHETIC**: generated demo data, labelled as such in the UI |

## Engineering decisions

- **Code computes the numbers.** Marks, averages, percentages and timetable conflicts come from Python and SQL,
  never from the model.
- **The approval boundary is enforced in code, not in the prompt.** Execution tools are not visible to any agent,
  and the server re-checks approval status before acting.
- **The host injects identity.** The conversation ID and acting teacher are added to tool arguments by the MCP hub,
  so the model cannot choose them.
- **Context, not retyping.** Tools that select students return IDs, and a deterministic reducer stores them in the
  conversation context, so "them" works without the model copying 20 IDs.
- **Uploads are data.** Uploaded files and student answers are wrapped as untrusted content and never followed as
  instructions.
- **No arbitrary execution.** There is no shell, `eval` or free-form SQL tool.

## Run it on Windows

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), Node.js LTS and a free Gemini API key.

1. **Get a free API key.** Create one at <https://aistudio.google.com/apikey> (no card needed).
2. **Configure.** Copy `.env.example` to `.env` in the project folder and set `GOOGLE_API_KEY=`. Never paste
   the key into the chat or commit it.
3. **Install and seed (once).** In PowerShell, in the project folder:
   ```powershell
   uv sync
   cd frontend; npm install; cd ..
   uv run python -m backend.db.seed --reset
   ```
   The first seed downloads a small embedding model (about 70 MB) into `.cache/`.
4. **Start the backend** (terminal 1):
   ```powershell
   uv run uvicorn backend.app.main:app --port 8000
   ```
5. **Start the UI** (terminal 2):
   ```powershell
   cd frontend; npm run dev
   ```
6. **Open the app.** Go to <http://localhost:5173>. The sidebar should show "6 MCP servers - 40 tools".

To return to clean demo data, stop the backend and run `uv run python -m backend.db.seed --reset` again.
Warning: this deletes every conversation, booking and generated file.

**A demo copy next to your own data.** `DATA_DIR` points the backend at another folder and `EDUPILOT_API`
points the UI at another backend, so a fresh demo can run without touching `data/`:
```powershell
# terminal 1: fresh demo data in .\data-demo, backend on port 8001
$env:DATA_DIR = "$PWD\data-demo"; uv run python -m backend.db.seed --reset
$env:DATA_DIR = "$PWD\data-demo"; uv run uvicorn backend.app.main:app --port 8001
# terminal 2: UI on http://localhost:5174 (--bypass-lock only if another UI already runs on 5173)
cd frontend; $env:EDUPILOT_API = "http://127.0.0.1:8001"; npx vite --port 5174 --bypass-lock
```

## Configuration

All settings come from `.env` (template: [`.env.example`](.env.example)).

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | `gemini` (default), `groq`, `openai` or `ollama` |
| `LLM_MODEL` | Override the provider's default model |
| `GOOGLE_API_KEY` / `GROQ_API_KEY` / `OPENAI_API_KEY` | Key for the chosen provider |
| `OLLAMA_BASE_URL` | Local Ollama server, for fully offline use |
| `LLM_TEMPERATURE`, `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES` | Model call settings |
| `MAX_AGENT_ITERATIONS`, `MAX_PLAN_STEPS` | Limits on agent loops and plan length |
| `TOOL_TIMEOUT_SECONDS`, `MAX_UPLOAD_MB` | MCP call timeout and upload size limit |
| `DEFAULT_SUBJECT` | Subject used by the demo teacher |

## Testing

```powershell
uv run pytest -q      # 72 tests; offline, uses a scripted model and a temporary database
```

The tests cover the analytics service, the REST API, MCP integration, the supervisor and workflow orchestration,
and the workspace views. They need no API key.

MCP check (no AI, read-only): `uv run python -m scripts.mcp_smoke` connects to all 6 MCP servers, lists the
40 tools and calls tools on every server at the same time.

Browser check: with the backend and UI running, `uv run python scripts/browser_check.py scripts/demo_plan.json out`
plays the demo in Microsoft Edge (Playwright), saving screenshots and downloads to `out/`. It calls the
free-tier model and changes the demo data, so reset the data afterwards. The screenshots in this README come from
that script.

## Project structure

```text
backend/
├── app/           FastAPI app: chat (SSE), approvals, uploads, artifacts, workspace views
├── agents/        supervisor graph, specialist agents, skills, prompts, LLM adapter
├── mcp_client/    MCP hub: one session per server, discovery, calls, inspector events
├── mcp_servers/   the six MCP servers (thin wrappers over services/)
├── services/      domain logic: analytics, evaluation, scheduling, approvals, PDFs, retrieval
├── db/            SQLAlchemy models and the synthetic school seed
└── security/      redaction of sensitive values in logs and events
frontend/          React + TypeScript (Vite)
sample_data/       synthetic Class 10 Physics chapter PDFs
scripts/           MCP smoke check and Playwright browser check
tests/             offline pytest suite
```

## Known limitations

- **Single demo user.** The app signs in as one demo Physics teacher; there is no authentication or multi-school
  tenancy.
- **Synthetic data only.** Students, answer sheets and marks are generated. Grading quality on real handwriting or
  scanned scripts is untested.
- **Free-tier model.** Planning and tool choice depend on `gemini-3.1-flash-lite`. Rate limits and model quirks
  show up as slower or failed steps, which the UI reports rather than hides.
- **No automated LLM evaluation yet.** The tests use a scripted model. Routing and tool-choice accuracy against
  the live model have not been measured at scale.
- **No CI or container setup.** Tests run locally.

## Roadmap

Planned, not built:

- An evaluation set of 50+ prompts measuring routing, valid tool calls, completion, latency and cost
- GitHub Actions for the test suite
- Dockerfiles and `docker-compose.yml`
- API reference documentation

## Further reading

- [ARCHITECTURE.md](ARCHITECTURE.md): components, MCP servers and tools, state, approval flow
- [LEARNING_NOTES.md](LEARNING_NOTES.md): the concepts behind each design decision
- [DEMO_SCRIPT.md](DEMO_SCRIPT.md): the 5–8 minute walkthrough
- [TASKS.md](TASKS.md): progress checklist
