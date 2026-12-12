import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { AlertTriangle, BarChart3, ListChecks, Table2, TrendingDown, Users } from 'lucide-react'
import type { ReactNode } from 'react'
import type { Card } from '../types'
import { WORKFLOW_CARDS } from './WorkflowCards'

const PALETTE = ['#14808a', '#e08a2c', '#5b6ee1', '#c2417a', '#4c9a4c']

function Shell({ icon, title, subtitle, children }: { icon: ReactNode; title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="mt-3 rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-2.5">
        <span className="text-brand-600">{icon}</span>
        <div className="min-w-0">
          <div className="text-sm font-semibold text-slate-800">{title}</div>
          {subtitle && <div className="truncate text-xs text-slate-500">{subtitle}</div>}
        </div>
      </div>
      <div className="p-4">{children}</div>
    </div>
  )
}

function pctTone(p: number | null) {
  if (p === null || p === undefined) return 'text-slate-400'
  if (p < 33) return 'text-rose-600'
  if (p < 40) return 'text-amber-600'
  return 'text-slate-700'
}

function StudentTable({ card }: { card: Card }) {
  const d = card.data
  const rows: any[] = d.students ?? []
  return (
    <Shell icon={<Users size={16} />} title={`${d.count ?? rows.length} students`} subtitle={d.exam_title}>
      <div className="max-h-72 overflow-auto scroll-thin">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-white text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th className="py-1.5 pr-3">ID</th><th className="pr-3">Name</th><th className="pr-3">Section</th><th className="pr-3 text-right">Marks</th><th className="text-right">%</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.student_id} className="border-t border-slate-100">
                <td className="py-1.5 pr-3 font-mono text-xs text-slate-500">{r.student_id}</td>
                <td className="pr-3">{r.name}</td>
                <td className="pr-3">{r.class_id}</td>
                <td className="pr-3 text-right tabular-nums">{r.absent ? 'Absent' : r.marks}</td>
                <td className={`text-right font-medium tabular-nums ${pctTone(r.percentage)}`}>{r.percentage ?? '-'}</td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={5} className="py-4 text-center text-slate-400">No students match these criteria.</td></tr>}
          </tbody>
        </table>
      </div>
      {(d.excluded_absent?.length > 0 || d.at_threshold_not_included?.length > 0) && (
        <div className="mt-3 flex flex-wrap gap-2 text-xs">
          {d.excluded_absent?.length > 0 && (
            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-slate-600">
              {d.excluded_absent.length} absent excluded: {d.excluded_absent.map((s: any) => s.name).join(', ')}
            </span>
          )}
          {d.at_threshold_not_included?.length > 0 && (
            <span className="rounded-full bg-amber-50 px-2.5 py-1 text-amber-700">
              Exactly at threshold (not included): {d.at_threshold_not_included.map((s: any) => s.name).join(', ')}
            </span>
          )}
        </div>
      )}
    </Shell>
  )
}

function Stat({ label, value, suffix = '' }: { label: string; value: any; suffix?: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="text-lg font-semibold tabular-nums text-slate-800">{value ?? '-'}{value !== null && value !== undefined ? suffix : ''}</div>
    </div>
  )
}

