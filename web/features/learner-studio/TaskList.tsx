'use client'

import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { ChevronDown, Plus } from 'lucide-react'
import { useTaskBoard } from '@/lib/task-board-store'
import { getTaskSuggestions } from '@/lib/task-board-api'
import { LEARNER_TASK_KINDS, validLocalDeadline, orderedLearnerTasks, normalizeLearnerTask } from '@/lib/learner-studio'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { useStudioCopy } from './copy'
import { fieldClass, primaryClass, secondaryClass, StudioFrame, TaskLoadState, TaskSummary, useStudioCourses } from './shared'
import { TaskComposer } from './TaskComposer'
import { TaskSectionTabs } from './TaskSectionTabs'
import { useSpaceCopy } from './space-copy'

const UNCATEGORIZED = '__none__'

export function TaskList() {
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const query = useSearchParams()
  const requestedKind = query.get('kind')
  const initialKind = LEARNER_TASK_KINDS.find(value => value === requestedKind)
  const initialCourseId = query.get('course') ?? ''
  const requestedDate = query.get('date') || ''
  const initialDate = validLocalDeadline(requestedDate) ? requestedDate : ''
  const { board, error } = useTaskBoard()
  const courseState = useStudioCourses()
  const [composerChoice, setComposerChoice] = useState<boolean | null>(null)
  const [search, setSearch] = useState('')
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const [course, setCourse] = useState(initialCourseId)
  const scope = activeWorkspaceId()
  const [archived, setArchived] = useState(false)
  const composerOpen = composerChoice ?? Boolean(initialKind || initialCourseId || initialDate || board?.cards.length === 0)
  const courseNames = new Map(courseState.courses.map(item => [item.id, item.name]))
  const archivedCards = useMemo(() => board?.cards.filter(card => card.archived) ?? [], [board])
  const cards = useMemo(
    () => archived ? archivedCards.map(normalizeLearnerTask) : orderedLearnerTasks(board?.cards ?? []),
    [archived, archivedCards, board],
  )
  const searchTerm = search.trim().toLocaleLowerCase()
  const tasks = useMemo(() => cards.filter(task =>
    (!kind || task.kind === kind) &&
    (!status || task.status === status) &&
    (course === UNCATEGORIZED
      ? !task.course_id && (task.workspace_id ?? '') === scope
      : !course || (task.course_id === course && (task.workspace_id ?? '') === scope)) &&
    (!searchTerm || `${task.title}\n${task.note}\n${task.next_action}`.toLocaleLowerCase().includes(searchTerm))
  ), [cards, kind, status, course, searchTerm, scope])
  const filtered = Boolean(searchTerm || kind || status || course)

  const [pendingOnly, setPendingOnly] = useState(false)
  const pendingBase = useMemo(() => cards.filter(task => task.status !== 'done' && !task.archived), [cards])
  const pendingKey = useMemo(
    () => pendingBase.map(task => `${task.id}:${task.updated_at}`).join('|'),
    [pendingBase],
  )
  const [pendingResult, setPendingResult] = useState<{
    key: string
    value: { ids: string[]; incomplete: boolean }
  } | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    if (!pendingBase.length) return () => controller.abort()
    async function load() {
      const ids: string[] = []
      let incomplete = false
      // Same lazy read as the course board: batched so a long list doesn't
      // tie up every browser socket, aborted when the filters change.
      for (let start = 0; start < pendingBase.length && !controller.signal.aborted; start += 5) {
        const group = await Promise.allSettled(pendingBase.slice(start, start + 5).map(async task => {
          const { items } = await getTaskSuggestions(task.id, controller.signal)
          return items.some(item => item.task_id === task.id && !item.applied_updated_at &&
            item.expected_updated_at === task.updated_at) ? task.id : ''
        }))
        for (const result of group) {
          if (result.status === 'rejected') incomplete = true
          else if (result.value) ids.push(result.value)
        }
      }
      if (!controller.signal.aborted) {
        setPendingResult({ key: pendingKey, value: { ids, incomplete } })
      }
    }
    void load()
    return () => controller.abort()
  }, [pendingBase, pendingKey])
  const pending = pendingResult?.key === pendingKey ? pendingResult.value : null
  const pendingIds = new Set(pending?.ids ?? [])
  const visible = pendingOnly ? tasks.filter(task => pendingIds.has(task.id)) : tasks

  function clearFilters() {
    setSearch('')
    setKind('')
    setStatus('')
    setCourse('')
    setPendingOnly(false)
  }

  return <StudioFrame>
    <TaskSectionTabs active="tasks" className="mb-5" />
    <header className="mb-5 flex flex-wrap items-center justify-between gap-3">
      <h1 className="font-serif text-3xl font-semibold tracking-tight">{copy.tasks}</h1>
      <button type="button" aria-expanded={composerOpen} aria-controls="new-task-form"
        onClick={() => setComposerChoice(!composerOpen)} className={composerOpen ? secondaryClass : primaryClass}>
        {composerOpen ? ux('收起新建表单', 'Close task form') : <><Plus size={16} aria-hidden />{copy.newTask}</>}
      </button>
    </header>
    <div id="new-task-form" hidden={!composerOpen} className="mb-6">
      {!board?.cards.length && <p className="mb-3 max-w-2xl text-sm leading-7 text-[var(--muted-foreground)]">{copy.noTasksBody}</p>}
      <TaskComposer key={JSON.stringify([initialKind, initialCourseId, initialDate])} initialDate={initialDate} board={board} courses={courseState.courses} initialKind={initialKind} initialCourseId={initialCourseId}
        courseLoading={courseState.loading} />
      {courseState.error && <p role="status" className="mt-3 text-sm text-[var(--muted-foreground)]">{copy.courseFailure}</p>}
    </div>
    <TaskLoadState loading={!board} error={error} copy={copy} />
    {Boolean(board?.cards.length) && <section aria-label={copy.tasks} className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="min-w-[min(12rem,100%)] flex-1 sm:max-w-xs">
          <span className="sr-only">{copy.search}</span>
          <input type="search" placeholder={copy.search} value={search} onChange={event => setSearch(event.target.value)} className={`${fieldClass} min-h-11`} />
        </label>
        {(archivedCards.length > 0 || archived) && (
          <label className="inline-flex min-h-11 items-center gap-2 px-2 text-sm text-[var(--muted-foreground)]">
            <input type="checkbox" checked={archived} onChange={event => setArchived(event.target.checked)} className="h-4 w-4 accent-[var(--primary)]" />
            {copy.showArchived}
          </label>
        )}
        {(pendingIds.size > 0 || pendingOnly) && (
          <button type="button" aria-pressed={pendingOnly} className={pendingOnly ? primaryClass : secondaryClass}
            onClick={() => setPendingOnly(value => !value)}>
            {ux('待确认', 'Awaiting confirmation')} · {pendingIds.size}
          </button>
        )}
        {pending?.incomplete && <p role="status" className="inline-flex min-h-11 items-center text-xs text-[var(--muted-foreground)]">{ux('有些提案暂时无法读取。', 'Some proposals are unavailable.')}</p>}
      </div>
      <details className="group" open={Boolean(initialCourseId)}>
        <summary className={`${secondaryClass} w-fit cursor-pointer [&::-webkit-details-marker]:hidden`}>
          {copy.filter}<ChevronDown size={15} aria-hidden className="group-open:rotate-180" />
        </summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <label className="text-xs text-[var(--muted-foreground)]">
            {copy.direction}
            <select value={kind} onChange={event => setKind(event.target.value)} className={`${fieldClass} mt-1.5`}>
              <option value="">{copy.allKinds}</option>
              {LEARNER_TASK_KINDS.map(value => <option key={value} value={value}>{copy.kinds[value]}</option>)}
            </select>
          </label>
          <label className="text-xs text-[var(--muted-foreground)]">
            {copy.progress}
            <select value={status} onChange={event => setStatus(event.target.value)} className={`${fieldClass} mt-1.5`}>
              <option value="">{copy.allStatuses}</option>
              {Object.entries(copy.statuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {(course || courseState.courses.length > 0) && (
            <label className="text-xs text-[var(--muted-foreground)]">
              {copy.course}
              <select value={course} onChange={event => setCourse(event.target.value)} className={`${fieldClass} mt-1.5`}>
                <option value="">{copy.allCourses}</option>
                <option value={UNCATEGORIZED}>{ux('未归课', 'No course')}</option>
                {course && course !== UNCATEGORIZED && !courseNames.has(course) && <option value={course}>{copy.currentCourseUnavailable}</option>}
                {courseState.courses.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
          )}
          <div className="flex flex-wrap items-center gap-2 self-end sm:col-span-2 lg:col-span-1">
            <Link className={secondaryClass} href={scopedUrl('/studio/plan', scope)}>{ux('复习计划', 'Review plan')}</Link>
            <Link className={secondaryClass} href={scopedUrl('/learning/practice', scope)}>{ux('到期练习', 'Due practice')}</Link>
          </div>
        </div>
      </details>
      {visible.length ? <div>{visible.map(task => <TaskSummary toggleStatus key={task.id} card={task} pending={pendingIds.has(task.id)} courseName={(task.workspace_id ?? '') === scope ? courseNames.get(task.course_id) : undefined} />)}</div> : (
        <div className="flex flex-wrap items-center gap-3 py-6">
          <p role="status" className="text-sm leading-7 text-[var(--muted-foreground)]">{filtered ? copy.noMatches : ux('这里还没有任务。', 'No tasks here yet.')}</p>
          {filtered && <button type="button" onClick={clearFilters} className={secondaryClass}>{ux('清除筛选', 'Clear filters')}</button>}
        </div>
      )}
    </section>}
  </StudioFrame>
}
