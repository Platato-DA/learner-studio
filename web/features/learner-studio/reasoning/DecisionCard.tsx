import { useLayoutEffect, useRef, type RefObject } from 'react'
import { isImeComposing } from '@/lib/composer-keyboard'
import type { LabArtifact, LabRule } from '@/lib/reasoning-labs-api'
import { methodsFor, questionParts, type LabCopy } from './copy'
import styles from './workbench.module.css'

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
  const choices = a.kind === 'logic' ? [t.matches, t.contradicts, t.unsure]
    : a.kind === 'causation' ? [t.yes, t.no] : [t.lower, t.same, t.higher]
  const classic = a.kind === 'trip' || a.kind === 'grid' || a.kind === 'logic'
  const numeric = !classic && !source && a.kind !== 'causation'
  const integer = a.kind === 'precision'
  const valid = numeric ? (integer ? /^-?\d+(?:\.\d+)?$/ : /^(?:\d+\/[1-9]\d*|\d+(?:\.\d+)?|\.\d+)$/).test(answer.trim()) : !!answer
  const methods = methodsFor(a)
  const keys = shown ? methods : choices
  return <div className={styles.decision} onKeyDown={event => {
    if (source || (numeric && !shown) || event.repeat || event.altKey || event.metaKey || event.ctrlKey || isImeComposing(event)) return
    const key = keys[Number(event.key) - 1]
    if (!key) return
    event.preventDefault()
    if (shown) revise(key as LabRule)
    else setAnswer(key)
  }}>
    <h2 ref={canRevise ? undefined : result} tabIndex={-1} className={classic || source ? undefined : styles.question}>{questionParts(a)[0]}</h2>
    {shown && !source && answer && <p>{t.predict} · {answer}</p>}
    {!shown && a.allowed.includes('predict') && (source ?
      <label>{t.recall}
        <input value={answer} maxLength={560} placeholder={t.optional} autoComplete="off"
          onChange={event => setAnswer(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && !event.repeat && !isImeComposing(event)) reveal()
          }} />
      </label> : numeric ?
      <label className={styles.number}>{t.predict}
        {integer && <span>{t.testOrder}</span>}
        <input type="text" autoComplete="off" maxLength={40} value={answer}
          inputMode={integer ? 'decimal' : 'text'} placeholder={integer ? t.numberHint : t.fractionHint}
          onChange={e => setAnswer(e.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && valid && !event.repeat && !isImeComposing(event)) reveal()
          }} />
      </label> :
      <div role="group" aria-label={t.predict} className={styles.choices}>
        {a.kind !== 'logic' && a.kind !== 'causation' && <p>{t.guess}</p>}
        {choices.map((label, index) => <button type="button" key={label} aria-pressed={answer === label}
          aria-keyshortcuts={String(index + 1)} onClick={() => setAnswer(label)}>
          <kbd aria-hidden>{index + 1}</kbd>{label}
        </button>)}
      </div>)}
    {!shown && a.allowed.includes('reveal') && <div className={styles.actions}>
      <button type="button" className={styles.primary} disabled={!source && !valid} onClick={reveal}>
        {source ? t.compare : t.reveal}
      </button>
      {!source && <button type="button" onClick={() => { setAnswer(''); reveal() }}>{t.explain}</button>}
    </div>}
    {canRevise && <>
      <div role="group" aria-label={t.revise} className={styles.choices}>
        <h3 ref={result} tabIndex={-1}>{t.revise}</h3>
        {methods.map((method, i) => <button type="button" key={method} aria-pressed={(a.rule_ref ?? (classic ? null : methods[0])) === method}
          aria-keyshortcuts={String(i + 1)} onClick={() => revise(method)}>
          <kbd aria-hidden>{i + 1}</kbd>{t[method]}
        </button>)}
      </div>
      {classic && <button type="button" onClick={() => revise(null)}>{t.neither}</button>}
    </>}
  </div>
}
