'use client'

import Link from 'next/link'
import { AddCanvasLink, canvasLinks } from '@/features/study-desk/AddCanvasLink'
import { useRouter, useSearchParams } from 'next/navigation'
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { ArrowLeft, ArrowRight, Archive, Check, Save } from 'lucide-react'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import { refreshTaskBoard, useTaskBoard } from '@/lib/task-board-store'
import { resolveTaskCard, TaskBoardError, updateTaskCard, type TaskCardChanges, type LearnerEvidenceState, type LearnerTaskKind, type LearnerTaskLanguage, type TaskStatus } from '@/lib/task-board-api'
import { activeWorkspaceId, scopedUrl, selectWorkspace } from '@/lib/workspace-scope'
import { deadlineToIso, learnerTaskChatHref, localDeadlineValue, normalizeLearnerTask, validLocalDeadline, LEARNER_TASK_KINDS, type LearnerTask } from '@/lib/learner-studio'
import { useStudioCopy } from './copy'
import { useSpaceCopy } from './space-copy'
import { fetchAuthStatus } from '@/lib/auth'
import { recoveryPrincipal, recoveryPrincipalEpoch, RECOVERY_PRINCIPAL_CHANGED } from '@/lib/recovery-principal'
import { clearTaskDraft, readTaskDraft, writeTaskDraft } from './drafts'
import { fieldClass, primaryClass, secondaryClass, StudioFrame, TaskLoadState, useAccountEpoch, useStudioCourses } from './shared'
import { TaskSources, type TaskWorkflowMutation } from './TaskSources'
import { TaskArtifactHistory, TaskSuggestions } from './TaskSuggestions'
import { CourseWorkDraft } from './CourseWorkDraft'

function editable(task: LearnerTask) {
  return {
    title: task.title,
    note: task.note,
    kind: task.kind,
    course_id: task.course_id,
    status: task.status,
    deadline: localDeadlineValue(task.due_at),
    next_action: task.next_action,
    artifact: task.artifact,
    explanation_language: task.explanation_language,
    output_language: task.output_language,
    evidence_state: task.evidence_state,
  }
}

type Draft = ReturnType<typeof editable>

function subscribePrincipal(listener: () => void) {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
}

export function TaskDetail({ taskId, onClose }: { taskId: string; onClose?: () => void }) {
  const accountEpoch = useAccountEpoch()
  return <TaskDetailContent key={`${taskId}:${accountEpoch}`} taskId={taskId} onClose={onClose} />
}

function TaskLinkResolution({ taskId, workspace, search }: { taskId: string; workspace: string | null; search: string }) {
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const { replace } = useRouter()
  const [status, setStatus] = useState<'loading' | 'missing' | 'ambiguous' | 'error'>('loading')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const epoch = recoveryPrincipalEpoch()
    void resolveTaskCard(taskId, workspace, controller.signal).then(card => {
      if (controller.signal.aborted || epoch !== recoveryPrincipalEpoch()) return
      const url = new URL(`/tasks/${encodeURIComponent(card.id)}`, window.location.origin)
      url.search = search
      url.searchParams.set('dt_workspace', card.workspace_id ?? '')
      url.hash = window.location.hash
      replace(url.pathname + url.search + url.hash)
      if (card.id === taskId) void refreshTaskBoard()
    }).catch(error => {
      if (controller.signal.aborted || epoch !== recoveryPrincipalEpoch()) return
      if (error instanceof TaskBoardError && error.status === 409) setStatus('ambiguous')
      else if (error instanceof TaskBoardError && error.status === 404) setStatus('missing')
      else setStatus('error')
    })
    return () => controller.abort()
  }, [attempt, replace, search, taskId, workspace])

  if (status === 'loading') return <StudioFrame><TaskLoadState loading error={false} copy={copy} /></StudioFrame>
  return <StudioFrame><section className="space-y-4 py-10">
    <h1 className="font-serif text-2xl font-semibold">{status === 'ambiguous'
      ? ux('这条旧链接对应多个任务', 'This old link matches more than one task')
      : status === 'missing' ? copy.notFound : copy.loadFailure}</h1>
    {status === 'missing' && <p className="text-sm text-[var(--muted-foreground)]">{copy.notFoundBody}</p>}
    {status === 'error' && <button type="button" className={secondaryClass} onClick={() => { setStatus('loading'); setAttempt(value => value + 1) }}>{copy.retry}</button>}
    <Link href={scopedUrl('/tasks', workspace ?? '')} className={secondaryClass}><ArrowLeft size={15} aria-hidden />{ux('选择任务', 'Choose a task')}</Link>
  </section></StudioFrame>
}

