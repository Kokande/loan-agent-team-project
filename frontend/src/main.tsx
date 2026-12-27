import { StrictMode, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { agent, ApiError } from './api'
import type { Client, Events } from './api'
import { ClientPicker } from './ClientPicker'
import { maxLength } from './conversation'
import type { Turn } from './conversation'
import { useChat } from './useChat'
import { Icon } from './Icon'
import { Workspace } from './Workspace'
import { mascotPose } from './Mascot'
import './styles.css'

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
            {answer.usage && <small className="muted">
              {answer.usage.complete ? 'Токены' : 'Токены (неполные данные)'} · {answer.usage.total_tokens.toLocaleString('ru-RU')}
              {' · вход '}{answer.usage.prompt_tokens.toLocaleString('ru-RU')}
              {' · выход '}{answer.usage.completion_tokens.toLocaleString('ru-RU')}
            </small>}
            {answer.citations.length > 0 && (
              <details className="sources">
                <summary>Источники · {answer.citations.length}</summary>
                {answer.citations.map(c => (
                  <div className="source" key={c.evidence_id}>
                    <strong>[{c.evidence_id}] {c.title || c.source}</strong>
                    {c.clause && ` · п. ${c.clause}`}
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

interface ChatProps {
  clients: Client[]
  client?: Client
  choose: (id: string) => void
}

function App({ clients, client, choose }: ChatProps) {
  const { turns, state, handoff, send, retry, reset, readError, refresh, history, restoring } = useChat(client?.client_id)
  const [draft, setDraft] = useState('')
  const [connectionError, setConnectionError] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const atBottom = useRef(true)
  const started = !!restoring || turns.length > 0
  const closed = state === 'closed'
  const last = turns.at(-1)
  const picker = client && <ClientPicker clients={clients} current={client} choose={id => {
    reset()
    choose(id)
  }} />

  useEffect(() => {
    const controller = new AbortController()
    const check = () => void agent.info(controller.signal).then(() => {
      if (controller.signal.aborted) return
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
    <Workspace started={started} newChat={newChat} ask={sendMessage}
      mascot={{ pose: mascotPose(last, !!draft, !!(connectionError || readError), !!restoring),
        answerId: last?.answer?.run_id }}
      history={{ ...history, open: saved => {
        if (saved.client_chat_id === history.currentId) return refresh()
        atBottom.current = true
        setDraft('')
        reset(saved)
      } }}>
      {!started && picker}
      {started && <>
        <header className="conversation-header content">
          <h1 className={client ? 'sr-only' : undefined}>Кредитный помощник</h1>
          {picker}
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

const profileKey = 'loan-agent.client.v1'

function Root() {
  const [clients, setClients] = useState<Client[]>()
  const [selected, setSelected] = useState(() => {
    try { return sessionStorage.getItem(profileKey) } catch { return null }
  })
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    async function load() {
      setError('')
      const info = await agent.info(signal)
      const list = info.client_selection ? (await agent.clients(signal)).clients : []
      if (signal.aborted) return
      if (info.client_selection && !list.length) return setError('В базе пока нет клиентов.')
      setClients(list)
    }
    void load().catch(reason => {
      if (!signal.aborted) setError(reason instanceof ApiError ? reason.message : 'Не удалось открыть чат.')
    })
    return () => controller.abort()
  }, [attempt])
  if (!clients) return <main className="scene profile-loading">
    {error ? <div role="alert">{error} <button className="link" onClick={() => setAttempt(n => n + 1)}>Повторить</button></div>
      : <span role="status">Открываю чат…</span>}
  </main>
  const client = clients.find(c => c.client_id === selected) ?? clients[0]
  return <App key={client?.client_id} clients={clients} client={client} choose={id => {
    try { sessionStorage.setItem(profileKey, id) } catch { /* Выбор сохранится до перезагрузки. */ }
    setSelected(id)
  }} />
}

createRoot(document.getElementById('root')!).render(<StrictMode><Root /></StrictMode>)
