'use client'

import Link from 'next/link'
import { BookOpen, BookmarkPlus, CalendarDays, GraduationCap, Library, PenLine, Undo2 } from 'lucide-react'
import { useId, useState } from 'react'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import AnswerEvidenceMarkdown from '@/components/common/AnswerEvidenceMarkdown'
import { useTranslation } from 'react-i18next'
import { CourseCitationCards } from '@/features/chat/messages/CourseCitationCards'
import { courseAnswerSegments, courseEvidenceLabels } from '@/lib/course-citations'
import { CourseQuizCard } from '@/features/chat/messages/CourseQuizCard'
import { scopedUrl } from '@/lib/workspace-scope'
import type { StudyCourse } from '@/lib/courses-api'
import { CourseStudyPlan } from './CourseStudyPlan'
import { derivationSteps, type LearningCard } from './workbench-card'
import { type TeachingMode, useWorkbenchCopy } from './workbench-copy'

const outlineButton = 'inline-flex min-h-9 items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--card)] px-3 py-1.5 text-xs font-medium text-[var(--foreground)] hover:border-[var(--ring)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-50'

export function TeachingModeControl({ value, onChange, disabled }: {
  value: TeachingMode | null
  onChange: (mode: TeachingMode | null) => void
  disabled: boolean
}) {
  const copy = useWorkbenchCopy()
  return (
    <label className="flex w-full items-center justify-between gap-2 rounded-xl bg-[var(--muted)]/65 px-3 py-2 text-xs font-medium text-[var(--foreground)]">
      {copy.teachingMode}
      <select
        value={value ?? ''}
        onChange={event => onChange(event.target.value ? event.target.value as TeachingMode : null)}
        disabled={disabled}
        className="min-h-9 max-w-[70%] rounded-lg border border-[var(--border)] bg-[var(--card)] px-2 text-sm text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
      >
        <option value="">{copy.methodsDefault}</option>
        {Object.entries(copy.modes).map(([mode, label]) => <option key={mode} value={mode}>{label}</option>)}
      </select>
    </label>
  )
}

export function CourseLearningPanel({ course, card, workspaceId, streaming, hasMessages, onSaveNote, onAskAboutStep }: {
  course: StudyCourse
  card: LearningCard | null
  workspaceId: string
  streaming: boolean
  hasMessages: boolean
  onSaveNote: (card: LearningCard, text: string) => void
  onAskAboutStep?: (prompt: string) => void
}) {
  const copy = useWorkbenchCopy()
  const humanities = course.subject_family === 'humanities'
  const courseHref = `/courses/${encodeURIComponent(course.id)}${humanities ? '#materials' : ''}`
  const studyQuery = new URLSearchParams({ course: course.id })
  if (card?.primaryPoint?.materialId) {
    studyQuery.set('point', card.primaryPoint.pointId)
    studyQuery.set('material', card.primaryPoint.materialId)
    if (card.primaryPoint.version) studyQuery.set('version', card.primaryPoint.version)
  }

  // Before the first answer there is no card to read. Keep the useful exits
  // available as one compact strip instead of letting an empty explanatory
  // panel claim most of a narrow two-column workspace.
  if (!card) {
    const emptyMessage = streaming ? copy.preparing : hasMessages ? copy.incomplete : copy.begin
    return (
      <section aria-label={copy.card} className="h-full overflow-y-auto bg-[var(--muted)]/20 px-3 py-3">
        <div className="rounded-xl border border-dashed border-[var(--border)] bg-[var(--card)] px-3.5 py-3 text-sm leading-6 text-[var(--muted-foreground)]">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <div className="min-w-0 flex-1 basis-48">
              <h2 className="font-serif text-[15px] font-semibold text-[var(--foreground)]">{copy.card}</h2>
              <p role={streaming ? 'status' : undefined} className="mt-0.5 text-xs leading-5">{emptyMessage}</p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-1.5">
              <Link href={scopedUrl(`/studio/study?${studyQuery}`, workspaceId)} className={outlineButton}><BookOpen size={14} aria-hidden />{copy.studyPage}</Link>
              <Link href={scopedUrl(courseHref, workspaceId)} className={outlineButton}><Library size={14} aria-hidden />{humanities ? copy.sourceAnalysis : copy.materials}</Link>
            </div>
          </div>
        </div>
      </section>
    )
  }

  return (
    <section aria-label={copy.card} className="h-full overflow-y-auto bg-[var(--muted)]/20 px-4 py-5 sm:px-6 lg:py-6">
      <div className="mx-auto max-w-[800px] space-y-4">
        <header className="studio-hero p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1 basis-[10rem]">
              <p className="break-words text-xs font-medium text-[var(--muted-foreground)]">{course.name}</p>
              <h2 className="mt-1 break-words font-serif text-2xl font-semibold tracking-tight text-[var(--foreground)] sm:text-3xl">{card?.title || copy.card}</h2>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link href={scopedUrl(`/studio/study?${studyQuery}`, workspaceId)} className={outlineButton}><BookOpen size={15} aria-hidden />{copy.studyPage}</Link>
              <Link href={scopedUrl(courseHref, workspaceId)} className={outlineButton}><Library size={15} aria-hidden />{humanities ? copy.sourceAnalysis : copy.materials}</Link>
            </div>
          </div>
        </header>
        {card ? (
          <LearningAnswer key={`${course.id}:${card.answer.id ?? card.title}:${card.events[0]?.seq ?? ''}`} card={card} course={course} workspaceId={workspaceId} onSaveNote={onSaveNote} onAskAboutStep={onAskAboutStep} />
        ) : (
          <p role={streaming ? 'status' : undefined} className="rounded-2xl border border-dashed border-[var(--border)] bg-[var(--card)] px-5 py-7 text-sm leading-7 text-[var(--muted-foreground)]">
            {streaming ? copy.preparing : hasMessages ? copy.incomplete : copy.begin}
          </p>
        )}
      </div>
    </section>
  )
}

