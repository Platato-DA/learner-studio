'use client'

import { useEffect, useRef, useState, type MutableRefObject, type ReactNode } from 'react'
import { LearnerCommandBar } from './LearnerCommandBar'
import { LaunchCases } from './LaunchCases'
import type { CaseId } from '../launch/entry-copy'
import { createTaskCard } from '@/lib/task-board-api'
import { useStudioCopy } from '../copy'
import styles from './canvas.module.css'

/** A pasted link becomes the card's note. */
function urlNote(text: string): string | undefined {
  try {
    const url = new URL(text)
    return url.protocol === 'http:' || url.protocol === 'https:' ? text : undefined
  } catch {
    return undefined
  }
}

type OnCaptured = (text: string, id?: string) => void

/** Keep the same draft and pending write when the canvas switches views. */
export function useIdeaCapture(scope: string) {
  const [note, setNote] = useState(false)
  const [askDraft, setAskDraft] = useState('')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const inFlight = useRef(false)

  const submit = async (onCaptured?: OnCaptured) => {
    const value = text.trim()
    if (!value || inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError(false)
    try {
      const note = urlNote(value) ?? (value.length > 60 ? value : undefined)
      const board = await createTaskCard(value.slice(0, 60), { kind: 'idea', note, workspace_id: scope })
      onCaptured?.(value, board.created_card_id)
      setText('')
    } catch {
      setError(true)
    } finally {
      setBusy(false)
      inFlight.current = false
    }
  }
  return { scope, note, setNote, askDraft, setAskDraft, text, setText, busy, error, submit }
}

export function StudioHero({
  capture,
  stats,
  onLaunch,
  inputRef,
  onMistake,
  onCaptured,
  children,
}: {
  capture: ReturnType<typeof useIdeaCapture>
  stats?: string
  onLaunch?: (id: CaseId) => void
  onMistake?: () => void
  inputRef?: MutableRefObject<HTMLInputElement | null>
  onCaptured?: OnCaptured
  children?: ReactNode
}) {
  const { locale } = useStudioCopy()
  const [dayLabel, setDayLabel] = useState('')
  useEffect(() => {
    const dateFormat = new Intl.DateTimeFormat(locale, { month: 'long', day: 'numeric', weekday: 'short' })
    const update = () => setDayLabel(dateFormat.format(new Date()))
    update()
    window.addEventListener('focus', update)
    return () => window.removeEventListener('focus', update)
  }, [locale])

  return (
    <>
      <p className={styles.heroDate}>
        {dayLabel}
      </p>
      {stats ? (
        <h1 className={styles.heroLine}>
          {stats.split(/(\d+)/g).map((part, index) =>
            /^\d+$/.test(part) ? <b key={index}>{part}</b> : part,
          )}
        </h1>
      ) : null}
      <LearnerCommandBar capture={capture} inputRef={inputRef} onMistake={onMistake} onCaptured={onCaptured} />
      {onLaunch && <LaunchCases onLaunch={onLaunch} />}
      {children}
    </>
  )
}
