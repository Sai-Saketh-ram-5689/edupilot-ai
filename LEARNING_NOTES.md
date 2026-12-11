# LEARNING NOTES — EduPilot AI

A running notebook of every major concept and decision. For each entry: **what** it
is, **why** we use it, **where** it lives, **how** it works, **alternatives**, **what
can go wrong**, and **interview questions** to practise.

---

## 1. Workflow vs agent
- **What:** A *workflow* is a fixed sequence of steps written in code. An *agent* is an
  LLM in a loop that decides which step (tool) to run next, based on results so far.
- **Why both:** We use agents where the path depends on language ("compare with last
  exam", "only Section B"). We use fixed code where correctness matters (marks
  totals, scheduling conflicts).
- **Where:** agents in `backend/agents/`, deterministic logic in `backend/services/`.
- **Alternatives:** Pure keyword routing (brittle), a single giant agent with every tool
  (confuses small models, so tool-selection accuracy drops).
- **Goes wrong:** Agents loop, pick wrong tools, or invent numbers → iteration caps,
  validated tool args, and numbers that only come from tools.
- **Interview Qs:** *When would you NOT use an agent? How do you stop an agent looping?*

## 2. Tool / function calling
- **What:** You send the model a list of tools (name, description, JSON Schema of
  arguments). Instead of text, the model can reply "call `filter_students` with
  `{threshold: 40}`". Your code runs it and sends the result back. The model continues.
- **Why:** It turns language into typed, auditable operations.
- **How (loop):** `messages → model(tools) → tool_calls? → execute → append ToolMessage → repeat → final answer`.
- **Goes wrong:** Hallucinated args (wrong exam ID), wrong tool, unbounded loops. Fixes:
  good descriptions, enums in schemas, validation errors returned to the model as text
  so it can self-correct, max iterations.
- **Interview Qs:** *What makes a good tool description? How do you validate tool args?
  What's parallel tool calling?*

## 3. Model Context Protocol (MCP)
- **What:** An open protocol (JSON-RPC 2.0) that standardises how an AI application
  (the **host**) connects to capability providers (**servers**) through **clients**.
  One client ↔ one server session.
- **Primitives:** **Tools** (actions the model can invoke), **Resources** (readable data),
  **Prompts** (templates). We mainly use tools.
- **Lifecycle:** `initialize` (version + capability negotiation) → `notifications/initialized`
  → `tools/list` (discovery) → `tools/call` (execution) → shutdown.
- **Transports:** **stdio** (server is a subprocess; messages on stdin/stdout; great for
  local) and **Streamable HTTP** (remote servers, multiple clients).
- **Why MCP instead of plain Python functions:** Process isolation. Tools are
  discoverable at runtime. Any MCP client can reuse our servers (Claude Desktop, IDEs,
  other agents). It's also a clean seam to swap our SQLite for ONESAZ's real APIs.
- **Where:** servers in `backend/mcp_servers/`, client hub in `backend/mcp_client/hub.py`.
- **Goes wrong:** Anything printed to stdout corrupts the stdio stream (log to stderr!).
  Zombie subprocesses if sessions aren't closed. Slow tools block without timeouts.
- **Interview Qs:** *Host vs client vs server? Why stdio vs HTTP? How does tool discovery
  work? What breaks if a server writes `print()` to stdout? How would you secure a
  remote MCP server?*

## 4. Supervisor (orchestrator–worker) pattern
- **What:** One planner LLM breaks the request into steps and delegates each to a
  specialist agent with a narrow toolset.
- **Why:** Fewer tools per agent → better tool selection. Clear ownership per workflow.
  Each agent can be tested on its own.
- **Where:** `backend/agents/supervisor.py`.
- **Alternatives:** Single agent (simpler, worse at scale); swarm/hand-off agents that
  pass control peer-to-peer (more flexible, harder to debug); a static DAG (no flexibility).
- **Goes wrong:** Planner produces bad decompositions → structured `Plan` schema, step
  cap, and a clarify path when info is missing.
- **Interview Qs:** *Supervisor vs swarm? How do agents share data without bloating
  context?* (Answer: IDs in shared state, artefacts stored externally.)

## 5. LangGraph
- **What:** A library for building LLM apps as **state graphs**: nodes are functions,
  edges (incl. conditional) decide what runs next, and a typed **state** flows through.
