import type { ChatMessage, Conversation, ExecEvent, SystemStatus } from './types'

/** POST /api/chat and parse the Server-Sent Events stream incrementally. */
export async function streamChat(
  message: string,
  conversationId: string | null,
  onEvent: (e: ExecEvent) => void,
  signal?: AbortSignal,
): Promise<string> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, conversation_id: conversationId }),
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