function StatsCard({ card }: { card: Card }) {
  const d = card.data
  const o = d.overall ?? {}
  const belowKey = Object.keys(o).find((k) => k.startsWith('below_'))
  const byClass = d.by_class ? Object.entries(d.by_class).map(([cls, s]: any) => ({ class: cls, average: s.average_pct, pass: s.pass_pct })) : null
  return (
    <Shell icon={<BarChart3 size={16} />} title="Class statistics" subtitle={d.exam_title}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Average" value={o.average_pct} suffix="%" />
        <Stat label="Pass rate" value={o.pass_pct} suffix="%" />
        <Stat label={`Below ${d.threshold_pct}%`} value={belowKey ? o[belowKey] : null} />
        <Stat label="Absent" value={o.absent} />
      </div>
      {byClass && (
        <div className="mt-4 h-52">
          <ResponsiveContainer>
            <BarChart data={byClass}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="class" fontSize={12} />
              <YAxis fontSize={12} domain={[0, 100]} />
              <Tooltip />
              <Legend />
              <Bar dataKey="average" name="Average %" fill={PALETTE[0]} radius={[4, 4, 0, 0]} />
              <Bar dataKey="pass" name="Pass %" fill={PALETTE[1]} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </Shell>
  )
}

function TopicCard({ card }: { card: Card }) {
  const d = card.data
  const key = d.level === 'chapter' ? 'chapter' : 'topic'
  const data = (d.items ?? []).map((i: any) => ({ name: i[key], average: i.average_pct }))
  return (
    <Shell icon={<ListChecks size={16} />} title={`Performance by ${key}`} subtitle={`Weakest: ${d.weakest?.[key]} (${d.weakest?.average_pct}%)`}>
      <div style={{ height: Math.max(160, data.length * 26) }}>
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ left: 20 }}>
            <CartesianGrid strokeDasharray="3 3" horizontal={false} />
            <XAxis type="number" domain={[0, 100]} fontSize={11} />
            <YAxis type="category" dataKey="name" width={190} fontSize={11} />
            <Tooltip />
            <Bar dataKey="average" name="Average %" fill={PALETTE[0]} radius={[0, 4, 4, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </Shell>
  )
}

function ComparisonCard({ card }: { card: Card }) {
  const d = card.data
  return (
    <Shell icon={<TrendingDown size={16} />} title="Exam comparison" subtitle={`${d.exam?.title} vs ${d.baseline?.title}`}>
      <div className="grid grid-cols-3 gap-2">
        <Stat label="Current avg" value={d.exam?.average_pct} suffix="%" />
        <Stat label="Previous avg" value={d.baseline?.average_pct} suffix="%" />
        <Stat label="Change" value={d.average_change_pct > 0 ? `+${d.average_change_pct}` : d.average_change_pct} suffix=" pts" />
      </div>
      {d.by_class?.length > 0 && (
        <div className="mt-4 h-48">
          <ResponsiveContainer>
            <BarChart data={d.by_class}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="class_id" fontSize={12} />
              <YAxis fontSize={12} domain={[0, 100]} />
              <Tooltip />
              <Legend />
              <Bar dataKey="baseline_avg" name="Previous" fill={PALETTE[2]} radius={[4, 4, 0, 0]} />
              <Bar dataKey="current_avg" name="Current" fill={PALETTE[0]} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
      {d.students && (
        <div className="mt-3 max-h-56 overflow-auto scroll-thin">
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="py-1">Name</th><th>Section</th><th className="text-right">Before</th><th className="text-right">After</th><th className="text-right">Change</th></tr></thead>
            <tbody>
              {d.students.map((s: any) => (
                <tr key={s.student_id} className="border-t border-slate-100">
                  <td className="py-1">{s.name}</td><td>{s.class_id}</td>
                  <td className="text-right tabular-nums">{s.baseline_pct}%</td>
                  <td className="text-right tabular-nums">{s.current_pct}%</td>
                  <td className={`text-right font-medium tabular-nums ${s.change < 0 ? 'text-rose-600' : 'text-emerald-600'}`}>{s.change > 0 ? '+' : ''}{s.change}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Shell>
  )
}

function ChartCard({ card }: { card: Card }) {
  const c = card.data.chart
  if (!c) return null
  const horizontal = c.chart_type === 'bar_horizontal'
  return (
    <Shell icon={<BarChart3 size={16} />} title={c.title}>
      <div style={{ height: horizontal ? Math.max(180, c.data.length * 26) : 240 }}>
        <ResponsiveContainer>
          {c.chart_type === 'line' ? (
            <LineChart data={c.data}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey={c.x_key} fontSize={12} />
              <YAxis fontSize={12} domain={[0, 100]} />
              <Tooltip /><Legend />
              {c.series.map((s: any, i: number) => <Line key={s.key} dataKey={s.key} name={s.label} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} />)}
            </LineChart>
          ) : (
            <BarChart data={c.data} layout={horizontal ? 'vertical' : 'horizontal'} margin={horizontal ? { left: 20 } : undefined}>
              <CartesianGrid strokeDasharray="3 3" />
              {horizontal ? <><XAxis type="number" fontSize={11} /><YAxis type="category" dataKey={c.x_key} width={190} fontSize={11} /></>
                : <><XAxis dataKey={c.x_key} fontSize={12} /><YAxis fontSize={12} /></>}
              <Tooltip /><Legend />
              {c.series.map((s: any, i: number) => <Bar key={s.key} dataKey={s.key} name={s.label} fill={PALETTE[i % PALETTE.length]} />)}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </Shell>
  )
}

function NoticeCard({ card }: { card: Card }) {
  const d = card.data
  const items: any[] = d.existing_classes ?? []
  return (
    <div className="mt-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
      <div className="flex items-center gap-2 font-semibold"><AlertTriangle size={16} /> Warning</div>
      <p className="mt-1">{d.message ?? card.summary}</p>
      {items.length > 0 && (
        <ul className="mt-2 list-disc pl-5">
          {items.map((c) => <li key={c.event_id}>{c.title} - {c.when} ({c.event_id}): {c.students_already_booked} of these students</li>)}
        </ul>
      )}
    </div>
  )
}

function GenericTable({ card }: { card: Card }) {
  const rows: any[] = Object.values(card.data ?? {}).find((v) => Array.isArray(v)) as any[] ?? []
  if (!rows.length || typeof rows[0] !== 'object') return null
  const cols = Object.keys(rows[0]).filter((k) => typeof rows[0][k] !== 'object').slice(0, 7)
  return (
    <Shell icon={<Table2 size={16} />} title={card.summary}>
      <div className="max-h-64 overflow-auto scroll-thin">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-slate-500"><tr>{cols.map((c) => <th key={c} className="py-1 pr-3">{c.replace(/_/g, ' ')}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-slate-100">{cols.map((c) => <td key={c} className="py-1 pr-3">{String(r[c] ?? '-')}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </Shell>
  )
}

export function ResultCard({ card }: { card: Card }) {
  const Workflow = WORKFLOW_CARDS[card.display]
  if (Workflow) return <Workflow card={card} />
  switch (card.display) {
    case 'student_table': return <StudentTable card={card} />
    case 'stats': return <StatsCard card={card} />
    case 'topic_chart': return <TopicCard card={card} />
    case 'comparison': return <ComparisonCard card={card} />
    case 'chart': return <ChartCard card={card} />
    case 'notice': return <NoticeCard card={card} />
    default: return <GenericTable card={card} />
  }
}
