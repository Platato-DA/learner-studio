'use client'

import { useId, useState, type ReactNode } from 'react'
import { isImeComposing } from '@/lib/composer-keyboard'
import { useSpaceCopy } from '../space-copy'
import { labCopy } from './copy'
import styles from './workbench.module.css'

export interface SplitLearnerWorkbenchProps {
  header?: ReactNode
  stage: ReactNode
  right: ReactNode
  status?: ReactNode
  onClose: () => void
  containerMode?: 'full' | 'embedded'
}

export function SplitLearnerWorkbench({
  header, stage, right, status, onClose, containerMode = 'full',
}: SplitLearnerWorkbenchProps) {
  const labels = labCopy[useSpaceCopy().language]
  const [expanded, setExpanded] = useState(true)
  const id = useId()
  const embedded = containerMode === 'embedded'
  return <div className={styles.root} data-mode={containerMode} onKeyDown={event => {
    if (event.key !== 'Escape' || event.defaultPrevented || isImeComposing(event)) return
    // The conversation owns Escape in its editor, menus and activity panel.
    if (embedded && event.target instanceof Element && event.target.closest('aside')) return
    event.preventDefault()
    event.stopPropagation()
    // Repeated Escape must not trigger the browser's native cancel on the next layer.
    if (event.repeat) return
    const picker = event.currentTarget.querySelector<HTMLDialogElement>('header dialog[open]')
    if (picker) picker.close()
    else onClose()
  }}>
    <header className={`${styles.header} ${styles.controls}`}>
      <button type="button" onClick={onClose}><span aria-hidden>←</span> {labels.back}</button>
      {header}
    </header>
    <div className={styles.split} data-expanded={expanded}>
      <section className={`${styles.stage} ${styles.controls}`} aria-label={labels.stage}>{stage}</section>
      <aside className={styles.side} aria-label={labels.decisions}>
        <div className={`${styles.bar} ${styles.controls}`}>
          {status}
          <button type="button" aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(!expanded)}>
            {labels.drawer} <span aria-hidden>{expanded ? '⌄' : '⌃'}</span>
          </button>
        </div>
        <div id={id} className={embedded ? styles.content : `${styles.content} ${styles.controls}`}>{right}</div>
      </aside>
    </div>
  </div>
}

export default SplitLearnerWorkbench
