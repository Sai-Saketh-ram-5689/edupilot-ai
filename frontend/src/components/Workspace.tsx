import { useEffect, useState, type ReactNode } from 'react'
import { ArrowUpRight, Download, RefreshCw } from 'lucide-react'
import type { SystemStatus } from '../types'

export type WorkspaceView = 'Assistant' | 'Examinations' | 'Student analytics' | 'Learning plans' | 'Generated documents' | 'Settings'

type Exam = { exam_id: string; title: string; status: string; total_marks: number; date: string | null }
type Worksheet = { id: string; student: string; exam: string | null; topics: string[]; artifact: string | null }
type Document = { artifact_id: string; title: string; kind: string; download_url: string }
type Analytics = {
  notice?: string | null
  statistics: { average_pct: number | null; present: number; absent: number } | null
  topics: { topic: string; chapter: string; average_pct: number }[]
  students: { student_id: string; name: string; class_id: string; percentage: number | null }[]
}

async function get<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal })
  if (!response.ok) throw new Error('Could not load this view. Check the backend and retry.')
  return response.json()
}

const descriptions = {
  Examinations: 'Browse assessments and start paper generation or grading.',
  'Student analytics': 'Use finalised marks to find students who need support.',
  'Learning plans': 'Reopen personalised worksheets from previous runs.',
  'Generated documents': 'Find and download papers, answer keys, worksheets and marks reports.',
  Settings: 'Check the model, integrations and connected MCP servers.',
}

const primary = 'inline-flex items-center gap-2 rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-900'
const secondary = 'inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:border-brand-500'

function Table({ columns, children }: { columns: string[]; children: ReactNode }) {
  return <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm">
    <table className="w-full text-left text-sm [&_td]:px-5 [&_td]:py-3.5 [&_th]:px-5 [&_th]:py-3.5">
      <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <tr>{columns.map((column) => <th key={column} scope="col">{column}</th>)}</tr>
      </thead>
      <tbody className="divide-y divide-slate-100 text-slate-800">{children}</tbody>
    </table>
  </div>
}

