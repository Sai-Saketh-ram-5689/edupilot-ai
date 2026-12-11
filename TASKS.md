# TASKS — EduPilot AI progress checklist

Legend: `[ ]` todo · `[~]` in progress · `[x]` done · `[-]` cut/deferred

## Phase 0 — Planning
- [x] Analyse requirements; review onesaz.com
- [x] Inspect environment (uv 0.10.6, Py 3.12.12, Ollama + qwen2.5:3b, RTX 3050 4 GB; Node & Docker missing)
- [x] Research LLM pricing / tool support; recommend provider
- [x] Planning files: CLAUDE.md, PROJECT_PLAN.md, ARCHITECTURE.md, TASKS.md, LEARNING_NOTES.md
- [ ] **User review of plan** ← blocking
- [ ] User: Gemini API key in `.env` (free tier); optional Groq key
- [ ] User: approve Node.js LTS install (winget); optional Docker Desktop

## Phase 1 — Foundation
- [ ] `uv init`, pin Python 3.12, dependencies, `.gitignore`, `.env.example`, `backend/config.py`
- [ ] Verify installed `mcp` SDK API (server decorator + `ClientSession` + stdio client)
- [ ] SQLAlchemy models + session
- [ ] Deterministic seed generator with edge cases; `--reset` flag
- [ ] Synthetic Class 10 Physics chapter PDFs (Electricity, Light) in `sample_data/`
- [ ] `analytics_server` (first MCP server) + services/analytics.py
- [ ] MCP client hub: spawn, initialise, discover, call, timeout, log, close
- [ ] `mcp_client.inspect` CLI
- [ ] Tests: services unit tests, MCP integration test (real stdio)

## Phase 2 — LLM + first vertical slice
- [ ] LLM provider adapter (gemini / groq / openai / ollama), token + latency accounting
- [ ] Spike: multi-turn tool calling on chosen Gemini model
- [ ] MCP tool → LLM tool adapter (JSON Schema passthrough)
- [ ] Analytics agent loop; "Show students below 40%" end-to-end
- [ ] Follow-up "only Section B" via context
- [ ] `/api/chat` SSE (minimal)

## Phase 3 — Orchestration + all workflows
- [ ] AcademicContext + LangGraph checkpointer
- [ ] Supervisor planner (structured `Plan`), executor, summariser
- [ ] documents_server: upload → extract → chunk → embed → FAISS; retrieval
- [ ] W1 Assessment: draft → validate (marks, difficulty, duplicates) → save → PDF
- [ ] W2 Evaluation: load CSV/XLSX → MCQ grading → rubric grading (provisional) → approval → report
- [ ] W3 Analytics: stats, filters, topics, comparison, chart data, principal report
- [ ] W4 Learning: gaps → per-student plan + worksheet → PDFs
- [ ] W5 Coordination: availability, conflicts, slots, drafts, propose_action
- [ ] Approval endpoints + `execute_approved_action` (idempotent)
- [ ] Cross-workflow request; follow-ups ("them", "change it to Tuesday")
- [ ] Demo utility: generate labelled synthetic responses for a given exam

## Phase 4 — Frontend
- [ ] Vite + React + TS + Tailwind scaffold; design tokens
- [ ] Layout: sidebar / chat / collapsible execution panel
- [ ] SSE client; execution timeline from real events
- [ ] Cards: table, exam preview, chart (Recharts), approval, download, plan
- [ ] File upload; suggested prompts; demo mode banner; status labels
- [ ] Sidebar pages: exams, analytics, plans, documents, settings (provider/mode)

## Phase 5 — Quality + delivery
- [ ] pytest: API (TestClient), MCP integration, e2e workflow (offline fake LLM, clearly labelled)
- [ ] evals/prompts.yaml ≥ 50 prompts; run_eval.py metrics (routing, valid tool calls, completion, latency, tokens, cost)
- [ ] Eval run (with approval for paid usage) → `evals/results/`
- [ ] Error handling pass (tool failure, timeouts, rejection, duplicates, invalid files)
- [ ] Dockerfiles + docker-compose.yml
- [ ] README (Windows install), docs/API.md, Mermaid diagrams, DEMO_SCRIPT.md, INTERVIEW_PREP.md, limitations
- [ ] Demo rehearsal (timed 5–8 min)
