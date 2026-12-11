import { Bot, Brain, CheckCircle2, ChevronDown, ChevronRight, Database, GitBranch, Layers, PanelRightClose, Server, SkipForward, Wrench, XCircle } from 'lucide-react'
import { useState } from 'react'
import type { ExecEvent } from '../types'

/** Renders ONLY real execution events received from the backend stream. */
export function ExecutionPanel({ events, running, onCollapse }: { events: ExecEvent[]; running: boolean; onCollapse: () => void }) {
  const finished = [...events].reverse().find((e) => e.type === 'run_finished')
  const activeAgent = [...events].reverse().find((e) => e.type === 'agent_started')
  const toolEvents = events.filter((e) => e.type === 'tool_finished')
  const usage = finished?.usage
  // Pair each tool_finished with its tool_started: the 'calling' row disappears once the call is done,
  // and the sanitised arguments move onto the finished row.
  const pending: Record<string, ExecEvent[]> = {}
  const done = new Set<number>()
  const argsFor: Record<number, unknown> = {}
  for (const e of events) {
    const key = `${e.server}.${e.tool}`
    if (e.type === 'tool_started') (pending[key] ??= []).push(e)
    if (e.type === 'tool_finished') {
      const start = pending[key]?.shift()
      if (start) { done.add(start.seq); argsFor[e.seq] = start.arguments }
    }
  }
  const visible = events.filter((e) => !(e.type === 'tool_started' && done.has(e.seq)))

  return (
    <aside className="flex h-full w-[380px] shrink-0 flex-col border-l border-slate-200 bg-white">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div>
          <div className="text-sm font-semibold text-slate-800">Execution inspector</div>
          <div className="text-xs text-slate-500">Live agent, MCP and LLM activity</div>
        </div>
        <button onClick={onCollapse} className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100" title="Collapse panel">
          <PanelRightClose size={16} />
        </button>
      </div>

      <div className="grid grid-cols-3 gap-2 border-b border-slate-100 px-4 py-3 text-center">
        <Metric label="Active agent" value={running ? activeAgent?.title ?? activeAgent?.agent ?? '...' : finished ? 'Done' : '-'} />
        <Metric label="MCP calls" value={String(toolEvents.length)} />
        <Metric label="Tokens" value={usage ? `${(usage.input_tokens + usage.output_tokens).toLocaleString()}` : '-'} />
      </div>

      <div className="flex-1 space-y-1.5 overflow-y-auto px-3 py-3 scroll-thin">
        {events.length === 0 && <div className="px-2 py-8 text-center text-sm text-slate-400">Send a message to see agents plan, select MCP tools and execute them.</div>}
        {visible.map((e) => <EventRow key={`${e.run_id}-${e.seq}`} e={e} args={argsFor[e.seq]} />)}
        {running && <div className="flex items-center gap-2 px-2 py-2 text-xs text-slate-500"><span className="h-2 w-2 animate-pulse rounded-full bg-brand-500" />Working...</div>}
      </div>

      {usage && (
        <div className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
          {usage.model} - {usage.llm_calls} LLM calls - {usage.input_tokens.toLocaleString()} in / {usage.output_tokens.toLocaleString()} out
          {' '}- est. ${usage.estimated_cost_usd_if_paid.toFixed(4)} if billed - {(finished!.t_ms / 1000).toFixed(1)}s
        </div>
      )}
    </aside>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-2 py-1.5">
      <div className="text-[10px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="truncate text-sm font-semibold text-slate-800">{value}</div>
    </div>
  )
}

