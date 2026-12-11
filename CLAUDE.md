# CLAUDE.md — EduPilot AI

Guidance for Claude Code (and any developer) working in this repository.

## What this project is
EduPilot AI is a conversational academic-operations assistant built as an interview
assignment for ONESAZ (an EdTech ERP/LMS/exam company). Teachers ask in natural
language; a LangGraph supervisor plans, delegates to specialist agents, and those
agents execute **real MCP tools** (official Python MCP SDK, stdio transport) against
a synthetic SQLite school database.

Read these before changing anything:
- `PROJECT_PLAN.md` — scope, MVP vs extensions, timeline, LLM choice
- `ARCHITECTURE.md` — components, MCP servers/tools, state, approval flow
- `TASKS.md` — the live progress checklist (update it as work completes)
- `LEARNING_NOTES.md` — concept explanations; add an entry for every new concept

## Environment
- Windows 11, PowerShell 5.1 (no `&&`; use `;` or `if ($?) {}`)
- Python 3.12 via `uv` (project venv at `.venv`). Never use the miniconda Python.
- Node.js LTS for the frontend (`frontend/`)
- RTX 3050 4 GB — do NOT add torch/transformers; embeddings use `fastembed` (ONNX, CPU)

## Common commands
```powershell
uv sync                                   # install backend deps
uv run python -m backend.db.seed --reset  # rebuild synthetic database
uv run uvicorn backend.app.main:app --reload --port 8000
uv run pytest -q                          # unit + integration tests
uv run python -m evals.run_eval           # routing/tool-call evaluation (uses LLM credits!)
cd frontend; npm install; npm run dev     # UI on http://localhost:5173
```

## Hard rules
1. **Real MCP only.** Anything presented as an MCP tool must be served by an MCP server
   process and called through `mcp.ClientSession`. Local LLM generation steps are
   labelled "LLM step", never "MCP tool".
2. **No fake results.** No hardcoded AI responses, no simulated success. Integrations are
   labelled REAL / LOCAL / SIMULATED / PENDING in the UI and docs.
3. **Deterministic numbers.** Marks, averages, percentages, validation and scheduling
   conflicts are computed in Python/Pandas/SQL — never by the LLM.
4. **Approval boundary.** The LLM can only *propose* external actions. Execution tools
   are not in any agent's tool list; they run only after an approval stored in the DB
   by the REST approval endpoint, and the MCP server re-checks status (idempotent).
5. **No arbitrary execution.** No shell, `eval`, or free-form SQL tools for the model.
6. **Untrusted content.** Uploaded files and retrieved text are data, wrapped in
   delimiters, never concatenated into system prompts.
7. **Secrets** only via `.env` (see `.env.example`). Never log API keys, phone numbers or
   emails unredacted.
8. **Cost control.** Do not run the eval suite or bulk LLM jobs against paid models
   without the user's approval. Prefer the free tier / Ollama during development.
9. Keep the code simple: type hints, Pydantic models, small modules, no speculative
   abstractions.

## Working style
- Vertical slices; run the app and tests after each phase; update `TASKS.md`.
- Explain new concepts in `LEARNING_NOTES.md` (what / why / where / how / alternatives /
  failure modes / interview questions).
- Ask the user before: adding credentials, paid API usage, installing system software,
  publishing anything, or major product decisions.
