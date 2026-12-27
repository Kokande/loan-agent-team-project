import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { Client } from './api'
import { Icon } from './Icon'
import './clients.css'

interface Props {
  clients: Client[]
  current: Client
  choose: (id: string) => void
}

function summary(client: Client) {
  const loans = client.loans ? `Кредитов — ${client.loans}` : 'Нет кредитов'
  return client.status ? `${loans} · Заявка — ${client.status.toLowerCase()}` : loans
}

export function ClientPicker({ clients, current, choose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const terms = query.toLowerCase().trim().split(/\s+/)
  const filtered = open ? clients.filter(c => {
    const text = [c.client_id, c.name, c.industry, c.region, summary(c)].join(' ').toLowerCase()
    return terms.every(term => text.includes(term))
  }) : []

  function select(client: Client) {
    dialog.current?.close()
    if (client.client_id !== current.client_id) choose(client.client_id)
  }

  return <>
    <button className="profile-switch" aria-haspopup="dialog"
      aria-label={`Выбрать клиента, сейчас ${current.client_id}, ${current.name}`}
      title={`${current.name} · ${current.region} · ${current.industry}`}
      onClick={() => {
        setOpen(true)
        dialog.current?.showModal()
        search.current?.focus()
      }}>
      <span className="profile-icon"><Icon name="user" /></span>
      <span className="profile-id">{current.client_id}</span>
      <span className="profile-name">{current.name}</span>
      <Icon name="down" />
    </button>
    {createPortal(<dialog className="profiles" ref={dialog} aria-label="Выбор клиента"
      onClose={() => { setOpen(false); setQuery('') }}
      onClick={e => { if (e.target === dialog.current) dialog.current.close() }}>
      <div className="panel">
        <button className="dismiss" aria-label="Закрыть" onClick={() => dialog.current?.close()}><Icon name="close" /></button>
        <h2>Выбор клиента</h2>
        <p>При смене клиента откроется новый чат.</p>
        <label className="profile-search">
          <Icon name="search" />
          <input ref={search} type="search" aria-label="Поиск клиента" placeholder="ID, название, город, отрасль"
            value={query} onChange={e => { setQuery(e.target.value); list.current?.scrollTo(0, 0) }}
            onKeyDown={e => { if (e.key === 'Enter' && filtered.length === 1) select(filtered[0]) }} />
        </label>
        <div className="profile-count" role="status">Найдено {filtered.length} из {clients.length}</div>
        <div ref={list} className="profile-list">
          {filtered.map(c => <button key={c.client_id} aria-pressed={c.client_id === current.client_id}
            className="profile-row" onClick={() => select(c)}>
            <span className="profile-id">{c.client_id}</span>
            <span className="profile-details">
              <strong>{c.name}</strong>
              <span>{c.region} · {c.industry}</span>
              <small>{summary(c)}</small>
            </span>
            {c.client_id === current.client_id && <Icon name="check" />}
          </button>)}
          {!filtered.length && <p>Попробуйте другой ID или название.</p>}
        </div>
      </div>
    </dialog>, document.body)}
  </>
}
