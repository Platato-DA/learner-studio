'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { STUDY_DESK, studyLibraryHref } from '@/lib/study-desk-routes'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { listStudyLibraries, libraryKindLabel, studyLibraryApi, studyRequest, type LibrarySummary } from './api'

export function canvasLinks(title: string, note: string) {
  return [...new Set([... `${title}\n${note}`.matchAll(/https?:\/\/[^\s"'<>）】》]+/gi)]
    .map(match => match[0].replace(/[).,;:!?'"\]}]+$/, '')))]
}

export function AddCanvasLink({ card, links, workspace }: { card: string; links: string[]; workspace: string }) {
  const { copy } = useSpaceCopy()
  const [open, setOpen] = useState(false)
  const [url, setUrl] = useState(links.length === 1 ? links[0] : '')
  const [library, setLibrary] = useState('')
  const [libraries, setLibraries] = useState<LibrarySummary[] | null>(null)
  const [status, setStatus] = useState<{ library: string; created: boolean } | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    void listStudyLibraries(workspace, controller.signal).then(data => {
      if (!controller.signal.aborted) setLibraries(data.libraries)
    }).catch(error => { if (!controller.signal.aborted) setError(error.message) })
    return () => controller.abort()
  }, [open, retry, workspace])
  async function add() {
    if (!library || !url || busy) return
    const epoch = recoveryPrincipalEpoch()
    setBusy(true)
    setStatus(null)
    setError('')
    try {
      const result = await studyRequest<{ created: boolean }>(`${studyLibraryApi(library)}/links`, workspace, {
        task_id: card,
        ...(links.length > 1 ? { url } : {}),
      })
      if (activeWorkspaceId() === workspace && recoveryPrincipalEpoch() === epoch) setStatus({ library, created: result.created })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      setBusy(false)
    }
  }
  return <div className="space-y-2">
    <button type="button" className={secondaryClass} aria-expanded={open} onClick={() => setOpen(value => !value)}>{copy('加入资料库', 'Add to library')}</button>
    {open && <fieldset className="space-y-2 rounded-xl border border-[var(--border)] p-3" disabled={busy}>
      {links.length > 1 && <label className="block text-sm">{copy('链接', 'Link')}
        <select aria-label={copy('链接', 'Link')} className={`${fieldClass} mt-1`} value={url} onChange={event => setUrl(event.target.value)}>
          <option value="">{copy('选择一条链接', 'Choose a link')}</option>
          {links.map(link => <option value={link} key={link}>{link}</option>)}
        </select>
      </label>}
      <label className="block text-sm">{copy('目标资料库', 'Destination library')}
        <select className={`${fieldClass} mt-1`} value={library} onChange={event => setLibrary(event.target.value)}>
          <option value="">{libraries ? copy('选择资料库', 'Choose library') : copy('加载资料库…', 'Loading libraries…')}</option>
          {libraries?.map(row => <option key={row.id} value={row.id}>{row.title} · {libraryKindLabel(row, copy)}</option>)}
        </select>
      </label>
      {libraries?.length === 0 && <Link className={secondaryClass} href={scopedUrl(STUDY_DESK, workspace)}>{copy('打开学习台', 'Open study desk')}</Link>}
      <button type="button" className={primaryClass} disabled={!url || !library} onClick={() => void add()}>{copy('确认加入', 'Add link')}</button>
      {error && <div role="alert" className="text-sm"><p>{error}</p>
        {!libraries && <button type="button" className={secondaryClass} onClick={() => { setError(''); setRetry(value => value + 1) }}>{copy('重试', 'Try again')}</button>}
      </div>}
      {status && <div role="status" className="flex flex-wrap items-center gap-2 text-sm">
        <span>{status.created ? copy('已加入资料库', 'Added to library') : copy('此链接已在库中', 'This link is already in the library')}</span>
        <Link className={secondaryClass} href={studyLibraryHref(status.library, workspace)}>{copy('打开资料库', 'Open library')}</Link>
      </div>}
    </fieldset>}
  </div>
}
