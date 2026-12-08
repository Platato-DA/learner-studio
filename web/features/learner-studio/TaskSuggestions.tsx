'use client'

import { useEffect, useState } from 'react'
import { confirmTaskSuggestion, getTaskArtifactVersions, getTaskSuggestions, TaskBoardError,
  type LearnerTaskArtifactVersion, type LearnerTaskSuggestion } from '@/lib/task-board-api'
import { refreshTaskBoard } from '@/lib/task-board-store'
import type { LearnerTask } from '@/lib/learner-studio'
import { useStudioCopy } from './copy'
import { primaryClass, secondaryClass } from './shared'
import type { TaskWorkflowMutation } from './TaskSources'

const draftPreviewClass = 'max-h-80 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-[var(--background)] p-3 text-sm leading-6'

export function TaskSuggestions({ task, locked, runMutation }: {
  task: LearnerTask
  locked: boolean
  runMutation: TaskWorkflowMutation
}) {
  const { copy } = useStudioCopy()
  const text = copy.workflow
  const [result, setResult] = useState<{ items: LearnerTaskSuggestion[]; error: boolean } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const [rejected, setRejected] = useState<string[]>([])
  const pending = result?.items.filter(item => !item.applied_updated_at) ?? []

  useEffect(() => {
    const abort = new AbortController()
    void getTaskSuggestions(task.id, abort.signal)
      .then(({ items }) => { if (!abort.signal.aborted) setResult({ items, error: false }) })
      .catch(() => { if (!abort.signal.aborted) setResult(previous => ({ items: previous?.items ?? [], error: true })) })
    return () => abort.abort()
  }, [task.id, attempt])

  function confirm(item: LearnerTaskSuggestion) {
    if (locked || item.expected_updated_at !== task.updated_at || rejected.includes(item.id)) return
    void runMutation(async () => {
      setFailure('')
      setNotice('')
      try {
        const { suggestion, staged_draft: staged } = await confirmTaskSuggestion(task.id, item.id)
        setResult(previous => previous && ({
          ...previous,
          items: previous.items.map(row => row.id === suggestion.id ? suggestion : row),
        }))
        setNotice(staged ? text.draftStaged : text.confirmed)
      } catch (error) {
        if (error instanceof TaskBoardError && error.status === 409) {
          setRejected(previous => [...previous, item.id])
          setFailure(text.suggestionOutdated)
          void refreshTaskBoard()
        } else setFailure(text.confirmFailed)
      }
    })
  }

  return <section aria-labelledby="task-suggestions-title" className="min-w-0 space-y-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 id="task-suggestions-title" className="text-base font-semibold">{text.suggestions}</h2>
      <button type="button" className={secondaryClass} onClick={() => setAttempt(value => value + 1)}>{text.refresh}</button>
    </div>
    <p className="text-xs leading-6 text-[var(--muted-foreground)]">{text.suggestionsHint}</p>
    {!result && <p role="status" className="text-sm text-[var(--muted-foreground)]">{copy.loading}</p>}
    {result?.error && <p role="status" className="text-sm leading-6">{text.suggestionsLoadFailed}</p>}
    {result && !result.error && !pending.length && <p className="text-sm leading-6 text-[var(--muted-foreground)]">{text.suggestionsEmpty}</p>}
    {notice && <p role="status" className="text-sm">{notice}</p>}
    {failure && <p role="alert" className="text-sm leading-6 text-[var(--destructive)]">{failure}</p>}
    {pending.map(item => {
      const outdated = item.expected_updated_at !== task.updated_at || rejected.includes(item.id)
      const next = item.next_action === '' ? text.clearNext : item.next_action
      return <details key={item.id} className="min-w-0 space-y-3 rounded-xl border border-[var(--border)] p-3">
        <summary className="cursor-pointer break-words text-sm font-medium leading-6">
          {next || text.suggestionDraft}
          <span className="ml-2 text-xs font-normal text-[var(--muted-foreground)]">{outdated ? text.suggestionOutdated : text.pending}</span>
        </summary>
        {next && <div><p className="text-xs font-semibold">{text.suggestionNext}</p><p className="mt-1 whitespace-pre-wrap break-words text-sm leading-6">{next}</p></div>}
        {item.artifact_append && <div><p className="mb-1 text-xs font-semibold">{text.suggestionDraft}</p><div className={draftPreviewClass}>{item.artifact_append}</div></div>}
        <div className="text-xs leading-6 text-[var(--muted-foreground)]">
          <p>{item.sources.length ? text.suggestionSources : text.noSuggestionSources}</p>
          {!!item.sources.length && <ul className="list-disc pl-5">{item.sources.map((source, index) => <li key={index} className="break-all">{source.document_key} · {source.source_digest.slice(0, 12)}{typeof source.page_index === 'number' ? ` · ${source.page_index + 1}` : ''}</li>)}</ul>}
        </div>
        <button type="button" disabled={locked || outdated} className={primaryClass} onClick={() => confirm(item)}>{text.confirm}</button>
      </details>
    })}
  </section>
}

export function TaskArtifactHistory({ task }: { task: LearnerTask }) {
  const { copy, locale } = useStudioCopy()
  const text = copy.workflow
  const [open, setOpen] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<{ version: string; items: LearnerTaskArtifactVersion[]; error: boolean } | null>(null)
  const history = result?.version === task.updated_at ? result : null

  useEffect(() => {
    if (!open) return
    const abort = new AbortController()
    const version = task.updated_at
    void getTaskArtifactVersions(task.id, abort.signal)
      .then(({ items }) => { if (!abort.signal.aborted) setResult({ version, items, error: false }) })
      .catch(() => { if (!abort.signal.aborted) setResult({ version, items: [], error: true }) })
    return () => abort.abort()
  }, [task.id, task.updated_at, open, attempt])

  return <details className="min-w-0 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-sm font-semibold">{text.versions}</summary>
    <div className="mt-3 space-y-2">
      {!history && <p role="status" className="text-sm text-[var(--muted-foreground)]">{copy.loading}</p>}
      {history?.error && <p role="status" className="text-sm">{text.versionsFailed} <button type="button" className="underline underline-offset-4" onClick={() => setAttempt(value => value + 1)}>{copy.retry}</button></p>}
      {history && !history.error && !history.items.length && <p className="text-sm text-[var(--muted-foreground)]">{text.versionsEmpty}</p>}
      {history?.items.map(item => <details key={item.version} className="min-w-0 rounded-xl border border-[var(--border)] p-3">
        <summary className="cursor-pointer break-words text-sm leading-6">#{item.version} · {new Date(item.created_at).toLocaleString(locale)} · {{ agent_confirmed: text.confirmedVersion, agent_baseline: text.baselineVersion, learner: text.learnerVersion, legacy: text.legacyVersion }[item.origin]}</summary>
        <div className={`mt-2 ${draftPreviewClass}`}>{item.artifact || text.blankVersion}</div>
      </details>)}
    </div>
  </details>
}
