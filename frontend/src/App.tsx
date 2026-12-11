import { ArrowUp, Bot, PanelRightOpen, Sparkles, User } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { getConversation, getSystemStatus, listConversations, streamChat } from './api'
import { ResultCard } from './components/Cards'
import { ExecutionPanel } from './components/ExecutionPanel'
import { Sidebar } from './components/Sidebar'
import type { Card, ChatMessage, Conversation, ExecEvent, SystemStatus } from './types'

const SUGGESTIONS = [
  'Show me all Class 10 Physics students who scored below 40%.',
  'Compare Section A and Section B in the latest Physics exam.',
  'Which Physics chapter was the most difficult in the mid-term?',
  'Find students whose Physics performance declined by 15% or more.',
]

export default function App() {
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [events, setEvents] = useState<ExecEvent[]>([])
  const [input, setInput] = useState('')
  const [running, setRunning] = useState(false)
  const [panelOpen, setPanelOpen] = useState(true)
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)

  const refreshConversations = useCallback(() => { listConversations().then(setConversations) }, [])
  useEffect(() => { refreshConversations(); getSystemStatus().then(setStatus) }, [refreshConversations])
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' }) }, [messages])

  const send = async (text: string) => {
    const message = text.trim()
    if (!message || running) return
    setInput('')
    setRunning(true)
    setEvents([])
    setMessages((m) => [...m, { role: 'user', content: message, cards: [] }, { role: 'assistant', content: '', cards: [], pending: true }])

    const updateLast = (fn: (msg: ChatMessage) => ChatMessage) =>
      setMessages((m) => [...m.slice(0, -1), fn(m[m.length - 1])])

    try {
      const cid = await streamChat(message, conversationId, (e) => {
        setEvents((prev) => [...prev, e])
        if (e.type === 'card') updateLast((msg) => ({ ...msg, cards: [...msg.cards, e as unknown as Card] }))
        if (e.type === 'message') updateLast((msg) => ({ ...msg, content: e.content ?? '', pending: false }))
        if (e.type === 'error') updateLast((msg) => ({ ...msg, content: e.message ?? 'Error', pending: false, error: true }))
      })
      setConversationId(cid)
      refreshConversations()
    } catch (err) {
      updateLast((msg) => ({ ...msg, content: `Could not reach the EduPilot backend. ${String(err)}`, pending: false, error: true }))
    } finally {
      setRunning(false)
    }
  }

  const openConversation = async (id: string) => {
    if (running) return
    const conv = await getConversation(id)
    setConversationId(id)
    setMessages(conv.messages)
    setEvents([])
  }

  const newConversation = () => { if (!running) { setConversationId(null); setMessages([]); setEvents([]) } }

  return (
    <div className="flex h-full">
      <Sidebar conversations={conversations} activeId={conversationId} onSelect={openConversation} onNew={newConversation} status={status} />

      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white/70 px-6 py-3 backdrop-blur">
          <div>
            <div className="text-sm font-semibold text-slate-800">Academic assistant</div>
            <div className="text-xs text-slate-500">Ask in plain English - agents pick the right tools and data for you</div>
          </div>
          <div className="flex items-center gap-2">
            <span className="rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-700">Demo mode - synthetic data</span>
            {!panelOpen && (
              <button onClick={() => setPanelOpen(true)} className="flex items-center gap-1.5 rounded-md border border-slate-200 px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-50">
                <PanelRightOpen size={14} /> Inspector
              </button>
            )}
          </div>
        </header>

        <div ref={scrollRef} className="flex-1 overflow-y-auto scroll-thin">
          <div className="mx-auto max-w-3xl px-6 py-6">
            {messages.length === 0 && (
              <div className="mt-10 text-center">
                <div className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-brand-100 text-brand-700"><Sparkles size={22} /></div>
                <h1 className="mt-4 text-2xl font-semibold text-slate-800">What would you like to do today?</h1>
                <p className="mt-2 text-sm text-slate-500">Analyse results, find students who need help, and plan follow-up actions.</p>
                <div className="mt-8 grid gap-2 sm:grid-cols-2">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} onClick={() => send(s)} className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-left text-sm text-slate-700 shadow-sm hover:border-brand-500 hover:shadow">
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => <Message key={i} m={m} />)}
          </div>
        </div>

        <div className="border-t border-slate-200 bg-white px-6 py-4">
          <form className="mx-auto flex max-w-3xl items-end gap-2" onSubmit={(e) => { e.preventDefault(); send(input) }}>
            <textarea value={input} onChange={(e) => setInput(e.target.value)} rows={1} placeholder="e.g. Show only Section B"
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(input) } }}
              className="max-h-40 min-h-[44px] flex-1 resize-none rounded-xl border border-slate-300 px-4 py-2.5 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100" />
            <button type="submit" disabled={running || !input.trim()} className="grid h-11 w-11 place-items-center rounded-xl bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-40">
              <ArrowUp size={18} />
            </button>
          </form>
        </div>
      </main>

      {panelOpen && <ExecutionPanel events={events} running={running} onCollapse={() => setPanelOpen(false)} />}
    </div>
  )
}

function Message({ m }: { m: ChatMessage }) {
  const isUser = m.role === 'user'
  return (
    <div className={`mb-6 flex gap-3 ${isUser ? 'flex-row-reverse' : ''}`}>
      <div className={`grid h-8 w-8 shrink-0 place-items-center rounded-full ${isUser ? 'bg-slate-200 text-slate-600' : 'bg-brand-600 text-white'}`}>
        {isUser ? <User size={15} /> : <Bot size={15} />}
      </div>
      <div className={`min-w-0 ${isUser ? 'max-w-[80%]' : 'flex-1'}`}>
        <div className={`rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${isUser ? 'bg-brand-600 text-white' : m.error ? 'border border-rose-200 bg-rose-50 text-rose-800' : 'border border-slate-200 bg-white'}`}>
          {m.pending && !m.content ? <span className="text-slate-400">Working on it...</span>
            : <div className="prose-chat"><ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown></div>}
        </div>
        {m.cards.map((c, i) => <ResultCard key={i} card={c} />)}
      </div>
    </div>
  )
}
