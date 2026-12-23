import { useEffect, useState } from 'react'
import { agent, ApiError } from './api'
import type { SavedChat } from './api'
import { Icon } from './Icon'

export interface HistoryProps {
  id: string
  persistent: boolean
  currentId?: string
  open: (chat: SavedChat) => void
}

const timestamps = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
})

export function History({ id, persistent, currentId, open }: HistoryProps) {
  const [rows, setRows] = useState<SavedChat[]>([])
  const [more, setMore] = useState(false)
  const [offset, setOffset] = useState<number | null>(0)
  const [error, setError] = useState('')

  useEffect(() => {
    if (offset === null) return
    const controller = new AbortController()
    const { signal } = controller
    setError('')
    agent.chats(id, offset, signal).then(page => {
      if (signal.aborted) return
      setRows(previous => [...previous, ...page.chats.filter(row =>
        !previous.some(old => old.session_id === row.session_id))])
      setMore(page.has_more)
    }).catch(reason => {
      if (!signal.aborted) setError(reason instanceof ApiError ? reason.message : 'Не удалось загрузить чаты.')
    }).finally(() => { if (!signal.aborted) setOffset(null) })
    return () => controller.abort()
  }, [id, offset])

  return (
    <div className="saved-chats">
      {!persistent && <p role="alert">Браузер заблокировал хранилище. Список доступен до обновления страницы.</p>}
      {rows.map(chat => (
        <button key={chat.session_id} aria-current={chat.client_chat_id === currentId}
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
          <Icon name="diagonal" />
        </button>
      ))}
      {offset !== null ? <p role="status">Загружаю чаты…</p> :
        error ? <p role="alert">{error} <button className="link" onClick={() => setOffset(rows.length)}>Повторить</button></p> :
        more ? <button className="link" onClick={() => setOffset(rows.length)}>Показать ещё</button> :
        rows.length === 0 ? <p>Здесь появятся чаты из этого браузера после отправки первого сообщения.</p> : null}
    </div>
  )
}
