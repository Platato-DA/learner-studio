'use client'

import { Download, ShieldCheck } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { refreshTaskBoard } from '@/lib/task-board-store'
import { scopedUrl } from '@/lib/workspace-scope'
import type { LearnerTask } from '@/lib/learner-studio'
import { clearCourseWorkDraft, readCourseWorkDraft, writeCourseWorkDraft } from './drafts'
import {
  CourseWorkError,
  checkCourseWorkSubmit,
  exportCourseWork,
  getCourseWork,
  getCourseWorkHistory,
  rebaseCourseWorkDraft,
  saveCourseWorkDraft,
  startCourseWorkDraft,
  submitCourseWork,
  type CourseWorkGate,
  type CourseWorkHistory,
  type CourseWorkState,
} from '@/lib/course-work-api'
import { fieldClass, primaryClass, secondaryClass, useRecoveryPrincipal } from './shared'
import { CourseDraftFeedback } from './CourseDraftFeedback'

/** The reason a refusal names, or a generic failure when it named none. */
function refusalText(t: (key: string, values?: Record<string, unknown>) => string, error: unknown): string {
  if (error instanceof CourseWorkError) {
    const key = `learner.courseWork.gate.${error.reason}`
    const named = t(key)
    if (named && named !== key) return named
    if (error.status === 409) return t('learner.courseWork.conflict')
    return t('learner.courseWork.failure')
  }
  return t('learner.courseWork.failure')
}