function TaskDetailContent({ taskId, onClose }: { taskId: string; onClose?: () => void }) {
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const [editingIdea, setEditingIdea] = useState(false)
  const [conversion, setConversion] = useState<Exclude<LearnerTaskKind, 'idea'> | '' | null>(null)
  const saving = useRef<AbortController | null>(null)
  const [leaveTarget, setLeaveTarget] = useState<string | null>(null)
  const [conversionError, setConversionError] = useState(false)
  const account = useSyncExternalStore(subscribePrincipal, recoveryPrincipal, () => null)
  const router = useRouter()
  const query = useSearchParams()
  const fromCanvas = query.get('from') === 'canvas'
  const requestedWorkspace = query.get('dt_workspace') ?? query.get('workspace')
  const { board, error: loadError } = useTaskBoard()
  const raw = board?.cards.find(card => card.id === taskId)
  const resolveLink = !onClose && (!raw || (requestedWorkspace !== null && (raw.workspace_id ?? '') !== requestedWorkspace))
  const current = useMemo(() => raw && !resolveLink ? normalizeLearnerTask(raw) : undefined, [raw, resolveLink])
  const courseState = useStudioCourses(current?.workspace_id ?? '', Boolean(current) && Boolean(account))
  const scopeMismatch = Boolean(current && (current.workspace_id ?? '') !== activeWorkspaceId())
  const [baseline, setBaseline] = useState<LearnerTask | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const [dateRejected, setDateRejected] = useState(false)
  const [deadlineBadInput, setDeadlineBadInput] = useState(false)
  const [conflict, setConflict] = useState(false)
  const [preview, setPreview] = useState(false)
  const [recovered, setRecovered] = useState(false)
  const [draftStorageFailure, setDraftStorageFailure] = useState(false)
  const draftOwner = useRef<string | null>(null)
  const discardAllowed = useRef(false)
  const workflowBusy = useRef(false)
  const saveButton = useRef<HTMLButtonElement | null>(null)
  const saveStatus = useRef<HTMLParagraphElement | null>(null)
  const deadlineInput = useRef<HTMLInputElement | null>(null)
  const savedValues = useMemo(() => baseline ? editable(baseline) : null, [baseline])
  const dirty = Boolean(draft && savedValues && (Object.keys(draft) as (keyof Draft)[]).some(key => draft[key] !== savedValues[key]))

  useEffect(() => { void fetchAuthStatus() }, [])

  useEffect(() => {
    if (!current || !scopeMismatch) return
    void selectWorkspace(current.workspace_id ?? '', scopedUrl(`/tasks/${encodeURIComponent(current.id)}`, current.workspace_id ?? ''))
  }, [current, scopeMismatch])

  useEffect(() => {
    if (!account || !current) return
    if (!baseline || current.id !== baseline.id || draftOwner.current !== account) {
      const recovery = readTaskDraft(account, current.id, current.workspace_id ?? '', localDeadlineValue(current.due_at))
      draftOwner.current = account
      setBaseline(recovery ? { ...current, updated_at: recovery.base_updated_at } : current)
      setDraft(recovery?.values ?? editable(current))
      setRecovered(Boolean(recovery))
      const changed = Boolean(recovery && recovery.base_updated_at !== current.updated_at)
      setConflict(changed)
      setFailure(changed ? copy.conflict : '')
    } else if (!dirty && current.updated_at !== baseline.updated_at) {
      setBaseline(current)
      setDraft(editable(current))
    }
  }, [account, current, baseline, dirty, copy.conflict])

  useEffect(() => {
    if (!account || draftOwner.current !== account || !baseline || !draft) return
    if (dirty) {
      const recoverable = validLocalDeadline(draft.deadline) ? draft : { ...draft, deadline: localDeadlineValue(baseline.due_at) }
      const saved = writeTaskDraft({ version: 1, account, task_id: baseline.id, workspace_id: baseline.workspace_id ?? '', base_updated_at: baseline.updated_at, values: recoverable })
      setDraftStorageFailure(!saved)
    } else {
      clearTaskDraft(account, baseline.id, baseline.workspace_id ?? '')
      setDraftStorageFailure(false)
    }
  }, [account, baseline, draft, dirty])

  useEffect(() => {
    if (!dirty || !draftStorageFailure) return
    const onSwitch = (event: Event) => {
      const pending = (event as CustomEvent<Promise<void>[]>).detail
      if (!discardAllowed.current && Array.isArray(pending)) pending.push(Promise.reject(new Error('The task draft has no recovery copy')))
    }
    const onNavigate = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
      const anchor = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>('a[href]') : null
      if (!anchor || anchor.target === '_blank') return
      const target = new URL(anchor.href, window.location.origin)
      if (target.origin !== window.location.origin || `${target.pathname}${target.search}` === `${window.location.pathname}${window.location.search}`) return
      if (discardAllowed.current) return
      event.preventDefault()
      event.stopPropagation()
      setLeaveTarget(target.pathname + target.search + target.hash)
    }
    window.addEventListener('deeptutor:before-workspace-switch', onSwitch)
    document.addEventListener('click', onNavigate, true)
    return () => { window.removeEventListener('deeptutor:before-workspace-switch', onSwitch); document.removeEventListener('click', onNavigate, true) }
  }, [dirty, draftStorageFailure])

  useEffect(() => {
    const input = deadlineInput.current
    if (!input || deadlineBadInput || !draft) return
    const day = draft.deadline.split('T')[0]
    if (input.value !== day) input.value = day
  }, [deadlineBadInput, draft])

  useEffect(() => {
    if (!dirty) return
    const onUnload = (event: BeforeUnloadEvent) => { if (!discardAllowed.current) { event.preventDefault(); event.returnValue = '' } }
    window.addEventListener('beforeunload', onUnload)
    return () => window.removeEventListener('beforeunload', onUnload)
  }, [dirty])

  const change = <K extends keyof Draft>(key: K, value: Draft[K]) => {
    discardAllowed.current = false
    if (key === 'deadline') setDateRejected(false)
    setDraft(previous => previous ? { ...previous, [key]: value } : previous)
    setFailure('')
    setConflict(false)
  }

  const save = async (extra: TaskCardChanges = {}): Promise<LearnerTask | null> => {
    if (!draft || !baseline || !savedValues || !current || busy || saving.current) return null
    if (!draft.title.trim()) { setFailure(copy.titleRequired); return null }
    if (deadlineBadInput) return null
    const patch: TaskCardChanges = { ...extra }
    for (const key of Object.keys(draft) as (keyof Draft)[]) {
      if (draft[key] === savedValues[key]) continue
      if (key === 'deadline') {
        try { patch.due_at = deadlineToIso(draft.deadline) }
        catch { return null }
      }
      else Object.assign(patch, { [key]: key === 'title' ? draft.title.trim() : draft[key] })
    }
    const latest = current as unknown as Record<string, unknown>
    const prior = baseline as unknown as Record<string, unknown>
    if (Object.entries(patch).some(([key, value]) => latest[key] !== prior[key] && latest[key] !== value)) {
      setConflict(true)
      setFailure(copy.conflict)
      return null
    }
    if (!Object.keys(patch).length) return current
    const controller = new AbortController()
    saving.current = controller
    setBusy(true)
    setFailure('')
    try {
      const result = await updateTaskCard(taskId, { ...patch, expected_updated_at: baseline.updated_at }, controller.signal)
      if (controller.signal.aborted) return null
      const saved = result.cards.find(card => card.id === taskId)
      if (!saved) throw new Error('Task unavailable after save')
      const next = normalizeLearnerTask(saved)
      setBaseline(next)
      setDraft(editable(next))
      clearTaskDraft(account, taskId, next.workspace_id ?? '')
      setRecovered(false)
      return next
    } catch (error) {
      if (controller.signal.aborted) return null
      if (error instanceof TaskBoardError && error.status === 409) {
        setConflict(true)
        setFailure(copy.conflict)
        void refreshTaskBoard()
      } else if (error instanceof TaskBoardError && error.field === 'due_at') setDateRejected(true)
      else setFailure(copy.saveFailure)
      return null
    } finally { if (saving.current === controller) { saving.current = null; setBusy(false) } }
  }

  const openChat = async () => {
    const owner = recoveryPrincipal()
    const epoch = recoveryPrincipalEpoch()
    if (!owner) return
    const saved = await save()
    if (!saved || owner !== recoveryPrincipal() || epoch !== recoveryPrincipalEpoch()) return
    const links = board?.session_links ?? []
    const href = learnerTaskChatHref(saved, links)
    const target = new URL(href, window.location.origin).searchParams.get('dt_workspace') ?? ''
    if (target === activeWorkspaceId()) router.push(href)
    else await selectWorkspace(target, href, { beforeNavigate: async () => {
      if (owner !== recoveryPrincipal() || epoch !== recoveryPrincipalEpoch()) throw new Error('The active account changed')
    } })
  }

  const discardEdits = () => {
    if (!current) return
    if (saving.current) {
      saving.current.abort()
      saving.current = null
      setBusy(false)
      void refreshTaskBoard()
    }
    setBaseline(current)
    setDraft(editable(current))
    setFailure('')
    setConflict(false)
    setRecovered(false)
    setEditingIdea(false)
    setDateRejected(false)
    setDeadlineBadInput(false)
    setDraftStorageFailure(false)
    clearTaskDraft(account, current.id, current.workspace_id ?? '')
  }

  const confirmLeave = <ConfirmDialog open={leaveTarget !== null} title={copy.discard}
    confirmLabel={ux('放弃并离开', 'Discard and leave')} cancelLabel={ux('继续编辑', 'Keep editing')} tone="danger"
    onCancel={() => setLeaveTarget(null)} onConfirm={() => {
      if (!leaveTarget) return
      discardAllowed.current = true
      discardEdits()
      router.push(leaveTarget)
      setLeaveTarget(null)
    }} />

  const runWorkflowMutation: TaskWorkflowMutation = async action => {
    if (workflowBusy.current || dirty || busy || !current || current.archived) return
    workflowBusy.current = true
    setBusy(true)
    try { await action() }
    finally { workflowBusy.current = false; setBusy(false) }
  }

  if (!account) return <StudioFrame><div role="status" className="py-10 text-sm leading-7 text-[var(--muted-foreground)]"><p>{copy.accountUnavailable}</p><button type="button" onClick={() => void fetchAuthStatus()} className={`${secondaryClass} mt-4`}>{copy.retry}</button></div></StudioFrame>
  if (!board || scopeMismatch || (!draft && current)) return <StudioFrame><TaskLoadState loading error={loadError} copy={copy} /></StudioFrame>
  if (resolveLink) return <TaskLinkResolution key={query.toString()} taskId={taskId} workspace={requestedWorkspace} search={query.toString()} />
  if (!current || !draft || !baseline) return <StudioFrame><Link href="/tasks" className={secondaryClass}><ArrowLeft size={15} />{copy.back}</Link><section className="py-12"><h1 className="font-serif text-2xl font-semibold">{copy.notFound}</h1><p className="mt-3 text-sm leading-7 text-[var(--muted-foreground)]">{copy.notFoundBody}</p></section></StudioFrame>

  if (current.kind === 'idea' || onClose) {
    const workspace = current.workspace_id ?? ''
    const courseName = courseState.courses.find(course => course.id === current.course_id)?.name
    const editing = editingIdea || dirty
    const savedLinks = canvasLinks(current.title, current.note)
    const ideaForm = <form className="space-y-4" onSubmit={event => {
      event.preventDefault()
      if (conversion !== null) return
      void save().then(result => { if (result) setEditingIdea(false) })
    }}>
      {current.kind !== 'idea' ? (
        <div className="space-y-3">
          <p role="status">{ux('这张卡已转为学习任务。', 'This card is now a study task.')}</p>
          <Link className={primaryClass} href={scopedUrl(`/tasks/${encodeURIComponent(taskId)}`, workspace)}>{ux('打开任务', 'Open task')}</Link>
        </div>
      ) : <>
        {editing ? (
          <fieldset className="space-y-3" disabled={busy || current.archived}>
            <label className="block text-sm font-medium">{ux('标题', 'Title')}
              <input data-autofocus required className={fieldClass} maxLength={160} onFocus={event => event.currentTarget.select()} value={draft.title}
                onChange={event => change('title', event.target.value)} />
            </label>
            <label className="block text-sm font-medium">{ux('原文或链接', 'Original text or link')}
              <textarea className={fieldClass} rows={5} maxLength={2000} value={draft.note}
                onChange={event => change('note', event.target.value)} />
            </label>
            <button type="submit" className={primaryClass} disabled={!dirty || conflict}>{busy ? copy.saving : copy.save}</button>
          </fieldset>
        ) : (
          <>
            <p className="break-words font-serif text-xl font-semibold">{current.title}</p>
            {current.note && <p className="whitespace-pre-wrap break-words text-sm leading-6">{current.note}</p>}
            <p className="text-sm text-[var(--muted-foreground)]">{courseName ?? (current.course_id ? copy.currentCourseUnavailable : copy.noCourse)}</p>
            {!current.archived && conversion === null && <div className="flex flex-wrap gap-2">
              <button type="button" className={secondaryClass} onClick={() => setEditingIdea(true)}>{copy.edit}</button>
              <button type="button" className={secondaryClass} onClick={() => { setConversion(''); setConversionError(false) }}>{ux('转为学习任务', 'Turn into a study task')}</button>
              {savedLinks.length > 0 && <AddCanvasLink key={JSON.stringify([current.id, savedLinks])} card={current.id} links={savedLinks} workspace={workspace} />}
            </div>}
          </>
        )}
        {conversion !== null && <fieldset className="space-y-3" disabled={busy || current.archived}>
          <label className="block text-sm font-medium">{copy.direction}
            <select className={fieldClass} value={conversion} aria-invalid={conversionError} onChange={event => { setConversion(event.target.value as typeof conversion); setConversionError(false) }}>
              <option value="">{ux('选择任务方向', 'Choose a task type')}</option>
              {LEARNER_TASK_KINDS.map(kind => <option key={kind} value={kind}>{copy.kinds[kind]}</option>)}
            </select>
          </label>
          {conversionError && <p role="alert" className="text-sm text-[var(--destructive)]">{ux('请先选择任务方向。', 'Choose a task type first.')}</p>}
          <div className="flex flex-wrap gap-2">
            <button type="button" className={primaryClass} disabled={conflict}
              onClick={() => { if (!conversion) { setConversionError(true); return } void save({ kind: conversion }).then(result => { if (result) setConversion(null) }) }}>
              {ux('确认转换', 'Confirm conversion')}
            </button>
            <button type="button" className={secondaryClass} onClick={() => setConversion(null)}>{ux('取消', 'Cancel')}</button>
          </div>
        </fieldset>}
      </>}
      {recovered && <p role="status" className="text-sm">{copy.recovered}</p>}
      {draftStorageFailure && <p role="alert" className="text-sm text-[var(--destructive)]">{copy.draftStorageFailure}</p>}
      {failure && <p role="alert" className="text-sm text-[var(--destructive)]">{failure}</p>}
      {(dirty || conflict) && <button type="button" className={secondaryClass} onClick={discardEdits}>{conflict ? copy.reload : ux('放弃未保存修改', 'Discard changes')}</button>}
      {confirmLeave}
    </form>
    return onClose ? <div className="p-4 sm:p-5">{ideaForm}</div> : <StudioFrame>
      <Link href={scopedUrl('/studio', workspace)} className={`${secondaryClass} mb-4`}><ArrowLeft size={15} />{ux('返回灵感画布', 'Back to idea canvas')}</Link>
      <h1 className="mb-4 font-serif text-2xl">{copy.kinds.idea}</h1>
      {ideaForm}
    </StudioFrame>
  }

  const hasConversation = board.session_links.some(link => link.task_ids.includes(taskId) && link.workspace_id === (current.workspace_id ?? ''))
  const hasCourse = courseState.courses.some(course => course.id === draft.course_id)
  const workspace = current.workspace_id ?? ''
  const workflowLocked = busy || dirty || current.archived
  const [deadlineDay, deadlineTime = ''] = draft.deadline.split('T')
  const invalidDeadline = dateRejected || deadlineBadInput || (draft.deadline !== savedValues?.deadline && !validLocalDeadline(draft.deadline))
  const practiceHref = scopedUrl('/learning/today?' + new URLSearchParams({ view: 'practice', task: current.id }), workspace)
  const courseReview = current.course_id && courseState.courses.some(course => course.id === current.course_id)
    ? scopedUrl(`/learning/practice?${new URLSearchParams({ course: current.course_id })}`, workspace)
    : null

  return <StudioFrame>
    {confirmLeave}
    <form noValidate onSubmit={event => {
      event.preventDefault()
      const trigger = saveButton.current
      const triggeredSave = trigger && document.activeElement === trigger
      void save().then(result => {
        if (result && triggeredSave && (document.activeElement === trigger || document.activeElement === document.body)) {
          saveStatus.current?.focus({ preventScroll: true })
        }
      })
    }}>
      <div className="sticky top-0 z-10 mb-5 flex min-h-14 flex-wrap items-center justify-between gap-x-3 gap-y-1 bg-[var(--background)] py-1">
        <Link href={scopedUrl(fromCanvas ? '/studio' : '/tasks', workspace)}
          className="motion-press inline-flex min-h-11 items-center gap-2 rounded-lg px-1 text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
          <ArrowLeft size={15} aria-hidden />{fromCanvas ? ux('返回灵感画布', 'Back to idea canvas') : copy.back}
        </Link>
        <p ref={saveStatus} role="status" tabIndex={-1} className={dirty ? 'sr-only' : 'inline-flex items-center gap-1.5 text-xs text-[var(--muted-foreground)] outline-none'}>
          {busy ? copy.saving : dirty ? copy.unsaved : <><Check size={13} aria-hidden />{copy.saved}</>}
        </p>
        {dirty && <button type="button" onClick={discardEdits} className={secondaryClass}>{ux('放弃未保存修改', 'Discard changes')}</button>}
        {dirty && <button ref={saveButton} type="submit" disabled={busy || conflict} aria-busy={busy} className={primaryClass}>
          <Save size={15} aria-hidden />{busy ? copy.saving : copy.save}
        </button>}
      </div>
      <header className="mb-7">
        <p className="mb-2 text-xs text-[var(--muted-foreground)]">{copy.kinds[draft.kind]}{current.archived ? ` · ${copy.archived}` : ''}</p>
        <h1 className="break-words font-serif text-2xl font-semibold leading-snug tracking-tight sm:text-3xl">{draft.title || current.title}</h1>
        <div className="mt-5 flex flex-wrap gap-3">
          {current.kind === 'coursework' && <a href="#course-work-title" className={primaryClass}>{ux('继续草稿', 'Continue draft')}</a>}
          {current.kind === 'exam' && <Link href={scopedUrl(`/studio/plan${current.course_id ? `?course=${encodeURIComponent(current.course_id)}` : ''}`, workspace)}
            className={primaryClass}>{ux('看复习安排', 'View the review plan')}</Link>}
          <button type="button" onClick={() => void openChat()} disabled={busy || current.archived}
            className={current.kind === 'understand' ? primaryClass : secondaryClass}>{hasConversation ? copy.continueChat : copy.startChat}<ArrowRight size={16} /></button>
        </div>
      </header>
      <TaskLoadState loading={false} error={loadError} copy={copy} />
      {recovered && <p role="status" className="mb-5 rounded-xl bg-[var(--muted)]/40 px-4 py-3 text-sm leading-7">{copy.recovered}</p>}
      {draftStorageFailure && <p role="alert" className="mb-5 text-sm leading-7 text-[var(--destructive)]">{copy.draftStorageFailure}</p>}
      {failure && <div role="alert" className="mb-5 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 text-sm leading-7"><p className="text-[var(--destructive)]">{failure}</p>{conflict && <button type="button" onClick={discardEdits} className="mt-2 underline underline-offset-4">{copy.reload}</button>}</div>}

      <fieldset disabled={busy} className="grid min-w-0 gap-7 lg:grid-cols-[minmax(0,1.8fr)_minmax(240px,1fr)]">
        <div className="min-w-0 space-y-6">
          <section aria-labelledby="task-learning-step" className="min-w-0 space-y-3 rounded-2xl border border-[var(--border)] bg-[var(--muted)]/30 p-4 sm:p-5">
            <h2 id="task-learning-step" className="text-base font-semibold">{copy.workflow.nextStep}</h2>
            <p className="whitespace-pre-wrap break-words text-sm leading-7">{current.next_action || (!current.course_id && current.kind === 'understand' ? ux('先独立试一次，再记下卡住的地方。', 'Try it yourself, then note where you got stuck.') : copy.workflow.steps[current.kind])}</p>
            {dirty && <p role="status" className="text-xs leading-6 text-[var(--muted-foreground)]">{copy.workflow.saveFirst}</p>}
            <div className="flex flex-wrap gap-2">
              {current.kind !== 'coursework' && <Link href={practiceHref} className={secondaryClass}>{copy.workflow.manualPractice}</Link>}
              {current.kind === 'exam' && <Link href={courseReview ?? scopedUrl('/learning/practice', workspace)} className={secondaryClass}>{courseReview ? copy.workflow.courseReview : copy.workflow.reviewQueue}</Link>}
            </div>
          </section>
          <TaskSuggestions task={current} locked={workflowLocked} runMutation={runWorkflowMutation} />
          {current.kind === 'coursework' && <CourseWorkDraft task={current} locked={workflowLocked} />}
          <section aria-labelledby="task-details-title" className="space-y-4 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
            <h2 id="task-details-title" className="text-base font-semibold">{copy.details}</h2>
            <label className="block text-sm font-medium">{copy.goal}<input required onFocus={event => event.currentTarget.select()} value={draft.title} maxLength={160} onChange={event => change('title', event.target.value)} className={`${fieldClass} mt-2`} /></label>
            <label className="block text-sm font-medium">{copy.context}<textarea value={draft.note} maxLength={2000} rows={5} onChange={event => change('note', event.target.value)} placeholder={copy.contextHint} className={`${fieldClass} mt-2 resize-y leading-7`} /></label>
            <label className="block text-sm font-medium">{copy.next}<textarea value={draft.next_action} maxLength={1000} rows={2} onChange={event => change('next_action', event.target.value)} placeholder={copy.nextPlaceholder} className={`${fieldClass} mt-2 resize-y leading-7`} /></label>
          </section>

          <section aria-labelledby="task-draft-title" className="min-w-0 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="task-draft-title" className="text-base font-semibold">{copy.draft}</h2><div role="group" aria-label={copy.draft} className="flex gap-1 rounded-lg bg-[var(--muted)]/55 p-1"><button type="button" aria-pressed={!preview} onClick={() => setPreview(false)} className={`min-h-9 rounded-md px-3 text-xs ${!preview ? 'bg-[var(--background)] shadow-sm' : 'text-[var(--muted-foreground)]'}`}>{copy.edit}</button><button type="button" aria-pressed={preview} onClick={() => setPreview(true)} className={`min-h-9 rounded-md px-3 text-xs ${preview ? 'bg-[var(--background)] shadow-sm' : 'text-[var(--muted-foreground)]'}`}>{copy.preview}</button></div></div>
            <p className="mt-2 text-xs leading-6 text-[var(--muted-foreground)]">{copy.draftHint}</p>
            {preview ? <div className="mt-4 min-h-[min(15rem,44dvh)] min-w-0 overflow-x-auto rounded-xl bg-[var(--background)] p-4 text-sm leading-7">{draft.artifact ? <MarkdownRenderer content={draft.artifact} /> : <p className="text-[var(--muted-foreground)]">{copy.emptyDraft}</p>}</div> : <textarea aria-label={copy.draft} value={draft.artifact} maxLength={80000} rows={8} onChange={event => change('artifact', event.target.value)} className={`${fieldClass} mt-4 h-[clamp(8rem,44dvh,26rem)] min-h-24 resize-y overflow-y-auto font-mono text-[13px] leading-7`} />}
          </section>
          <TaskArtifactHistory task={current} />
        </div>

        <aside className="min-w-0 space-y-5">
          <TaskSources task={current} locked={workflowLocked} runMutation={runWorkflowMutation} />
          <section className="space-y-4 rounded-2xl border border-[var(--border)] p-4 sm:p-5">
            <label className="block text-xs font-medium text-[var(--muted-foreground)]">{copy.direction}<select value={draft.kind} onChange={event => change('kind', event.target.value as LearnerTaskKind)} className={`${fieldClass} mt-2`}>{LEARNER_TASK_KINDS.map(value => <option key={value} value={value}>{copy.kinds[value]}</option>)}</select></label>
            <label className="block text-xs font-medium text-[var(--muted-foreground)]">{copy.progress}<select value={draft.status} onChange={event => change('status', event.target.value as TaskStatus)} className={`${fieldClass} mt-2`}>{Object.entries(copy.statuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            <label className="block text-xs font-medium text-[var(--muted-foreground)]">{copy.courseOptional}<select value={draft.course_id} onChange={event => change('course_id', event.target.value)} className={`${fieldClass} mt-2`}><option value="">{copy.noCourse}</option>{draft.course_id && !hasCourse && <option value={draft.course_id}>{copy.currentCourseUnavailable}</option>}{courseState.courses.map(course => <option key={course.id} value={course.id}>{course.name}</option>)}</select></label>
            {courseState.error && <p role="status" className="text-xs leading-6 text-[var(--muted-foreground)]">{copy.courseFailure}</p>}
            <div className="grid min-w-0 gap-3 sm:grid-cols-2">
              <label className="min-w-0 text-xs font-medium">{ux('截止日期', 'Due date')}
                <input ref={deadlineInput} type="date" min="2000-01-01" max="2100-12-31" defaultValue={deadlineDay} aria-invalid={invalidDeadline} aria-describedby={invalidDeadline ? 'deadline-error' : undefined}
                  onChange={event => {
                    const badInput = event.currentTarget.validity.badInput
                    setDeadlineBadInput(badInput)
                    if (!badInput) change('deadline', event.target.value + (event.target.value && deadlineTime ? 'T' + deadlineTime : ''))
                  }} className={`${fieldClass} mt-2`} />
              </label>
              <label className="min-w-0 text-xs font-medium">{ux('时间（可选）', 'Time (optional)')}
                <input type="time" value={deadlineTime} disabled={!deadlineDay}
                  onChange={event => change('deadline', deadlineDay + (event.target.value ? 'T' + event.target.value : ''))} className={`${fieldClass} mt-2`} />
              </label>
            </div>
            {invalidDeadline && <p id="deadline-error" role="alert" className="text-xs text-[var(--destructive)]">{ux('请填写 2000 至 2100 年之间的有效本地日期和时间。', 'Enter a valid local date and time from 2000 to 2100.')}</p>}
          </section>
          <section className="space-y-4 rounded-2xl border border-[var(--border)] p-4 sm:p-5">
            <label className="block text-xs font-medium text-[var(--muted-foreground)]">{copy.explanation}<select value={draft.explanation_language} onChange={event => change('explanation_language', event.target.value as LearnerTaskLanguage)} className={`${fieldClass} mt-2`}>{Object.entries(copy.languages).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            <label className="block text-xs font-medium text-[var(--muted-foreground)]">{copy.output}<select value={draft.output_language} onChange={event => change('output_language', event.target.value as LearnerTaskLanguage)} className={`${fieldClass} mt-2`}>{Object.entries(copy.languages).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          </section>
          <section className="rounded-2xl border border-[var(--border)] p-4 sm:p-5"><label className="block text-sm font-medium">{copy.evidence}<select value={draft.evidence_state} onChange={event => change('evidence_state', event.target.value as LearnerEvidenceState)} className={`${fieldClass} mt-2`}>{Object.entries(copy.evidenceStates).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label><p className="mt-3 text-xs leading-6 text-[var(--muted-foreground)]">{copy.evidenceHint}</p></section>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--muted-foreground)]"><Link href={scopedUrl('/learning/today?view=note', current.workspace_id ?? '')} className="inline-flex min-h-10 items-center hover:text-[var(--foreground)]">{copy.notes}</Link><Link href={scopedUrl('/learning/practice', current.workspace_id ?? '')} className="inline-flex min-h-10 items-center hover:text-[var(--foreground)]">{copy.review}</Link></div>
        </aside>
      </fieldset>
      <footer className="mt-7 border-t border-[var(--border)] pt-5">
        <button type="button" disabled={busy || conflict} onClick={() => void save({ archived: !current.archived })}
          className="motion-press inline-flex min-h-11 items-center gap-2 rounded-lg px-2 text-sm text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-50">
          <Archive size={15} aria-hidden />{current.archived ? copy.restore : copy.archive}
        </button>
      </footer>
    </form>
  </StudioFrame>
}
