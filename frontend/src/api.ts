export type Status = 'queued' | 'processing' | 'completed' | 'failed' | 'escalated'
export type Mode = 'demo' | 'rag'

export interface Source {
  title: string
  page?: number
  chunk_id: string
  excerpt?: string
}

export interface Result {
  request_id: string
  status: Status
  answer?: { text: string; sources: Source[] }
  error?: string
}

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`)
  }
}

async function request<T>(path: string, signal: AbortSignal, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    ...options,
    cache: 'no-store',
    signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
  })
  if (!response.ok) throw new ApiError(response.status)
  return response.json() as Promise<T>
}

export const agent = {
  invoke(sessionId: string, messageId: string, text: string, signal: AbortSignal) {
    return request<Result>('/invoke', signal, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, client_message_id: messageId, message: text }),
    })
  },

  get(sessionId: string, requestId: string, signal: AbortSignal) {
    const query = new URLSearchParams({ session_id: sessionId, request_id: requestId })
    return request<Result>(`/get?${query}`, signal)
  },

  health(signal: AbortSignal) {
    return request<{ mode: Mode }>('/health', signal)
  },
}
