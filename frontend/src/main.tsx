import { StrictMode, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { agent, ApiError } from './api'
import type { Events, Mode } from './api'
import { maxLength } from './conversation'
import type { Turn } from './conversation'
import { useChat } from './useChat'
import './styles.css'

const paths = {
  new: 'M12 5H6a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-6 M17 4l3 3 M9 15l1-4 8-8a2.1 2.1 0 0 1 3 3l-8 8-4 1Z',
  documents: 'M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9L13 2ZM13 2v7h7M8 13h8m-8 4h5',
  steps: 'M8 5H6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M8 3h8v4H8zM8 14l3 3 5-6',
  support: 'M3 14v-2a9 9 0 0 1 18 0v5a4 4 0 0 1-4 4h-4M5 12h2v6H5a2 2 0 0 1-2-2v-2a2 2 0 0 1 2-2Zm14 0h-2v6h2a2 2 0 0 0 2-2v-2a2 2 0 0 0-2-2Z',
  diagonal: 'M6 18 18 6M6 6h12v12',
  send: 'M12 20V4M5 11l7-7 7 7',
  lock: 'M7 10V7a5 5 0 0 1 10 0v3M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2ZM12 14v3',
}

function Icon({ name }: { name: keyof typeof paths }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  )
}

const prompts = [
  { icon: 'documents', text: 'Какие документы нужны для заявки?' },
  { icon: 'steps', text: 'Как проходит рассмотрение заявки?' },
  { icon: 'support', text: 'Свяжите меня с оператором' },
] as const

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
  const { turns, state, handoff, send, retry, reset, readError, refresh } = useChat()
  const [draft, setDraft] = useState('')
  const [mode, setMode] = useState<Mode>()
  const [connectionError, setConnectionError] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const atBottom = useRef(true)
  const closed = state === 'closed'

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
    const list = transcript.current!
    const observer = new ResizeObserver(() => {
      if (atBottom.current) list.scrollTop = list.scrollHeight
    })
    observer.observe(list)
    return () => observer.disconnect()
  }, [])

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
    setDraft('')
    input.current?.focus()
  }

  function newChat() {
    reset()
    setDraft('')
    atBottom.current = true
    requestAnimationFrame(() => input.current?.focus())
  }

  return (
    <div className="workspace">
      <header className="topbar">
        <div className="brand">
          <img src="/logo.svg" alt="" width="40" height="40" />
          <div>Кредитный помощник<span>Для малого бизнеса</span></div>
        </div>
        <div className="actions">
          <span className={`mode${connectionError ? ' disconnected' : ''}`} role="status">
            {connectionError ? 'Нет связи' : mode ? modes[mode] : 'Подключение…'}
          </span>
          <button type="button" className="new-chat" onClick={newChat}
            title="Начать заново. При обновлении страницы также откроется новый чат.">
            <Icon name="new" />Новый чат
          </button>
        </div>
      </header>

      <main className="transcript" ref={transcript} onScroll={event => {
        const list = event.currentTarget
        atBottom.current = list.scrollHeight - list.scrollTop - list.clientHeight < 75
      }}>
        <div className="content">
          {turns.length ? (
            <section className="messages" aria-label="История переписки">
              {turns.map(turn => <ChatTurn key={turn.id} turn={turn} closed={closed}
                retry={() => { atBottom.current = true; retry(turn) }} />)}
              {!closed && <Operator handoff={handoff} />}
              {readError && <div className="error" role="alert">
                {readError} <button className="link" onClick={refresh}>Обновить ответы</button>
              </div>}
            </section>
          ) : (
            <section className="welcome">
              <img className="shop" src="/shop.svg" alt="" width="304" height="152" />
              <h1>Чем могу помочь?</h1>
              <p>Задайте вопрос о кредите для бизнеса или выберите тему</p>
              <div className="prompts">
                {prompts.map(({ icon, text }) => (
                  <button type="button" key={icon} onClick={() => sendMessage(text)}>
                    <span className={`symbol ${icon}`}><Icon name={icon} /></span>
                    <span>{text}</span>
                    <Icon name="diagonal" />
                  </button>
                ))}
              </div>
            </section>
          )}
        </div>
      </main>

      <footer className="content">
        {connectionError && <p className="error" role="alert">{connectionError}</p>}
        {closed ? <div className="closed">Диалог закрыт. <button className="link" onClick={newChat}>Новый чат</button></div> :
          <form className="composer" onSubmit={event => { event.preventDefault(); sendMessage(draft) }}>
            <textarea aria-label="Сообщение" ref={input} rows={1} value={draft} maxLength={maxLength}
              placeholder={state === 'human_pending' ? 'Добавьте сообщение к обращению…' : 'Напишите ваш вопрос…'}
              onChange={event => setDraft(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  sendMessage(draft)
                }
              }} />
            <div className="controls">
              <span>{draft.length > maxLength - 500 ? `${draft.length} / ${maxLength}` :
                state === 'human_pending' ? 'Сообщения сохраняются без автоматического ответа' :
                  <span className="keyboard">Enter — отправить <span>·</span> Shift + Enter — новая строка</span>}</span>
              <button type="submit" className="send" disabled={!draft.trim()} aria-label="Отправить сообщение">
                <Icon name="send" />
              </button>
            </div>
          </form>}
        <p className="privacy"><Icon name="lock" />Не указывайте персональные данные</p>
      </footer>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
