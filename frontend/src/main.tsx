import { StrictMode, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { agent, ApiError } from './api'
import type { Events, Mode } from './api'
import { maxLength } from './conversation'
import type { Turn } from './conversation'
import { useChat } from './useChat'
import { Icon } from './Icon'
import { Workspace } from './Workspace'
import { mascotPose } from './Mascot'
import './styles.css'

const modes = { demo: 'Учебный режим', rag: 'Поиск по документам', agent: 'ИИ-агент' }
const stages = {
  sending: 'Отправляю сообщение…',
  queued: 'В очереди…',
  running: 'Готовлю ответ…',
  retrying: 'Повторяю запрос после временной ошибки…',
}

function ChatTurn({ turn, retry, closed }: { turn: Turn; retry: () => void; closed: boolean }) {
  const { stage, answer, error } = turn
  return (
    <article className="turn">
      <div className="question"><span className="sr-only">Вы. </span>{turn.text}</div>
      <div className="reply">
        <img width="32" height="32" src="/logo.svg" alt="Кредитный помощник" />
        <div className="response" aria-live="polite">
          {stage === 'held' && <p className="muted">Сообщение сохранено. Автоматические ответы остановлены.</p>}
          {stage in stages && <p className="pending">{stages[stage as keyof typeof stages]}</p>}
          {error && <div className="error">
            <p>{error}</p>
            {!closed && <button type="button" className="link" onClick={retry}>Повторить</button>}
          </div>}
          {answer && <>
            <p>{answer.text}</p>
            {answer.citations.length > 0 && (
              <details className="sources">
                <summary>Источники · {answer.citations.length}</summary>
                {answer.citations.map(c => (
                  <div className="source" key={c.evidence_id}>
                    <strong>[{c.evidence_id}] {c.title || c.source}</strong>
                    {c.page && ` · стр. ${c.page}`}
                    <div>{[c.source === 'demo' ? 'Учебные материалы' : c.source, c.revision, c.effective_date && `от ${c.effective_date}`]
                      .filter(Boolean).join(' · ')}</div>
                  </div>
                ))}
              </details>
            )}
          </>}
        </div>
      </div>
    </article>
  )
}

function Operator({ handoff }: { handoff: Events['handoff'] }) {
  if (!handoff) return null
  const labels = {
    pending: 'Запрос на передачу зарегистрирован',
    sending: 'Отправляем запрос оператору',
    delivered: 'Доставка подтверждена',
    unavailable: 'Канал связи с оператором не подключён',
    failed: 'Не удалось доставить запрос оператору',
    cancelled: 'Передача отменена',
  }
  return (
    <div className="handoff" role="status">
      <Icon name="support" />
      <div>
        <strong>{labels[handoff.status]}{handoff.ticket_id && ` · № ${handoff.ticket_id}`}</strong>
        <div>Чтобы продолжить с помощником, начните новый чат.</div>
      </div>
    </div>
  )
}

function App() {
  const { turns, state, handoff, send, retry, reset, readError, refresh, history, restoring } = useChat()
  const [draft, setDraft] = useState('')
  const [mode, setMode] = useState<Mode>()
  const [connectionError, setConnectionError] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const atBottom = useRef(true)
  const started = !!restoring || turns.length > 0
  const closed = state === 'closed'
  const last = turns.at(-1)

  useEffect(() => {
    const controller = new AbortController()
    const check = () => void agent.info(controller.signal).then(({ mode }) => {
      if (controller.signal.aborted) return
      setMode(mode)
      setConnectionError('')
    }).catch(error => {
      if (controller.signal.aborted) return
      setConnectionError(error instanceof ApiError ? error.message : 'Проверьте подключение к сервису.')
    })
    check()
    const timer = window.setInterval(check, 15_000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [])

  useEffect(() => {
    const list = transcript.current
    if (list && atBottom.current) list.scrollTop = list.scrollHeight
  }, [turns, handoff, readError])

  useEffect(() => {
    const list = transcript.current
    if (!list) return
    const observer = new ResizeObserver(() => {
      if (atBottom.current) list.scrollTop = list.scrollHeight
    })
    observer.observe(list)
    return () => observer.disconnect()
  }, [started])

  useEffect(() => {
    const field = input.current
    if (field) {
      field.style.height = 'auto'
      field.style.height = field.scrollHeight + 'px'
    }
  }, [draft, closed])

  function sendMessage(text: string) {
    if (!text.trim() || closed) return
    atBottom.current = true
    send(text)
    input.current?.focus()
  }

  function submitDraft() {
    if (!draft.trim() || closed) return
    sendMessage(draft)
    setDraft('')
  }

  function newChat() {
    reset()
    setDraft('')
    atBottom.current = true
    requestAnimationFrame(() => input.current?.focus())
  }

  return (
    <Workspace started={started} active={!restoring && state === 'active'} newChat={newChat} ask={sendMessage}
      mascot={{ pose: mascotPose(last, !!draft, !!(connectionError || readError), !!restoring),
        answerId: last?.answer?.run_id }}
      history={{ ...history, open: saved => {
        if (saved.client_chat_id === history.currentId) return refresh()
        atBottom.current = true
        setDraft('')
        reset(saved)
      } }}
      focusInput={() => {
        if (closed) transcript.current?.scrollTo({ top: transcript.current.scrollHeight })
        else input.current?.focus()
      }} offline={!!connectionError}
      status={connectionError ? 'Нет связи' : mode ? modes[mode] : 'Подключение…'}>
      {started && <>
        <header className="conversation-header content">
          <h1>Кредитный помощник</h1>
          <button onClick={newChat}><Icon name="new" />Новый чат</button>
        </header>
        <div className="transcript" ref={transcript} onScroll={event => {
          const list = event.currentTarget
          atBottom.current = list.scrollHeight - list.scrollTop - list.clientHeight < 75
        }}>
          <section className="messages content" aria-label="История переписки">
            {turns.map(turn => <ChatTurn key={turn.id} turn={turn} closed={closed}
              retry={() => { atBottom.current = true; retry(turn) }} />)}
            {!closed && <Operator handoff={handoff} />}
            {readError && <div className="error" role="alert">
              {readError} <button className="link" onClick={refresh}>Обновить ответы</button>
            </div>}
          </section>
        </div>
      </>}

      <footer className="content">
        {connectionError && <p className="error" role="alert">{connectionError}</p>}
        {restoring ? !readError && <div className="closed" role="status">Загружаю переписку…</div> :
          closed ? <div className="closed">Диалог закрыт. <button className="link" onClick={newChat}>Новый чат</button></div> :
          <form className="composer glass" onSubmit={event => { event.preventDefault(); submitDraft() }}>
            <div className="field">
              <textarea aria-label="Сообщение" ref={input} rows={1} value={draft} maxLength={maxLength}
                placeholder={state === 'human_pending' ? 'Добавьте сообщение…' : 'Спросите о кредите…'}
                onChange={event => setDraft(event.target.value)}
                onKeyDown={event => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    submitDraft()
                  }
                }} />
              <div className="hint">
                {draft.length > maxLength - 500 ? `${draft.length} / ${maxLength}` :
                  state === 'human_pending' ? 'Сообщения сохраняются без автоматического ответа' :
                    <><Icon name="lock" />Не указывайте персональные данные</>}
              </div>
              <button type="submit" className="send" disabled={!draft.trim()} aria-label="Отправить сообщение" title="Отправить (Enter)">
                <Icon name="send" />
              </button>
            </div>
          </form>}
      </footer>
    </Workspace>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
