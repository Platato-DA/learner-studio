'use client'

import { useLayoutEffect, useRef, type RefObject } from 'react'
import { X } from 'lucide-react'
import { isImeComposing } from '@/lib/composer-keyboard'
import type { StudyCourse } from '@/lib/courses-api'
import { useCloseOnNavigation } from '@/hooks/useCloseOnNavigation'
import { useSurfacePresence } from '@/hooks/useSurfacePresence'
import { useStudioCopy } from '../copy'
import { useAccountEpoch } from '../shared'
import { DoubtWall } from '../StudioDoubtWall'
import styles from './canvas.module.css'

/**
 * Right-side sheet that rehomes the doubt wall — the app's only
 * doubt-creation surface. Escape closes it only when no modal is above it.
 * Focus moves to the close button on open, and returns to the
 * element that opened the sheet when it closes.
 */
export function DoubtSheet({
  open,
  onClose,
  courses,
  workspace,
  doubtId,
  invokerRef,
}: {
  open: boolean
  onClose: () => void
  courses: StudyCourse[]
  workspace: string
  doubtId?: string | null
  invokerRef: RefObject<HTMLElement | null>
}) {
  const { copy } = useStudioCopy()
  const epoch = useAccountEpoch()
  const { present, surfaceRef } = useSurfacePresence(open)
  const openedAt = useRef('')
  useCloseOnNavigation(open, () => {
    // The workbench owns Back for its same-URL history entry.
    if (window.location.href === openedAt.current && document.querySelector('dialog[open]')) return
    onClose()
  })
  const closeButton = useRef<HTMLButtonElement | null>(null)
  const onCloseRef = useRef(onClose)

  useLayoutEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  useLayoutEffect(() => {
    const panel = surfaceRef.current
    if (!open) {
      const invoker = invokerRef.current
      invokerRef.current = null
      const focused = document.activeElement
      if (invoker?.isConnected && (focused === document.body || panel?.contains(focused))) {
        invoker.focus({ preventScroll: true })
      }
      return
    }
    openedAt.current = window.location.href
    if (document.activeElement instanceof HTMLElement) invokerRef.current ??= document.activeElement
    closeButton.current?.focus({ preventScroll: true })
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.repeat || isImeComposing(event)) return
      if (panel?.closest('[inert]') || document.querySelector('dialog[open]')) return
      const activeDialog = document.activeElement?.closest('[role="dialog"], [role="alertdialog"]')
      if (activeDialog && activeDialog !== panel) return
      event.preventDefault()
      onCloseRef.current()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, invokerRef, surfaceRef])

  if (!present) return null
  return (
    <div ref={surfaceRef} data-open={open} className={styles.sheet} inert={!open} aria-hidden={!open || undefined} role="dialog" aria-label={copy.canvas.sheetTitle}>
      <div className={styles.sheetHead}>
        <h2 className={styles.sheetTitle}>{copy.canvas.sheetTitle}</h2>
        <button
          type="button"
          ref={closeButton}
          className={`${styles.toolBtn} motion-press`}
          aria-label={copy.canvas.close}
          onClick={onClose}
        >
          <X size={16} aria-hidden />
        </button>
      </div>
      <div className={styles.sheetBody}>
        <DoubtWall
          key={JSON.stringify([epoch, workspace])}
          courses={courses}
          workspace={workspace}
          epoch={epoch}
          doubtId={doubtId}
        />
      </div>
    </div>
  )
}
