'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { ArrowRight, LibraryBig, Plus } from 'lucide-react'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { studyLibraryHref } from '@/lib/study-desk-routes'
import { StudioFrame, fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { libraryKindLabel, listStudyLibraries, studyLibraryApi, studyRequest, type LibrarySummary } from './api'
import { useStudyDeskScope } from './state'

export function StudyDeskIndex() {
  const scope = useStudyDeskScope()
  return <LibraryList key={scope.key} workspace={scope.workspace} />
}

function LibraryList({ workspace }: { workspace: string }) {
  const { copy } = useSpaceCopy()
  const router = useRouter()
  const [libraries, setLibraries] = useState<LibrarySummary[]>([])
  const [pending, setPending] = useState(true)
  const [refresh, setRefresh] = useState(0)
  const [error, setError] = useState('')
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [createError, setCreateError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    void listStudyLibraries(workspace, controller.signal)
      .then(data => { if (!controller.signal.aborted) setLibraries(data.libraries) })
      .catch(error => { if (!controller.signal.aborted) setError(String(error.message || error)) })
      .finally(() => { if (!controller.signal.aborted) setPending(false) })
    return () => controller.abort()
  }, [workspace, refresh])

  async function createLibrary() {
    if (!name.trim() || busy) return
    const epoch = recoveryPrincipalEpoch()
    setBusy(true)
    setCreateError('')
    try {
      const result = await studyRequest<{ library_id: string }>(studyLibraryApi(), workspace, { name: name.trim() })
      if (activeWorkspaceId() === workspace && recoveryPrincipalEpoch() === epoch) {
        router.push(studyLibraryHref(result.library_id, workspace))
      }
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }

  return <StudioFrame>
    <header className="mb-6 flex flex-wrap items-center justify-between gap-3">
      <h1 className="font-serif text-3xl font-semibold">{copy('学习台', 'Study desk')}</h1>
      <button type="button" className={primaryClass} aria-expanded={creating} onClick={() => setCreating(value => !value)}>
        <Plus size={16} aria-hidden />{copy('新建资料库', 'New library')}
      </button>
    </header>
    {creating && <form className="mb-5 flex flex-wrap items-end gap-2 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4" onSubmit={event => { event.preventDefault(); void createLibrary() }}>
      <label className="min-w-0 flex-1 text-sm">{copy('独立主题名称', 'Topic name')}
        <input className={`${fieldClass} mt-1`} value={name} required maxLength={120} onChange={event => setName(event.target.value)} />
      </label>
      <button className={primaryClass} disabled={busy || !name.trim()}>{copy('创建资料库', 'Create library')}</button>
      {createError && <p role="alert" className="basis-full text-sm text-[var(--destructive)]">{createError}</p>}
    </form>}
    {pending && <p role="status">{copy('正在加载资料库…', 'Loading libraries…')}</p>}
    {error && <div role="alert" className="space-y-2">
      <p>{error}</p><button className={secondaryClass} onClick={() => { setError(''); setPending(true); setRefresh(value => value + 1) }}>{copy('重试', 'Try again')}</button>
    </div>}
    {!pending && !error && !libraries.length && <div className="space-y-2 text-sm text-[var(--muted-foreground)]">
      <p>{copy('还没有资料库。', 'You have no libraries yet.')}</p>
      <p>{copy('新建一个独立主题资料库，或从课程进入。', 'Create a topic library, or start from a course.')}</p>
    </div>}
    <ul className="divide-y divide-[var(--border)] rounded-xl border-[var(--border)] bg-[var(--card)] empty:hidden [&:not(:empty)]:border">
      {libraries.map(library => <li key={library.id}>
        <Link href={studyLibraryHref(library.id, workspace)} className="flex min-h-14 items-center gap-3 px-4 py-2 hover:bg-[var(--muted)] focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2">
          <LibraryBig size={17} className="shrink-0 text-[var(--studio-accent)]" aria-hidden />
          <span className="min-w-0 flex-1 break-words font-medium">{library.title}</span>
          {library.counts?.sources != null && (library.counts.sources > 0
            ? <span className="shrink-0 text-xs text-[var(--muted-foreground)]">{copy(`${library.counts.sources} 份资料`, `${library.counts.sources} materials`)}</span>
            : <span className="shrink-0 text-xs text-[var(--muted-foreground)]">{copy('暂无资料', 'No materials yet')}</span>)}
          <span className="text-xs text-[var(--muted-foreground)]">{libraryKindLabel(library, copy)}</span>
          <ArrowRight size={15} className="shrink-0" aria-hidden />
        </Link>
      </li>)}
    </ul>
    <div className="mt-5 flex flex-wrap gap-2">
      <Link href={scopedUrl('/courses', workspace)} className={secondaryClass}>{copy('课程管理', 'Manage courses')}</Link>
    </div>
  </StudioFrame>
}
