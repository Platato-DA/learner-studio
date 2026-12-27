import { useLayoutEffect, useRef, type RefObject } from 'react'
import { isImeComposing } from '@/lib/composer-keyboard'
import type { LabArtifact, LabRule } from '@/lib/reasoning-labs-api'
import type { LabCopy } from './copy'
import styles from './workbench.module.css'

const rules: Record<Exclude<LabArtifact['kind'], 'cloze'>, LabRule[]> = {
  trip: ['simple_mean', 'fixed_time', 'total_rate'],
  grid: ['reverse', 'given'],
  logic: ['converse', 'necessary', 'iff'],
}

interface Props {
  artifact: LabArtifact
  copy: LabCopy
  answer: string
  setAnswer: (answer: string) => void
  pendingFocus: RefObject<HTMLElement | null>
  reveal: () => void
  revise: (rule: LabRule | null) => void
}

export function DecisionCard({ artifact: a, copy: t, answer, setAnswer, pendingFocus, reveal: requestReveal, revise }: Props) {
  const source = a.kind === 'cloze'
  const shown = !!a.comparison
  const canRevise = shown && !source && a.allowed.includes('revise')
  const result = useRef<HTMLHeadingElement>(null)
  function reveal() {
    // The prediction controls disappear or become inert during the request.
    pendingFocus.current?.focus({ preventScroll: true })
    requestReveal()
  }
  useLayoutEffect(() => {
    if (shown && document.activeElement === pendingFocus.current) result.current?.focus()
  }, [shown, pendingFocus])
  const choices = a.kind === 'logic' ? [t.matches, t.contradicts, t.unsure] : [t.lower, t.same, t.higher]
  const methods = a.kind === 'cloze' ? [] : rules[a.kind]
  const keys = shown ? methods : choices
  return <div className={styles.decision} onKeyDown={event => {
    if (source || event.repeat || event.altKey || event.metaKey || event.ctrlKey || isImeComposing(event)) return
    const key = keys[Number(event.key) - 1]
    if (!key) return
    event.preventDefault()
    if (shown) revise(key as LabRule)
    else setAnswer(key)
  }}>
    <h2 ref={canRevise ? undefined : result} tabIndex={-1}>{a.prompt}</h2>
    {shown && !source && answer && <p>{t.predict} · {answer}</p>}
    {!shown && a.allowed.includes('predict') && (source ?
      <label>{t.recall}
        <input value={answer} maxLength={560} placeholder={t.optional} autoComplete="off"
          onChange={event => setAnswer(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && !event.repeat && !isImeComposing(event)) reveal()
          }} />
      </label> :
      <div role="group" aria-label={t.predict} className={styles.choices}>
        {a.kind !== 'logic' && <p>{t.guess}</p>}
        {choices.map((label, index) => <button type="button" key={label} aria-pressed={answer === label}
          aria-keyshortcuts={String(index + 1)} onClick={() => setAnswer(label)}>
          <kbd aria-hidden>{index + 1}</kbd>{label}
        </button>)}
      </div>)}
    {!shown && a.allowed.includes('reveal') && <div className={styles.actions}>
      <button type="button" className={styles.primary} disabled={!source && !answer} onClick={reveal}>
        {source ? t.compare : t.reveal}
      </button>
      {!source && <button type="button" onClick={() => { setAnswer(''); reveal() }}>{t.explain}</button>}
    </div>}
    {canRevise && <>
      <div role="group" aria-label={t.revise} className={styles.choices}>
        <h3 ref={result} tabIndex={-1}>{t.revise}</h3>
        {methods.map((method, i) => <button type="button" key={method} aria-pressed={a.rule_ref === method}
          aria-keyshortcuts={String(i + 1)} onClick={() => revise(method)}>
          <kbd aria-hidden>{i + 1}</kbd>{t[method]}
        </button>)}
      </div>
      <button type="button" onClick={() => revise(null)}>{t.neither}</button>
    </>}
  </div>
}
