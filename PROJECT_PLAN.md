# EduPilot AI — Project Plan

*An AI-powered academic operations assistant.* Prepared 11 Dec 2026.

---

## 1. Requirements analysis

### What the founder will judge
| Lens | What convinces them |
|---|---|
| Business | Workflows map 1:1 to ONESAZ modules, so the value is obvious |
| Technical | Real MCP client↔server traffic, real model-driven tool selection, multi-agent hand-offs, visible in the UI |
| Product | Polished UI, consistent data through the whole story, safe human approval |
| Engineering | Tests, measured eval results, honest labelling of what is real vs simulated |

### Fit with ONESAZ (from onesaz.com)
ONESAZ ("by Acadhub") sells an **AI-powered education management platform** for schools,
colleges, coaching institutes and educational trusts. Its homepage lists: ERP, LMS,
automated attendance, **OMR scanning, descriptive evaluation, question bank & test
creation**, an **AI Tutor**, and fee payments.

| EduPilot workflow | ONESAZ module it extends |
|---|---|
| 1. Question paper generation | Question Bank & Test Creation |
| 2. Answer evaluation | OMR Scanning + Descriptive Evaluation |
| 3. Performance analytics | ERP / academic reports |
| 4. Personalised learning | LMS + AI Tutor |
| 5. Scheduling & communication | ERP timetable + parent communication |

**Pitch line:** *"EduPilot is a conversational layer on top of modules you already have.
Each MCP server is a thin adapter, so it could be pointed at your existing APIs
instead of our demo SQLite database."*

### Hard parts and how we handle them
| Challenge | Mitigation |
|---|---|
| Small, cheap models make bad tool calls | Few tools per agent (≤10); Pydantic-validated args; errors fed back to the model; max-iteration limits; eval suite measures it |
| Long outputs (a whole question paper) passed as tool-call JSON are fragile | Generation is a **structured-output LLM step** (Pydantic schema). MCP tools then **validate and persist** it, with up to 2 repair retries |
| Context bloat across agents | Tools return **IDs + compact summaries**. Large artefacts stay in the DB/files and are referenced by ID |
| Data consistency across the demo story | A labelled demo utility generates student responses for whichever exam was just generated; a pre-seeded exam is the fallback path |
| MCP SDK v2 / FastMCP 4 released Aug–Oct 2026, with breaking changes | We use the **official `mcp` SDK directly** (server + `ClientSession`) and write our own small adapter, not the fast-moving `langchain-mcp-adapters`. Exact APIs get verified against the installed version in Phase 1 |
| Gemini 3.x function calling through OpenAI-compatible endpoints (thought-signature handling) | Phase 2 spike tests multi-turn tool calls. If it breaks, use the native `langchain-google-genai` client for Gemini |
| Node.js and Docker are not installed | Install Node LTS via winget (needs your approval). Docker Desktop is optional: Dockerfiles are written either way and tested only if you install it |
| Copyright of textbooks | Sample Physics chapters are **original synthetic text** we write, rendered to PDF (not NCERT content) |

---

## 2. Environment inspection (done)
| Item | Found | Action |
|---|---|---|
| uv | 0.10.6 ✅ | Use it for everything Python |
| Python 3.12 | 3.12.12 (uv-managed) ✅ | Pin `.python-version` to 3.12 |
| Git | 2.54 ✅ | Repo initialised |
| Ollama | 0.40.21, `qwen2.5:3b` pulled ✅ | Offline mode |
| GPU | RTX 3050, 4 GB | No torch; CPU ONNX embeddings |
| Node.js / npm | ❌ missing | **Needs install** (`winget install OpenJS.NodeJS.LTS`) |
| Docker | ❌ missing | Optional (Docker Desktop) |

---

## 3. LLM provider recommendation

Prices from Google's official pricing page (aistudio.google.com/docs/pricing, read
11 Dec 2026) and Groq's docs. Flash-Lite prices came from a summary of the page and
still need checking.

| Option | Price (per 1M in / out) | Free tier | Tool calling | Verdict |
|---|---|---|---|---|
| **Gemini `gemini-3.8-flash`** | $0.75 / $3.75 (doubles on 1 Jan 2027) | Yes, "free of charge" | Yes, strong | **Primary** |
| Gemini `gemini-3.1-flash-lite` | ~$0.25 / $1.50 | Yes | Yes | Cheaper candidate, compared in the eval suite |
| Groq `openai/gpt-oss-120b` | not on pricing page (~$0.15 / $0.60 per 3rd-party sources) | 30 RPM, **8K tokens/min**, 1K RPD | Yes (no parallel calls) | **Secondary**: very fast, but 8K TPM is tight for multi-agent prompts |
| OpenAI `gpt-5.4-mini` | $0.75 / $4.50 | No | Excellent | Optional paid fallback |
| Ollama `qwen2.5:3b` (local) | ₹0 | n/a | Weak or unreliable on multi-step | **Offline dev mode** (clearly labelled) |

**Recommendation:** develop and demo on the **Gemini free tier (`gemini-3.8-flash`)**.
The data is synthetic, so the free tier's "may be used to improve Google products"
term is acceptable. Groq is configured as the hot-swap backup, and Ollama is the offline
mode. All providers sit behind one `LLM_PROVIDER` setting.

**Cost estimate (paid tier, if we need it):** a complex cross-workflow request is
roughly 5–8 LLM calls, about 40K input and 4K output tokens, so about $0.045 (≈₹4).
The full 50-prompt eval suite is about $1.5–2.5 (≈₹130–220) per run. Two eval runs plus
development fit inside the ₹300–500 budget. Real token counts are logged so we report
*measured* spend.