export function CourseWorkDraft({ task, locked }: { task: LearnerTask; locked: boolean }) {
  const { t, i18n } = useTranslation()
  const uiText = useCallback((zh: string, en: string) => (
    i18n.language.toLowerCase().startsWith('zh') ? zh : en
  ), [i18n.language])
  const account = useRecoveryPrincipal()
  const courseId = task.course_id ?? ''
  const workspaceId = task.workspace_id ?? ''
  const [surface, setSurface] = useState<CourseWorkState | null>(null)
  const [lineage, setLineage] = useState<CourseWorkHistory | null>(null)
  const [text, setText] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [chosen, setChosen] = useState<string[] | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [notice, setNotice] = useState<string>('')
  const [recovered, setRecovered] = useState(false)
  const [conflict, setConflict] = useState(false)
  const [storageFailed, setStorageFailed] = useState(false)
  const draftOwner = useRef<string | null>(null)
  const draftBase = useRef('')
  const editor = useRef<HTMLTextAreaElement | null>(null)

  useEffect(() => {
    if (!courseId) {
      setSurface(null)
      return
    }
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    getCourseWork(courseId, task.id, controller.signal)
      .then(next => {
        setSurface(next)
        setConfirmed(false)
        setChosen(null)
        const owner = account && draftOwner.current !== `${account}:${task.id}` ? account : null
        draftOwner.current = owner ? `${owner}:${task.id}` : draftOwner.current
        const stored = owner ? readCourseWorkDraft(owner, task.id, workspaceId) : null
        if (stored) {
          setText(stored.text)
          draftBase.current = stored.task_updated_at
          setRecovered(stored.text !== next.draft.artifact)
          setConflict(stored.task_updated_at !== next.task_updated_at)
        } else {
          setText(next.draft.artifact)
          draftBase.current = next.task_updated_at
          setRecovered(false)
          setConflict(false)
        }
      })
      .catch(reason => {
        if ((reason as Error)?.name !== 'AbortError') setError(reason)
      })
      .finally(() => setLoading(false))
    return () => controller.abort()
  }, [courseId, task.id, account, workspaceId, attempt])

  const loadLineage = useCallback(() => {
    if (!courseId) return
    getCourseWorkHistory(courseId, task.id)
      .then(setLineage)
      .catch(() => setLineage(null))
  }, [courseId, task.id])

  useEffect(() => { loadLineage() }, [loadLineage])

  const outline = surface?.outline ?? null
  const selected = chosen ?? outline?.sections.map(section => section.id) ?? []
  const gate: CourseWorkGate | null = surface?.gate ?? null
  const saved = surface?.draft.artifact ?? ''
  const dirty = Boolean(surface) && text !== saved

  useEffect(() => {
    if (!account || draftOwner.current !== `${account}:${task.id}` || !surface) return
    if (dirty) {
      const written = writeCourseWorkDraft({ version: 1, account, task_id: task.id, workspace_id: workspaceId, task_updated_at: draftBase.current || surface.task_updated_at, text })
      setStorageFailed(!written)
    } else {
      clearCourseWorkDraft(account, task.id, workspaceId)
      setStorageFailed(false)
      setRecovered(false)
    }
  }, [account, surface, dirty, text, task.id, workspaceId])

  useEffect(() => {
    if (!dirty) return
    const guard = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty])

  const titles = useMemo(() => {
    const map = new Map<string, string>()
    for (const section of surface?.sections ?? []) if (section.title) map.set(section.id, section.title)
    return map
  }, [surface])

  const run = async (action: () => Promise<void>) => {
    setBusy(true)
    setNotice('')
    try {
      await action()
    } catch (reason) {
      setNotice(refusalText(t, reason))
      if (reason instanceof CourseWorkError && reason.status === 409) void refreshTaskBoard()
    } finally {
      setBusy(false)
    }
  }

  const start = () => run(async () => {
    if (!surface) return
    const next = await startCourseWorkDraft(courseId, task.id, selected, surface.task_updated_at)
    setSurface(next)
    setText(next.draft.artifact)
    draftBase.current = next.task_updated_at
    setConfirmed(false)
    setChosen(null)
    setRecovered(false)
    setConflict(false)
    loadLineage()
    void refreshTaskBoard()
  })

  const save = () => run(async () => {
    if (!surface) return
    const next = await saveCourseWorkDraft(courseId, task.id, text, surface.task_updated_at)
    setSurface(next)
    setText(next.draft.artifact)
    draftBase.current = next.task_updated_at
    setConfirmed(false)
    setRecovered(false)
    setConflict(false)
    loadLineage()
    void refreshTaskBoard()
  })

  const check = () => run(async () => {
    const result = await checkCourseWorkSubmit(courseId, task.id)
    setSurface(previous => previous ? {
      ...previous,
      gate: {
        reason: result.reason,
        requires_confirmation: result.requires_confirmation,
        changed_sections: result.changed_sections,
        unchanged_sections: result.unchanged_sections,
        changed_characters: result.changed_characters,
      },
      task_updated_at: result.task_updated_at,
    } : previous)
  })

  const submit = () => run(async () => {
    if (!surface) return
    const result = await submitCourseWork(courseId, task.id, surface.task_updated_at)
    setSurface({ ...surface, submission: result.submission, gate: result.gate })
    setConfirmed(false)
    loadLineage()
    void refreshTaskBoard()
  })

  const rebase = () => run(async () => {
    if (!surface) return
    const next = await rebaseCourseWorkDraft(courseId, task.id, surface.task_updated_at)
    setSurface(next)
    setText(next.draft.artifact)
    draftBase.current = next.task_updated_at
    setConfirmed(false)
    setRecovered(false)
    setConflict(false)
    loadLineage()
    void refreshTaskBoard()
  })

  const discardDraft = () => {
    clearCourseWorkDraft(account, task.id, workspaceId)
    draftBase.current = surface?.task_updated_at ?? ''
    setText(saved)
    setRecovered(false)
    setConflict(false)
    setStorageFailed(false)
    setNotice('')
  }

  const download = () => run(async () => {
    const { filename, markdown } = await exportCourseWork(courseId, task.id)
    const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }))
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = filename
    anchor.click()
    URL.revokeObjectURL(url)
  })

  const gateLine = gate?.reason === 'changed' && surface?.baseline
    ? t('learner.courseWork.changed', { count: gate.changed_sections.length })
    : ''
  const gateReason = gate ? t(`learner.courseWork.gate.${gate.reason}`) : ''

  const disabled = locked || busy
  const canSubmit = Boolean(
    surface?.baseline && gate?.requires_confirmation && confirmed && !dirty && !disabled,
  )
  const submitBlock = dirty
    ? t('learner.courseWork.saveFirst')
    : gate?.requires_confirmation
      ? confirmed ? '' : t('learner.courseWork.confirmMissing')
      : gateReason

  return <section aria-labelledby="course-work-title" aria-busy={busy}
    className="min-w-0 space-y-4 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
      <h2 id="course-work-title" className="text-base font-semibold">{t('learner.courseWork.title')}</h2>
      <p id="course-work-gate" role="status" className="text-xs text-[var(--muted-foreground)]">{gateLine}</p>
    </div>
    <div className="flex justify-end">
      <a href={scopedUrl(`/tasks/${encodeURIComponent(task.id)}/write`, task.workspace_id ?? '')}
        className="motion-press inline-flex min-h-11 items-center rounded-xl border border-[var(--border)] px-3 text-xs font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
        {t('writingEntry.openWorkbench')}
      </a>
    </div>

    {!courseId && <p className="text-sm leading-7 text-[var(--muted-foreground)]">{t('learner.courseWork.noCourse')}</p>}
    {loading && <p role="status" className="text-sm text-[var(--muted-foreground)]">{t('learner.courseWork.loading')}</p>}
    {error !== null && <div role="alert" className="space-y-2 text-sm leading-7">
      <p className="text-[var(--destructive)]">{refusalText(t, error)}</p>
      <button type="button" onClick={() => setAttempt(value => value + 1)} className={secondaryClass}>{t('learner.courseWork.retry')}</button>
    </div>}

    {recovered && <p role="status" className="rounded-xl bg-[var(--muted)]/40 px-4 py-3 text-sm leading-7">{t('learner.courseWork.recovered')}</p>}
    {storageFailed && <p role="alert" className="text-sm leading-7 text-[var(--destructive)]">{t('learner.courseWork.draftStorageFailure')}</p>}
    {conflict && <div role="alert" className="space-y-2 rounded-xl border border-[var(--border)] p-4 text-sm leading-7">
      <p className="text-[var(--destructive)]">{t('learner.courseWork.conflict')}</p>
      <button type="button" onClick={discardDraft} className="underline underline-offset-4">{t('learner.courseWork.reload')}</button>
    </div>}

    {courseId && surface && !surface.baseline && surface.draft.version === 0 && !surface.draft.artifact && <div
      data-testid="course-work-empty-draft" className="rounded-xl bg-[var(--muted)]/35 px-4 py-3 text-sm leading-7">
      <p className="font-medium">{uiText('还没有草稿，开始写第一版。', 'No draft yet — start your first version.')}</p>
      <p className="text-[var(--muted-foreground)]">
        {uiText('在下方保留需要的分段，生成基准稿后再改成自己的内容。', 'Keep the sections you need below, generate the starting draft, then make it your own.')}
      </p>
    </div>}

    {courseId && surface && !surface.baseline && outline && <div className="space-y-3">
      <p className="text-xs leading-6 text-[var(--muted-foreground)]">{t('learner.courseWork.outlineLead')}</p>
      {outline.sections.length === 0
        ? <p className="text-sm leading-7 text-[var(--muted-foreground)]">{t('learner.courseWork.noSections')}</p>
        : <ul className="space-y-2">{outline.sections.map(section => <li key={section.id} className="rounded-xl border border-[var(--border)] p-3">
          <label className="flex items-start gap-2.5 text-sm font-medium">
            <input type="checkbox" className="mt-1" checked={selected.includes(section.id)} disabled={disabled}
              onChange={event => setChosen(current => {
                const base = current ?? selected
                return event.target.checked ? [...base, section.id] : base.filter(id => id !== section.id)
              })} />
            <span className="min-w-0 break-words">{section.title}</span>
          </label>
          <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{t('learner.courseWork.evidenceCount', { count: section.evidence.length })}</p>
          {section.evidence.length > 0 && <details className="mt-2">
            <summary className="cursor-pointer text-xs text-[var(--muted-foreground)]">{t('learner.courseWork.quotes')}</summary>
            <ul className="mt-2 space-y-2">{section.evidence.map(row => <li key={row.point_id} className="text-xs leading-6">
              <p className="font-medium">{row.title} · {row.filename} · {t(`learner.courseWork.${row.page_kind}`, { page: row.page })}</p>
              {row.stale
                ? <p className="text-[var(--destructive)]">{t('learner.courseWork.staleEvidence')}</p>
                : <blockquote className="mt-1 border-l-2 border-[var(--border)] pl-3 text-[var(--muted-foreground)]">{row.quote}</blockquote>}
            </li>)}</ul>
          </details>}
        </li>)}</ul>}
      {outline.notes.length > 0 && <ul className="space-y-1 text-xs leading-6 text-[var(--muted-foreground)]">
        {outline.notes.map(note => <li key={`${note.code}:${note.count ?? ''}`}>
          {t(`learner.courseWork.notes.${note.code}`, note.count === null ? undefined : { count: note.count })}
        </li>)}
      </ul>}
      {outline.sections.length > 0 && selected.length === 0 && <p id="course-work-start-invalid" role="alert" className="text-sm text-[var(--destructive)]">
        {uiText('至少保留一个分段，才能开始第一版。', 'Keep at least one section selected to start the first version.')}
      </p>}
      <button type="button" onClick={() => void start()} disabled={disabled || !selected.length} className={primaryClass}
        aria-describedby={selected.length === 0 ? 'course-work-start-invalid' : undefined}>
        {busy ? t('learner.courseWork.starting') : t('learner.courseWork.start')}
      </button>
    </div>}

    {surface && surface.baseline && surface.baseline_state === 'unverified' && <div role="alert"
      className="space-y-2 rounded-xl border border-[var(--border)] p-3 text-xs leading-6">
      <p>{t('learner.courseWork.baselineUnverified')}</p>
      <button type="button" onClick={() => void rebase()} disabled={disabled} className={secondaryClass}>
        {busy ? t('learner.courseWork.rebasing') : t('learner.courseWork.rebase')}
      </button>
    </div>}

    {surface && surface.baseline && <div className="grid min-w-0 gap-4 lg:grid-cols-2">
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium">{t('learner.courseWork.baseline')}</h3>
          <button type="button" aria-expanded={expanded} aria-controls="course-work-baseline"
            onClick={() => setExpanded(value => !value)} className="text-xs underline underline-offset-4">
            {expanded ? t('learner.courseWork.collapse') : t('learner.courseWork.expand')}
          </button>
        </div>
        <pre id="course-work-baseline" tabIndex={0}
          className={`overflow-auto whitespace-pre-wrap break-words rounded-xl bg-[var(--background)] p-3 text-[13px] leading-6 ${expanded ? 'max-h-none' : 'max-h-72'}`}>{surface.baseline.artifact}</pre>
        <p className="text-xs leading-6 text-[var(--muted-foreground)]">{t('learner.courseWork.baselineSource', { version: surface.baseline.version })}</p>
      </div>
      <div className="min-w-0 space-y-2">
        <label htmlFor="course-work-text" className="text-sm font-medium">{t('learner.courseWork.working')}</label>
        <textarea id="course-work-text" ref={editor} value={text} rows={14} maxLength={80000} disabled={disabled}
          onChange={event => { setText(event.target.value); setConfirmed(false); setNotice('') }}
          aria-describedby="course-work-gate"
          className={`${fieldClass} min-h-72 resize-y font-mono text-[13px] leading-7`} />
      </div>
    </div>}

    {surface && surface.baseline && <div className="space-y-3 border-t border-[var(--border)] pt-4">
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => void save()} disabled={disabled || !dirty} className={secondaryClass}>
          {busy ? t('learner.courseWork.saving') : t('learner.courseWork.save')}
        </button>
        <button type="button" onClick={() => void check()} disabled={disabled} className={secondaryClass}>
          {t('learner.courseWork.check')}
        </button>
        <button type="button" onClick={() => void submit()} disabled={!canSubmit} className={primaryClass}>
          <ShieldCheck size={15} />{t('learner.courseWork.submit', { version: surface.draft.version })}
        </button>
      </div>
      <p className="text-xs leading-6 text-[var(--muted-foreground)]">
        {t('learner.courseWork.submitRange', {
          version: surface.draft.version,
          count: gate?.changed_sections.length ?? 0,
          characters: gate?.changed_characters ?? 0,
        })}
      </p>
      {gate?.requires_confirmation && gate.changed_sections.length > 0 && <div data-testid="course-work-changed" className="rounded-lg bg-[var(--muted)]/35 p-3 text-xs leading-6">
        <p className="font-medium">{t('learner.courseWork.changedSections', { count: gate.changed_sections.length })}</p>
        <ul className="mt-1 list-disc pl-5 text-[var(--muted-foreground)]">
          {gate.changed_sections.map(id => <li key={id}>{titles.get(id) ?? id}</li>)}
        </ul>
        <p className="mt-1 text-[var(--muted-foreground)]">{t('learner.courseWork.changedCharacters', { count: gate.changed_characters })}</p>
      </div>}
      <label className="flex items-start gap-2.5 text-sm leading-7">
        <input type="checkbox" className="mt-1.5" checked={confirmed} disabled={disabled}
          onChange={event => setConfirmed(event.target.checked)} />
        <span>{t('learner.courseWork.confirm')}</span>
      </label>
      {submitBlock && <p role="status" className="text-xs leading-6 text-[var(--muted-foreground)]">{submitBlock}</p>}
      {notice && <p role="alert" className="text-xs leading-6 text-[var(--destructive)]">{notice}</p>}
      {surface.submission && <p role="status" className="text-xs leading-6">
        {t('learner.courseWork.submitted', {
          version: surface.submission.version,
          when: new Date(surface.submission.submitted_at).toLocaleString(i18n.language),
        })}
      </p>}
    </div>}

    {courseId && surface?.baseline && <a href="#course-draft-feedback" className={secondaryClass}>
      {i18n.language.startsWith('zh') ? '按评分要求检查' : 'Check against a rubric'}
    </a>}
    {courseId && surface?.baseline && <CourseDraftFeedback key={`${account}:${workspaceId}:${task.id}`}
      courseId={courseId} taskId={task.id} workspace={workspaceId} revision={surface.task_updated_at}
      sections={surface.sections} dirty={dirty} disabled={disabled} onFindExcerpt={excerpt => {
        const start = text.indexOf(excerpt)
        if (!editor.current || start < 0) return
        editor.current.focus()
        editor.current.setSelectionRange(start, start + excerpt.length)
      }} />}

    {courseId && surface && <div className="space-y-3 border-t border-[var(--border)] pt-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-medium">{t('learner.courseWork.history')}</h3>
        <button type="button" onClick={() => void download()} disabled={disabled} className={secondaryClass}>
          <Download size={15} />{t('learner.courseWork.export')}
        </button>
      </div>
      <p className="text-xs leading-6 text-[var(--muted-foreground)]">
        {t('learner.courseWork.exportRange', { count: lineage?.items.length ?? 0 })}
      </p>
      {lineage && lineage.items.length === 0 && <p className="text-xs leading-6 text-[var(--muted-foreground)]">{t('learner.courseWork.historyEmpty')}</p>}
      {lineage && lineage.items.length > 0 && <ol className="space-y-2">
        {lineage.items.map(item => <li key={item.version} className="rounded-xl border border-[var(--border)] p-3 text-xs leading-6">
          <p className="font-medium">
            {t('learner.courseWork.historyItem', {
              version: item.version,
              when: new Date(item.created_at).toLocaleString(i18n.language),
              summary: t(`learner.courseWork.summary.${item.summary}`),
            })}
            {item.submitted ? ` · ${t('learner.courseWork.historySubmitted')}` : ''}
          </p>
          {item.sections_changed.length > 0 && <p className="text-[var(--muted-foreground)]">
            {t('learner.courseWork.historyDelta', {
              count: item.sections_changed.length,
              characters: item.changed_characters,
            })}
            {' · '}
            {item.sections_changed.map(id => titles.get(id) ?? id).join('、')}
          </p>}
        </li>)}
      </ol>}
    </div>}
  </section>
}
