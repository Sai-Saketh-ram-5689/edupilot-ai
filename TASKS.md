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

## Phase 3 — Orchestration + all workflows ✅ (Day 2, commit 901e76e + follow-ups)
- [x] AcademicContext + LangGraph checkpointer; pending approvals / attachments refreshed from DB each turn
- [x] Supervisor planner, executor (partial-failure: keep done steps, report skipped), deterministic summary fallback
- [x] documents_server: upload → validate → SHA-256 dedupe → extract → chunk → fastembed → FAISS; cited retrieval
- [x] Synthetic Physics chapter PDFs; unfamiliar PDF Q&A verified live (biology notes, correct page cited)
- [x] W1 Assessment skill: blueprint → retrieval → LLM step per section → validate (marks, rubric, duplicates)
      → repair ≤2 → PDF paper + answer key; replace Qn / harder / new total / new version = new persistent ID
- [x] W2 Evaluation skill: CSV/XLSX load with file checks → deterministic MCQ → rubric LLM steps (injection-resistant)
      → provisional marks → finalise approval → FINAL XLSX; retry of ungraded answers
- [x] W3 Analytics (Day 1) — provisional marks excluded from totals *and* topic analysis
- [x] W4 Learning skill: per-student gaps → personalised worksheet PDFs (+ guarded AI notes) + bundle
- [x] W5 Coordination: availability, conflicts, slots, propose / modify / cancel, masked parent drafts
- [x] Approval endpoints + host-only `execute_approved_action` (atomic, idempotent, re-checks at execution)
- [x] Cross-workflow request + all five follow-ups verified live
- [x] Synthetic answer-sheet generator (files and UI labelled SYNTHETIC)
- [x] Re-evaluation supersedes earlier final marks (no double counting) — regression test added

## Phase 4 — Frontend
- [x] Vite + React + TS + Tailwind scaffold; design tokens
- [x] Layout: sidebar / chat / collapsible execution panel
- [x] SSE client; execution timeline from real events (skills, LLM steps, fallbacks, failed/skipped steps)
- [x] Cards: table, stats, charts, exam paper, worksheets, evaluation, passages, slots, downloads,
      approval cards with Approve / Reject (status re-read from DB; execution server.tool + duration shown)
- [x] File upload (paperclip, chips, SYNTHETIC tag); suggestions for all workflows; demo-mode banner
- [x] Browser pass (Day 3): Playwright driving installed Microsoft Edge through all five workflows on one exam,
      the founder's exact request, a Friday conflict, double-click and simultaneous-approve checks (one booking)
- [x] Fixes from the browser pass: duplicate same-agent plan steps merged; older finalise proposals
      superseded; approval cards re-read status after runs/decisions/reopen; inspector pairs calling/finished
      rows; planner sees teacher decisions; default subject instead of "which exam ID?"; current slot not
      offered as an alternative; class topics from worksheet weak topics; summary may not offer impossible actions
- [-] Separate sidebar pages (exams, analytics, plans, documents) — chat-first is enough for the demo

## Phase 5 — Quality + delivery
- [ ] pytest: API (TestClient), MCP integration, e2e workflow (offline fake LLM, clearly labelled)
- [ ] evals/prompts.yaml ≥ 50 prompts; run_eval.py metrics (routing, valid tool calls, completion, latency, tokens, cost)
- [ ] Eval run (with approval for paid usage) → `evals/results/`
- [ ] Error handling pass (tool failure, timeouts, rejection, duplicates, invalid files)
- [ ] Dockerfiles + docker-compose.yml
- [x] README.md (Windows launch, REAL/LOCAL/SIMULATED table) and DEMO_SCRIPT.md (timed, ~7 min)
- [ ] docs/API.md, INTERVIEW_PREP.md
- [ ] Demo rehearsal (timed 5–8 min)
- [x] Five-workflow audit fixes (2026-12-12, tests/test_audit_fixes.py, browser-verified):
  "This exam has no finalised marks yet" for provisional-only exams; approvals mentioned only when one is really
  pending; worksheets reused when exam, students and final marks are unchanged; warning (no proposal) when
  students already have a booked remedial class; approval-card average follows teacher changes; final XLSX note;
  "queued in the local outbox (SIMULATED)" wording; MCQ option labels in worksheets
- [x] Dashboard views (EduPilot_Dashboard.patch, 2026-12-12): Examinations, Student analytics, Learning plans,
  Generated documents, Settings. Read-only REST views (`/api/workspace`), not MCP tools; analytics shows
  "This exam has no finalised marks yet" for provisional-only exams. Browser-verified; tests/test_workspace.py
- [x] "Suggest a remedial class time" for selected students now creates a proposal (approval card) instead
  of only listing free slots (coordinator instructions; seen working in the 2026-12-12 full Edge run)
- [x] Students at exactly the threshold: the reply guard rewrites "kept/included" wording from the tool's own
  count (`supervisor.fix_boundary_wording`); unit + end-to-end tests
- [x] Full rehearsal flow in Edge on an isolated demo database (2026-12-12): Create paper -> Grade in chat ->
  provisional notice in Student analytics -> approve -> final stats -> Plan student support -> Learning plans /
  Generated documents downloads -> approve class once (repeat = 409, one event) -> parent drafts queued_local
  -> Settings -> back to Assistant. README / DEMO_SCRIPT updated for the sidebar
