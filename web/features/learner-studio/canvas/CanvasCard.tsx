'use client'

import { ArrowUpRight, MessageSquare, Scale, Sigma } from 'lucide-react'
import type { TaskCard } from '@/lib/task-board-api'
import type { SampleSpace } from '@/lib/sample-spaces-api'
import type { LearnerDoubt } from '@/lib/learner-doubts-api'
import { useStudioCopy } from '../copy'
import { useSpaceCopy } from '../space-copy'
import type { CanvasItem } from './canvas-store'
import styles from './canvas.module.css'

const IDEA_DOT = 'var(--accent)'
const DOUBT_DOT = 'var(--dot-doubt)'
const REVIEW_DOT = 'var(--dot-review)'
const TASK_DOT = 'var(--dot-task)'
const SAMPLE_DOT = 'var(--accent)'

/**
 * Shared card content for both views. The idea opener covers the card body
 * and sits alongside the question button in the accessibility tree.
 */
export function CanvasCard({
  item,
  courseName,
  statusColor,
  sampleOpening,
  onSampleOpen,
  onOpen,
  onAsk,
}: {
  item: CanvasItem
  courseName?: string
  statusColor?: string
  /** 'Opening…' state for the sample card's CTA. */
  sampleOpening?: boolean
  /** Fires the open-sample flow; the wrapper click reaches the same path. */
  onSampleOpen?: () => void
  onOpen?: (invoker: HTMLButtonElement) => void
  onAsk?: () => void
}) {
  const { copy, locale } = useStudioCopy()
  const { language, copy: ux } = useSpaceCopy()
  const day = new Intl.DateTimeFormat(locale, { month: 'short', day: 'numeric' })
  const ask = onAsk && (
    <button type="button" className={styles.cardAsk} data-card-ask
      aria-label={ux(`就「${item.title}」向助手提问`, `Ask about “${item.title}”`)}
      onClick={event => { event.stopPropagation(); onAsk() }}>
      <MessageSquare size={12} aria-hidden />{ux('向助手提问', 'Ask assistant')}
    </button>
  )

  if (item.entity === 'review') {
    const due = Number((item.payload as { due?: number })?.due ?? item.title) || 0
    return (
      <article className={styles.card}>
        <button type="button" data-idea-open className={styles.cardOpen} onClick={event => onOpen?.(event.currentTarget)}>
        <span className={styles.cardBody}>
          <span className={styles.cardBig}>{due}</span>
          <span role="heading" aria-level={3} className={styles.cardTitle}>{(item.payload as { source?: string }).source === 'manual' ? ux('我记录的题', 'My recorded questions') : ux('题库练习', 'Question-bank practice')}</span>
        </span>
        <span className={styles.cardFoot}>
          <span className={styles.cardDot} style={{ background: REVIEW_DOT }} />
          <span className={styles.cardSource}>{ux('去复习', 'Go to review')}</span>
        </span>
        </button>
      </article>
    )
  }

  if (item.entity === 'sample') {
    const sample = item.payload as SampleSpace
    const Icon = sample.subject_family === 'stem' ? Sigma : Scale
    return (
      <article className={`${styles.card} ${styles.sampleCard}`}>
        <div className={styles.cardBody}>
          <span className={styles.sampleIcon}><Icon size={17} aria-hidden /></span>
          <h3>{sample.title[language]}</h3>
          <p>{sample.description[language]}</p>
        </div>
        <div className={styles.cardFoot}>
          <span className={styles.cardDot} style={{ background: SAMPLE_DOT }} />
          <span className={styles.cardSource}>{copy.canvas.sample}</span>
          <button
            type="button"
            className={styles.sampleCta}
            disabled={sampleOpening}
            onClick={event => {
              event.stopPropagation()
              onSampleOpen?.()
            }}
          >
            {sampleOpening
              ? copy.canvas.openingSample
              : sample.course_id
                ? copy.canvas.continueSample
                : copy.canvas.openSample}
            <ArrowUpRight size={13} aria-hidden />
          </button>
        </div>
      </article>
    )
  }

  if (item.entity === 'doubt') {
    const source = (item.payload as LearnerDoubt).matches[0]
    return (
      <article className={styles.card}>
        <button type="button" data-idea-open className={styles.cardOpen} aria-haspopup="dialog"
          onClick={event => onOpen?.(event.currentTarget)}>
          <span className={styles.cardBody}>
            <span role="heading" aria-level={3} className={styles.cardTitle}>{item.title}</span>
            {source && <span className={styles.cardText}>{source.filename} · {copy.courseware.pageRef(source.page_kind, source.page)}</span>}
          </span>
          <span className={styles.cardFoot}>
            <span className={styles.cardDot} style={{ background: DOUBT_DOT }} />
            <span className={styles.cardSource}>{copy.canvas.doubt}{courseName ? ` · ${courseName}` : ''}</span>
          </span>
        </button>
        {ask}
      </article>
    )
  }

  const card = item.payload as TaskCard
  const kind = card.kind ?? (item.entity === 'idea' ? 'idea' : 'understand')
  const due = card.due_at ? new Date(card.due_at) : null
  return (
    <article className={styles.card}>
      <button type="button" data-idea-open className={styles.cardOpen}
        aria-label={item.entity === 'idea' ? ux(`打开灵感「${item.title}」`, `Open idea “${item.title}”`) : undefined}
        aria-haspopup={item.entity === 'idea' ? 'dialog' : undefined}
        onClick={event => onOpen?.(event.currentTarget)}>
      <span className={styles.cardBody}>
        <span role="heading" aria-level={3} className={styles.cardTitle}>{item.title}</span>
        {card.next_action || item.body ? <span className={styles.cardText}>{card.next_action || item.body}</span> : null}
      </span>
      <span className={styles.cardFoot}>
        <span
          className={styles.cardDot}
          style={{ background: item.entity === 'idea' ? IDEA_DOT : statusColor || TASK_DOT }}
        />
        <span className={styles.cardSource}>{copy.kinds[kind]}{courseName ? ` · ${courseName}` : ''}</span>
        {due && !Number.isNaN(due.valueOf()) && <span className={styles.cardTime}>{ux('截止', 'Due')} {day.format(due)}</span>}
      </span>
      </button>
      {ask}
    </article>
  )
}