**What I need from you:** a free Gemini API key from Google AI Studio (no card needed).
A Groq key is optional. I won't enable billing or run anything paid without asking.

---

## 4. Recommended architecture (summary; details in ARCHITECTURE.md)

```
React UI ──REST + SSE──▶ FastAPI (MCP host)
                            │
                  LangGraph supervisor ──plan──▶ specialist agents (5)
                            │                         │ tool calls
                       MCP client hub ─── stdio ──▶ 5 MCP servers ──▶ SQLite / files / FAISS
```

- **Supervisor + specialists** in LangGraph. The supervisor produces a structured
  `Plan`; an executor runs the steps and passes shared context (exam ID, student IDs…)
  between agents.
- **5 MCP servers** (stdio subprocesses): Documents & Resources, Assessment &
  Evaluation, Academic Analytics, Learning, Coordination.
- **Approval boundary** enforced in the DB and the MCP server, not just in the prompt.
- **SSE event stream** drives the right-hand execution panel from real events.

### Stack decisions vs your proposal
| Proposed | Decision | Why |
|---|---|---|
| LangGraph + LangChain | Keep (langchain-core chat models + LangGraph) | Provider-agnostic `bind_tools`, checkpointing |
| langchain-mcp-adapters | **Replace** with our own ~100-line adapter on the official SDK | Package in flux with SDK v2; writing it ourselves teaches the protocol, which helps in the interview |
| FAISS + "lightweight embeddings" | FAISS-cpu + **fastembed** (`bge-small-en-v1.5`, ONNX) | No torch, CPU-fast, ~130 MB |
| Plotly or Recharts | **Recharts** in the frontend; backend returns chart *data* | Smaller bundle; numbers stay deterministic |
| ReportLab | Keep | Reliable on Windows, no system deps |
| Component library | **shadcn/ui-style components + lucide icons** on Tailwind | Professional look, no heavy dependency |
| Real-time | **SSE** (not WebSockets) | One-directional event stream is all we need; simpler |
| Approvals via LangGraph `interrupt()` | **DB-backed approvals + REST endpoint** | The model can't approve its own actions, approvals survive restarts, and execution is idempotent |

---

## 5. MVP vs extensions

### MVP (must ship)
- [ ] 5 MCP servers, dynamic tool discovery, real stdio sessions, execution logs
- [ ] Supervisor + 5 specialist agents; model-driven tool selection
- [ ] W1: paper from uploaded PDF (RAG-grounded), validation (marks, difficulty, duplicates), answer key + rubric, PDF export, exam ID
- [ ] W2: CSV/XLSX submissions; deterministic MCQ grading; LLM rubric grading marked *provisional*; teacher approval; marks report
- [ ] W3: stats, thresholds, sections, topic analysis, exam comparison, charts, principal report PDF
- [ ] W4: per-student gaps → different revision plans + worksheets (PDF)
- [ ] W5: conflict-free slot finding, proposal, parent message drafts, approval → local calendar + outbox (SQLite)
- [ ] Cross-workflow request + follow-ups ("them", "change it to Tuesday")
- [ ] Polished 3-pane UI with live execution panel, approval cards, downloads, demo prompts
- [ ] Tests + 50-prompt eval with measured results; README, diagrams, demo script, interview prep

### Extensions (only if time permits)
- Digital-PDF submissions (text-layer) → then OCR for clean scans
- Google Calendar / Gmail (behind approval, test account only)
- Streamable HTTP transport for one server (to show remote MCP)
- Question regeneration UI per question
- Docker Compose verified end-to-end (needs Docker Desktop)
- Handwritten maths answers: out of scope, documented as future work

---

## 6. Timeline (target: done by Mon 14 Dec 2026)

| When | Phase | Exit criterion |
|---|---|---|
| Day 1 (0–8 h) | **P1** foundation: uv project, DB schema, deterministic seed, Analytics MCP server, MCP client hub + tests | `pytest` passes; client lists and calls tools over stdio |
| Day 1 (8–14 h) | **P2** LLM + first slice: provider config, tool-calling agent, "students below 40%" + follow-up, minimal SSE endpoint | Real answer from real DB through real MCP in a chat request |
| Day 2 | **P3** LangGraph supervisor, memory, all 5 workflows, approvals, cross-workflow | Scripted demo story runs end-to-end through the API |
| Day 2–3 | **P4** frontend: layout, chat, execution panel, artefact cards, charts, downloads, demo mode | Founder story clickable in the browser |
| Day 3 | **P5** tests, eval run (measured), error handling, Docker files, docs, demo rehearsal | All deliverables in §18 present |

Buffer: Phase 4 polish is the first thing cut if we slip. The Phase 3 workflows are not.

---

## 7. How genuine MCP + agents will work (short version)
1. On FastAPI startup the **MCP hub** spawns each server (`python -m backend.mcp_servers.<name>`)
   over stdio, runs `initialize`, and calls `tools/list`. It now knows every tool's name,
   description and JSON input schema **at runtime**; nothing is hardcoded.
2. Each tool schema is converted into an LLM tool definition. Each agent gets only its
   allow-listed servers' tools.
3. The LLM picks a tool and args → the hub sends `tools/call` over the session → the server
   validates the args (Pydantic), runs SQL/Pandas, and returns structured content → the
   hub emits `tool_started`/`tool_finished` events (server, tool, duration, status) to the UI.
4. On shutdown the sessions close cleanly via `AsyncExitStack`.

The repeatable proof for the interview: `uv run python -m backend.mcp_client.inspect` lists
all servers and tools live, and the MCP Inspector can attach to any server.
