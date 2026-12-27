'use client'

import { createContext, useContext, useRef, useState, type Ref } from 'react'
import type { AskPort } from '@/lib/workbench-entry'
import { useRouter } from 'next/navigation'
import { isImeComposing } from '@/lib/composer-keyboard'
import { captureClientBoundary } from '@/lib/client-cache'
import { questionDraftHref } from '@/lib/learner-composer'
import { flushConversationDraft, studioConversationHref } from '@/lib/studio-conversation'
import { useStudioCopy } from '../copy'
import { useSpaceCopy } from '../space-copy'
import { entryCopy } from '../launch/entry-copy'
import styles from './canvas.module.css'

// undefined means there is no side chat. null reserves the active editor while it mounts.
export const AskPortContext = createContext<AskPort | null | undefined>(undefined)

export interface CommandProps {
  capture: {
    text: string
    setText: (text: string) => void
    submit: (after?: CommandProps['onCaptured']) => Promise<void>
    busy: boolean
    error: boolean
    note: boolean
    setNote: (note: boolean) => void
    askDraft: string
    setAskDraft: (text: string) => void
    scope: string
  }
  inputRef?: Ref<HTMLInputElement>
  onCaptured?: (text: string, id?: string) => void
  onMistake?: () => void
}

export function LearnerCommandBar({ capture, inputRef, onCaptured, onMistake }: CommandProps) {
  const { copy } = useStudioCopy()
  const { language, copy: ux } = useSpaceCopy()
  const labels = entryCopy[language]
  const router = useRouter()
  const editor = useContext(AskPortContext)
  const composing = useRef(false)
  const pending = useRef(false)
  const [preparing, setPreparing] = useState(false)
  const [failed, setFailed] = useState(false)
  const { note, askDraft, scope } = capture
  const value = note ? capture.text : askDraft
  const busy = note ? capture.busy : preparing

  async function submit() {
    if (busy || !value.trim() || composing.current) return
    if (note) return capture.submit(onCaptured)
    if (pending.current) return
    const boundary = captureClientBoundary()
    if (boundary.workspace !== scope) return
    if (editor !== undefined) {
      const staged = editor?.stage(value.trim()) ?? false
      if (staged) capture.setAskDraft('')
      setFailed(!staged)
      editor?.focus()
      return
    }
    pending.current = true
    setPreparing(true)
    setFailed(false)
    try {
      await flushConversationDraft()
      boundary.assertCurrent()
      const url = studioConversationHref({ workspace: scope, scope: 'general', returnTo: '/studio' })
      const href = await questionDraftHref(url, value.trim(), scope, boundary.assertCurrent)
      if (boundary.isCurrent()) router.push(href)
    } catch {
      if (boundary.isCurrent()) setFailed(true)
    } finally {
      pending.current = false
      setPreparing(false)
    }
  }

  return <>
    <div className={styles.modes} role="group" aria-label={labels.mode}>
      <button type="button" aria-pressed={!note} disabled={preparing} onClick={() => {
        capture.setNote(false)
        if (!askDraft) editor?.focus()
      }}>{labels.ask}</button>
      <button type="button" aria-pressed={note} disabled={preparing} onClick={() => capture.setNote(true)}>{labels.note}</button>
      {note && onMistake && <button type="button" disabled={busy} onClick={onMistake}>{ux('记错题', 'Record a missed question')}</button>}
    </div>
    <form className={styles.heroInput} onSubmit={event => { event.preventDefault(); void submit() }}>
      <input ref={inputRef} value={value} maxLength={2000} disabled={busy}
        onChange={event => (note ? capture.setText : capture.setAskDraft)(event.target.value)}
        onCompositionStart={() => { composing.current = true }}
        onCompositionEnd={() => { composing.current = false }}
        onKeyDown={event => {
          if (event.key === 'Enter' && (event.repeat || isImeComposing(event, composing.current))) event.preventDefault()
        }}
        placeholder={note ? copy.canvas.capturePlaceholder : labels.prompt}
        aria-label={note ? copy.canvas.captureLabel : labels.prompt}
        enterKeyHint={note ? 'done' : 'next'} />
      <button type="submit" disabled={busy || (note && !value.trim())}
        aria-disabled={!note && !value.trim() || undefined}
        className={`${styles.send} aria-disabled:cursor-not-allowed aria-disabled:bg-[var(--active)] aria-disabled:text-[var(--ink3)]`}
        aria-label={note ? copy.canvas.captureSend : undefined}>
        {note ? ux('记下', 'Save') : preparing ? labels.preparing : labels.prepare}
      </button>
    </form>
    {(note ? capture.error : failed) && <p role="alert" className={styles.heroError}>
      {note ? copy.canvas.captureError : editor !== undefined
        ? ux('问题还在这里，请先检查右侧草稿。', 'Your question is still here. Check the draft in the side chat first.')
        : labels.failed}
    </p>}
  </>
}
