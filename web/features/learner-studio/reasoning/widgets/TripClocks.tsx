import { useRef, useState, type PointerEvent } from 'react'
import type { LabArtifact, LabChange } from '@/lib/reasoning-labs-api'
import type { LabCopy } from '../copy'
import styles from '../workbench.module.css'

type Trip = Extract<LabArtifact, { kind: 'trip' }>
const home = 36
const old = 344
const turn = 498

export default function TripClocks({ artifact: a, copy: t, onChange }: {
  artifact: Trip; copy: LabCopy; onChange: (change: LabChange) => void
}) {
  const [position, setPosition] = useState<number | null>(null)
  const dragging = useRef<number | null>(null)
  const end = position ?? (a.change === 'home' ? home : old)
  const stop = end < (home + old) / 2 ? 'home' : 'equal_time'
  const result = position === null ? a.comparison : undefined
  const d = result?.derived
  function move(event: PointerEvent<SVGGElement>) {
    const box = event.currentTarget.ownerSVGElement!.getBoundingClientRect()
    return Math.max(home, Math.min(old, (event.clientX - box.left) * 534 / box.width))
  }
  return <>
    <div className={styles.pair}>
      {[t.outbound, t.inbound].map((label, i) => <div key={label}>
        <p>{label} · {i ? a.view.backKmh : a.view.outKmh} {'km/h'}</p>
        <div className={styles.clock}>
          <svg viewBox="0 0 44 44" aria-hidden>
            <circle cx="22" cy="22" r="19" fill="none" stroke="currentColor" strokeWidth="2"/>
            <path d="M22 7V22" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>
            {(d || !i) && <path d="M22 22V11" stroke="currentColor" strokeWidth="3" strokeLinecap="round"
              transform={'rotate(' + Number(d?.hours[i] ?? a.view.outHours) * 30 + ' 22 22)'}/>}
          </svg>
          <strong>{d?.hours[i] ?? (i ? '?' : a.view.outHours)}</strong> {'h'}
        </div>
      </div>)}
    </div>
    <svg viewBox="0 0 534 148" className={styles.route}>
      <g textAnchor="middle" fill="currentColor">
        <text x={home} y="26">{t.house}</text>
        <text x={old} y="26">{t.stop}</text>
        <text x={528} y="26" textAnchor="end">{t.turn}</text>
      </g>
      <path d="M36 56H498" stroke="currentColor" strokeWidth="3"/>
      <circle cx={home} cy="56" r="7"/><circle cx={turn} cy="56" r="7"/>
      <path d="M335 62l9-16 9 16Z" stroke="currentColor" fill="var(--paper)" strokeWidth="2"/>
      <path d="M36 66V112H344V66" fill="none" stroke="currentColor" opacity=".5" strokeDasharray="4 6"/>
      <path d={'M498 56C534 56 534 112 498 112H' + end} stroke="var(--accent)" strokeWidth="4" fill="none"/>
      <g role="slider" aria-label={t.route} aria-valuemin={0} aria-valuemax={1}
        aria-valuenow={stop === 'home' ? 0 : 1} aria-valuetext={t[stop]} tabIndex={0}
        className={styles.handle} transform={'translate(' + end + ' 112)'}
        onKeyDown={event => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
          event.preventDefault()
          if (!event.repeat) onChange(['ArrowLeft', 'Home'].includes(event.key) ? 'home' : 'equal_time')
        }}
        onPointerDown={event => {
          if (event.button !== 0 || dragging.current !== null) return
          event.currentTarget.setPointerCapture(event.pointerId)
          dragging.current = event.pointerId
        }}
        onPointerMove={event => { if (dragging.current === event.pointerId) setPosition(move(event)) }}
        onPointerUp={event => {
          if (dragging.current !== event.pointerId) return
          dragging.current = null
          setPosition(null)
          onChange(move(event) < (home + old) / 2 ? 'home' : 'equal_time')
        }}
        onLostPointerCapture={() => { dragging.current = null; setPosition(null) }}>
        <circle r="28" fill="transparent"/><circle r="16" fill="var(--accent)"/>
        <path d="M4-7L-4 0l8 7" stroke="var(--paper)" strokeWidth="3" fill="none"/>
      </g>
    </svg>
    <div className={styles.actions}>
      {(['equal_time', 'home'] as const).map(change => <button type="button" key={change}
        aria-pressed={stop === change} onClick={() => onChange(change)}>{t[change]}</button>)}
    </div>
    {result && d ? <>
      <div className={styles.pair}>
        <div><p>{t[a.rule_ref ?? 'simple_mean']}</p><strong>{result.after[0]}</strong> {'km/h'}</div>
        <div><p>{t.total_rate}</p><strong>{result.after[1]}</strong> {'km/h'}
          <p>{d.total_km} {'km ÷'} {d.total_h} {'h'}</p>
        </div>
      </div>
      <p>{a.change === 'home' ? t.duration : t.equal}</p>
    </> : position === null ? <p className={styles.prompt}>{a.prompt}</p> : <p>{t.pending}</p>}
  </>
}
