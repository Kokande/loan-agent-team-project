export type Mode = 'agent' | 'demo' | 'rag'

export interface Client {
  client_id: string
  name: string
  industry: string
  region: string
  loans: number
  status: string | null
}

export interface Citation {
  evidence_id: string
  source: string
  title: string
  revision?: string | null
  effective_date?: string | null
  page?: number | null
  chunk_index?: number
  clause?: string
}

interface Accepted {
  session_id: string
  message_id: string
  run_id: string | null
  status: 'queued' | 'running' | 'completed' | 'failed' | 'awaiting_operator'
}

export interface Usage {
  calls: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  complete: boolean
}

export interface Answer {
  usage?: Usage
  type: 'assistant.message'
  run_id: string
  reply_to_message_id: string
  outcome: 'answer' | 'clarification' | 'handoff_requested'
  text: string
  citations: Citation[]
}

type ChatEvent =
  | Answer
  | { type: 'run.started' | 'run.retrying'; run_id: string }
  | { type: 'run.failed'; usage?: Usage; run_id: string; error_code: string }
  | { type: 'message.accepted'; client_message_id: string; run_id: string | null; text: string }
  | { type: 'handoff.updated' | 'session.closed' }

export interface SavedChat {
  client_chat_id: string
  session_id: string
  session_state: Events['session_state']
  title: string
  updated_at: string
}

export interface Events {
  session_state: 'active' | 'human_pending' | 'closed'
  events: ChatEvent[]
  next_event_id: number
  has_more: boolean
  handoff: {
    status: 'pending' | 'sending' | 'unavailable' | 'delivered' | 'failed' | 'cancelled'
    ticket_id: string | null
  } | null
}

const errors: Record<number, string> = {
  401: 'Нет доступа к чату. Проверьте токен веб-клиента на сервере.',
  404: 'Диалог не найден. Начните новый чат.',
  409: 'Диалог закрыт или сообщение уже изменилось. Начните новый чат.',
  422: 'Проверьте текст сообщения и его длину.',
  429: 'Очередь заполнена. Дождитесь ответа и повторите отправку.',
  503: 'База данных временно недоступна.',
}

export class ApiError extends Error {
  status: number
  constructor(status: number) {
    super(errors[status] || 'Сервис временно недоступен.')
    this.status = status
  }
}

async function request<T>(path: string, signal: AbortSignal, body?: object, historyId?: string): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method: body ? 'POST' : 'GET',
    headers: {
      'X-Chat-Client': 'web',
      ...(historyId && { 'X-Chat-History': historyId }),
      ...(body && { 'Content-Type': 'application/json' }),
    },
    body: body && JSON.stringify(body),
    keepalive: !!body,
    cache: 'no-store',
    signal: AbortSignal.any([signal, AbortSignal.timeout(12_000)]),
  })
  if (!response.ok) throw new ApiError(response.status)
  return response.json() as Promise<T>
}

export const agent = {
  invoke(chatId: string, sessionId: string | null, messageId: string, text: string, signal: AbortSignal, clientId?: string) {
    return request<Accepted>('/invoke', signal, {
      client_id: clientId,
      client_chat_id: chatId, session_id: sessionId, client_message_id: messageId, text,
    })
  },

  chats(historyId: string, offset: number, signal: AbortSignal, clientId?: string) {
    const query = new URLSearchParams({ offset: String(offset) })
    if (clientId) query.set('client_id', clientId)
    return request<{ chats: SavedChat[]; has_more: boolean }>(`/chats?${query}`, signal, undefined, historyId)
  },

  get(sessionId: string, after: number, signal: AbortSignal, historyId?: string, clientId?: string) {
    const query = new URLSearchParams({ session_id: sessionId, after_event_id: String(after) })
    if (clientId) query.set('client_id', clientId)
    return request<Events>(`/get?${query}`, signal, undefined, historyId)
  },

  info(signal: AbortSignal) {
    return request<{ mode: Mode; client_selection?: boolean }>('/info', signal)
  },

  clients(signal: AbortSignal) {
    return request<{ clients: Client[] }>('/clients', signal)
  },
}
