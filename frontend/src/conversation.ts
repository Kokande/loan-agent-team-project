import { agent, ApiError } from './api.ts'
import type { Answer, Events, SavedChat } from './api.ts'

export const maxLength = 8000

export interface Turn {
  id: string
  text: string
  stage: 'sending' | 'queued' | 'running' | 'retrying' | 'answered' | 'held' | 'offline' | 'failed'
  runId?: string | null
  answer?: Answer
  error?: string
}

export interface Chat {
  turns: Turn[]
  state: Events['session_state']
  handoff: Events['handoff']
  readError?: string
  restoring?: boolean
}

export const emptyChat: Chat = { turns: [], state: 'active', handoff: null }

function failure(code: string) {
  switch (code) {
    case 'gigachat_credentials_missing': return 'На сервере не настроен ключ GigaChat.'
    case 'rag_unavailable': return 'Сервис поиска по документам недоступен.'
    case 'run_timeout': return 'Сервис не успел подготовить ответ.'
    case 'invalid_model_response': return 'Не удалось проверить ответ модели.'
    default: return 'Не удалось подготовить ответ. Попробуйте ещё раз.'
  }
}

function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'Не удалось связаться с сервисом.'
}

function applyEvents(turn: Turn, page: Events): Turn {
  if (!turn.runId || turn.answer || turn.stage === 'failed') return turn
  for (const event of page.events) {
    if (!('run_id' in event) || event.run_id !== turn.runId) continue
    switch (event.type) {
      case 'run.started': turn = { ...turn, stage: 'running' }; break
      case 'run.retrying': turn = { ...turn, stage: 'retrying' }; break
      case 'run.failed': return { ...turn, stage: 'failed', error: failure(event.error_code) }
      case 'assistant.message': return { ...turn, stage: 'answered', answer: event }
    }
  }
  if (page.session_state !== 'active' && !page.has_more) return { ...turn, stage: 'held' }
  return turn
}

function mergeEvents(turns: Turn[], page: Events) {
  const byId = new Map(turns.map(turn => [turn.id, turn]))
  for (const event of page.events) {
    if (event.type !== 'message.accepted' || !event.client_message_id) continue
    const existing = byId.get(event.client_message_id)
    if (existing && existing.stage !== 'offline') continue
    byId.set(event.client_message_id, {
      id: event.client_message_id, text: event.text, runId: event.run_id,
      stage: event.run_id ? 'queued' : 'held',
    })
  }
  return Array.from(byId.values(), turn => applyEvents(turn, page))
}

// Один курсор на диалог. POST и чтение событий не обгоняют друг друга.
export class Conversation {
  private chat: Chat = emptyChat
  readonly clientId: string
  private historyId?: string
  private bankClientId?: string
  private leaving = false
  private sessionId: string | null = null
  private controller = new AbortController()
  private cursor = 0
  private busy = false
  private timer?: ReturnType<typeof setTimeout>
  private notify: (chat: Chat) => void
  private onHistoryChange?: () => void

  constructor(notify: (chat: Chat) => void, historyId?: string, saved?: SavedChat, onHistoryChange?: () => void, bankClientId?: string) {
    this.bankClientId = bankClientId
    this.notify = notify
    this.historyId = historyId
    this.onHistoryChange = onHistoryChange
    this.clientId = saved?.client_chat_id ?? (historyId ? historyId + '.' : '') + crypto.randomUUID()
    if (saved) {
      this.sessionId = saved.session_id
      this.update({ state: saved.session_state, restoring: true })
    }
  }

  private update(fields: Partial<Chat>) {
    if (this.controller.signal.aborted) return
    this.chat = { ...this.chat, ...fields }
    this.notify(this.chat)
  }

  send(text: string) {
    text = text.trim()
    if (!text || text.length > maxLength || this.chat.state === 'closed' || this.chat.restoring) return
    const turn: Turn = { id: crypto.randomUUID(), text, stage: 'sending' }
    this.update({ turns: [...this.chat.turns, turn] })
    void this.sync()
  }

  retry(turn: Turn) {
    if (turn.stage === 'failed') {
      // Завершённый запуск остаётся в истории, вопрос повторяется в конце очереди.
      this.send(turn.text)
    } else if (turn.stage === 'offline') {
      this.change(turn, { stage: 'sending', error: undefined })
      void this.sync()
    }
  }

  private change(turn: Turn, fields: Partial<Turn>) {
    this.update({ turns: this.chat.turns.map(t => t.id === turn.id ? { ...t, ...fields } : t) })
  }

  private async submit(turn: Turn) {
    try {
      const reply = await agent.invoke(this.clientId, this.sessionId, turn.id, turn.text, this.controller.signal, this.bankClientId)
      this.sessionId = reply.session_id
      // Если подтверждение POST терялось, событие могло уже пройти через общий курсор.
      if (reply.status === 'completed' || reply.status === 'failed') this.cursor = 0
      this.change(turn, {
        runId: reply.run_id,
        stage: !reply.run_id ? 'held' : reply.status === 'running' ? 'running' : 'queued',
      })
      this.onHistoryChange?.()
    } catch (error) {
      this.change(turn, { stage: 'offline', error: errorText(error) })
    }
  }

  async sync() {
    if (this.busy || this.controller.signal.aborted) return
    this.busy = true
    clearTimeout(this.timer)
    try {
      while (!this.controller.signal.aborted) {
        const next = this.chat.turns.find(turn => turn.stage === 'sending')
        if (next) {
          await this.submit(next)
          continue
        }
        if (!this.sessionId || this.leaving) return
        const page = await agent.get(this.sessionId, this.cursor, this.controller.signal, this.historyId, this.bankClientId)
        if (this.controller.signal.aborted) return
        if (this.chat.state !== page.session_state) this.onHistoryChange?.()
        this.cursor = page.next_event_id
        this.update({
          state: page.session_state, handoff: page.handoff, readError: undefined,
          restoring: this.chat.restoring && page.has_more,
          turns: mergeEvents(this.chat.turns, page),
        })
        if (page.has_more) continue
        const awaiting = this.chat.turns.some(t => ['queued', 'running', 'retrying'].includes(t.stage))
        if (!this.leaving && (awaiting || page.handoff?.status === 'pending' || page.handoff?.status === 'sending')) {
          this.timer = setTimeout(() => void this.sync(), 1000)
        }
        return
      }
    } catch (error) {
      this.update({ readError: errorText(error) })
    } finally {
      this.busy = false
      // Пользователь мог отправить следующий вопрос, пока выполнялся GET.
      if (this.chat.turns.some(t => t.stage === 'sending')) void this.sync()
    }
  }

  leave() {
    // При переключении завершаем передачу уже введённых вопросов, но не опрашиваем старый чат.
    if (!this.chat.turns.some(t => t.stage === 'sending')) return this.dispose()
    this.notify = () => {}
    this.leaving = true
  }

  dispose() {
    this.controller.abort()
    clearTimeout(this.timer)
  }
}
