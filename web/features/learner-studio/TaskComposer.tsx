'use client'

import { useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { ArrowRight } from 'lucide-react'
import type { StudyCourse } from '@/lib/courses-api'
import { createTaskCard, type LearnerTaskKind, type TaskBoard } from '@/lib/task-board-api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { deadlineToIso, localDeadlineIssue, createdLearnerTask, LEARNER_TASK_KINDS } from '@/lib/learner-studio'
import { useSpaceCopy } from './space-copy'
import { useStudioCopy } from './copy'
import { fieldClass, KindIcon, primaryClass, useAccountEpoch } from './shared'

type TaskComposerProps = { board: TaskBoard | null; courses: StudyCourse[]; initialKind?: LearnerTaskKind; initialCourseId?: string; initialDate?: string; courseLoading?: boolean }

export function TaskComposer(props: TaskComposerProps) {
  const accountEpoch = useAccountEpoch()
  return <TaskComposerForm key={accountEpoch} {...props} />
}

function TaskComposerForm({ board, courses, initialKind = 'understand', initialCourseId = '', initialDate = '', courseLoading = false }: TaskComposerProps) {
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const [date, setDate] = useState(initialDate)
  const [dateBadInput, setDateBadInput] = useState(false)
  const [dateAttempts, setDateAttempts] = useState(0)
  const dateInput = useRef<HTMLInputElement>(null)
  const [step, setStep] = useState('')
  const router = useRouter()
  const [kind, setKind] = useState<LearnerTaskKind>(initialKind)
  const [goal, setGoal] = useState('')
  const [courseOverride, setCourseOverride] = useState<string | null>(null)
  const submitting = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [savedWithoutLink, setSavedWithoutLink] = useState(false)
  const activeCourses = courses.filter(item => item.status !== 'archived')
  const requestedCourse = courseOverride ?? initialCourseId
  const course = activeCourses.some(item => item.id === requestedCourse) ? requestedCourse : ''
  const awaitingCourse = Boolean(initialCourseId && courseLoading)
  const dateIssue = localDeadlineIssue(date, dateBadInput)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!goal.trim() || submitting.current || !board || savedWithoutLink || awaitingCourse) return
    if (dateIssue) {
      // Re-announce the alert and return the learner to the field that blocks creation.
      setDateAttempts(value => value + 1)
      const focusDate = () => dateInput.current?.focus()
      focusDate()
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(focusDate)
      return
    }
    submitting.current = true
    setBusy(true)
    setError('')
    const clean = goal.trim()
    const title = clean.split('\n')[0].slice(0, 160)
    const workspace = activeWorkspaceId()
    const accountEpoch = recoveryPrincipalEpoch()
    try {
      const next = await createTaskCard(title, { kind, course_id: course, note: clean === title ? '' : clean, workspace_id: workspace || null, ...(date ? { due_at: deadlineToIso(date) } : {}), ...(step.trim() ? { next_action: step.trim() } : {}) })
      if (accountEpoch !== recoveryPrincipalEpoch() || workspace !== activeWorkspaceId()) return
      const created = createdLearnerTask(board, next)
      if (!created) {
        setSavedWithoutLink(true)
        setError(copy.createReceiptFailure)
        return
      }
      router.push(scopedUrl(`/tasks/${encodeURIComponent(created.id)}`, created.workspace_id ?? ''))
    } catch {
      setError(copy.createFailure)
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  return <form noValidate onSubmit={submit} aria-busy={busy} className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-6">
    <div role="group" aria-label={copy.direction} className="mb-5 flex flex-wrap gap-2">
      {LEARNER_TASK_KINDS.map(value => <button key={value} type="button" aria-pressed={kind === value} disabled={busy} onClick={() => setKind(value)} className={`motion-press inline-flex min-h-11 items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] ${kind === value ? 'bg-[var(--primary)]/10 font-medium text-[var(--primary)]' : 'text-[var(--muted-foreground)] hover:bg-[var(--muted)]/60'}`}><KindIcon kind={value} size={15} />{copy.kinds[value]}</button>)}
    </div>
    <label className="block text-sm font-medium" htmlFor="studio-new-goal">{copy.goal}</label>
    <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{copy.kindDescriptions[kind]}</p>
    <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{ux('选择「推进课业」（课程作业／论文）类型创建任务后，可在任务详情页打开 6 阶段写作工作台。', 'Create a task as Coursework (assignments and papers) to open the six-stage writing workbench from the task page.')}</p>
    <textarea id="studio-new-goal" rows={3} value={goal} maxLength={2000} disabled={busy || savedWithoutLink} onChange={event => setGoal(event.target.value)} placeholder={copy.placeholders[kind]} className={`${fieldClass} mt-3 resize-y text-base leading-7`} />
    <details className="mt-3" open={initialDate ? true : undefined}>
      <summary className="w-fit cursor-pointer text-sm">{ux('日期与下一步', 'Date and next step')}</summary>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        <label className="text-sm">{ux('截止日期（可选）', 'Due date (optional)')}<input ref={dateInput} type="date" min="2000-01-01" max="2100-12-31" className={fieldClass} defaultValue={initialDate} disabled={busy} aria-invalid={Boolean(dateIssue)} aria-describedby={dateIssue ? 'task-composer-date-error' : undefined} onChange={event => {
          const badInput = event.currentTarget.validity.badInput
          setDateBadInput(badInput)
          if (!badInput) setDate(event.target.value)
        }} /></label>
        <label className="text-sm">{copy.next}<input className={fieldClass} maxLength={1000} value={step} disabled={busy} onChange={event => setStep(event.target.value)} /></label>
      </div>
      {dateIssue && <p key={`${dateIssue}-${dateAttempts}`} id="task-composer-date-error" role="alert" className="text-sm text-[var(--destructive)]">{dateIssue === 'year_range' ? ux('年份需在 2000 至 2100 年之间，请选择有效日期。', 'Enter a date between 2000 and 2100.') : ux('请输入真实存在的有效日期（如 2 月没有 30 日）。', 'Enter a real calendar date (February has no 30th).')}</p>}
    </details>
    <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      {awaitingCourse ? <p role="status" className="text-sm text-[var(--muted-foreground)]">{copy.loading}</p> : activeCourses.length > 0 && (
        <label className="block min-w-0 flex-1 text-xs text-[var(--muted-foreground)] sm:max-w-xs">{copy.courseOptional}<select value={course} onChange={event => setCourseOverride(event.target.value)} disabled={busy} className={`${fieldClass} mt-1.5`}><option value="">{copy.noCourse}</option>{activeCourses.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      )}
      <button type="submit" disabled={!goal.trim() || busy || !board || savedWithoutLink || awaitingCourse} className={`${primaryClass} self-end sm:ml-auto`}>{busy ? copy.creating : copy.create}<ArrowRight size={16} aria-hidden /></button>
    </div>
    {error && <p role="alert" className="mt-4 text-sm leading-6 text-[var(--destructive)]">{error}</p>}
  </form>
}
