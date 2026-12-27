'use client'

import dynamic from 'next/dynamic'
import { useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import type { LocalProps } from './LocalWorkbench'
import { railCopy } from '../launch/rail-copy'
import { useSpaceCopy } from '../space-copy'

const LocalWorkbench = dynamic(() => import('./LocalWorkbench'), { ssr: false })

export { useCourseSource } from '@/lib/workbench-entry'

/** Keep the canvas and original reader mounted. Back owns exactly one entry per opening. */
export function WorkbenchEntry(props: LocalProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const close = useRef(props.onClose)
  const returning = useRef<{ page?: number } | null>(null)
  const dismissingPicker = useRef(false)
  const copy = railCopy[useSpaceCopy().language]
  useLayoutEffect(() => { close.current = props.onClose })
  useLayoutEffect(() => {
    const node = dialog.current!
    const trigger = document.activeElement
    if (!history.state?.localLab) history.pushState({ ...history.state, localLab: true }, '')
    // Original-page modals close on popstate. Open the reader after our Back, never before it.
    const back = () => close.current(returning.current?.page)
    const resetEscape = () => { dismissingPicker.current = false }
    window.addEventListener('popstate', back)
    window.addEventListener('blur', resetEscape)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    if (node.showModal) node.showModal()
    else node.open = true
    return () => {
      window.removeEventListener('popstate', back)
      window.removeEventListener('blur', resetEscape)
      node.close?.()
      document.body.style.overflow = overflow
      const original = trigger instanceof HTMLElement && trigger.isConnected ? trigger :
        trigger?.id ? document.getElementById(trigger.id) : null
      queueMicrotask(() => {
        if (document.activeElement === document.body) original?.focus({ preventScroll: true })
      })
    }
  }, [])
  function exit(page?: number) {
    if (returning.current) return
    if (!history.state?.localLab) { props.onClose(page); return }
    returning.current = { page }
    history.back()
  }
  return createPortal(
    <dialog ref={dialog} aria-label={copy.workbench}
      onKeyDownCapture={event => {
        if (event.key === 'Escape' && !event.repeat) {
          dismissingPicker.current = !!event.currentTarget.querySelector('dialog[open]')
        }
      }}
      onKeyUpCapture={event => { if (event.key === 'Escape') dismissingPicker.current = false }}
      onCancel={event => {
        event.preventDefault()
        if (event.target === event.currentTarget && !dismissingPicker.current) exit()
      }}
      className="fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none overflow-hidden border-0 bg-[var(--background)] p-0 [&>[data-mode=full]]:hidden">
      <LocalWorkbench {...props} onClose={exit} />
      <p className="p-6" role="status">{copy.loading}</p>
    </dialog>, document.body,
  )
}
