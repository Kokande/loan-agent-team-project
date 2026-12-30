import { useCallback, useEffect, useRef, useState } from 'react'
import { agent, ApiError } from './api'
import type { SavedChat } from './api'
import { Icon } from './Icon'

export interface HistoryProps {
  bankClientId?: string
  id: string
  persistent: boolean
  currentId?: string
  revision: number
  open: (chat: SavedChat) => void
}

const timestamps = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
})

export function History({ id, persistent, currentId, revision, open, bankClientId }: HistoryProps) {
  const [rows, setRows] = useState<SavedChat[]>([])
  const [more, setMore] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  const list = useRef<HTMLDivElement>(null)
  const offset = useRef(0)

  const load = useCallback(async (start: number) => {
    request.current?.abort()
    request.current = new AbortController()
    const { signal } = request.current
    offset.current = start
    setLoading(true)
    setError('')
    try {
      const page = await agent.chats(id, start, signal, bankClientId)
      if (signal.aborted) return
      setRows(previous => {
        if (!start) return page.chats
        const known = new Set(previous.map(row => row.session_id))
        return [...previous, ...page.chats.filter(row => !known.has(row.session_id))]
      })
      offset.current = start + page.chats.length
      setMore(page.has_more)
      if (!start) list.current?.scrollTo(0, 0)
    } catch (reason) {
      if (!signal.aborted) setError(reason instanceof ApiError ? reason.message : 'Не удалось загрузить чаты.')
    } finally {
      if (!signal.aborted) setLoading(false)
    }
  }, [id, bankClientId])

  useEffect(() => {
    void load(0)
    return () => request.current?.abort()
  }, [load, revision])

  return (
    <div className="saved-chats" ref={list} aria-busy={loading}>
      {!persistent && <p role="alert">Список доступен до обновления страницы. Браузер заблокировал хранилище.</p>}
      {rows.map(chat => (
        <button key={chat.session_id} className="chat-row" aria-current={chat.client_chat_id === currentId}
          onClick={() => open(chat)} title={chat.title}>
          <Icon name="chat" />
          <span>
            <strong>{chat.title}</strong>
            <small>
              {timestamps.format(new Date(chat.updated_at))}
              {chat.session_state === 'closed' && ' · Закрыт'}
              {chat.session_state === 'human_pending' && ' · Оператор'}
            </small>
          </span>
        </button>
      ))}
      {loading && !rows.length && <p role="status">Загружаю чаты…</p>}
      {error && <p role="alert">{error} <button className="link" onClick={() => load(offset.current)}>Повторить</button></p>}
      {!loading && !error && more && <button className="more" onClick={() => load(offset.current)}>Показать ещё</button>}
      {!loading && !error && !rows.length && <p>Здесь появятся ваши чаты после первого сообщения.</p>}
    </div>
  )
}
