import type { WorkspaceView } from './Workspace'
import { BarChart3, FileText, GraduationCap, MessageSquare, NotebookPen, Plus, Settings, ClipboardList } from 'lucide-react'
import type { Conversation, SystemStatus } from '../types'

const NAV = [
  { icon: ClipboardList, label: 'Examinations' },
  { icon: BarChart3, label: 'Student analytics' },
  { icon: NotebookPen, label: 'Learning plans' },
  { icon: FileText, label: 'Generated documents' },
  { icon: Settings, label: 'Settings' },
] as const

export function Sidebar({ conversations, activeId, onSelect, onNew, status, view, onNavigate }: {
  conversations: Conversation[]; activeId: string | null; onSelect: (id: string) => void; onNew: () => void; status: SystemStatus | null
  view: WorkspaceView; onNavigate: (view: WorkspaceView) => void
}) {
  const connected = status?.mcp.servers.filter((s) => s.status === 'connected') ?? []
  const toolCount = connected.reduce((n, s) => n + s.tools.length, 0)
  const offline = status?.llm.provider === 'ollama'
  const navClass = (label: WorkspaceView) => `flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm ${view === label ? 'bg-white/15 text-white' : 'text-slate-300 hover:bg-white/10'}`
  return (
    <aside className="flex h-full w-64 shrink-0 flex-col bg-brand-900 text-slate-200">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <div className="grid h-9 w-9 place-items-center rounded-lg bg-brand-500 text-white"><GraduationCap size={20} /></div>
        <div>
          <div className="text-base font-semibold text-white">EduPilot AI</div>
          <div className="text-[11px] text-slate-400">Academic operations assistant</div>
        </div>
      </div>
      <div className="px-3">
        <button onClick={onNew} className="flex w-full items-center justify-center gap-2 rounded-lg bg-white/10 px-3 py-2 text-sm font-medium text-white hover:bg-white/15">
          <Plus size={16} /> New conversation
        </button>
      </div>
      <div className="mt-5 px-5 text-[11px] font-medium uppercase tracking-wider text-slate-400">Recent</div>
      <div className="mt-1 flex-1 overflow-y-auto px-2 scroll-thin">
        {conversations.map((c) => (
          <button key={c.id} onClick={() => onSelect(c.id)}
            className={`flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm ${c.id === activeId ? 'bg-white/15 text-white' : 'text-slate-300 hover:bg-white/5'}`}>
            <MessageSquare size={14} className="shrink-0 opacity-70" /><span className="truncate">{c.title}</span>
          </button>
        ))}
        {conversations.length === 0 && <div className="px-3 py-2 text-xs text-slate-500">No conversations yet.</div>}
      </div>
      <nav className="border-t border-white/10 px-3 py-3">
        <button onClick={() => onNavigate('Assistant')} aria-current={view === 'Assistant' ? 'page' : undefined}
          className={navClass('Assistant')}><MessageSquare size={16} /> Assistant</button>
        {NAV.map(({ icon: Icon, label }) => (
          <button key={label} onClick={() => onNavigate(label)} aria-current={view === label ? 'page' : undefined}
            className={navClass(label)}><Icon size={16} /> {label}</button>
        ))}
      </nav>
      <div className="border-t border-white/10 px-5 py-3 text-[11px] leading-relaxed text-slate-400">
        <div className="flex items-center gap-1.5">
          <span className={`h-1.5 w-1.5 rounded-full ${status ? 'bg-emerald-400' : 'bg-rose-400'}`} />
          {status ? `${connected.length} MCP servers - ${toolCount} tools` : 'Backend offline'}
        </div>
        {status && <div className={offline ? 'text-amber-300' : ''}>LLM: {status.llm.model} ({offline ? 'OFFLINE mode' : 'online'})</div>}
        <div>Data: synthetic demo school</div>
      </div>
    </aside>
  )
}
