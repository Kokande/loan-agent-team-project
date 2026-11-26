import { useEffect, useRef, useState } from 'react'
import { agent, ApiError } from './api'
import type { Result } from './api'

type Stage = Result['status'] | 'sending' | 'offline'

export interface Turn {
  id: string
  messageId: string
  text: string
  stage: Stage
  result?: Result
}

interface Session {
  id: string
  controller: AbortController
  submits: Promise<unknown>
}

function wait(signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    function finish() {
      clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
    const timer = window.setTimeout(finish, 850)
    signal.addEventListener('abort', finish, { once: true })
  })
}

export function useChat() {
  const [turns, setTurns] = useState<Turn[]>([])
  const sessionRef = useRef<Session | null>(null)

  useEffect(() => () => sessionRef.current?.controller.abort(), [])

  function update(session: Session, id: string, fields: Partial<Turn>) {
    if (sessionRef.current !== session || session.controller.signal.aborted) return
    setTurns((current) => current.map((turn) => turn.id === id ? { ...turn, ...fields } : turn))
  }

  async function run(session: Session, turn: Turn) {
    const { signal } = session.controller
    let result = turn.result
    try {
      if (!result) {
        // Preserve submission order without waiting for the preceding answer.
        const submit = session.submits.then(() => agent.invoke(
          session.id, turn.messageId, turn.text, signal,
        ))
        session.submits = submit.catch(() => undefined)
        result = await submit
      }
      const deadline = Date.now() + 180_000
      while (!signal.aborted) {
        update(session, turn.id, { result, stage: result.status })
        if (result.status !== 'queued' && result.status !== 'processing') return
        if (Date.now() >= deadline) throw new Error('poll timeout')
        await wait(signal)
        if (signal.aborted) return
        result = await agent.get(session.id, result.request_id, signal)
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) result = undefined
      update(session, turn.id, { result, stage: 'offline' })
    }
  }

  function send(text: string) {
    const trimmed = text.trim()
    if (!trimmed || trimmed.length > 2000) return
    const session = sessionRef.current ??= {
      id: crypto.randomUUID(),
      controller: new AbortController(),
      submits: Promise.resolve(),
    }
    const id = crypto.randomUUID()
    const turn: Turn = { id, messageId: id, text: trimmed, stage: 'sending' }
    setTurns((current) => [...current, turn])
    void run(session, turn)
  }

  function retry(turn: Turn) {
    const session = sessionRef.current
    if (!session) return
    const next = turn.stage === 'failed'
      ? { ...turn, messageId: crypto.randomUUID(), result: undefined }
      : turn
    update(session, turn.id, { ...next, stage: next.result ? next.result.status : 'sending' })
    void run(session, next)
  }

  function reset() {
    sessionRef.current?.controller.abort()
    sessionRef.current = null
    setTurns([])
  }

  return { turns, send, retry, reset }
}