function LearningAnswer({ card, course, workspaceId, onSaveNote, onAskAboutStep }: {
  card: LearningCard
  course: StudyCourse
  workspaceId: string
  onSaveNote: (card: LearningCard, text: string) => void
  onAskAboutStep?: (prompt: string) => void
}) {
  const copy = useWorkbenchCopy()
  const { t } = useTranslation()
  const planId = useId()
  const [draft, setDraft] = useState(card.answer.content)
  const [editing, setEditing] = useState(false)
  const [planOpen, setPlanOpen] = useState(false)
  const [quizOpen, setQuizOpen] = useState(false)
  const changed = draft !== card.answer.content
  const primarySource = card.primaryPoint
  const basis = card.evidence.basis
  const basisLabel = basis === 'course' ? copy.grounded : basis === 'derived' ? copy.derived : basis === 'general' ? copy.general : basis === 'partial' ? copy.partial : copy.gap

  return (
    <>
      <article className="studio-card p-5 sm:p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-serif text-xl font-semibold">{copy.explanation}</h3>
            <span className="rounded-full bg-[var(--muted)] px-2.5 py-1.5 text-xs font-medium text-[var(--muted-foreground)]">
              {changed ? copy.ownEdit : basisLabel}
            </span>
          </div>
          <div className="flex flex-wrap gap-2">
            {changed && <button type="button" className={outlineButton} onClick={() => { setDraft(card.answer.content); setEditing(false) }}><Undo2 size={14} aria-hidden />{copy.undo}</button>}
            <button type="button" className={outlineButton} onClick={() => setEditing(value => !value)}><PenLine size={14} aria-hidden />{editing ? copy.preview : copy.edit}</button>
          </div>
        </div>
        {editing ? (
          <textarea aria-label={copy.edit} rows={9} maxLength={80_000} value={draft} onChange={event => setDraft(event.target.value)} className="w-full resize-y rounded-xl border border-[var(--border)] bg-[var(--background)] p-3 text-sm leading-7 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" />
        ) : (
          <AnswerEvidenceMarkdown
            content={draft}
            segments={courseAnswerSegments(card.events)}
            labels={courseEvidenceLabels(t)}
            allowHtml={false}
            enableImages={false}
            enableMermaid={false}
          />
        )}
        {basis === 'general' ? <p className="mt-4 text-xs leading-6 text-[var(--muted-foreground)]">{copy.guide}</p> : null}
        <div className="mt-5 flex flex-wrap gap-2 border-t border-[var(--border)] pt-4">
          <button type="button" disabled={!draft.trim()} className={outlineButton} onClick={() => onSaveNote(card, draft)}><BookmarkPlus size={15} aria-hidden />{copy.save}</button>
          <button type="button" aria-controls={planId} aria-expanded={planOpen} className={outlineButton} onClick={() => setPlanOpen(open => !open)}><CalendarDays size={15} aria-hidden />{copy.plan}</button>
          {primarySource?.materialId && <button type="button" className={outlineButton} onClick={() => setQuizOpen(true)}><GraduationCap size={15} aria-hidden />{copy.quiz}</button>}
        </div>
      </article>
      {course.subject_family === 'stem' && <MathLearningSteps card={card} onAskAboutStep={onAskAboutStep} />}
      {basis !== 'general' ? (
        <section className="studio-card p-5 sm:p-6">
          <h3 className="font-serif text-xl font-semibold">{changed ? copy.originalAnswerSources : copy.originalSources}</h3>
          <CourseCitationCards courseId={course.id} events={card.events} />
        </section>
      ) : null}
      <div id={planId} hidden={!planOpen}>
        {planOpen && <CourseStudyPlan courseId={course.id} workspaceId={workspaceId} />}
      </div>
      {quizOpen && primarySource ? (
        <CourseQuizCard courseId={course.id} pointId={primarySource.pointId} materialId={primarySource.materialId} onClose={() => setQuizOpen(false)} />
      ) : null}
    </>
  )
}

