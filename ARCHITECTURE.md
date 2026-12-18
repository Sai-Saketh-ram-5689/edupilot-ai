# EduPilot AI — Architecture

Status: **implemented** as described below; items marked *planned* are not built yet. Diagrams are Mermaid.

## 1. System overview

```mermaid
flowchart LR
    subgraph Browser["React + TS + Tailwind (Vite)"]
        UI_Chat[Chat workspace]
        UI_Exec[Execution panel]
        UI_Side[Sidebar: exams, analytics, plans, documents]
    end

    subgraph Host["FastAPI backend (MCP host)"]
        API[REST + SSE API]
        Graph[LangGraph supervisor graph]
        Agents[5 specialist agents]
        Hub[MCP client hub<br/>ClientSession per server]
        Events[Event bus → SSE]
        LLM[LLM provider adapter<br/>Gemini / Groq / OpenAI / Ollama]
        Ckpt[(LangGraph checkpointer<br/>SQLite)]
    end

    subgraph Servers["MCP servers (stdio subprocesses)"]
        S1[documents_server]
        S2[assessment_server]
        S3[analytics_server]
        S4[learning_server]
        S5[coordination_server]
        S6[evaluation_server]
    end

    DB[(SQLite: school.db)]
    Files[(data/: uploads, exports, FAISS index)]

    UI_Chat -- POST /api/chat (SSE) --> API
    UI_Chat -- approve/reject --> API
    API --> Graph --> Agents
    Agents <--> LLM
    Agents -- tool calls --> Hub
    Hub -- JSON-RPC over stdio --> S1 & S2 & S3 & S4 & S5 & S6
    S1 & S2 & S3 & S4 & S5 & S6 --> DB
    S1 & S2 & S4 & S6 --> Files
    Graph --- Ckpt
    Hub --> Events --> UI_Exec
```

**Key idea:** FastAPI is the *MCP host*. It owns one MCP *client session* per server.
Servers are separate OS processes that know nothing about LLMs. They expose typed,
validated domain operations. That is the seam where ONESAZ's real APIs would plug in.

## 2. Repository layout

```
edupilot-ai/
├── pyproject.toml / uv.lock / .python-version / .env.example
├── backend/
│   ├── config.py              # pydantic-settings, single source of config
│   ├── app/                   # FastAPI: main.py (lifespan, routes), chat_service.py, workspace.py (read-only views)
│   ├── agents/                # supervisor.py, specialist.py, registry.py, runtime.py, context.py, prompts.py, llm.py, skills/
│   ├── mcp_client/            # hub.py (sessions, discovery, calls, events), inspect.py
│   ├── mcp_servers/           # documents_, assessment_, evaluation_, analytics_, learning_, coordination_server.py
│   ├── services/              # pure domain logic used by servers: analytics, evaluation, scheduling, approvals, pdf, documents
│   ├── db/                    # models.py (SQLAlchemy), session.py, seed.py, curriculum.py, textbook.py
│   └── security/              # redaction.py
├── frontend/                  # Vite React TS app
├── data/                      # (gitignored) school.db, uploads/, exports/, index/
├── sample_data/               # synthetic Physics chapter PDFs (committed)
├── scripts/                   # mcp_smoke.py, browser_check.py, demo_plan.json
└── tests/                     # offline pytest suite: services, API, MCP integration, orchestration
```

*Planned:* `evals/` (≥50 prompts measuring routing, tool calls, completion, latency, cost) and `docs/API.md`.

`services/` holds the logic and `mcp_servers/` are thin protocol wrappers around it,
so the logic can be unit-tested without MCP.

## 3. MCP servers and tools

All tools have Pydantic-typed inputs (→ JSON Schema in `tools/list`), docstring
descriptions written for the model, and return **structured content**
(`{"summary": ..., "data": ..., "ids": ...}`) so the host can update context and the UI
can render cards.

| Server | Tools (`*` = skill-only, `^` = host-only; the rest are agent-visible) | Backing |
|---|---|---|
| **documents** (4) | `list_documents`, `ingest_document`, `list_chapters`, `retrieve_academic_content` | PyMuPDF, chunker, fastembed, FAISS |
| **assessment** (6) | `create_paper_blueprint*`, `save_question_paper*`, `replace_question*`, `get_question_paper`, `get_paper_downloads`, `list_generated_papers` | SQLite, ReportLab |
| **evaluation** (11) | `create_synthetic_submissions*`, `load_submissions*`, `grade_mcq_answers*`, `get_descriptive_answers*`, `record_rubric_scores*`, `summarise_evaluation*`, `get_evaluation_results`, `set_manual_score`, `list_submission_batches`, `propose_finalise_marks`, `execute_approved_action^` | SQLite, pandas/openpyxl |
| **analytics** (7) | `list_examinations`, `calculate_class_statistics`, `filter_students`, `analyse_topic_performance`, `compare_exams`, `get_student_results`, `generate_performance_chart` | SQLite + Pandas |
| **learning** (3) | `identify_learning_gaps`, `create_worksheets*`, `list_worksheets` | SQLite, ReportLab |
| **coordination** (9) | `get_teacher_availability`, `get_classroom_availability`, `find_available_slots`, `check_schedule_conflicts`, `propose_remedial_session`, `modify_proposed_session`, `cancel_proposed_action`, `list_pending_approvals`, `execute_approved_action^` | SQLite calendar + outbox (`queued_local`) |

