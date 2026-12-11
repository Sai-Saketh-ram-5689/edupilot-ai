# TASKS — EduPilot AI progress checklist

Legend: `[ ]` todo · `[~]` in progress · `[x]` done · `[-]` cut/deferred

## Phase 0 — Planning
- [x] Analyse requirements; review onesaz.com
- [x] Inspect environment (uv 0.10.6, Py 3.12.12, Ollama + qwen2.5:3b, RTX 3050 4 GB; Node & Docker missing)
- [x] Research LLM pricing / tool support; recommend provider
- [x] Planning files: CLAUDE.md, PROJECT_PLAN.md, ARCHITECTURE.md, TASKS.md, LEARNING_NOTES.md
- [x] User review of plan (approved 11 Dec)
- [x] User: Gemini API key in `.env` (free tier) - verified 11 Dec, key never committed
- [x] Node.js LTS installed via winget (v26.15.0, npm 11.21.3). Docker deferred.

## Phase 1 — Foundation ✅ (commit ed3bedb)
- [x] `uv init`, Python 3.12.12, dependencies locked in uv.lock, `.gitignore`, `.env.example`, `backend/config.py`
- [x] Verified installed `mcp` 2.3.0 API by spike (MCPServer, ClientSession, stdio_client, snake_case types)
- [x] SQLAlchemy models + session (WAL mode for multi-process access)
- [x] Deterministic seed generator with edge cases; `--reset` flag
- [ ] Synthetic Class 10 Physics chapter PDFs in `sample_data/` → moved to Phase 3 (needed by W1)
- [x] `analytics_server` (7 tools) + services/analytics.py
- [x] MCP client hub: spawn, initialise, discover, call, timeout, log (DB), close
- [x] `mcp_client.inspect` CLI
- [x] Tests: services unit tests, MCP integration test (real stdio)

## Phase 2 — LLM + first vertical slice ✅
- [x] LLM provider factory (gemini / groq / openai / ollama), token + latency accounting, cost estimate
- [x] Gemini verified: 29 models visible; multi-turn tool calling OK on flash-lite models
- [x] Fallback chain + circuit breaker (full Flash models 503/504 on free tier today)
- [x] Live Gemini validation: below-40% slice, Section B follow-up, A vs B, decline >=15, hardest chapter,
      threshold 55%, why-selected, unavailable workflows, cancel-with-nothing-pending, out-of-scope
- [x] Fixes from live testing: honest `unavailable` intent, no fabricated actions, ID-list guard,
      selection lineage on narrowing, one-step-per-agent planning
- [x] Custom MCP → LLM tool adapter (schema simplification, hidden host args, LLM view vs UI view)
- [x] `@selected` context reference resolved by host (model never re-types IDs)
- [x] LangGraph supervisor (plan → execute → respond) with AsyncSqliteSaver memory per conversation
- [x] Analytics agent loop; "Show students below 40%" end-to-end (verified offline with Ollama)
- [x] Follow-up "Show only Section B" via context (verified offline with Ollama)
- [x] `/api/chat` SSE + conversations + system status endpoints
- [x] Minimal frontend: sidebar, chat, result cards (tables, stats, charts), execution inspector
- [x] Orchestration tests with scripted test-double LLM (17 tests passing)
- [x] Robustness fix found in testing: multi-section stats always broken down per section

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
