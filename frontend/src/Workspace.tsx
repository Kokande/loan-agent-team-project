import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Icon } from './Icon'
import { Navigation } from './Navigation'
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
    <section className="suggestions glass" aria-label="Темы для начала диалога">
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

const titles = { support: 'Обращение к оператору', pets: 'Маскоты курса' }

interface WorkspaceProps {
  children: ReactNode
  history: HistoryProps
  mascot: MascotState
  started: boolean
  newChat: () => void
  ask: (text: string) => void
}

export function Workspace({ children, started, newChat, ask, history, mascot }: WorkspaceProps) {
  const { choice, choose } = useMascot()
  const dialog = useRef<HTMLDialogElement>(null)
  const [panel, setPanel] = useState<keyof typeof titles>()

  useEffect(() => {
    if (panel) dialog.current?.showModal()
  }, [panel])

  function openPets() {
    setPanel('pets')
  }

  return (
    <div className="workspace">
      <Navigation history={history} newChat={newChat} openPets={openPets} />
      <main className={started ? 'scene conversation' : 'scene landing'}>
        {!started && <header className="welcome">
          <h1>Чем могу помочь?</h1>
          <p>Кредитный помощник для малого бизнеса</p>
        </header>}
        {children}
        {!started && <div className="dashboard content">
          <Suggestions ask={ask} contact={() => setPanel('support')} />
        </div>}
        {choice !== 'off' && <Mascot key={choice} teacher={choice} select={openPets} {...mascot} />}
        {!started && <Clock />}
      </main>

      {panel && <dialog ref={dialog} className={panel} aria-label={titles[panel]} onClose={() => setPanel(undefined)}
        onClick={event => { if (event.target === dialog.current) dialog.current.close() }}>
        <div className="panel">
          <button className="dismiss" aria-label="Закрыть" onClick={() => dialog.current?.close()}><Icon name="close" /></button>
          <h2>{titles[panel]}</h2>
          {panel === 'pets' ? <MascotMenu choice={choice} choose={next => {
            choose(next)
            dialog.current?.close()
          }} /> : <>
            <p>После запроса на передачу оператору автоматические ответы могут остановиться. Статус обращения появится в чате.</p>
            <button className="confirm" onClick={() => {
              dialog.current?.close()
              ask(operator)
            }}>{operator}</button>
          </>}
        </div>
      </dialog>}
    </div>
  )
}
