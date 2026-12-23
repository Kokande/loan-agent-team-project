import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Icon } from './Icon'
import { History } from './History'
import type { HistoryProps } from './History'
import { Mascot, MascotMenu, useMascot } from './Mascot'
import type { MascotState } from './Mascot'

const questions = [
  'Как проходит рассмотрение заявки?',
  'Как погасить кредит досрочно?',
  'Как оформить реструктуризацию?',
]

const products = [
  ['Бизнес-Оборот', 'Оборотный'],
  ['Бизнес-Развитие', 'Инвестиционный'],
  ['Бизнес-Лимит', 'Овердрафт'],
  ['Бизнес-Старт', 'Экспресс'],
  ['Бизнес-Перезагрузка', 'Рефинансирование'],
]

const documents = 'Какие документы нужны для заявки?'
const operator = 'Свяжите меня с оператором'

interface SuggestionsProps {
  ask: (text: string) => void
  contact: () => void
}

function Suggestions({ ask, contact }: SuggestionsProps) {
  return (
    <section className="suggestions glass" aria-label="Быстрые вопросы">
      <div className="frequent">
        <h2>Частые вопросы</h2>
        {questions.map(text => (
          <button key={text} onClick={() => ask(text)}>{text}<Icon name="diagonal" /></button>
        ))}
      </div>
      <div className="shortcuts">
        <button aria-label={documents} title={documents} onClick={() => ask(documents)}>
          <Icon name="documents" />Документы<Icon name="diagonal" />
        </button>
        <button aria-label="Связаться с оператором" onClick={contact}>
          <Icon name="support" />Оператор<Icon name="diagonal" />
        </button>
      </div>
      <div className="products">
        <h2>Кредитные продукты</h2>
        {products.map(([name, type]) => (
          <button key={name} onClick={() => ask(`Какие условия по кредиту «${name}»?`)}>
            {name}<span>{type}</span>
          </button>
        ))}
      </div>
    </section>
  )
}

function Clock() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = window.setTimeout(() => setNow(new Date()), 60_000 - now.getTime() % 60_000)
    return () => window.clearTimeout(timer)
  }, [now])
  return (
    <time className="clock" dateTime={now.toISOString()}>
      {now.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}
      <span>{now.toLocaleDateString('ru-RU', { weekday: 'short', day: 'numeric', month: 'long' })}</span>
    </time>
  )
}

const titles = {
  topics: 'Быстрые вопросы', help: 'О чате', support: 'Связь с оператором',
  history: 'История чатов', pets: 'Маскоты курса',
}

interface WorkspaceProps {
  children: ReactNode
  history: HistoryProps
  mascot: MascotState
  started: boolean
  active: boolean
  status: string
  offline: boolean
  newChat: () => void
  focusInput: () => void
  ask: (text: string) => void
}

export function Workspace({ children, started, active, status, offline, newChat, focusInput, ask, history, mascot }: WorkspaceProps) {
  const { choice, choose } = useMascot()
  const dialog = useRef<HTMLDialogElement>(null)
  const welcome = useRef<HTMLDivElement>(null)
  const [panel, setPanel] = useState<keyof typeof titles>()

  useEffect(() => {
    if (!panel) return
    const modal = dialog.current!
    if (!active && (panel === 'topics' || panel === 'support')) modal.close()
    else if (!modal.open) modal.showModal()
  }, [panel, active])

  function select(text: string) {
    dialog.current?.close()
    ask(text)
  }

  function topics() {
    if (started) setPanel('topics')
    else welcome.current?.querySelector('button')?.focus()
  }

  const suggestions = <Suggestions ask={select} contact={() => setPanel('support')} />

  return (
    <div className="workspace">
      <nav className="rail" aria-label="Управление чатом">
        <button className="current" aria-label="К сообщению" onClick={focusInput}>
          <Icon name={started ? 'chat' : 'home'} />
        </button>
        <button aria-label="Новый чат" onClick={newChat}><Icon name="new" /></button>
        <button aria-label="История чатов" onClick={() => setPanel('history')}><Icon name="history" /></button>
        {active && <>
          <button aria-label="Быстрые вопросы" onClick={topics}><Icon name="grid" /></button>
          <button className="contact" aria-label="Связь с оператором" onClick={() => setPanel('support')}><Icon name="support" /></button>
        </>}
        <button className="pets-button" aria-label="Маскоты курса" onClick={() => setPanel('pets')}><Icon name="pet" /></button>
        <button className="help" aria-label="О чате" onClick={() => setPanel('help')}><Icon name="help" /></button>
        <img src="/logo.svg" alt="Кредитный помощник" width="28" height="28" />
      </nav>
      <div className={`mode${offline ? ' disconnected' : ''}`} role="status">{status}</div>

      <main className={started ? 'scene conversation' : 'scene landing'}>
        {!started && <header className="welcome">
          <h1>Чем могу помочь?</h1>
          <p>Кредитный помощник для малого бизнеса</p>
        </header>}
        {children}
        {!started && <div ref={welcome} className="dashboard content">{suggestions}</div>}
        {choice !== 'off' && <Mascot key={choice} teacher={choice} select={() => setPanel('pets')} {...mascot} />}
      </main>
      {!started && <Clock />}

      {panel && <dialog ref={dialog} className={panel} aria-label={titles[panel]} onClose={() => setPanel(undefined)}
        onClick={event => { if (event.target === dialog.current) dialog.current.close() }}>
        <div className="panel">
          <button className="dismiss" aria-label="Закрыть" onClick={() => dialog.current?.close()}><Icon name="close" /></button>
          {panel === 'topics' ? suggestions : <>
            <h2>{titles[panel]}</h2>
            {panel === 'pets' ? <MascotMenu choice={choice} choose={next => {
              choose(next)
              dialog.current?.close()
            }} /> : panel === 'history' ? <History {...history} open={chat => {
              dialog.current?.close()
              history.open(chat)
            }} /> : panel === 'support' ? <>
              <p>После запроса на передачу оператору автоматические ответы могут остановиться. Статус обращения появится в чате.</p>
              <button className="confirm" onClick={() => select(operator)}>{operator}</button>
            </> : <>
              <p>Спросите о кредите для бизнеса или выберите готовый вопрос. Помощник покажет источники, если ответ опирается на документы.</p>
              <p>Enter отправляет сообщение, Shift + Enter добавляет строку. Пока помощник отвечает, новые вопросы встают в очередь.</p>
              <p>Обновление открывает новый чат. Чтобы продолжить прежний, откройте «Историю чатов» в этом браузере. Не указывайте персональные данные.</p>
            </>}
          </>}
        </div>
      </dialog>}
    </div>
  )
}
