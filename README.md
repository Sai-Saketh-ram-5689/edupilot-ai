# EduPilot AI

A chat assistant for school academic operations. A teacher types a request in plain English. A supervisor
agent plans the work and hands each step to a specialist agent. Each specialist does the work through
**real MCP tools**: 6 MCP servers and 40 tools, built with the official Python MCP SDK over stdio. The data
is a synthetic Class 10 school.

Built as an assignment for ONESAZ. All student data is synthetic.

## The five workflows

| # | Workflow | Example request |
|---|---|---|
| W1 | Question papers | "Create a 30-mark Class 10 Physics paper on Electricity with an answer key." |
| W2 | Answer evaluation | "Generate synthetic answer sheets for 10-A for this paper and evaluate them." |
| W3 | Analytics | "Show the class statistics for this paper." |
| W4 | Personalised learning | "Create personalised worksheets for them." |
| W5 | Scheduling & parent messages | "Suggest a remedial class time based on teacher and classroom availability." |

All five also chain together in one request, for example: *"Find students who scored below 40%, create
personalised worksheets for them, and suggest a remedial class time based on teacher and classroom
availability."*

## The sidebar

The **Assistant** is the chat. Five views sit next to it. They read the database through plain REST
endpoints (`/api/workspace/...`, read-only; they are not MCP tools). Their buttons only fill in a chat
request, so every action still runs through the agents, the MCP tools and the approval cards.

| View | What it shows | Button |
|---|---|---|
| Examinations | Every exam with its marks and status | **Create paper**, **Grade in chat** (per exam) |
| Student analytics | Class average, students below a threshold and weakest topics, from **final** marks only. An exam with provisional marks says "This exam has no finalised marks yet" | **Plan student support** (worksheets + remedial class for those students) |
| Learning plans | Personalised worksheets, with PDF downloads | |
| Generated documents | Papers, answer keys, worksheets, worksheet bundles and marks reports (newest 50) | |
| Settings | The model and the live status of the 6 MCP servers; REAL / LOCAL / SIMULATED integrations | |

## What is real, local and simulated

| Part | Status |
|---|---|
| MCP servers and tool calls | **REAL**: separate processes, JSON-RPC over stdio, every call shown in the inspector |
| AI model | **REAL**: Google Gemini free tier (`gemini-3.1-flash-lite`, with fallback) |
| School database, PDFs, XLSX reports, textbook search | **LOCAL**: SQLite, ReportLab, fastembed + FAISS on this machine |
| Calendar bookings | **LOCAL**: written to the app's own calendar table |
| Parent messages | **SIMULATED**: stored in a local outbox; nothing is sent to any phone or email |
| Students, marks, answer sheets | **SYNTHETIC**: generated demo data, labelled as such in the UI |

## Safety rules built into the code
- **Approval required.** The AI can only *propose* bookings, messages or final marks. They run only after a
  teacher clicks **Approve**. The tool that executes them is not visible to any agent, and a second click
  does nothing.
- **Code computes the numbers.** Marks, averages, percentages and timetable conflicts are calculated in
  Python, never by the model.
- **AI marks are provisional.** AI-graded answers stay provisional until a teacher approves them;
  analytics only counts final marks.
- **Uploads are treated as data.** Uploaded files and student answers are never followed as instructions.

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

## Tests
```powershell
uv run pytest -q      # 72 tests; offline, uses a scripted model and a temporary database
```
MCP check (no AI, read-only): `uv run python scripts/mcp_smoke.py` connects to all 6 MCP servers, lists the
40 tools and calls tools on every server at the same time.

Browser check: with the backend and UI running, `uv run python scripts/browser_check.py scripts/demo_plan.json out`
plays the demo in Microsoft Edge (Playwright), saving screenshots and downloads to `out/`. It calls the
free-tier model and changes the demo data, so reset the data afterwards.

## Where to read more
- `ARCHITECTURE.md`: components, MCP servers and tools, approval flow
- `LEARNING_NOTES.md`: the concepts behind each design decision
- `DEMO_SCRIPT.md`: the 5–8 minute founder demo
- `TASKS.md`: progress checklist
