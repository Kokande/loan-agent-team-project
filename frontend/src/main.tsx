import { StrictMode, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { agent } from './api'
import type { Mode } from './api'
import { useChat } from './useChat'
import type { Turn } from './useChat'
import './styles.css'

const prompts = [
  'Какие документы нужны для заявки?',
  'Как проходит рассмотрение заявки?',
  'Мне нужна помощь оператора',
]

const pendingLabels = {
  sending: 'Отправляем сообщение…',
  queued: 'Сообщение в очереди',
  processing: 'Готовим ответ…',
}

function ChatTurn({ turn, retry }: { turn: Turn; retry: (turn: Turn) => void }) {
  const { stage, text, result } = turn
  const pending = stage === 'sending' || stage === 'queued' || stage === 'processing'
  const failed = stage === 'offline' || stage === 'failed'
  const answer = result?.answer

  return (
    <article className="turn">
      <div className="user-message"><span className="sr-only">Вы: </span>{text}</div>
      <div className="agent-message">
        <span className="agent-mark" aria-hidden="true">К</span>
        <div className="response" aria-live="polite">
          <span className="message-author">Кредитный помощник</span>
          {pending && <p className="pending">{pendingLabels[stage]}</p>}
          {failed && (
            <div className="message-error">
              <p>{stage === 'offline' ? 'Не удалось связаться с сервисом или дождаться ответа.' : result?.error}</p>
              <button className="retry" type="button" onClick={() => retry(turn)}>Повторить</button>
            </div>
          )}
          {!pending && !failed && answer && (
            <>
              {stage === 'escalated' && <span className="operator-status">Требуется оператор</span>}
              <p>{answer.text}</p>
              {answer.sources.length > 0 && (
                <details className="sources">
                  <summary>Источники · {answer.sources.length}</summary>
                  <ul>
                    {answer.sources.map((source) => (
                      <li key={source.chunk_id}>
                        <strong>{source.title}</strong>{source.page && ` · стр. ${source.page}`}
                        {source.excerpt && <blockquote>{source.excerpt}</blockquote>}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}
        </div>
      </div>
    </article>
  )
}

function App() {
  const { turns, send, retry, reset } = useChat()
  const [draft, setDraft] = useState('')
  const [mode, setMode] = useState<Mode>()
  const input = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const atBottom = useRef(true)

  useEffect(() => {
    const controller = new AbortController()
    const checkMode = () => void agent.health(controller.signal)
      .then(({ mode }) => setMode(mode))
      .catch(() => { if (!controller.signal.aborted) setMode(undefined) })
    checkMode()
    const timer = window.setInterval(checkMode, 12_000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [])

  useEffect(() => {
    const list = transcript.current
    if (list && atBottom.current) list.scrollTop = list.scrollHeight
  }, [turns])

  function sendMessage(text: string) {
    if (!text.trim()) return
    atBottom.current = true
    send(text)
    setDraft('')
    input.current?.focus()
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    sendMessage(draft)
  }

  return (
    <div className="workspace">
      <aside className="sidebar" aria-label="Управление чатом">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">К</span>
          <div>Кредитный<br /> помощник</div>
        </div>
        <button className="new-chat" type="button" disabled={!turns.length && !draft}
          onClick={() => { reset(); setDraft(''); input.current?.focus() }}>
          <span aria-hidden="true">+</span> Новый чат
        </button>
        <p className="sidebar-note">История чата сбрасывается при обновлении страницы.</p>
      </aside>

      <main className="main">
        <header className="topbar">
          <span>Поддержка бизнеса</span>
          <span className="mode">{mode === 'rag' ? 'Поиск по документам' : mode === 'demo' ? 'Учебный режим' : 'Подключение к сервису'}</span>
        </header>

        <div className="transcript" ref={transcript} onScroll={(event) => {
          const list = event.currentTarget
          atBottom.current = list.scrollHeight - list.scrollTop - list.clientHeight < 80
        }}>
          <div className="chat-width">
            {turns.length ? (
              <section className="messages" aria-label="История переписки">
                {turns.map((turn) => <ChatTurn key={turn.id} turn={turn} retry={retry} />)}
              </section>
            ) : (
              <section className="welcome" aria-labelledby="welcome-title">
                <div className="welcome-line" aria-hidden="true" />
                <h1 id="welcome-title">Поддержка<br />кредитования МСБ</h1>
                <p>Задайте вопрос о документах или этапах подачи и рассмотрения заявки.</p>
                <div className="prompts" aria-label="Примеры вопросов">
                  {prompts.map((prompt) => (
                    <button key={prompt} type="button" onClick={() => sendMessage(prompt)}>{prompt}</button>
                  ))}
                </div>
              </section>
            )}
          </div>
        </div>

        <div className="composer-wrap">
          <div className="chat-width">
            <form className="composer" onSubmit={submit}>
              <label className="sr-only" htmlFor="message">Сообщение</label>
              <textarea id="message" ref={input} rows={2} value={draft} maxLength={2000}
                placeholder="Напишите ваш вопрос…" onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    sendMessage(draft)
                  }
                }} />
              <button className="send" type="submit" disabled={!draft.trim()}>Отправить</button>
            </form>
            <p className="input-note">Пожалуйста, не вводите персональные данные.</p>
          </div>
        </div>
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
