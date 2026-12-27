import { useId, useRef } from 'react'
import { groups, type PackId } from '@/lib/reasoning-packs'
import { entryCopy } from '../launch/entry-copy'
import { useSpaceCopy } from '../space-copy'
import styles from './workbench.module.css'

export function PackPicker({ current, select, disabled }: {
  current: PackId; select: (id: PackId) => void; disabled: boolean
}) {
  const labels = entryCopy[useSpaceCopy().language]
  const id = useId()
  const panel = useRef<HTMLDivElement>(null)
  return <>
    <button type="button" className={styles.explore} popoverTarget={id} disabled={disabled}>
      <svg aria-hidden width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
        <path d="M1 1h5v5H1zM10 1h5v5h-5zM1 10h5v5H1zM10 10h5v5h-5z" />
      </svg>
      {labels.explore}
    </button>
    <div ref={panel} id={id} popover="auto" role="dialog" aria-label={labels.explore} className={styles.picker}>
      <div>
        <h2>{labels.explore}</h2>
        <button type="button" aria-label={labels.closeList} popoverTarget={id} popoverTargetAction="hide">×</button>
      </div>
      <nav aria-label={labels.explore}>
        {Object.entries(groups).map(([key, names]) =>
          <section key={key}>
            <h3>{labels[key as keyof typeof groups]}</h3>
            {names.map(name => <button type="button" key={name} aria-current={name === current}
              onClick={() => {
                panel.current?.hidePopover()
                if (current !== name) select(name)
              }}>
              {labels[name]} <span aria-hidden>{current === name ? '✓' : '↗'}</span>
            </button>)}
          </section>)}
      </nav>
    </div>
  </>
}
