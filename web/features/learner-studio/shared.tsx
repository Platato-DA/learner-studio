'use client'

import Link from 'next/link'
import { useEffect, useId, useState, useSyncExternalStore, type ReactNode } from 'react'
import { ArrowRight, BookOpen, CalendarDays, FilePenLine, RotateCcw } from 'lucide-react'
import { listCourses, type StudyCourse } from '@/lib/courses-api'
import { getTodayAgenda, type TodayAgenda } from '@/lib/today-api'
import { refreshTaskBoard } from '@/lib/task-board-store'
import { notify } from '@/lib/notifications'
import { normalizeLearnerTask } from '@/lib/learner-studio'
import { updateTaskCard, type LearnerTaskKind, type TaskCard } from '@/lib/task-board-api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { recoveryPrincipal, recoveryPrincipalEpoch, RECOVERY_PRINCIPAL_CHANGED } from '@/lib/recovery-principal'
import { useStudioCopy, type StudioCopy } from './copy'
import { useSpaceCopy } from './space-copy'

export const fieldClass = 'w-full rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2.5 text-sm text-[var(--foreground)] outline-none transition-colors focus:border-[var(--ring)] focus:ring-2 focus:ring-[var(--ring)]/15 disabled:opacity-50'
export const primaryClass = 'motion-press inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-[var(--primary)] px-4 py-2.5 text-sm font-medium text-[var(--primary-foreground)] transition-opacity hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50'
export const secondaryClass = 'motion-press inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-[var(--border)] px-3 py-2 text-sm text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-50'

export function StudioFrame({ children }: { children: ReactNode }) {
  return <div className="h-full min-w-0 overflow-y-auto"><main className="mx-auto w-full max-w-6xl px-5 py-7 sm:px-8 sm:py-10 lg:px-12">{children}</main></div>
}

function subscribeAccount(listener: () => void) {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
}

export function useAccountEpoch() {
  return useSyncExternalStore(subscribeAccount, recoveryPrincipalEpoch, () => 0)
}

export function useRecoveryPrincipal() {
  return useSyncExternalStore(subscribeAccount, recoveryPrincipal, () => null)
}

export function useStudioCourses(workspaceId = activeWorkspaceId(), enabled = true) {
  const accountEpoch = useAccountEpoch()
  const [attempt, setAttempt] = useState(0)
  const requestKey = JSON.stringify([accountEpoch, workspaceId, attempt])
  const [result, setResult] = useState<{ key: string; courses: StudyCourse[]; error: boolean } | null>(null)
  useEffect(() => {
    if (!enabled) return
    let active = true
    void listCourses({ force: true, workspaceId }).then(courses => {
      if (active && recoveryPrincipalEpoch() === accountEpoch) setResult({ key: requestKey, courses, error: false })
    }).catch(() => {
      if (active && recoveryPrincipalEpoch() === accountEpoch) setResult({ key: requestKey, courses: [], error: true })
    })
    return () => { active = false }
  }, [requestKey, workspaceId, enabled, accountEpoch])
  const current = enabled && result?.key === requestKey ? result : null
  return { courses: current?.courses ?? [], error: current?.error ?? false, loading: enabled && current === null, retry: () => setAttempt(value => value + 1) }
}

export function useTodayAgenda(enabled = true) {
  // DEBUG

  const accountEpoch = useAccountEpoch()
  const [attempt, setAttempt] = useState(0)
  const requestKey = JSON.stringify([accountEpoch, attempt])
  const [result, setResult] = useState<{ key: string; agenda: TodayAgenda | null; error: boolean } | null>(null)
  useEffect(() => {
    if (!enabled) return
    let active = true
    void getTodayAgenda().then(agenda => {
      if (active && recoveryPrincipalEpoch() === accountEpoch) setResult({ key: requestKey, agenda, error: false })
    }).catch(() => {
      if (active && recoveryPrincipalEpoch() === accountEpoch) setResult({ key: requestKey, agenda: null, error: true })
    })
    return () => { active = false }
  }, [requestKey, enabled, accountEpoch])
  const current = enabled && result?.key === requestKey ? result : null
  return { agenda: current?.agenda ?? null, error: current?.error ?? false, loading: enabled && current === null, retry: () => setAttempt(value => value + 1) }
}