export function Workspace({ view, status, onCompose }: {
  view: Exclude<WorkspaceView, 'Assistant'>; status: SystemStatus | null; onCompose: (text: string) => void
}) {
  const [exams, setExams] = useState<Exam[]>([])
  const [worksheets, setWorksheets] = useState<Worksheet[]>([])
  const [documents, setDocuments] = useState<Document[]>([])
  const [examId, setExamId] = useState('')
  const [threshold, setThreshold] = useState('40')
  const [result, setResult] = useState<Analytics | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(view !== 'Settings')
  const [refresh, setRefresh] = useState(0)
  const [search, setSearch] = useState('')
  const [showInspector, setShowInspector] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    async function load() {
      if (view === 'Settings') return
      setLoading(true)
      setError('')
      try {
        if (view === 'Generated documents') setDocuments(await get<Document[]>('/api/artifacts', signal))
        else if (view === 'Learning plans') setWorksheets(await get<Worksheet[]>('/api/workspace/learning', signal))
        else {
          const list = await get<Exam[]>('/api/workspace/exams', signal)
          setExams(list)
          setExamId((id) => list.some((exam) => exam.exam_id === id) ? id :
            (list.find((exam) => exam.status === 'completed') ?? list[0])?.exam_id ?? '')
        }
      } catch (err) {
        if (!signal.aborted) setError(String(err))
      } finally {
        if (!signal.aborted) setLoading(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [view, refresh])

  useEffect(() => {
    if (view !== 'Student analytics' || !examId || threshold === '' || !Number.isFinite(Number(threshold)) ||
      Number(threshold) < 0 || Number(threshold) > 100) return
    const controller = new AbortController()
    get<Analytics>(`/api/workspace/analytics/${encodeURIComponent(examId)}?threshold=${Number(threshold)}`, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult(data) })
      .catch((err) => { if (!controller.signal.aborted) setError(String(err)) })
    return () => controller.abort()
  }, [examId, threshold, view, refresh])

  const visibleDocuments = documents.filter((doc) => `${doc.title} ${doc.kind}`.toLowerCase().includes(search.trim().toLowerCase()))

  return <section className="min-w-0 flex-1 overflow-auto bg-[#f4f7f7]">
    <div className="mx-auto max-w-6xl p-5 lg:p-9">
      <header className="mb-7 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-brand-100 bg-white px-6 py-6 shadow-sm">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight text-slate-900">{view}</h1>
          <p className="mt-1 text-sm text-slate-600">{descriptions[view]}</p>
        </div>
        {view === 'Examinations' ? <button className={primary} onClick={() => onCompose('Create a 30-mark Class 10 Physics paper on Electricity with an answer key.')}>Create paper <ArrowUpRight size={16} /></button>
          : view !== 'Settings' && <button className={secondary} onClick={() => { setResult(null); setRefresh((n) => n + 1) }}><RefreshCw size={15} /> Refresh</button>}
      </header>
      {error && <p role="alert" className="mb-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {loading && <p role="status" className="text-sm text-slate-600">Loading records…</p>}
      {!loading && !error && view === 'Examinations' && (exams.length ?
        <Table columns={['Examination', 'Marks', 'Status', 'Actions']}>{exams.map((exam) =>
          <tr key={exam.exam_id}><td><b>{exam.title}</b><div className="text-xs text-slate-500">{exam.exam_id}</div></td><td>{exam.total_marks}</td><td className="capitalize">{exam.status}</td>
            <td><button className={secondary} onClick={() => onCompose(`Show my options for grading submissions for exam ${exam.exam_id}.`)}>Grade in chat</button></td></tr>)}</Table>
        : <p>No examinations yet. Create a paper to get started.</p>)}
      {!loading && !error && view === 'Student analytics' && <>
        <div className="mb-5 flex flex-wrap gap-3">
          <label className="text-sm text-slate-700">Exam
            <select value={examId} onChange={(event) => { setResult(null); setError(''); setExamId(event.target.value) }} className={`ml-2 ${secondary}`}>
              {exams.map((exam) => <option key={exam.exam_id} value={exam.exam_id}>{exam.title} ({exam.exam_id})</option>)}
            </select>
          </label>
          <label className="text-sm text-slate-700">Below (%)
            <input type="number" min="0" max="100" value={threshold} onChange={(event) => { setResult(null); setError(''); setThreshold(event.target.value) }}
              className={`ml-2 w-24 ${secondary}`} />
          </label>
        </div>
        {result?.statistics ? <>
          <div className="mb-6 grid gap-3 sm:grid-cols-3">
            {[
              ['Class average', result.statistics.average_pct === null ? '—' : `${result.statistics.average_pct}%`],
              ['Students assessed', result.statistics.present],
              [`Below ${threshold}%`, result.students.length],
            ].map(([label, value]) => <div key={label} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="text-sm text-slate-600">{label}</div><div className="mt-1 text-3xl font-semibold tabular-nums">{value}</div>
            </div>)}
          </div>
          {result.topics.length > 0 && <section className="mb-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-3 font-semibold text-slate-900">Lowest-scoring topics</h2>
            <ul className="space-y-2">{result.topics.map((topic) => <li key={`${topic.chapter}/${topic.topic}`}
              className="flex justify-between gap-4 border-b border-slate-100 py-2 text-sm text-slate-700">
              <span>{topic.topic} <small className="text-slate-500">· {topic.chapter}</small></span><b>{topic.average_pct}%</b>
            </li>)}</ul>
          </section>}
          {result.students.length ? <><div className="mb-3 flex justify-end"><button className={primary}
            onClick={() => onCompose(`For exam ${examId}, find students below ${threshold}%, create personalised worksheets for them and suggest a remedial class time based on teacher and classroom availability.`)}>
            Plan student support <ArrowUpRight size={16} /></button></div>
            <Table columns={['Student', 'Class', 'Score']}>{result.students.map((student) =>
              <tr key={student.student_id}><td>{student.name}</td><td>{student.class_id}</td><td>{student.percentage}%</td></tr>)}</Table></> :
            <p>No students scored below {threshold}%.</p>}
        </> : <p role="status">{!exams.length ? 'No examinations available.' : result ? (result.notice ?? 'This exam has no finalised marks yet.') :
          threshold === '' || Number(threshold) < 0 || Number(threshold) > 100 ? 'Enter a threshold between 0 and 100.' : 'Loading analytics…'}</p>}
      </>}
      {!loading && !error && view === 'Learning plans' && (worksheets.length ?
        <Table columns={['Student', 'Exam', 'Focus topics', 'Worksheet']}>{worksheets.map((row) =>
          <tr key={row.id}><td>{row.student}</td><td>{row.exam ?? '—'}</td><td>{row.topics.join(', ')}</td>
            <td>{row.artifact ? <a className={secondary} href={`/api/artifacts/${encodeURIComponent(row.artifact)}/download`}><Download size={15} /> PDF</a> : '—'}</td></tr>)}</Table>
        : <p>No worksheets yet. Use <b>Plan student support</b> in Student analytics to create them.</p>)}
      {!loading && !error && view === 'Generated documents' && <>
        <input aria-label="Filter documents" placeholder="Search by title or type" value={search}
          onChange={(event) => setSearch(event.target.value)} className={`mb-4 w-full max-w-md ${secondary}`} />
        {visibleDocuments.length ? <Table columns={['Document', 'Type', 'Download']}>{visibleDocuments.map((doc) =>
          <tr key={doc.artifact_id}><td>{doc.title}</td><td className="capitalize">{doc.kind.replaceAll('_', ' ')}</td>
            <td><a className={secondary} href={doc.download_url}><Download size={15} /> Download</a></td></tr>)}</Table>
          : <p>{documents.length ? 'No documents match your search.' : 'Reports and PDFs will appear here when you generate them.'}</p>}
      </>}
      {view === 'Settings' && (status ? <div className="space-y-4">
        <Table columns={['Connection', 'Status']}>
          <tr><td>Model</td><td>{status.llm.model} · {status.llm.mode}</td></tr>
          {status.mcp.servers.map((server) => <tr key={server.name}><td>{server.title ?? server.name}</td><td>{server.status} · {server.tools.length} tools</td></tr>)}
        </Table>
        <button className={secondary} aria-expanded={showInspector} onClick={() => setShowInspector(!showInspector)}>Integration details</button>
        {showInspector && <Table columns={['Integration', 'Mode']}>{Object.entries(status.integrations).map(([key, value]) =>
          <tr key={key}><td className="capitalize">{key.replaceAll('_', ' ')}</td><td>{value}</td></tr>)}</Table>}
      </div> : <p>Backend status unavailable.</p>)}
    </div>
  </section>
}