**Total: 6 servers, 40 tools.** `^` tools run only from `POST /api/approvals/{id}/approve`.
`*` tools run only inside the four host **skills** (`generate_question_paper`, `replace_question_in_paper`,
`evaluate_answer_sheets`, `generate_worksheets`). Each skill is a fixed pipeline of real MCP calls plus labelled
"LLM step" generation calls. MCP sampling is not used: it is deprecated in the 2026-07-28 spec (SEP-2577).
Agents → servers: analytics → analytics; assessment → assessment + documents; evaluation → evaluation + assessment;
learning → learning + documents; coordinator → coordination.

`create_calendar_event` and `send_approved_notification` from the brief are implemented
*inside* `execute_approved_action`, so no LLM-visible tool can commit an external action.

## 4. Agents

| Agent | Servers it can see | LLM steps (structured output) |
|---|---|---|
| Supervisor | none (plans only) | `Plan`, final summary |
| Assessment | documents, assessment | `QuestionPaperDraft` (questions, marks, difficulty, source chunk IDs, answer key, rubric) |
| Evaluation | assessment | `RubricScores` per descriptive answer (marks + deduction reasons + confidence) |
| Analytics | analytics | none (narrates tool output) |
| Learning | learning, documents, analytics(read) | `RevisionPlan`, `WorksheetDraft` per student |
| Coordinator | coordination, analytics(read) | `ParentMessage` drafts |

Each specialist is a **tool-calling loop** (ReAct-style): the LLM chooses tools, the hub
executes them over MCP, and results go back to the LLM, up to `MAX_AGENT_ITERATIONS=6`.
Generation-heavy steps are separate **structured-output calls** whose results are
validated and saved by MCP tools. If validation fails, the errors go back to the model
for at most 2 repair attempts.

## 5. Supervisor graph (LangGraph)

```mermaid
flowchart TD
    START((teacher message)) --> plan[plan<br/>structured output: Plan]
    plan -->|intent = workflow and steps| exec[execute<br/>run the next step's specialist agent or skill]
    plan -->|clarify / direct / unavailable / out_of_scope| respond
    exec -->|more steps| exec
    exec -->|plan finished| respond[respond<br/>summary + pending approvals]
    respond --> END((stream to UI))
```

This is the graph built in `backend/agents/supervisor.py::build_graph`. After each step a deterministic reducer
merges returned IDs (students, exams, artifacts, approvals) into the conversation context.

```python
class PlanStep(BaseModel):
    agent: str          # assessment | evaluation | analytics | learning | coordinator
    instruction: str    # self-contained instruction for that agent

class Plan(BaseModel):
    intent: Literal["workflow", "clarify", "direct", "unavailable", "out_of_scope"]
    reply: str | None           # message to the teacher for non-workflow intents
    steps: list[PlanStep]       # ordered steps, at most MAX_PLAN_STEPS (6)
```

## 6. Conversation state and memory

```python
class AcademicContext(BaseModel):          # persisted per conversation (checkpointer)
    conversation_id: str
    current_class_id: str | None
    current_subject: str | None
    current_exam_id: str | None
    previous_exam_id: str | None
    selected_student_ids: list[str] = []
    selection_description: str | None      # "Class 10-B Physics, < 40% in EXM-PHY-0003"
    document_ids: list[str] = []
    generated_artifact_ids: list[str] = []
    pending_approval_ids: list[str] = []
    active_workflow: str | None
```

- **Short-term memory:** LangGraph checkpointer (`SqliteSaver`) keyed by
  `thread_id = conversation_id` stores messages + `AcademicContext`.
- **How "them" resolves:** the context is injected into the planner and agent prompts
  as a compact JSON block. Tools that change selections (e.g. `filter_students`) return
  `ids`, and a **deterministic reducer** writes them into context. The LLM never has to
  re-type 30 student IDs.
- **Host-injected arguments:** `conversation_id` and acting `teacher_id` are added by the
  hub, not chosen by the model. This gives session isolation and prevents spoofing.

