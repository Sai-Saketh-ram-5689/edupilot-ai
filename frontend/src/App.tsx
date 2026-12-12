import { ArrowUp, Bot, FileText, Loader2, PanelRightOpen, Paperclip, Sparkles, User, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { getConversation, getSystemStatus, listConversations, streamChat, uploadFile } from './api'
import { ResultCard } from './components/Cards'
import { ApprovalRefresh } from './components/WorkflowCards'
import { ExecutionPanel } from './components/ExecutionPanel'
import { Workspace, type WorkspaceView } from './components/Workspace'
import { Sidebar } from './components/Sidebar'
import type { Attachment, Card, ChatMessage, Conversation, ExecEvent, SystemStatus } from './types'

const SUGGESTIONS = [
  'Analyse the latest Class 10 Physics examination, identify students scoring below 40%, determine their weakest topics, generate individual practice worksheets and schedule a remedial class for next week.',
  'Create a 30-mark Physics question paper on Electricity and Magnetism with a balanced difficulty mix.',
  'Evaluate synthetic answer sheets for Class 10-A on the latest generated paper.',
  'Compare Section A and Section B in the latest Physics exam.',
  'Explain Ohm\'s law using the uploaded textbook, with page references.',
  'Find students whose Physics performance declined by 15% or more.',
]

const ACTION_LABELS = ['Plan remedial support', 'Create a question paper', 'Grade sample submissions', 'Compare sections', 'Ask about a textbook', 'Find falling scores']

const ACCEPT = '.pdf,.csv,.xlsx'

export default function App() {
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [events, setEvents] = useState<ExecEvent[]>([])
  const [input, setInput] = useState('')
  const [running, setRunning] = useState(false)
  const [panelOpen, setPanelOpen] = useState(false)
  const [view, setView] = useState<WorkspaceView>('Assistant')
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [tick, setTick] = useState(0)
  const bump = useCallback(() => setTick((t) => t + 1), [])

  const refreshConversations = useCallback(() => { listConversations().then(setConversations) }, [])
  useEffect(() => { refreshConversations(); getSystemStatus().then(setStatus) }, [refreshConversations])
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' }) }, [messages])

  const send = async (text: string) => {
    const message = text.trim()
    if (!message || running || uploading) return
    setPanelOpen(true)
    setView('Assistant')
    const files = attachments
    setInput('')
    setAttachments([])
    setUploadError(null)
    setRunning(true)
    setEvents([])
    setMessages((m) => [...m, { role: 'user', content: message, cards: [], attachments: files }, { role: 'assistant', content: '', cards: [], pending: true }])

    const updateLast = (fn: (msg: ChatMessage) => ChatMessage) =>
      setMessages((m) => [...m.slice(0, -1), fn(m[m.length - 1])])

    try {
      const cid = await streamChat(message, conversationId, (e) => {
        setEvents((prev) => [...prev, e])
        if (e.type === 'card') updateLast((msg) => ({ ...msg, cards: [...msg.cards, e as unknown as Card] }))
        if (e.type === 'message') updateLast((msg) => ({ ...msg, content: e.content ?? '', pending: false }))
        if (e.type === 'error') updateLast((msg) => ({ ...msg, content: e.message ?? 'Error', pending: false, error: true }))
      }, files.map((f) => f.document_id))
      setConversationId(cid)
      refreshConversations()
    } catch (err) {
      updateLast((msg) => ({ ...msg, content: `Could not reach the EduPilot backend. ${String(err)}`, pending: false, error: true }))
    } finally {
      setRunning(false)
      bump()
    }
  }

  const onFiles = async (list: FileList | null) => {
    if (!list?.length) return
    setUploading(true)
    setUploadError(null)
    try {
      for (const f of Array.from(list)) {
        const info = await uploadFile(f, conversationId)
        if (info.status === 'failed') setUploadError(`${info.filename}: ${info.error ?? 'could not be indexed'}`)
        else setAttachments((a) => a.some((x) => x.document_id === info.document_id) ? a : [...a, info])
      }
    } catch (err) {
      setUploadError(String((err as Error).message))
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const openConversation = async (id: string) => {
    if (running) return
    const conv = await getConversation(id)
    setConversationId(id)
    setMessages(conv.messages)
    setEvents([])
    bump()  // approval cards re-read their status from the database
  }

  const newConversation = () => { if (!running) { setConversationId(null); setMessages([]); setEvents([]) } }

  return (
    <div className="flex h-full">
      <Sidebar conversations={conversations} activeId={conversationId} onSelect={(id) => { setView('Assistant'); void openConversation(id) }} onNew={() => { setView('Assistant'); newConversation() }} status={status} view={view} onNavigate={setView} />

      {view !== 'Assistant' && <Workspace key={view} view={view} status={status}
        onCompose={(prompt) => { setInput(prompt); setView('Assistant') }} />}
      <main className={view === 'Assistant' ? "flex min-w-0 flex-1 flex-col" : "hidden"}>
        <header className="flex items-center justify-between border-b border-slate-200 bg-white/70 px-6 py-3 backdrop-blur">
          <div>
            <div className="text-sm font-semibold text-slate-800">Academic assistant</div>
            <div className="text-xs text-slate-500">
              Ask in plain English - agents pick the right tools and data for you
              {status?.demo_teacher && <> - signed in as the demo <span className="font-medium text-slate-600">{status.demo_teacher}</span></>}
            </div>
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
          <div className="mx-auto max-w-3xl px-6 py-8">
            {messages.length === 0 && (
              <div className="mt-6 rounded-3xl border border-brand-100 bg-gradient-to-b from-brand-50 to-white p-6 text-center shadow-sm sm:p-9">
                <div className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-brand-100 text-brand-700"><Sparkles size={22} /></div>
                <h1 className="mt-4 text-2xl font-semibold text-slate-800">What are you working on today?</h1>
                <p className="mt-2 text-sm text-slate-500">Analyse results, find students who need help, and plan follow-up actions.</p>
                <div className="mt-8 grid gap-2 sm:grid-cols-2">
                  {SUGGESTIONS.map((s, index) => (
                    <button key={s} onClick={() => send(s)} className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-left text-sm text-slate-700 shadow-sm hover:border-brand-500 hover:shadow">
                      <span className="block font-semibold text-brand-900">{ACTION_LABELS[index]}</span>
                      <span className="mt-1 block text-xs leading-relaxed text-slate-600">{s}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            <ApprovalRefresh.Provider value={{ tick, bump }}>
              {messages.map((m, i) => <Message key={i} m={m} />)}
            </ApprovalRefresh.Provider>
          </div>
        </div>

        <div className="border-t border-slate-200 bg-white px-6 py-4">
          {(attachments.length > 0 || uploading || uploadError) && (
            <div className="mx-auto mb-2 flex max-w-3xl flex-wrap items-center gap-2">
              {attachments.map((a) => (
                <AttachmentChip key={a.document_id} a={a} onRemove={() => setAttachments((x) => x.filter((y) => y.document_id !== a.document_id))} />
              ))}
              {uploading && <span className="flex items-center gap-1 text-xs text-slate-500"><Loader2 size={12} className="animate-spin" /> Uploading and indexing...</span>}
              {uploadError && <span className="rounded bg-rose-50 px-2 py-1 text-xs text-rose-700">{uploadError}</span>}
            </div>
          )}
          <form className="mx-auto flex max-w-3xl items-end gap-2" onSubmit={(e) => { e.preventDefault(); send(input) }}>
            <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={(e) => onFiles(e.target.files)} />
            <button type="button" onClick={() => fileRef.current?.click()} disabled={running || uploading} title="Attach a PDF textbook or a CSV/XLSX of answers"
              className="grid h-11 w-11 place-items-center rounded-xl border border-slate-300 text-slate-500 hover:bg-slate-50 disabled:opacity-40">
              <Paperclip size={17} />
            </button>
            <textarea value={input} onChange={(e) => setInput(e.target.value)} rows={1} placeholder={attachments.length ? 'What should I do with the attached file?' : 'e.g. Only include Section B'}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(input) } }}
              className="max-h-40 min-h-[44px] flex-1 resize-none rounded-xl border border-slate-300 px-4 py-2.5 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100" />
            <button type="submit" disabled={running || uploading || !input.trim()} className="grid h-11 w-11 place-items-center rounded-xl bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-40">
              <ArrowUp size={18} />
            </button>
          </form>
        </div>
      </main>

      {view === 'Assistant' && panelOpen && <ExecutionPanel events={events} running={running} onCollapse={() => setPanelOpen(false)} />}
    </div>
  )
}

function AttachmentChip({ a, onRemove }: { a: Attachment; onRemove?: () => void }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-700">
      <FileText size={12} className="text-brand-600" />
      <span className="max-w-[220px] truncate">{a.filename}</span>
      <span className="text-slate-400">{a.status}{a.duplicate ? ', already uploaded' : ''}</span>
      {a.synthetic && <span className="rounded bg-amber-100 px-1 text-[10px] font-semibold text-amber-800">SYNTHETIC</span>}
      {onRemove && <button onClick={onRemove} className="text-slate-400 hover:text-slate-700" title="Remove"><X size={12} /></button>}
    </span>
  )
}

function Message({ m }: { m: ChatMessage }) {
  const isUser = m.role === 'user'
  // stored user messages keep their attachments in `cards` with type 'attachment'
  const stored = m.cards.filter((c) => (c as { type: string }).type === 'attachment') as unknown as Attachment[]
  const files = [...(m.attachments ?? []), ...stored]
  const cards = m.cards.filter((c) => (c as { type: string }).type !== 'attachment')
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
        {files.length > 0 && <div className="mt-1.5 flex flex-wrap justify-end gap-1.5">{files.map((a) => <AttachmentChip key={a.document_id} a={a} />)}</div>}
        {cards.map((c, i) => <ResultCard key={i} card={c} />)}
      </div>
    </div>
  )
}
