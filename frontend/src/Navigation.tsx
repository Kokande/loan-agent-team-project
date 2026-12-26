import { useEffect, useRef, useState } from 'react'
import { History } from './History'
import type { HistoryProps } from './History'
import { Icon } from './Icon'
import './navigation.css'

interface NavigationProps {
  history: HistoryProps
  newChat: () => void
  openPets: () => void
}

const compactScreen = matchMedia('(max-width: 64rem), (max-height: 31rem)')

export function Navigation({ history, newChat, openPets }: NavigationProps) {
  const [expanded, setExpanded] = useState(false)
  const [compact, setCompact] = useState(compactScreen.matches)
  const drawer = useRef<HTMLDialogElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    function resize() {
      setExpanded(false)
      setCompact(compactScreen.matches)
    }
    compactScreen.addEventListener('change', resize)
    return () => compactScreen.removeEventListener('change', resize)
  }, [])

  useEffect(() => {
    if (!expanded) return
    if (compact) {
      drawer.current?.showModal()
      return
    }
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape' && !document.querySelector('dialog[open]')) {
        setExpanded(false)
        toggle.current?.focus()
      }
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [expanded, compact])

  function closeDrawer() {
    drawer.current?.close()
  }

  function rail(full: boolean) {
    return (
      <nav className={full ? 'rail expanded' : 'rail folded'} aria-label="Навигация">
        <div className="rail-header">
          {full && <div className="brand"><img src="/logo.svg" alt="" width="30" height="30" />Кредитный помощник</div>}
          <button type="button" className="rail-toggle" ref={full && compact ? undefined : toggle}
            aria-label={full ? 'Свернуть панель' : 'Раскрыть панель'} aria-expanded={expanded}
            onClick={() => full && compact ? closeDrawer() : setExpanded(!expanded)}>
            <Icon name={full && compact ? 'close' : 'sidebar'} />
          </button>
        </div>
        <button className="rail-action compose" aria-label="Новый чат" onClick={() => {
          closeDrawer()
          newChat()
        }}>
          <Icon name="new" /><span>Новый чат</span>
        </button>
        {full && <>
          <h2>Последние чаты</h2>
          <History {...history} open={saved => {
            closeDrawer()
            history.open(saved)
          }} />
        </>}
        <div className="rail-footer">
          <button className="rail-action pets-button" aria-label="Маскоты курса" onClick={() => {
            closeDrawer()
            openPets()
          }}>
            <Icon name="pet" /><span>Маскоты курса</span>
          </button>
        </div>
      </nav>
    )
  }

  return <>
    {rail(expanded && !compact)}
    {expanded && compact && (
      <dialog className="drawer" aria-label="Меню чатов" ref={drawer} onClose={() => setExpanded(false)}
        onClick={event => { if (event.target === drawer.current) closeDrawer() }}>
        {rail(true)}
      </dialog>
    )}
  </>
}
