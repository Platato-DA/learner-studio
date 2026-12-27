import { useState } from 'react'
import type { LabArtifact, LabChange } from '@/lib/reasoning-labs-api'
import type { LabCopy } from '../copy'
import styles from '../workbench.module.css'

export default function FrequencyGrid({ artifact: a, copy: t, onChange }: {
  artifact: Extract<LabArtifact, { kind: 'grid' }>; copy: LabCopy; onChange: (change: LabChange) => void
}) {
  const { view: v, comparison: result } = a
  const [original, setOriginal] = useState(false)
  const swap = a.change === 'swap_given'
  const blueCount = original && !swap ? v.blueBefore : v.blueAfter
  const byStars = swap && !original
  const d = result?.derived
  return <>
    <div className={styles.books}>
      <div className={styles.grid} aria-hidden>
        {Array.from({ length: v.total }, (_, i) => {
          // Fixed shelves: starred first, then the unstarred books in cover-change order.
          const star = i < v.starred
          const blue = star ? i < v.both : i - v.starred < blueCount - v.both
          return <span key={i} data-blue={blue} data-dim={!(byStars ? star : blue)}>{star && '★'}</span>
        })}
      </div>
      <div>
        <p>{t.star} · {v.starred}</p>
        <p>{t.blue} · {blueCount}</p>
        <p>{t.both} · {v.both}</p>
        <div className={styles.actions}>
          <button type="button" aria-pressed={original} onClick={() => setOriginal(true)}>{t.before}</button>
          <button type="button" aria-pressed={!original && !swap} onClick={() => {
            setOriginal(false)
            onChange('grow_blue')
          }}>{t.grow_blue}</button>
          <button type="button" aria-pressed={swap && !original} onClick={() => {
            setOriginal(false)
            onChange(swap ? 'grow_blue' : 'swap_given')
          }}>{t.swap_given}</button>
        </div>
      </div>
    </div>
    {result && d ? <>
      <div className={styles.pair}>
        <div><p>{t.before}</p><strong>{d.numerator}/{v[swap ? 'blueAfter' : 'blueBefore']}</strong></div>
        <div><p>{t.after}</p><strong>{d.numerator}/{d.denominator}</strong></div>
      </div>
      <p>{t[a.rule_ref ?? 'reverse']} · {result.after[0]}　{t.reference} · {result.after[1]}</p>
      <table aria-label={t.books}>
        <thead><tr><th>{t.books}</th><th>{t.before}</th><th>{t.after}</th></tr></thead>
        <tbody>{[t.both, t.blueOnly, t.starOnly, t.other].map((name, i) =>
          <tr key={name}><th scope="row">{name}</th><td>{d.cells_before[i]}</td><td>{d.cells_after[i]}</td></tr>)}</tbody>
      </table>
      <p>{t.fraction}</p>
    </> : <p className={styles.prompt}>{a.prompt}</p>}
  </>
}
