'use client'

import { useId, useState, type ReactNode } from 'react'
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
  return <div className={styles.root} data-mode={containerMode}>
    <header className={styles.header}>
      <button type="button" onClick={onClose}><span aria-hidden>←</span> {labels.back}</button>
      {header}
    </header>
    <div className={styles.split} data-expanded={expanded}>
      <section className={styles.stage} aria-label={labels.stage}>{stage}</section>
      <aside className={styles.side} aria-label={labels.decisions}>
        <div className={styles.bar}>
          {status}
          <button type="button" aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(!expanded)}>
            {labels.drawer} <span aria-hidden>{expanded ? '⌄' : '⌃'}</span>
          </button>
        </div>
        <div id={id} className={styles.content}>{right}</div>
      </aside>
    </div>
  </div>
}

export default SplitLearnerWorkbench
