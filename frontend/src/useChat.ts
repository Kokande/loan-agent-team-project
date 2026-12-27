import { useEffect, useReducer, useRef, useState } from 'react'
import type { SavedChat } from './api'
import { Conversation, emptyChat } from './conversation'
import type { Turn } from './conversation'

function browserHistory() {
  const key = 'loan-agent.history.v1'
  const fresh = crypto.randomUUID()
  try {
    const saved = localStorage.getItem(key)
    if (saved && /^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(saved)) {
      return { id: saved, persistent: true }
    }
    localStorage.setItem(key, fresh)
    return { id: fresh, persistent: true }
  } catch {
    return { id: fresh, persistent: false }
  }
}

export function useChat(bankClientId?: string) {
  const [history] = useState(browserHistory)
  const [revision, refreshHistory] = useReducer((n: number) => n + 1, 0)
  const [chat, setChat] = useState(emptyChat)
  const session = useRef<Conversation | null>(null)
  const [currentId, setCurrentId] = useState<string>()

  useEffect(() => () => session.current?.dispose(), [])

  function reset(saved?: SavedChat) {
    session.current?.leave()
    session.current = null
    setCurrentId(saved?.client_chat_id)
    setChat(emptyChat)
    if (saved) {
      session.current = new Conversation(setChat, history.id, saved, refreshHistory, bankClientId)
      void session.current.sync()
    }
  }

  function send(text: string) {
    session.current ??= new Conversation(setChat, history.id, undefined, refreshHistory, bankClientId)
    setCurrentId(session.current.clientId)
    session.current.send(text)
  }

  return {
    ...chat, send, reset, history: { ...history, currentId, revision, bankClientId },
    retry: (turn: Turn) => session.current?.retry(turn),
    refresh: () => void session.current?.sync(),
  }
}
