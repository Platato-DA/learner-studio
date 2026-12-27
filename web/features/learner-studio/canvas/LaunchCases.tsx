import { useId } from 'react'
import { cases, entryCopy, type CaseId } from '../launch/entry-copy'
import { useSpaceCopy } from '../space-copy'
import styles from './canvas.module.css'

export function LaunchCases({ onLaunch }: { onLaunch: (id: CaseId) => void }) {
  const labels = entryCopy[useSpaceCopy().language]
  const pattern = useId()
  return <section className={styles.launch} aria-label={labels.launch}>
    <h2>{labels.launch}</h2>
    <div>
      {cases.map(id => <button type="button" id={'launch-' + id} key={id} onClick={() => onLaunch(id)}>
        <svg aria-hidden viewBox="0 0 80 32" width="80" height="32" fill="currentColor">
          {id === 'ride.home' ? <>
            <path d="M8 10H66Q79 17 66 24H36l5-5m-5 5 5 5" stroke="currentColor" strokeWidth="2" fill="none" />
            <circle cx="8" cy="10" r="4"/><circle cx="66" cy="10" r="4"/>
          </> : id === 'books.blue' ? <>
            <pattern id={pattern} width="3" height="3" patternUnits="userSpaceOnUse">
              <circle cx="1.5" cy="1.5" r="1"/>
            </pattern>
            <rect x="24" width="30" height="30" fill={'url(#' + pattern + ')'} />
          </> : <text x="40" y="23" textAnchor="middle" fontSize="20">{'E → B'}</text>}
        </svg>
        {labels[id]}
      </button>)}
    </div>
  </section>
}
