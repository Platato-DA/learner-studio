'use client'

import { useEffect, useRef, useState, type MutableRefObject, type ReactNode } from 'react'
import { Plus } from 'lucide-react'
import { createTaskCard } from '@/lib/task-board-api'
import { isImeComposing } from '@/lib/composer-keyboard'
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
  return { text, setText, busy, error, submit }
}

export function StudioHero({
  capture,
  stats,
  inputRef,
  onMistake,
  onCaptured,
  children,
}: {
  capture: ReturnType<typeof useIdeaCapture>
  stats?: string
  onMistake?: () => void
  inputRef?: MutableRefObject<HTMLInputElement | null>
  onCaptured?: OnCaptured
  children?: ReactNode
}) {
  const { copy, locale } = useStudioCopy()
  const { text, setText, busy, error, submit } = capture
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
      <form className={styles.heroInput} onSubmit={event => {
        event.preventDefault()
        void submit(onCaptured)
      }}>
        <Plus size={16} aria-hidden />
        <input
          ref={inputRef}
          value={text}
          maxLength={2000}
          disabled={busy}
          onChange={event => setText(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && isImeComposing(event)) event.preventDefault()
          }}
          placeholder={copy.canvas.capturePlaceholder}
          aria-label={copy.canvas.captureLabel}
          enterKeyHint="done"
        />
        <button
          type="submit"
          className={styles.send}
          aria-label={copy.canvas.captureSend}
          disabled={!text.trim() || busy}
        >
          {locale.startsWith('zh') ? '记下' : 'Save'}
        </button>
      </form>
      {onMistake && <button type="button" onClick={onMistake} disabled={busy} className="min-h-9 rounded-md px-2 text-xs text-[var(--studio-muted)] underline-offset-4 hover:underline">{locale.startsWith('zh') ? '记错题' : 'Record a missed question'}</button>}
      {error ? <p role="alert" className={styles.heroError}>{copy.canvas.captureError}</p> : null}
      {children}
    </>
  )
}