function MathLearningSteps({ card, onAskAboutStep }: {
  card: LearningCard
  onAskAboutStep?: (prompt: string) => void
}) {
  const copy = useWorkbenchCopy()
  const steps = derivationSteps(card.answer.content)
  return (
    <section className="studio-card min-w-0 space-y-5 p-5 sm:p-6">
      {steps.length > 0 && (
        <div>
          <h3 className="font-serif text-xl font-semibold">{copy.derive}</h3>
          <ol className="mt-3 divide-y divide-[var(--border)]">
            {steps.map((step, index) => (
              <li key={index} className="flex min-w-0 items-start gap-3 py-3">
                <span aria-hidden="true" className="flex size-7 shrink-0 items-center justify-center rounded-full bg-[var(--muted)] text-xs font-semibold tabular-nums">{step.number}</span>
                <div className="min-w-0 flex-1 space-y-2 overflow-x-auto">
                  <MarkdownRenderer content={step.text} allowHtml={false} enableImages={false} enableCode={false} enableMermaid={false} />
                  {onAskAboutStep && <button type="button" className={outlineButton} aria-label={`${copy.whyStep} · ${step.number}`} onClick={() => onAskAboutStep(copy.stepQuestion(step.number, step.text))}>{copy.whyStep}</button>}
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}
      <div className="min-w-0">
        <h3 className="font-serif text-xl font-semibold">{copy.checks}</h3>
        {card.mathChecks.length === 0 ? (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-[var(--muted)] px-2.5 py-1 text-xs font-semibold text-[var(--muted-foreground)]">{copy.mathUnverified}</span>
            <p className="text-sm leading-6 text-[var(--muted-foreground)]">{copy.noMathCheck}</p>
          </div>
        ) : (
          <ul className="mt-3 space-y-2">
            {card.mathChecks.map((check, index) => (
              <li key={index} className="min-w-0 rounded-xl border border-[var(--border)] p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold">{copy.mathOperations[check.operation]}</span>
                  <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${check.status === 'verified' ? 'bg-emerald-100 text-emerald-900 dark:bg-emerald-900/60 dark:text-emerald-100' : 'bg-[var(--muted)] text-[var(--muted-foreground)]'}`}>
                    {check.status === 'verified' ? copy.mathVerified : copy.mathUnverified}
                  </span>
                </div>
                {check.input && <p className="mt-2 break-all font-mono text-xs text-[var(--muted-foreground)]">{check.input}</p>}
                {check.status === 'verified' && (
                  <div className="min-w-0 overflow-x-auto">
                    {check.equivalent !== undefined
                      ? <p className="mt-2 text-sm font-medium">{check.equivalent ? copy.equivalent : copy.notEquivalent}</p>
                      : check.latex && !check.latex.includes('$')
                        ? <MarkdownRenderer content={`$$\n${check.latex}\n$$`} allowHtml={false} enableImages={false} enableCode={false} enableMermaid={false} />
                        : check.result && <p className="mt-2 break-all font-mono text-sm">{check.result}</p>}
                    {check.scope && <p className="mt-2 text-xs text-[var(--muted-foreground)]">{copy.mathScopes[check.scope]}</p>}
                    {check.unit && <p className="mt-2 text-xs text-[var(--muted-foreground)]">{copy.resultUnit} <span className="font-mono">{check.unit}</span></p>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
