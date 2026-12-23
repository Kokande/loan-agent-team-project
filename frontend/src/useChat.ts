import { useEffect, useRef, useState } from 'react'
import { Conversation, emptyChat } from './conversation'
import type { Turn } from './conversation'

export function useChat() {
  const [chat, setChat] = useState(emptyChat)
  const session = useRef<Conversation | null>(null)

  useEffect(() => () => session.current?.dispose(), [])

  function reset() {
    session.current?.dispose()
    session.current = null
    setChat(emptyChat)
  }

  function send(text: string) {
    session.current ??= new Conversation(setChat)
    session.current.send(text)
  }

  return {
    ...chat, send, reset,
    retry: (turn: Turn) => session.current?.retry(turn),
    refresh: () => void session.current?.sync(),
  }
}
