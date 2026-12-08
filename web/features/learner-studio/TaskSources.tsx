'use client'

import { useEffect, useState } from 'react'
import { StudySources } from '@/components/manual-study/StudyLinks'
import type { SourceCheckItem, SourceRef } from '@/lib/manual-study-api'
import { getTaskSources, TaskBoardError, updateTaskSources } from '@/lib/task-board-api'
import { refreshTaskBoard } from '@/lib/task-board-store'
import type { LearnerTask } from '@/lib/learner-studio'
import { scopedUrl } from '@/lib/workspace-scope'
import { useStudioCopy } from './copy'
import { primaryClass, secondaryClass } from './shared'

export type TaskWorkflowMutation = (action: () => Promise<void>) => Promise<void>
const NO_SOURCES: SourceRef[] = []

function sourceKey(source: SourceRef) {
  return JSON.stringify([source.kind, source.origin_account, source.kb_ref, source.document_key,
    source.source_digest, source.page_index, source.text_digest, source.parser_signature, source.char_start, source.char_end])
}

function originalUrl(source: SourceRef, check: SourceCheckItem | undefined, workspace: string) {
  if (!source.origin_account || !check?.available || !check.url ||
      sourceKey(source) !== sourceKey(check.source_ref) || typeof window === 'undefined') return null
  try {
    const url = new URL(check.url, window.location.origin)
    if (url.origin !== window.location.origin || !url.pathname.startsWith('/api/knowledge-bases/') ||
        url.searchParams.get('source_digest') !== source.source_digest) return null
    url.searchParams.delete('dt_workspace')
    url.searchParams.delete('workspace')
    return scopedUrl(url.pathname + url.search + url.hash, workspace)
  } catch { return null }
}

export function TaskSources({ task, locked, runMutation }: {
  task: LearnerTask
  locked: boolean
  runMutation: TaskWorkflowMutation
}) {
  const { copy } = useStudioCopy()
  const text = copy.workflow
  const sources = task.sources ?? NO_SOURCES
  const workspace = task.workspace_id ?? ''
  const [edit, setEdit] = useState<{ sources: SourceRef[]; version: string } | null>(null)
  const [result, setResult] = useState<{ version: string; items: SourceCheckItem[]; error: boolean } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const savedChecks = result?.version === task.updated_at ? result : null
  const outdated = Boolean(edit && edit.version !== task.updated_at)
  const sourceEdits = Boolean(edit && edit.sources.map(sourceKey).join() !== sources.map(sourceKey).join())

  useEffect(() => {
    if (!sources.length) return
    const abort = new AbortController()
    const version = task.updated_at
    void getTaskSources(task.id, abort.signal)
      .then(({ items }) => {
        if (!abort.signal.aborted) setResult({ version, items, error: false })
      })
      .catch(() => {
        if (!abort.signal.aborted) setResult({ version, items: [], error: true })
      })
    return () => abort.abort()
  }, [task.id, task.updated_at, sources.length, attempt])

  function save() {
    if (!edit || outdated || locked) return
    void runMutation(async () => {
      setNotice('')
      setFailure('')
      try {
        const board = await updateTaskSources(task.id, edit.sources, edit.version)
        if (!board.cards.some(card => card.id === task.id)) throw new TaskBoardError(502)
        setEdit(null)
        setNotice(text.sourcesSaved)
        setAttempt(value => value + 1)
      } catch (error) {
        if (error instanceof TaskBoardError && error.status === 409) {
          setFailure(text.sourcesChanged)
          void refreshTaskBoard()
          setAttempt(value => value + 1)
        } else setFailure(text.sourcesSaveFailed)
      }
    })
  }

  return <section aria-labelledby="task-sources-title" className="min-w-0 space-y-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
    <h2 id="task-sources-title" className="text-base font-semibold">{text.sources}</h2>
    <p className="text-xs leading-6 text-[var(--muted-foreground)]">{text.sourcesHint}</p>
    {!sources.length && <p className="text-sm leading-6 text-[var(--muted-foreground)]">{text.sourcesMissing}</p>}
    {savedChecks?.error && <div role="status" className="text-sm leading-6">{text.sourcesCheckFailed} <button type="button" className="underline underline-offset-4" onClick={() => setAttempt(value => value + 1)}>{copy.retry}</button></div>}
    {sources.length > 0 && !savedChecks && <p role="status" className="text-xs text-[var(--muted-foreground)]">{copy.loading}</p>}
    {sources.length > 0 && <ul className="space-y-2">{sources.map(source => {
      const check = savedChecks?.items.find(item => sourceKey(item.source_ref) === sourceKey(source))
      const href = originalUrl(source, check, workspace)
      return <li key={sourceKey(source)} className="min-w-0 rounded-xl border border-[var(--border)] p-3">
        <p className="break-words text-sm">{check?.title ?? source.document_key}{typeof source.page_index === 'number' ? ` · ${source.page_index + 1}` : ''}</p>
        <p className="mt-1 break-all text-xs text-[var(--muted-foreground)]">{source.source_digest.slice(0, 12)}</p>
        {href && <a href={href} target="_blank" rel="noreferrer" className="mt-2 inline-flex min-h-9 items-center text-sm underline underline-offset-4">{text.openOriginal}</a>}
        {check && !check.available && <p role="status" className="mt-2 text-xs leading-6 text-[var(--muted-foreground)]">{text.sourcesChanged}</p>}
      </li>
    })}</ul>}
    {notice && <p role="status" className="text-sm">{notice}</p>}
    {failure && <p role="alert" className="text-sm leading-6 text-[var(--destructive)]">{failure}</p>}
    {outdated && <p role="status" className="text-sm leading-6 text-[var(--muted-foreground)]">{text.sourcesStaleEdit}</p>}
    {!edit && <button type="button" disabled={locked} className={secondaryClass} onClick={() => {
      setEdit({
        sources: sources.map(({ page_index, ...source }) => typeof page_index === 'number' ? { ...source, page_index } : source),
        version: task.updated_at,
      })
      setNotice('')
      setFailure('')
    }}>{text.manageSources}</button>}
    {edit && <div className="space-y-3">
      <fieldset disabled={locked || outdated} className="min-w-0">
        <StudySources sources={edit.sources} initialChecks={savedChecks?.items} workspace={workspace}
          onChange={next => {
            if (next.length > 12) { setFailure(text.sourcesLimit); return }
            setFailure('')
            setEdit(previous => previous && { ...previous, sources: next })
          }} />
      </fieldset>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={locked || outdated || !sourceEdits} className={primaryClass} onClick={save}>{text.saveSources}</button>
        <button type="button" className={secondaryClass} onClick={() => { setEdit(null); setFailure('') }}>{text.cancelSources}</button>
      </div>
    </div>}
  </section>
}
