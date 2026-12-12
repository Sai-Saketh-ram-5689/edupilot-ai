import {
  BookOpen, CalendarClock, CheckCircle2, ClipboardCheck, Download, FileText, GraduationCap,
  Loader2, ShieldCheck, XCircle,
} from 'lucide-react'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { decideApproval, getApproval } from '../api'
import type { Approval, Card } from '../types'

export function Shell({ icon, title, subtitle, badge, children }: { icon: ReactNode; title: string; subtitle?: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <div className="mt-3 rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-2.5">
        <span className="text-brand-600">{icon}</span>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold text-slate-800">{title}</div>
          {subtitle && <div className="truncate text-xs text-slate-500">{subtitle}</div>}
        </div>
        {badge}
      </div>
      <div className="p-4">{children}</div>
    </div>
  )
}

export function SyntheticBadge() {
  return <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-800">Synthetic data</span>
}

function DownloadLink({ href, label }: { href: string; label: string }) {
  return (
    <a href={href} className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50" download>
      <Download size={12} /> {label}
    </a>
  )
}

// ----------------------------------------------------------------------------- approvals
/** Bumped after every chat run and every decision, so all approval cards re-read their status. */
export const ApprovalRefresh = createContext<{ tick: number; bump: () => void }>({ tick: 0, bump: () => {} })

const STATUS_TONE: Record<string, string> = {
  pending: 'bg-amber-50 text-amber-700', approved: 'bg-sky-50 text-sky-700', executed: 'bg-emerald-50 text-emerald-700',
  rejected: 'bg-slate-100 text-slate-600', cancelled: 'bg-slate-100 text-slate-600', superseded: 'bg-slate-100 text-slate-500',
  failed: 'bg-rose-50 text-rose-700',
}