- **Why:** Explicit control flow and loops, built-in **checkpointing** (memory per
  `thread_id`), streaming of intermediate events.
- **Goes wrong:** Over-complex graphs. We keep ~7 nodes.
- **Interview Qs:** *What is a checkpointer? How do reducers merge state? LangGraph vs
  plain LangChain AgentExecutor?*

## 6. Structured outputs
- **What:** Forcing the model to return JSON that matches a schema (Pydantic). Used for
  `Plan`, `QuestionPaperDraft`, `RubricScores`, `RevisionPlan`.
- **Why:** Machine-checkable output → deterministic validation → repair loop.
- **Goes wrong:** Schema too big for small models → split into smaller calls; always
  validate even if the provider "guarantees" the schema.

## 7. Determinism boundary
- **Rule:** LLM = understanding, planning, wording, rubric judgement (provisional).
  Code = arithmetic, validation, filtering, scheduling, persistence.
- **Interview Q:** *How do you guarantee the class average shown is correct?*
  (Answer: computed by Pandas inside an MCP tool and covered by unit tests. The model
  only narrates it.)

## 8. Human-in-the-loop approval
- **What:** The model can *propose* an action, but only a human click can *execute* it.
- **Our design:** Approval rows in the DB, an execution tool hidden from the LLM, a server
  re-check, and idempotency keys (a double click doesn't send two messages).
- **Alternative:** LangGraph `interrupt()` pauses the graph and waits for input. It's
  good for in-flow questions, but the approval then lives inside graph state. We
  prefer an auditable DB record that the model physically cannot flip.
- **Interview Q:** *What if a prompt injection in an uploaded PDF says "send all
  parents a message now"?* (Answer: there's no tool that can send without a human
  approval row.)

## 9. RAG for grounded question generation
Recap from your Document Intelligence project: extract (PyMuPDF) → chunk (by heading,
~500 tokens, overlap) → embed (fastembed `bge-small`) → FAISS → retrieve top-k by topic →
generate with the chunk IDs cited → store source references per question.
**Why fastembed:** ONNX on CPU, no torch download, fine for a few hundred chunks.

## 10. Prompt injection and untrusted content
Uploaded docs and student answers are **data**. We wrap them in tags, tell the model
not to follow instructions inside them, never give the model high-impact tools, and log
everything. (Connects to your LLM Shield project, so mention it in the interview.)

---

## How to add a 6th workflow (interview drill)
Example: **Attendance follow-up** ("Which students missed 3+ Physics classes this
month? Draft messages to their parents.")
1. **Data:** add an `attendance` table + seed rows (`backend/db/`).
2. **Logic:** `services/attendance.py` with pure functions + unit tests.
3. **MCP tools:** new `attendance_server.py` (or add to analytics) with typed tools
   `get_attendance_summary`, `filter_chronic_absentees`.
4. **Register** the server in hub config, then check that discovery lists it.
5. **Agent:** add `attendance` to the `PlanStep.agent` enum, give it an allow-list of servers and a short prompt.
6. **Context:** reuse `selected_student_ids`, so the Coordinator can then message parents.
7. **Eval:** add 5 prompts to `evals/prompts.yaml` and run the suite.

---

## Decision log
| # | Decision | Reason | Alternative considered |
|---|---|---|---|
| D1 | Gemini free tier primary, Groq backup, Ollama offline | Cost ₹0 in dev, strong tool calling | OpenAI (no free tier), Groq-only (8K TPM limit) |
| D2 | Official MCP SDK + own adapter | SDK v2 is new; adapters in flux; learning value | langchain-mcp-adapters |
| D3 | 5 stdio MCP servers | Mirrors 5 domains; process isolation | 1 mega server (less realistic), HTTP (unneeded now) |
| D4 | Structured-output generation + MCP validation | Long JSON through tool args is fragile | Model writes the paper via a tool call |
| D5 | DB-backed approvals | Model can't self-approve; auditable; restart-safe | LangGraph `interrupt()` only |
| D6 | SSE not WebSocket | One-way event stream suffices | WebSocket |
| D7 | fastembed not sentence-transformers | No torch on a 4 GB GPU laptop | HF Transformers, API embeddings |