export function TaskLoadState({ loading, error, copy }: { loading: boolean; error: boolean; copy: StudioCopy }) {
  return <>
    {error && <div role="alert" className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 text-sm"><p>{copy.loadFailure}</p><button type="button" onClick={() => void refreshTaskBoard()} className={secondaryClass}><RotateCcw size={14} />{copy.retry}</button></div>}
    {loading && !error && <div role="status" className="space-y-3 py-5"><p className="text-sm text-[var(--muted-foreground)]">{copy.loading}</p><div aria-hidden className="h-24 rounded-xl bg-[var(--muted)]/50" /><div aria-hidden className="h-24 rounded-xl bg-[var(--muted)]/50" /></div>}
  </>
}

export function KindIcon({ kind, size = 17 }: { kind: LearnerTaskKind; size?: number }) {
  const Icon = kind === 'exam' ? CalendarDays : kind === 'coursework' ? FilePenLine : BookOpen
  return <Icon size={size} strokeWidth={1.7} aria-hidden />
}

export function TaskSummary({ card, courseName, pending, toggleStatus = false }: { card: TaskCard; courseName?: string; pending?: boolean; toggleStatus?: boolean }) {
  const { copy, locale } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const titleId = useId()
  const detailsId = `${titleId}-details`
  const task = normalizeLearnerTask(card)
  const nextStep = task.next_action || task.note
  const [busy, setBusy] = useState(false)
  async function toggle() {
    setBusy(true)
    try { await updateTaskCard(task.id, { status: task.status === 'done' ? 'todo' : 'done', expected_updated_at: task.updated_at }) }
    catch { notify(ux('进度更新失败，请重试。', 'Could not update progress. Try again.'), { tone: 'error' }); void refreshTaskBoard() }
    finally { setBusy(false) }
  }
  return <article className="flex min-w-0 items-center border-b border-[var(--border)] last:border-0">
    {toggleStatus && !task.archived && <label className="grid size-11 shrink-0 place-items-center"><input type="checkbox" checked={task.status === 'done'} disabled={busy}
      aria-label={ux(`完成任务 ${task.title}`, `Complete task ${task.title}`)} onChange={() => void toggle()} /></label>}
    <Link href={scopedUrl(`/tasks/${encodeURIComponent(task.id)}`, task.workspace_id ?? '')}
      aria-labelledby={titleId} aria-describedby={detailsId}
      className="group flex min-w-0 flex-1 items-start gap-3 rounded-xl px-2.5 py-4 text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--ring)] sm:gap-4 sm:px-3.5">
      <span className="mt-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[var(--muted)]/55 text-[var(--muted-foreground)]"><KindIcon kind={task.kind} /></span>
      <div className="min-w-0 flex-1">
        <div id={detailsId} className="mb-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--muted-foreground)]">
          <span>{copy.kinds[task.kind]}</span>
          {courseName && <span className="[overflow-wrap:anywhere]">{courseName}</span>}
          <span>{task.archived ? copy.archived : copy.statuses[task.status]}</span>
          {pending && <span className="rounded border border-dashed border-[var(--studio-accent)] px-1.5 py-0.5">{ux('待确认', 'Awaiting confirmation')}</span>}
          {task.evidence_state !== 'unverified' && <span>{copy.evidenceStates[task.evidence_state]}</span>}
          {task.due_at && <span>{copy.due} {new Date(task.due_at).toLocaleString(locale, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</span>}
        </div>
        <p id={titleId} className="break-words text-base font-medium leading-7">{task.title}</p>
        {nextStep && <p className="mt-1 line-clamp-2 whitespace-pre-wrap break-words text-sm leading-6 text-[var(--muted-foreground)]">{nextStep}</p>}
      </div>
      <ArrowRight size={17} className="mt-1.5 shrink-0 text-[var(--muted-foreground)]" aria-hidden />
    </Link>
  </article>
}