function ApprovalItem({ initial }: { initial: Approval }) {
  const [a, setA] = useState<Approval>(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showDrafts, setShowDrafts] = useState(false)
  const { tick, bump } = useContext(ApprovalRefresh)

  // the card is a snapshot from the chat; the database is the source of truth
  useEffect(() => { getApproval(initial.approval_id).then((x) => x && setA((cur) => ({ ...x, execution: cur.execution }))) }, [initial.approval_id, tick])

  const decide = async (d: 'approve' | 'reject') => {
    setBusy(true); setError(null)
    try { setA(await decideApproval(a.approval_id, d)) } catch (e) { setError(String((e as Error).message)) } finally { setBusy(false); bump() }
  }
  const p = a.payload ?? {}
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium text-slate-800">{a.title}</div>
          <div className="mt-0.5 font-mono text-[11px] text-slate-400">{a.approval_id} - {a.action_type}</div>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${STATUS_TONE[a.status] ?? 'bg-slate-100'}`}>{a.status}</span>
      </div>

      {a.action_type === 'schedule_session' && (
        <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-slate-600">
          <div><span className="text-slate-400">When:</span> {p.when}</div>
          <div><span className="text-slate-400">Teacher:</span> {p.teacher}</div>
          <div><span className="text-slate-400">Room:</span> {p.room_name}</div>
          <div><span className="text-slate-400">Students:</span> {p.student_count}</div>
          {p.topics?.length > 0 && <div className="col-span-2"><span className="text-slate-400">Topics:</span> {p.topics.join(', ')}</div>}
        </div>
      )}
      {a.action_type === 'send_notifications' && (
        <div className="mt-2 text-xs text-slate-600">
          <div>{p.drafts?.length ?? 0} individual messages (English template, filled from database facts) for the class on {p.when}.
            {p.skipped?.length > 0 && <span className="text-amber-700"> {p.skipped.length} student(s) have no parent contact: {p.skipped.map((s: any) => s.name).join(', ')}.</span>}
          </div>
          <button onClick={() => setShowDrafts(!showDrafts)} className="mt-1 text-brand-700 hover:underline">{showDrafts ? 'Hide' : 'Preview'} drafts</button>
          {showDrafts && (
            <div className="mt-2 max-h-56 space-y-2 overflow-auto scroll-thin">
              {p.drafts?.map((d: any) => (
                <div key={d.student_id} className="rounded bg-slate-50 p-2">
                  <div className="text-[11px] text-slate-400">To {d.parent_name} via {d.channel} ({d.recipient_masked}) - draft in {d.draft_language}, parent prefers {d.parent_preferred_language}</div>
                  <div className="mt-0.5 text-slate-700">{d.body}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {a.action_type === 'finalise_marks' && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-600">
          <span>{p.students} students - class average {p.average_percentage}%{a.status === 'pending' ? ' - marks are provisional until approved.' : '.'}</span>
          {p.synthetic && <SyntheticBadge />}
          {p.replaces_final_for > 0 && <span className="text-amber-700">Replaces existing final marks for {p.replaces_final_for} student(s).</span>}
        </div>
      )}

      {a.status === 'superseded' && <div className="mt-2 text-xs text-slate-500">Replaced by a newer proposal - nothing was done.</div>}
      {a.status === 'pending' && (
        <div className="mt-3 flex gap-2">
          <button disabled={busy} onClick={() => decide('approve')} className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50">
            {busy ? <Loader2 size={12} className="animate-spin" /> : <CheckCircle2 size={12} />} Approve
          </button>
          <button disabled={busy} onClick={() => decide('reject')} className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
            <XCircle size={12} /> Reject
          </button>
        </div>
      )}
      {error && <div className="mt-2 rounded bg-rose-50 px-2 py-1 text-xs text-rose-700">{error}</div>}
      {a.execution && (
        <div className="mt-2 rounded bg-slate-50 px-2 py-1.5 text-[11px] text-slate-600">
          Executed by MCP tool <span className="font-mono">{a.execution.server}.{a.execution.tool}</span> in {a.execution.duration_ms} ms
        </div>
      )}
      {a.status === 'executed' && a.result && (
        <div className="mt-2 text-xs text-emerald-700">
          {a.result.calendar_event_id && <>Added to the LOCAL school calendar ({a.result.calendar_event_id}).</>}
          {a.result.queued_local !== undefined && <>{a.result.queued_local} messages stored in the local outbox - SIMULATED delivery, nothing was sent.</>}
          {a.result.finalised_students !== undefined && <>{a.result.finalised_students} students' marks are now final.</>}
          {a.result.report?.download_url && <span className="ml-2"><DownloadLink href={a.result.report.download_url} label="Final marks (XLSX)" /></span>}
        </div>
      )}
      {a.status === 'failed' && a.result && <div className="mt-2 text-xs text-rose-700">Not executed: {String(a.result.error ?? '')} {a.result.conflicts?.join('; ')}</div>}
    </div>
  )
}

function ApprovalsCard({ card }: { card: Card }) {
  const list: Approval[] = card.data.approvals ?? card.data.cancelled ?? []
  const cancelled = !card.data.approvals && card.data.cancelled
  return (
    <Shell icon={<ShieldCheck size={16} />} title={cancelled ? 'Cancelled proposals' : 'Needs your approval'}
      subtitle={cancelled ? 'Nothing was sent or scheduled' : 'Nothing happens until you approve. Calendar and messages are LOCAL / SIMULATED.'}>
      {card.data.duplicate && <div className="mb-2 text-xs text-slate-500">An identical proposal already existed - no duplicate was created.</div>}
      <div className="space-y-2">{list.map((a) => <ApprovalItem key={a.approval_id} initial={a} />)}</div>
    </Shell>
  )
}

// ----------------------------------------------------------------------------- learning
function WorksheetsCard({ card }: { card: Card }) {
  const d = card.data
  const rows: any[] = d.worksheets ?? []
  return (
    <Shell icon={<GraduationCap size={16} />} title={`${rows.length} personalised worksheets`} subtitle={`Batch ${d.batch_id}${d.exam_id ? ` - based on ${d.exam_id}` : ''}${d.reused ? ' - reused: same exam, students and final marks' : ''}`}
      badge={d.bundle?.download_url && <DownloadLink href={d.bundle.download_url} label="All (PDF)" />}>
      <div className="max-h-72 overflow-auto scroll-thin">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-white text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th className="py-1.5 pr-3">Student</th><th className="pr-3">Focus topics</th><th className="pr-3 text-right">Qs</th><th /></tr>
          </thead>
          <tbody>
            {rows.map((w) => (
              <tr key={w.worksheet_id} className="border-t border-slate-100 align-top">
                <td className="py-1.5 pr-3"><div>{w.name}</div><div className="text-xs text-slate-400">{w.class_id}{w.exam_percentage !== undefined && ` - ${w.exam_percentage}%`}</div></td>
                <td className="pr-3 text-xs text-slate-600">{w.weak_topics}</td>
                <td className="pr-3 text-right text-xs tabular-nums text-slate-500">{w.practice_questions ?? ''}</td>
                <td className="py-1.5 text-right">{w.download_url && <DownloadLink href={w.download_url} label="PDF" />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {d.skipped?.length > 0 && <div className="mt-2 text-xs text-amber-700">Skipped (no question-level marks): {d.skipped.map((s: any) => s.name).join(', ')}</div>}
    </Shell>
  )
}

// ----------------------------------------------------------------------------- assessment
function ExamCard({ card }: { card: Card }) {
  const d = card.data
  const [open, setOpen] = useState(false)
  const qs: any[] = d.questions ?? []
  const ready = d.status === 'ready'
  const latest = (kind: string) => (d.downloads ?? []).find((a: any) => a.kind === kind)
  return (
    <Shell icon={<FileText size={16} />} title={d.title} subtitle={`${d.exam_id} - v${d.version}${d.parent_exam_id ? ` (from ${d.parent_exam_id})` : ''} - ${d.duration_minutes} min`}
      badge={<span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${ready ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>{d.status}</span>}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Mini label="Total marks" value={d.total_marks} />
        <Mini label="Questions" value={qs.length} />
        <Mini label="MCQ / short / long" value={d.counts ? `${d.counts.mcq} / ${d.counts.short} / ${d.counts.long}` : '-'} />
        <Mini label="Easy / med / hard (marks)" value={d.difficulty_marks ? `${d.difficulty_marks.easy} / ${d.difficulty_marks.medium} / ${d.difficulty_marks.hard}` : '-'} />
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {latest('question_paper') && <DownloadLink href={latest('question_paper').download_url} label="Question paper (PDF)" />}
        {latest('answer_key') && <DownloadLink href={latest('answer_key').download_url} label="Answer key (PDF)" />}
        <button onClick={() => setOpen(!open)} className="text-xs text-brand-700 hover:underline">{open ? 'Hide' : 'Show'} questions</button>
      </div>
      {open && (
        <ol className="mt-3 max-h-80 space-y-2 overflow-auto text-sm scroll-thin">
          {qs.map((q) => (
            <li key={q.number} className="rounded bg-slate-50 p-2">
              <div className="text-[11px] text-slate-400">Q{q.number} - Section {q.section} - {q.qtype} - {q.marks} marks - {q.difficulty} - {q.topic}{q.sources ? ` - source ${q.sources}` : ''}</div>
              <div className="text-slate-700">{q.text}</div>
              {q.options && <div className="mt-1 grid grid-cols-2 gap-x-3 text-xs text-slate-600">{q.options.map((o: string, i: number) => <div key={i}>({'ABCD'[i]}) {o}</div>)}</div>}
            </li>
          ))}
        </ol>
      )}
    </Shell>
  )
}

function Mini({ label, value }: { label: string; value: any }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2">
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className="text-sm font-semibold tabular-nums text-slate-800">{value ?? '-'}</div>
    </div>
  )
}

// ----------------------------------------------------------------------------- evaluation
function EvaluationCard({ card }: { card: Card }) {
  const d = card.data
  const rows: any[] = d.students ?? []
  return (
    <Shell icon={<ClipboardCheck size={16} />} title={`Evaluation - ${d.exam_title ?? d.exam_id}`} subtitle={`Batch ${d.batch_id} - status ${d.status} - average ${d.average_percentage}%`}
      badge={<div className="flex items-center gap-2">{d.synthetic && <SyntheticBadge />}{d.report?.download_url && <DownloadLink href={d.report.download_url} label="Marks (XLSX)" />}</div>}>
      <div className="mb-2 rounded bg-sky-50 px-2.5 py-1.5 text-xs text-sky-800">
        MCQs are graded deterministically from the answer key. Descriptive answers are AI-graded against the rubric and stay <b>provisional</b> until you approve them.
      </div>
      {d.needs_review?.length > 0 && <div className="mb-2 rounded bg-amber-50 px-2.5 py-1.5 text-xs text-amber-800">{d.needs_review.length} answers need manual review (not graded - no marks were invented).</div>}
      {d.load_issues?.length > 0 && <div className="mb-2 text-xs text-slate-500">File checks: {d.load_issues.map((i: any) => i.detail).join('; ')}</div>}
      <div className="max-h-64 overflow-auto scroll-thin">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-white text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th className="py-1.5 pr-3">Student</th><th className="pr-3">Section</th><th className="pr-3 text-right">Marks</th><th className="pr-3 text-right">%</th><th>Status</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.student_id} className="border-t border-slate-100">
                <td className="py-1.5 pr-3">{r.name}</td><td className="pr-3">{r.class_id}</td>
                <td className="pr-3 text-right tabular-nums">{r.marks}</td><td className="pr-3 text-right tabular-nums">{r.percentage}</td>
                <td className={`text-xs ${r.status === 'needs review' ? 'text-amber-700' : r.status === 'final' ? 'text-emerald-700' : 'text-slate-500'}`}>{r.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Shell>
  )
}

// ----------------------------------------------------------------------------- documents & scheduling
function PassagesCard({ card }: { card: Card }) {
  const ps: any[] = card.data.passages ?? []
  return (
    <Shell icon={<BookOpen size={16} />} title={`${ps.length} textbook passages`} subtitle="Semantic search over uploaded PDFs (local embeddings)">
      <div className="max-h-72 space-y-2 overflow-auto scroll-thin">
        {ps.map((p) => (
          <div key={p.chunk_id} className="rounded bg-slate-50 p-2 text-xs">
            <div className="text-slate-400">{p.filename} - page {p.page} - {p.section ?? p.chapter} - score {p.score}</div>
            <div className="mt-0.5 text-slate-700">{p.text.slice(0, 420)}{p.text.length > 420 ? '...' : ''}</div>
          </div>
        ))}
      </div>
    </Shell>
  )
}

function DocumentCard({ card }: { card: Card }) {
  const d = card.data
  return (
    <Shell icon={<BookOpen size={16} />} title={d.filename} subtitle={`${d.document_id} - ${d.pages} pages - ${d.chunks} chunks${d.already_indexed ? ' (already indexed)' : ''}`}>
      <ul className="space-y-1 text-xs text-slate-600">
        {(d.chapters ?? []).map((c: any) => (
          <li key={c.chapter}><span className="font-medium text-slate-700">{c.chapter}</span>{c.sections?.length > 0 && <> - {c.sections.map((s: any) => `${s.section} (p.${s.page})`).join(', ')}</>}</li>
        ))}
      </ul>
    </Shell>
  )
}

function SlotsCard({ card }: { card: Card }) {
  const d = card.data
  return (
    <Shell icon={<CalendarClock size={16} />} title={`Free slots for ${d.teacher}`} subtitle={`${d.group_size} students - ${d.free_slot_count} free after-school slots`}>
      {d.already_booked && (
        <div className="mb-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          Warning: {d.already_booked.students.length} of these {d.group_size} students already have a booked remedial class
          {' '}({d.already_booked.classes.map((c: any) => `${c.when}, ${c.event_id}`).join('; ')}).
        </div>
      )}
      <div className="space-y-1 text-xs">
        {(d.free_slots ?? []).map((s: any) => <div key={s.date + s.start} className="text-emerald-700">{s.day} {s.date} {s.start}-{s.end} in {s.classroom_id}</div>)}
        {(d.unavailable ?? []).slice(0, 6).map((s: any) => <div key={s.date + s.start} className="text-slate-500">{s.day} {s.date} {s.start}: {s.reasons}</div>)}
      </div>
    </Shell>
  )
}

function DownloadsCard({ card }: { card: Card }) {
  const arts: any[] = card.data.artifacts ?? []
  return (
    <Shell icon={<Download size={16} />} title="Downloads">
      <div className="flex flex-wrap gap-2">{arts.map((a) => <DownloadLink key={a.artifact_id} href={a.download_url} label={a.filename} />)}</div>
    </Shell>
  )
}

export const WORKFLOW_CARDS: Record<string, (p: { card: Card }) => ReactNode> = {
  approvals: ApprovalsCard,
  worksheets: WorksheetsCard,
  exam: ExamCard,
  evaluation: EvaluationCard,
  passages: PassagesCard,
  document: DocumentCard,
  slots: SlotsCard,
  downloads: DownloadsCard,
}
