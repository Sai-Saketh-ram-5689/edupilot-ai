import type { Approval, Attachment, ChatMessage, Conversation, ExecEvent, SystemStatus } from './types'

/** POST /api/chat and parse the Server-Sent Events stream incrementally. */
export async function streamChat(
  message: string,
  conversationId: string | null,
  onEvent: (e: ExecEvent) => void,
  attachmentIds: string[] = [],
  signal?: AbortSignal,
): Promise<string> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, conversation_id: conversationId, attachment_ids: attachmentIds }),
    signal,
  })
  if (!res.ok || !res.body) throw new Error(`Chat request failed (${res.status})`)
  const cid = res.headers.get('X-Conversation-Id') ?? conversationId ?? ''
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx: number
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const frame = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      for (const line of frame.split('\n')) {
        if (line.startsWith('data:')) onEvent(JSON.parse(line.slice(5)))
      }
    }
  }
  return cid
}

export async function listConversations(): Promise<Conversation[]> {
  const r = await fetch('/api/conversations')
  return r.ok ? r.json() : []
}

export async function getConversation(id: string): Promise<{ messages: ChatMessage[] }> {
  const r = await fetch(`/api/conversations/${id}`)
  if (!r.ok) throw new Error('Conversation not found')
  return r.json()
}

export async function getSystemStatus(): Promise<SystemStatus | null> {
  try {
    const r = await fetch('/api/system/status')
    return r.ok ? r.json() : null
  } catch {
    return null
  }
}

async function errorText(r: Response): Promise<string> {
  try {
    const j = await r.json()
    return typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
  } catch {
    return `Request failed (${r.status})`
  }
}

/** Upload a PDF / CSV / XLSX. PDFs are indexed by the documents MCP server. */
export async function uploadFile(file: File, conversationId: string | null): Promise<Attachment & Record<string, any>> {
  const form = new FormData()
  form.append('file', file)
  if (conversationId) form.append('conversation_id', conversationId)
  const r = await fetch('/api/uploads', { method: 'POST', body: form })
  if (!r.ok) throw new Error(await errorText(r))
  return r.json()
}

export async function getApproval(id: string): Promise<Approval | null> {
  const r = await fetch(`/api/approvals/${id}`)
  return r.ok ? r.json() : null
}

/** The human decision. Approve -> the owning MCP server executes it (host-only tool). */
export async function decideApproval(id: string, decision: 'approve' | 'reject'): Promise<Approval> {
  const r = await fetch(`/api/approvals/${id}/${decision}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ decided_by: 'teacher' }),
  })
  if (!r.ok) throw new Error(await errorText(r))
  return r.json()
}