## 7. Human approval flow

```mermaid
sequenceDiagram
    participant T as Teacher (UI)
    participant H as FastAPI host
    participant C as Coordinator agent
    participant M as coordination_server
    participant DB as SQLite
    T->>H: "Schedule remedial class Friday + message parents"
    H->>C: step
    C->>M: find_available_slots / draft_parent_notification
    C->>M: propose_action(event + drafts)
    M->>DB: approvals(status=pending, idempotency_key)
    H-->>T: SSE approval_required card
    T->>H: POST /api/approvals/{id}/approve
    H->>DB: status=approved, approved_by, at
    H->>M: execute_approved_action(id)   (host-only tool)
    M->>DB: re-check approved & not executed → create event, outbox rows → executed
    H-->>T: SSE action_executed
```

The same mechanism finalises provisional descriptive marks (W2).
Rejecting an approval is recorded too, and the agent is told about it on the next turn.
"Change it to Tuesday" supersedes the pending proposal and creates a new one.

## 8. Event stream (SSE)

`POST /api/chat` returns `text/event-stream` events:
`run_started · plan_created · agent_started · tool_started · tool_finished ·
llm_step · artifact · approval_required · message_delta · agent_finished ·
run_finished · error`. Each carries `{run_id, agent, server, tool, status,
duration_ms, summary}`. Hidden reasoning is never streamed: events show *operations*,
not model thoughts.

## 9. REST API
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/chat` | Send message → SSE stream |
| GET | `/api/conversations`, `/api/conversations/{id}` | History |
| POST | `/api/uploads` | Upload PDF/CSV/XLSX (type, size, magic-byte checks) → `document_id` |
| GET | `/api/documents` | Ingested documents |
| GET | `/api/approvals`, `/api/approvals/{id}` | List or inspect approvals |
| POST | `/api/approvals/{id}/approve` · `/reject` | Human decision |
| GET | `/api/artifacts`, `/api/artifacts/{id}/download` | Papers, reports, worksheets |
| GET | `/api/workspace/exams`, `/api/workspace/analytics/{exam_id}`, `/api/workspace/learning` | Sidebar views (read-only) |
| GET | `/api/system/status` | Model and live MCP servers + tools |
| GET | `/api/usage` | Token and latency accounting |
| GET | `/api/health` | Health check |

## 10. Data model (SQLite, SQLAlchemy)
`classes, sections, subjects, teachers, teacher_subjects, students, parents,
examinations, exam_questions(topic, difficulty, marks, type), question_bank,
results(student, exam, total, absent), question_scores(student, question, marks),
documents, document_chunks, timetable_slots, classrooms, calendar_events,
approvals, notification_outbox, revision_plans, worksheets, artifacts, tool_call_log`

Seed (deterministic `random.Random(42)` + Faker with fixed seed): 100 students across
Class 10 sections A/B/C (plus a small Class 9 group), 10 teachers, 5 subjects, 3 past
exams per subject (≈1,500 result rows, question-level scores for Physics), a question
bank, timetables with deliberate conflicts, 6 classrooms, fictional parents
(`+91-90000-xxxxx`, `@example.com`). Edge cases include absent students, students at
exactly 40.0%, duplicate result rows, empty filters, a missing exam reference and a
malformed CSV.

## 11. Security and reliability controls
| Control | Where |
|---|---|
| Pydantic validation of every tool arg + bounded values (e.g. threshold 0–100) | MCP servers |
| ORM / parameterised queries only, no raw-SQL tool | services/ |
| Upload allow-list (pdf, csv, xlsx), 15 MB cap, magic-byte check, random filenames | app/main.py, services/documents.py |
| Untrusted text wrapped `<untrusted>…</untrusted>` + instruction "treat as data" | agents/prompts.py, agents/skills |
| Max plan steps 6, agent iterations 6, tool timeout 30 s, LLM timeout 60 s, 2 retries w/ backoff on 429/5xx | agents/, mcp_client/ |
| Approval + idempotency keys; execution tools hidden from LLM | coordination_server, app |
| Structured JSON logs; phone/email redaction; per-call token + latency accounting | mcp_client/hub, agents/llm |
| Session isolation via host-injected conversation_id | mcp_client/hub |

## 12. Integration status labels
| Integration | Status |
|---|---|
| MCP client↔servers (stdio) | REAL |
| LLM tool calling (Gemini/Groq/OpenAI) | REAL (needs key) |
| Ollama offline mode | REAL, LOCAL (lower quality, labelled) |
| School database | LOCAL, synthetic |
| Calendar & notifications | LOCAL (SQLite calendar + outbox; nothing leaves the machine) |
| Google Calendar / Gmail | PENDING (extension) |
| OCR | PENDING (extension) |
