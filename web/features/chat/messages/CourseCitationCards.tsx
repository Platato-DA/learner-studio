'use client'

import { useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import Link from 'next/link'
import { BookOpen, FileText } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { scopedUrl } from '@/lib/workspace-scope'
import { useStudioCopy } from '@/features/learner-studio/copy'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { CourseCitationDialog, locationLabel } from '@/features/learner-studio/CourseCitationDialog'
import { CoursePractice } from '@/features/learner-studio/CoursePractice'
import Modal from '@/components/common/Modal'
import {
  collectCourseCitations,
  collectCourseGrounding,
  settledCourseEvidence,
  type ChatEventLike,
  type CourseCitation,
  type CourseGrounding,
} from '@/lib/course-citations'

export type { ChatEventLike } from '@/lib/course-citations'

export type StudyPassageNavigation = {
  conversationHref: string
  workspace: string
  navigate: (href: string) => void
  onOpenCitation?: (citation: CourseCitation) => void
}

/**
 * Citation chips for a course-bound answer. Each chip opens the passage it
 * cites: the quote the server copied out of the original, plus the page text
 * around it. A quote that no longer matches the stored file is never shown as
 * current — the reason replaces it and the page still opens.
 *
 * Sentences the turn marked as beyond the courseware are shown under their own
 * label, never inside the course answer, and a gap that stopped the answer
 * ends at the file that would close it.
 */
export function CourseCitationCards({
  courseId,
  events,
  answerId,
  studyNavigation,
}: {
  courseId?: string | null
  events: ChatEventLike[]
  answerId?: number
  studyNavigation?: StudyPassageNavigation
}) {
  const citations = useMemo(() => collectCourseCitations(events), [events])
  const settled = useMemo(() => settledCourseEvidence(events), [events])
  const grounding = useMemo(() => collectCourseGrounding(events), [events])
  const course = courseId?.trim() ?? ''
  if (!course || settled?.courseId && settled.courseId !== course) return null
  return <CourseCitationSources course={course} citations={citations} onOpenCitation={studyNavigation?.onOpenCitation}
    chat={{ answerId, studyNavigation, grounding }} />
}

export function CourseCitationSources({ course, citations, chat, onOpenCitation }: {
  course: string
  citations: CourseCitation[]
  chat?: { answerId?: number; studyNavigation?: StudyPassageNavigation; grounding: CourseGrounding }
  onOpenCitation?: (citation: CourseCitation) => void
}) {
  const { t } = useTranslation()
  const { copy } = useStudioCopy()
  const { copy: localize } = useSpaceCopy()
  const { answerId, studyNavigation, grounding } = chat ?? {}
  const [citation, setCitation] = useState<CourseCitation | null>(null)
  const [practice, setPractice] = useState<CourseCitation | null>(null)
  const [practiceSourceOpen, setPracticeSourceOpen] = useState(false)
  const practiceTrigger = useRef<HTMLButtonElement | null>(null)

  function openPractice(reference: CourseCitation, trigger: HTMLButtonElement) {
    practiceTrigger.current = trigger
    trigger.focus({ preventScroll: true })
    setPractice(reference)
  }

  function closePractice() {
    setPractice(null)
    setPracticeSourceOpen(false)
    const trigger = practiceTrigger.current
    requestAnimationFrame(() => {
      if (trigger?.isConnected && !trigger.closest('[inert]')) trigger.focus({ preventScroll: true })
    })
  }

  if (citations.length === 0 && !grounding?.supplements.length && !grounding?.withheld && !grounding?.notice) return null

  const point = citations.find(row => row.materialId && row.pointId.startsWith('kp_'))
  const original = citations.find(row => row.materialId && row.page && row.version)
  const practiceLabel = localize('练一道', 'Practise one question')
  const coursePath = `/courses/${encodeURIComponent(course)}`
  const readingQuery = original && new URLSearchParams({
    course, material: original.materialId, version: original.version, page: String(original.page),
  })
  const persistedAnswerId = answerId && Number.isSafeInteger(answerId) && answerId > 0 ? answerId : undefined
  if (readingQuery && persistedAnswerId && studyNavigation?.conversationHref) {
    const origin = new URL(studyNavigation.conversationHref, 'http://localhost')
    origin.searchParams.set('answer', String(persistedAnswerId))
    readingQuery.set('return', origin.pathname + origin.search)
  }
  const readingPath = readingQuery ? scopedUrl(`/studio/study?${readingQuery}`, studyNavigation?.workspace) : ''
  const actionClass = 'inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-[var(--border)] px-2.5 text-xs hover:bg-[var(--muted)]'
  return (
    <>
      {citations.length > 0 && <p className="mt-2 text-xs text-[var(--muted-foreground)]">{localize('查看原文', 'View source')}</p>}
      <div className='mt-3 flex flex-wrap items-center gap-1.5'>
        {citations.map(citation => {
          const name = citation.title || copy.courseware.title
          const location = locationLabel(copy.courseware, citation.pageKind, citation.page)
          return (
            <button
              key={JSON.stringify([citation.pointId, citation.materialId, citation.version, citation.page])}
              type='button'
              onClick={event => {
                event.currentTarget.focus({ preventScroll: true })
                if (onOpenCitation) onOpenCitation(citation)
                else setCitation({ ...citation })
              }}
              aria-haspopup={onOpenCitation ? undefined : 'dialog'}
              aria-label={
                location
                  ? t('Open {{title}} at {{location}}', { title: name, location })
                  : name
              }
              className='inline-flex min-h-8 [@media(pointer:coarse)]:min-h-11 max-w-[min(100%,22rem)] items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--card)] px-2.5 py-1 text-left text-[12px] leading-5 text-[var(--muted-foreground)] transition-colors hover:border-[var(--ring)] hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]'
            >
              <FileText className='h-3.5 w-3.5 shrink-0' aria-hidden />
              <span className='min-w-0 truncate'>{name}</span>
              {location ? (
                <span className='shrink-0 tabular-nums opacity-70'>{location}</span>
              ) : null}
            </button>
          )
        })}
      </div>

      {chat && citations.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">
        {point
          ? <button type="button" className={actionClass}
            onClick={event => openPractice(point, event.currentTarget)}>{practiceLabel}</button>
          : <Link href={scopedUrl(coursePath + '#points')} className={actionClass}>{localize('选择知识点练习', 'Choose a topic to practise')}</Link>}
        {readingPath && <Link href={readingPath} className={actionClass}
          data-turn-key={persistedAnswerId ? `citation-${persistedAnswerId}` : undefined}
          onNavigate={studyNavigation ? event => {
            event.preventDefault()
            studyNavigation.navigate(readingPath)
          } : undefined}><BookOpen size={13} aria-hidden />{localize('一起读这段', 'Study this passage')}</Link>}
        <Link href={scopedUrl(`/studio?doubt_course=${encodeURIComponent(course)}#studio-doubts`)} className={actionClass}>{localize('记下疑问', 'Record a question')}</Link>
        <Link href={scopedUrl(`/studio/plan?course=${encodeURIComponent(course)}`)} className={actionClass}>{localize('预览复习安排', 'Preview review plan')}</Link>
      </div>}
      {practice && createPortal(
        <Modal isOpen title={practiceLabel} suspended={practiceSourceOpen} onClose={closePractice}>
          <div className="p-4">
            <CoursePractice courseId={course} pointId={practice.pointId} materialId={practice.materialId}
              version={practice.version || undefined} onSourceOpenChange={setPracticeSourceOpen} />
          </div>
        </Modal>, document.body
      )}

      {grounding && grounding.supplements.length > 0 ? (
        <div className='mt-2 space-y-1'>
          <p className='text-[11px] font-medium uppercase tracking-wide text-[var(--muted-foreground)]'>
            {copy.courseware.supplement}
          </p>
          {grounding.supplements.map(item => (
            <p key={item} className='whitespace-pre-wrap text-sm leading-7 text-[var(--muted-foreground)]'>
              {item}
            </p>
          ))}
        </div>
      ) : null}

      {grounding && (grounding.withheld > 0 || grounding.notice === 'withheld_content') ? (
        <p data-grounding-notice="withheld" role="status" className='mt-2 rounded-lg border border-[var(--warning)]/40 bg-[var(--warning-surface)] px-3 py-2 text-xs leading-6 text-[var(--warning-foreground)]'>
          {t('Some of this reply could not be checked against the current handout and was not shown; only verified content is displayed.')}
        </p>
      ) : null}

      {!onOpenCitation && <CourseCitationDialog course={course} citation={citation} citations={citations} exactLocation={!chat}
        workspace={studyNavigation?.workspace} onClose={() => setCitation(null)} suspended={Boolean(practice)}
        onNavigate={next => setCitation({ ...next })}
        onPractise={chat && citation?.pointId.startsWith('kp_') ? openPractice : undefined} />}
    </>
  )
}