function EventRow({ e, args }: { e: ExecEvent; args?: unknown }) {
  const [open, setOpen] = useState(false)
  switch (e.type) {
    case 'agent_started':
      return (
        <Row icon={<Bot size={14} />} tone="brand" title={`${e.title ?? e.agent} started`}>
          {e.instruction && <div className="text-slate-600">{e.instruction}</div>}
          {Array.isArray(e.servers) && e.servers.length > 0 && (
            <div className="mt-1 text-slate-500">MCP servers: {(e.servers as string[]).join(', ')} - {(e.tools_available as string[])?.length ?? 0} tools discovered</div>
          )}
        </Row>
      )
    case 'plan_created':
      return (
        <Row icon={<GitBranch size={14} />} tone="violet" title={`Plan: ${e.intent}`}>
          {e.steps?.map((s, i) => <div key={i} className="text-slate-600"><span className="font-medium">{i + 1}. {s.agent}</span> - {s.instruction}</div>)}
        </Row>
      )
    case 'llm_call':
      return (
        <Row icon={<Brain size={14} />} tone={e.status === 'error' ? 'rose' : 'slate'}
          title={String(e.purpose ?? '').startsWith('LLM step') ? `${e.purpose} (${e.agent})` : `LLM call - ${e.agent} (${e.purpose})`}
          right={e.duration_ms !== undefined ? `${e.duration_ms} ms` : undefined}>
          {e.status === 'error' && <div className="text-rose-700">Output rejected or unavailable: {String(e.error ?? 'invalid structured output')} - nothing was invented.</div>}
          <div className="text-slate-500">
            {e.input_tokens} in / {e.output_tokens} out tokens
            {e.tool_calls_requested && e.tool_calls_requested.length > 0 && <> - selected tool: <span className="font-mono">{e.tool_calls_requested.join(', ')}</span></>}
            {typeof e.model === "string" && <> - {e.model}</>}
          </div>
          {Array.isArray(e.model_arguments) && (e.model_arguments as unknown[]).length > 0 && (
            <>
              <button onClick={() => setOpen(!open)} className="flex items-center gap-1 text-slate-500 hover:text-slate-700">
                {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} arguments chosen by the model
              </button>
              {open && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2 text-[11px] text-slate-700">{JSON.stringify(e.model_arguments, null, 2)}</pre>}
            </>
          )}
        </Row>
      )
    case 'tool_started':
      return (
        <Row icon={<Wrench size={14} />} tone="amber" title={<span className="font-mono">{e.server}.{e.tool}</span>} right="calling">
          <button onClick={() => setOpen(!open)} className="flex items-center gap-1 text-slate-500 hover:text-slate-700">
            {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} arguments (sanitised)
          </button>
          {open && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2 text-[11px] text-slate-700">{JSON.stringify(e.arguments, null, 2)}</pre>}
        </Row>
      )
    case 'tool_finished': {
      const ok = e.status === 'ok'
      return (
        <Row icon={ok ? <CheckCircle2 size={14} /> : <XCircle size={14} />} tone={ok ? 'emerald' : 'rose'}
          title={<span><span className="font-mono">{e.server}.{e.tool}</span> {ok ? 'succeeded' : 'failed'}</span>} right={`${e.duration_ms} ms`}>
          <div className="flex items-center gap-1 text-slate-500"><Server size={11} /> MCP server: {e.server} - real tools/call over stdio</div>
          <div className="text-slate-600">{e.summary}</div>
          {args !== undefined && (
            <>
              <button onClick={() => setOpen(!open)} className="flex items-center gap-1 text-slate-500 hover:text-slate-700">
                {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} arguments (sanitised)
              </button>
              {open && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2 text-[11px] text-slate-700">{JSON.stringify(args, null, 2)}</pre>}
            </>
          )}
        </Row>
      )
    }
    case 'skill_started':
      return (
        <Row icon={<Layers size={14} />} tone="violet" title={<span>Skill <span className="font-mono">{String(e.skill)}</span> started</span>}>
          <div className="text-slate-500">Host pipeline: each data step below is a real MCP call; generation steps are labelled "LLM step".</div>
          <button onClick={() => setOpen(!open)} className="flex items-center gap-1 text-slate-500 hover:text-slate-700">
            {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} arguments (sanitised)
          </button>
          {open && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2 text-[11px] text-slate-700">{JSON.stringify(e.arguments, null, 2)}</pre>}
        </Row>
      )
    case 'skill_finished': {
      const ok = e.status === 'ok'
      return (
        <Row icon={ok ? <CheckCircle2 size={14} /> : <XCircle size={14} />} tone={ok ? 'emerald' : 'rose'}
          title={<span>Skill <span className="font-mono">{String(e.skill)}</span> {ok ? 'finished' : 'failed'}</span>} right={`${e.duration_ms} ms`}>
          <div className="text-slate-600">{e.summary}</div>
        </Row>
      )
    }
    case 'step_finished':
      return e.ok ? null : (
        <Row icon={<XCircle size={14} />} tone="rose" title={`Step ${Number(e.index) + 1} (${e.agent}): request not carried out`}>
          <div className="text-slate-500">Nothing was changed by this step (see the tool result above). Results from earlier steps are kept.</div>
        </Row>
      )
    case 'step_skipped':
      return (
        <Row icon={<SkipForward size={14} />} tone="slate" title={`Step ${Number(e.index) + 1} (${e.agent}) skipped`}>
          <div className="text-slate-500">{String(e.reason)}</div>
        </Row>
      )
    case 'context_updated':
      return (
        <Row icon={<Database size={14} />} tone="slate" title="Conversation context updated">
          <div className="text-slate-500">{e.changed?.join(', ')}</div>
        </Row>
      )
    case 'llm_fallback':
      return (
        <Row icon={<Brain size={14} />} tone="amber" title="Model fallback">
          <div className="text-slate-600">{String(e.from_model)} unavailable - {e.retry_after_pause ? `retrying ${String(e.to_model)} after a short pause` : `switched to ${String(e.to_model)}`}</div>
        </Row>
      )
    case 'guard_blocked':
      return (
        <Row icon={<XCircle size={14} />} tone="rose" title={`Guard blocked ${e.tool}`}>
          <div className="text-slate-600">{String(e.reason)}</div>
        </Row>
      )
    case 'error':
      return <Row icon={<XCircle size={14} />} tone="rose" title="Error"><div className="text-rose-700">{e.message}</div></Row>
    default:
      return null
  }
}

const TONES: Record<string, string> = {
  brand: 'bg-brand-50 text-brand-700', violet: 'bg-violet-50 text-violet-700', slate: 'bg-slate-100 text-slate-600',
  amber: 'bg-amber-50 text-amber-700', emerald: 'bg-emerald-50 text-emerald-700', rose: 'bg-rose-50 text-rose-700',
}

function Row({ icon, tone, title, right, children }: { icon: React.ReactNode; tone: string; title: React.ReactNode; right?: string; children?: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-slate-100 px-2.5 py-2 text-xs">
      <div className="flex items-center gap-2">
        <span className={`grid h-5 w-5 place-items-center rounded ${TONES[tone]}`}>{icon}</span>
        <span className="flex-1 font-medium text-slate-700">{title}</span>
        {right && <span className="text-[11px] tabular-nums text-slate-400">{right}</span>}
      </div>
      {children && <div className="mt-1 space-y-0.5 pl-7">{children}</div>}
    </div>
  )
}
