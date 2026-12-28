import { useRef, type RefObject } from 'react'
import { groups, type PackId } from '@/lib/reasoning-packs'
import { entryCopy } from '../launch/entry-copy'
import { useSpaceCopy } from '../space-copy'
import styles from './workbench.module.css'

export function PackPicker({ current, select, disabled, trigger }: {
  current: PackId
  select: (id: PackId) => void
  disabled: boolean
  trigger: RefObject<HTMLButtonElement | null>
}) {
  const labels = entryCopy[useSpaceCopy().language]
  const panel = useRef<HTMLDialogElement>(null)
  return <>
    <button ref={trigger} type="button" className={styles.explore} aria-haspopup="dialog" disabled={disabled}
      onClick={event => {
        // Give showModal a return target even on browsers that don't focus clicked buttons.
        event.currentTarget.focus({ preventScroll: true })
        panel.current?.showModal()
      }}>
      <svg aria-hidden width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
        <path d="M1 1h5v5H1zM10 1h5v5h-5zM1 10h5v5H1zM10 10h5v5h-5z" />
      </svg>
      {labels.explore}
    </button>
    <dialog ref={panel} aria-label={labels.explore} className={styles.picker}
      onCancel={event => event.stopPropagation()}
      onClick={event => {
        if (event.target !== event.currentTarget) return
        const { left, right, top, bottom } = event.currentTarget.getBoundingClientRect()
        if (event.clientX < left || event.clientX >= right || event.clientY < top || event.clientY >= bottom) {
          event.currentTarget.close()
        }
      }}
      onKeyDown={event => {
        if (event.key !== 'Tab' || event.defaultPrevented) return
        const buttons = event.currentTarget.querySelectorAll('button')
        const first = buttons[0]
        const last = buttons[buttons.length - 1]
        // Clicking the title or padding focuses the dialog itself.
        const edge = event.shiftKey ? first : last
        if (event.target !== event.currentTarget && event.target !== edge) return
        event.preventDefault()
        const next = event.shiftKey ? last : first
        next.focus()
      }}>
      <div>
        <h2>{labels.explore}</h2>
        <button type="button" aria-label={labels.closeList} onClick={() => panel.current?.close()}>×</button>
      </div>
      <nav aria-label={labels.explore}>
        {Object.entries(groups).map(([key, names]) =>
          <section key={key}>
            <h3>{labels[key as keyof typeof groups]}</h3>
            {names.map(name => <button type="button" key={name} aria-current={name === current}
              onClick={() => {
                panel.current?.close()
                if (current !== name) select(name)
              }}>
              {labels[name]} <span aria-hidden>{current === name ? '✓' : '↗'}</span>
            </button>)}
          </section>)}
      </nav>
    </dialog>
  </>
}
