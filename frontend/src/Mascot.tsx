import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, PointerEvent } from 'react'
import type { Turn } from './conversation'
import './mascot.css'

const teachers = {
  artem: 'Артем Самойлов',
  vitaliy: 'Виталий Ракитин',
  ivan: 'Иван Попандуполо',
  kirill: 'Кирилл Овчинников',
  sergey: 'Сергей Таращенков',
}
type Teacher = keyof typeof teachers
type Choice = Teacher | 'off'
const storageKey = 'loan-agent.mascot'
const choices = Object.keys(teachers) as Teacher[]
const poses = { idle: 0, wave: 1, work: 2, jump: 3, error: 4, wait: 5, run: 6, focus: 7 }
type Pose = keyof typeof poses

export function useMascot() {
  const [choice, setChoice] = useState<Choice>(() => {
    try {
      const saved = localStorage.getItem(storageKey)
      if (saved === 'off' || (saved && Object.hasOwn(teachers, saved))) return saved as Choice
    } catch { /* Настройка останется в памяти вкладки. */ }
    return 'ivan'
  })
  function choose(value: Choice) {
    setChoice(value)
    try { localStorage.setItem(storageKey, value) } catch { /* Хранилище отключено. */ }
  }
  return { choice, choose }
}

function Sprite({ teacher, pose, direction }: { teacher: Teacher; pose: Pose; direction?: number }) {
  const row = direction === undefined ? poses[pose] : 8 + Math.floor(direction / 8)
  const style = {
    backgroundImage: `url(/mascots/${teacher}.png)`,
    backgroundPositionY: row / 9 * 100 + '%',
    ...(direction !== undefined && { backgroundPositionX: direction % 8 / 7 * 100 + '%', animation: 'none' }),
  }
  return <span className={`sprite pose-${pose}`} style={style} aria-hidden="true" />
}

export function MascotMenu({ choice, choose }: ReturnType<typeof useMascot>) {
  const [preview, setPreview] = useState<Teacher>()
  return (
    <div className="mascot-grid">
      {choices.map(id => (
        <button key={id} aria-pressed={choice === id} onClick={() => choose(id)}
          onPointerEnter={() => setPreview(id)} onPointerLeave={() => setPreview(undefined)}
          onFocus={() => setPreview(id)} onBlur={() => setPreview(undefined)}>
          <Sprite teacher={id} pose={preview === id ? 'wave' : 'idle'} />
          <span>{teachers[id]}</span>
        </button>
      ))}
      <button aria-pressed={choice === 'off'} onClick={() => choose('off')}>
        <svg viewBox="0 0 32 32" width="36" height="36" aria-hidden="true" stroke="currentColor" strokeWidth="2" fill="none">
          <circle cx="16" cy="16" r="13" /><path d="M7 7l18 18" />
        </svg>
        <span>Без маскота</span>
      </button>
    </div>
  )
}

export function mascotPose(last: Turn | undefined, typing: boolean, error: boolean, restoring: boolean): Pose {
  if (error || last?.error) return 'error'
  if (restoring || last?.stage === 'queued' || last?.stage === 'retrying') return 'wait'
  if (last?.stage === 'running' || last?.stage === 'sending') return 'work'
  return typing ? 'focus' : 'idle'
}

export interface MascotState {
  pose: Pose
  answerId?: string
}

interface MascotProps extends MascotState {
  teacher: Teacher
  select: () => void
}

export function Mascot({ teacher, select, pose, answerId }: MascotProps) {
  const button = useRef<HTMLButtonElement>(null)
  const previous = useRef(answerId)
  const [gesture, setGesture] = useState<Pose | undefined>('wave')
  const [direction, setDirection] = useState<number>()
  const [position, setPosition] = useState<CSSProperties>()
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null)
  const [facing, setFacing] = useState<'left' | 'right'>()

  useEffect(() => {
    if (answerId && answerId !== previous.current) setGesture('jump')
    previous.current = answerId
  }, [answerId])

  useEffect(() => {
    if (!gesture) return
    const timer = window.setTimeout(() => setGesture(undefined), 1650)
    return () => window.clearTimeout(timer)
  }, [gesture])

  useEffect(() => {
    const observer = new ResizeObserver(() => setPosition(undefined))
    observer.observe(button.current!.parentElement!)
    return () => observer.disconnect()
  }, [])

  const motion = facing ? 'run' : pose === 'idle' && gesture ? gesture : pose
  useEffect(() => {
    if (motion !== 'idle' || !matchMedia('(hover: hover) and (prefers-reduced-motion: no-preference)').matches) return
    let timer: number
    const look = (event: globalThis.PointerEvent) => {
      const rect = button.current?.getBoundingClientRect()
      if (!rect) return
      const x = event.clientX - rect.left - rect.width / 2
      const y = event.clientY - rect.top - rect.height / 3
      setDirection((Math.round(Math.atan2(y, x) * 8 / Math.PI) + 16) % 16)
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setDirection(undefined), 950)
    }
    window.addEventListener('pointermove', look)
    return () => {
      window.removeEventListener('pointermove', look)
      window.clearTimeout(timer)
      setDirection(undefined)
    }
  }, [motion])

  function grab(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || getComputedStyle(event.currentTarget).touchAction !== 'none') return
    const rect = event.currentTarget.getBoundingClientRect()
    drag.current = { x: event.clientX - rect.left, y: event.clientY - rect.top, moved: false }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const origin = drag.current
    if (!origin || !event.currentTarget.hasPointerCapture(event.pointerId)) return
    const rect = event.currentTarget.getBoundingClientRect()
    const left = event.clientX - origin.x
    const top = event.clientY - origin.y
    if (!origin.moved && Math.hypot(left - rect.left, top - rect.top) < 5) return
    origin.moved = true
    setFacing(event.movementX < 0 ? 'left' : 'right')
    const bounds = event.currentTarget.parentElement!.getBoundingClientRect()
    setPosition({
      left: Math.max(0, Math.min(left - bounds.left, bounds.width - rect.width)),
      top: Math.max(0, Math.min(top - bounds.top, bounds.height - rect.height)),
    })
  }

  return (
    <button ref={button} type="button" className="mascot" style={position} data-facing={facing}
      aria-label={`Сменить маскота. ${teachers[teacher]}`} title={teachers[teacher] + ' · Сменить маскота'}
      onPointerDown={grab} onPointerMove={move} onLostPointerCapture={() => setFacing(undefined)}
      onPointerEnter={() => { if (!facing && pose === 'idle') setGesture('wave') }}
      onClick={event => {
        if (!drag.current?.moved || !event.detail) select()
        drag.current = null
      }}>
      <Sprite teacher={teacher} pose={motion} direction={motion === 'idle' ? direction : undefined} />
    </button>
  )
}
