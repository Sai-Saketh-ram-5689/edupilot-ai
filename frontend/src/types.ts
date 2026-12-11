// Shapes of events streamed by POST /api/chat (see backend/app/chat_service.py)

export type ExecEvent = {
  type: string
  seq: number
  run_id: string
  t_ms: number
  agent?: string
  title?: string
  server?: string
  tool?: string
  arguments?: Record<string, unknown>
  status?: string
  duration_ms?: number
  summary?: string
  instruction?: string
  intent?: string
  steps?: { agent: string; instruction: string }[]
  input_tokens?: number
  output_tokens?: number
  purpose?: string
  tool_calls_requested?: string[]
  changed?: string[]
  message?: string
  content?: string
  usage?: Usage
  display?: string
  data?: Record<string, any>
  [key: string]: unknown
}

export type Usage = {
  model: string
  llm_calls: number
  input_tokens: number
  output_tokens: number
  estimated_cost_usd_if_paid: number
}

export type Card = {
  type: 'card'
  agent: string
  tool: string
  server: string
  display: string
  summary: string
  data: Record<string, any>
}

export type Attachment = {
  type?: 'attachment'
  document_id: string
  filename: string
  purpose: string
  status: string
  synthetic?: boolean
  duplicate?: boolean
}

export type Approval = {
  approval_id: string
  action_type: string
  title: string
  status: string
  payload: Record<string, any>
  result: Record<string, any> | null
  execution?: { server: string; tool: string; ok: boolean; duration_ms: number; summary: string }
}

export type ChatMessage = {
  role: 'user' | 'assistant'
  content: string
  cards: Card[]
  attachments?: Attachment[]
  run_id?: string
  pending?: boolean
  error?: boolean
}

export type Conversation = { id: string; title: string; updated_at: string }

export type SystemStatus = {
  llm: { provider: string; model: string; mode: string }
  mcp: { servers: { name: string; title?: string; status: string; tools: { name: string; description: string }[] }[] }
  agents: { name: string; title: string; servers: string[] }[]
  integrations: Record<string, string>
  demo_teacher?: string
}
