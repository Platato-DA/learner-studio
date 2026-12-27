import { useState } from 'react'
import type { LabArtifact, LabChange } from '@/lib/reasoning-labs-api'
import type { LabCopy } from '../copy'
import styles from '../workbench.module.css'

export default function LogicWitness({ artifact: a, copy: t, onChange }: {
  artifact: Extract<LabArtifact, { kind: 'logic' }>; copy: LabCopy; onChange: (change: LabChange) => void
}) {
  const [original, setOriginal] = useState(false)
  const { view, comparison } = a
  const pair = original ? comparison?.before : comparison?.after
  const badge = original || view.badge
  const entered = original || view.entered
  const verdict = (value: boolean) => value ? '✓ ' + t.matches : '✕ ' + t.contradicts
  return <>
    <blockquote lang="en">{t.sentence}</blockquote>
    <div className={styles.person}>
      <svg viewBox="0 0 160 116" width="144" aria-hidden>
        <path d="M60 104V10H133V104M32 104H152" stroke="currentColor" strokeWidth="3" fill="none"/>
        <g transform={entered ? 'translate(98 0)' : 'translate(26 0)'}>
          <circle cx="0" cy="40" r="12"/>
          <rect x="-17" y="56" width="34" height="42" rx="12"/>
          {badge && <path d="M7 59l3 6 6 1-5 5 1 6-5-3-6 3 1-6-5-5 7-1Z" fill="var(--paper)"/>}
        </g>
      </svg>
      <p>{t.badge} · {Number(badge)}　{t.entered} · {Number(entered)}</p>
    </div>
    <div className={styles.actions}>
      <button type="button" aria-pressed={original} onClick={() => setOriginal(true)}>{t.bothTrue}</button>
      {(['stay_out', 'enter_without_badge'] as const).map(change =>
        <button type="button" key={change} aria-pressed={!original && a.change === change}
          onClick={() => { setOriginal(false); onChange(change) }}>{t[change]}</button>)}
    </div>
    {pair && comparison ? <>
      <div className={styles.pair}>
        <div><p>{a.rule_ref ? t.rewrite : t.candidate}</p>
          <strong>{a.rule_ref === 'iff' ? 'B ⇔ E' : a.rule_ref === 'necessary' ? 'E ⇒ B' : 'B ⇒ E'}</strong>
          <p data-conflict={!pair[0]}>{verdict(pair[0])}</p></div>
        <div><p>{t.original}</p><strong>{'E ⇒ B'}</strong><p data-conflict={!pair[1]}>{verdict(pair[1])}</p></div>
      </div>
      <table aria-label={t.matrix}>
        <thead><tr><th>{t.badge}</th><th>{t.entered}</th><th>{'B ⇒ E'}</th><th>{'E ⇒ B'}</th><th>{'B ⇔ E'}</th></tr></thead>
        <tbody>{comparison.derived.rows.map((row, i) =>
          <tr key={i} aria-current={row.entered === entered && row.badge === badge}>
            {[row.badge, row.entered, row.converse, row.necessary, row.iff].map((value, j) =>
              <td key={j}>{Number(value)}</td>)}
          </tr>)}</tbody>
      </table>
      <p>{t.logicHint}</p>
    </> : <p className={styles.prompt}>{a.prompt}</p>}
  </>
}
