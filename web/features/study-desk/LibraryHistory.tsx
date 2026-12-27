'use client'

import Link from 'next/link'
import { useEffect, useState, type MouseEvent } from 'react'
import { deskConversationHref } from '@/lib/workbench-routes'
import { listSessions, sessionWorkspaceId, type SessionSummary } from '@/lib/session-api'
import { sessionRoute } from '@/lib/mastery-session'
import { scopedUrl } from '@/lib/workspace-scope'
import { primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import type { LibraryConversationRow } from './api'

function openInPlace(event: MouseEvent<HTMLAnchorElement>, session: string, onOpen: (session: string) => void) {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  onOpen(session)
}

export function LibraryHistory({ id, workspace, rows, active, returnTo, onLeave, onOpen, onCreate, busy, error, retry }: {
  onLeave: (event: MouseEvent<HTMLAnchorElement>) => void; returnTo?: string
  id: string; workspace: string; rows: LibraryConversationRow[] | null; active: string
  onOpen: (session: string) => void; onCreate: () => void; busy: boolean; error: string; retry: () => void
}) {
  const { copy } = useSpaceCopy()
  const [all, setAll] = useState(false)
  return <div className="space-y-3 border-b border-[var(--border)] p-4">
    <div className="flex flex-wrap gap-2">
      <button type="button" className={secondaryClass} aria-pressed={!all} onClick={() => setAll(false)}>{copy('本库历史', 'Library history')}</button>
      <button type="button" className={secondaryClass} aria-pressed={all} onClick={() => setAll(true)}>{copy('全部历史', 'All history')}</button>
      {all ? <Link onClick={onLeave} href={scopedUrl('/chat', workspace)} className={primaryClass}>{copy('新建通用对话', 'New general chat')}</Link>
        : <button type="button" className={primaryClass} disabled={busy} onClick={onCreate}>{copy('新建本库对话', 'New library conversation')}</button>}
    </div>
    {all ? <AllHistory returnTo={returnTo} onLeave={onLeave} id={id} workspace={workspace} onOpen={onOpen} /> : <>
      {error && <div role="alert" className="text-sm"><p>{error}</p><button className={secondaryClass} onClick={retry}>{copy('重试', 'Try again')}</button></div>}
      {!rows && !error && <p role="status" className="text-sm">{copy('正在打开本库历史…', 'Opening library history…')}</p>}
      {rows && !rows.length && <p className="text-sm text-[var(--muted-foreground)]">{copy('本库还没有对话。', 'No library conversations yet.')}</p>}
      <ul className="max-h-56 divide-y divide-[var(--border)] overflow-y-auto overscroll-contain">
        {rows?.map(row => <li key={row.session_id}>
          <Link href={deskConversationHref(id, workspace, row.session_id, returnTo)} className="flex min-h-11 items-center justify-between gap-2 px-2 text-sm hover:bg-[var(--muted)]"
            aria-current={active === row.session_id ? 'page' : undefined} scroll={false}
            onClick={event => openInPlace(event, row.session_id, onOpen)}>
            <span className="break-words">{row.title || copy('未命名对话', 'Untitled conversation')}</span>
            {row.binding === 'course' && <span className="shrink-0 text-xs text-[var(--muted-foreground)]">{copy('旧课内对话', 'Course conversation')}</span>}
          </Link>
        </li>)}
      </ul>
    </>}
  </div>
}

function AllHistory({ id, workspace, onOpen, onLeave, returnTo }: { id: string; workspace: string
  onLeave: (event: MouseEvent<HTMLAnchorElement>) => void; returnTo?: string; onOpen: (session: string) => void }) {
  const { copy } = useSpaceCopy()
  const [rows, setRows] = useState<SessionSummary[] | null>(null)
  const [error, setError] = useState('')
  const [page, setPage] = useState(0)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let active = true
    void listSessions(30, page * 30, { force: true, allWorkspaces: true }).then(data => {
      if (active) setRows(data)
    }).catch(error => { if (active) setError(error.message) })
    return () => { active = false }
  }, [page, retry])
  return <>
    {error ? <div role="alert" className="text-sm"><p>{error}</p><button className={secondaryClass} onClick={() => { setError(''); setRetry(value => value + 1) }}>{copy('重试', 'Try again')}</button></div>
      : !rows ? <p role="status">{copy('加载历史…', 'Loading history…')}</p> :
      rows.length ? <ul className="max-h-56 divide-y divide-[var(--border)] overflow-y-auto overscroll-contain">
        {rows.map(row => {
          const inLibrary = row.preferences?.study_library_id === id ||
            (row.preferences?.course_id && `course:${row.preferences.course_id}` === id)
          const local = inLibrary && sessionWorkspaceId(row) === workspace
          const href = local ? deskConversationHref(id, workspace, row.session_id, returnTo) : sessionRoute(row)
          return <li key={href}><Link href={href}
            onClick={local ? event => openInPlace(event, row.session_id, onOpen) : onLeave}
            className="flex min-h-11 items-center break-words px-2 text-sm hover:bg-[var(--muted)]">{row.title || copy('未命名对话', 'Untitled conversation')}</Link></li>
        })}
      </ul> : <p className="text-sm">{copy('没有更多对话。', 'No more conversations.')}</p>}
    <div className="flex flex-wrap gap-2">
      {page > 0 && <button className={secondaryClass} onClick={() => { setRows(null); setError(''); setPage(value => value - 1) }}>{copy('上一页', 'Previous page')}</button>}
      {rows?.length === 30 && <button className={secondaryClass} onClick={() => { setRows(null); setError(''); setPage(value => value + 1) }}>{copy('下一页', 'Next page')}</button>}
      <Link onClick={onLeave} className={secondaryClass} href={scopedUrl('/space/chat-history', workspace)}>{copy('管理对话历史', 'Manage chat history')}</Link>
    </div>
  </>
}
