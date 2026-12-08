'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import dynamic from 'next/dynamic'
import { useRouter, useSearchParams } from 'next/navigation'
import { ArrowLeft, BookOpen, History, Plus } from 'lucide-react'
import { notifySessionsChanged } from '@/lib/session-events'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { STUDY_DESK, studyLibraryHref } from '@/lib/study-desk-routes'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { studyLibraryApi, studyRequest, type LibraryCitation, type LibraryConversationRow, type LibraryView } from './api'
import { LibraryConversation } from './LibraryConversation'
import { LibraryHistory } from './LibraryHistory'
import { LibraryReader } from './LibraryReader'
import { selectedLibrarySources, LibrarySources, sourceInProgress } from './LibrarySources'
import { LibraryOutputs } from './LibraryOutputs'
import { SaveLibraryNote, type SavedAnswer } from './LibraryNotes'
import { readDeskState, useStudyDeskScope, writeDeskState } from './state'

const LegacyChat = dynamic(() => import('@/features/chat/components/ChatWorkspace'))
type Panel = 'sources' | 'chat' | 'outputs'
const panelIds: Panel[] = ['sources', 'chat', 'outputs']

export function StudyDesk({ libraryId }: { libraryId: string }) {
  const scope = useStudyDeskScope()
  return <LibraryWorkspace key={`${scope.key}:${libraryId}`} id={libraryId}
    workspace={scope.workspace} deviceKey={`study-desk:${scope.key}:${libraryId}`} />
}

function LibraryWorkspace({ id, workspace, deviceKey }: { id: string; workspace: string; deviceKey: string }) {
  const { copy } = useSpaceCopy()
  const search = useSearchParams()
  const router = useRouter()
  const [view, setView] = useState<LibraryView | null>(null)
  const [history, setHistory] = useState<LibraryConversationRow[] | null>(null)
  const [error, setError] = useState('')
  const [historyError, setHistoryError] = useState('')
  const [createError, setCreateError] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [creating, setCreating] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [panel, setPanel] = useState<Panel>('chat')
  const [sourcesOpen, setSourcesOpen] = useState(true)
  const [outputsOpen, setOutputsOpen] = useState(false)
  const [choices, setChoices] = useState<Record<string, boolean>>({})
  const [citation, setCitation] = useState<LibraryCitation | null>(null)
  const [savedAnswer, setSavedAnswer] = useState<SavedAnswer | null>(null)
  const [notesRevision, setNotesRevision] = useState(0)
  const [prompt, setPrompt] = useState<{ text: string }>()
  const viewRead = useRef(0)
  const historyRead = useRef(0)
  const conversation = search.get('conversation') || ''
  const active = history?.find(row => row.session_id === conversation)
  const base = studyLibraryApi(id)

  useEffect(() => {
    setChoices(readDeskState(`${deviceKey}:choices`, {}))
    const lastPanel = readDeskState<Panel>(`${deviceKey}:panel`, 'chat')
    setPanel(conversation ? 'chat' : lastPanel)
    // A change of query in this library keeps the panel the learner chose.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceKey])

  const refresh = useCallback(async (signal?: AbortSignal) => {
    const epoch = recoveryPrincipalEpoch()
    const read = ++viewRead.current
    const current = () => read === viewRead.current && !signal?.aborted &&
      activeWorkspaceId() === workspace && recoveryPrincipalEpoch() === epoch
    try {
      const next = await studyRequest<LibraryView>(base, workspace, undefined, signal)
      if (current()) { setView(next); setError('') }
    } catch (reason) {
      if (current()) setError(reason instanceof Error ? reason.message : String(reason))
    }
  }, [base, workspace])

  async function refreshSources() {
    setRefreshing(true)
    try {
      await refresh()
    } finally {
      setRefreshing(false)
    }
  }

  const refreshHistory = useCallback(async (signal?: AbortSignal) => {
    const epoch = recoveryPrincipalEpoch()
    const read = ++historyRead.current
    const current = () => read === historyRead.current && !signal?.aborted &&
      activeWorkspaceId() === workspace && recoveryPrincipalEpoch() === epoch
    try {
      const next = await studyRequest<{ conversations: LibraryConversationRow[] }>(`${base}/conversations`, workspace, undefined, signal)
      if (current()) { setHistory(next.conversations); setHistoryError('') }
    } catch (reason) {
      if (current()) setHistoryError(reason instanceof Error ? reason.message : String(reason))
    }
  }, [base, workspace])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    void refreshHistory(controller.signal)
    return () => controller.abort()
  }, [refresh, refreshHistory])

  const parsing = Boolean(view?.sources.some(sourceInProgress))
  useEffect(() => {
    if (!parsing) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      await refresh(controller.signal)
      if (!controller.signal.aborted) timer = setTimeout(() => void poll(), 1500)
    }
    timer = setTimeout(() => void poll(), 1500)
    return () => { clearTimeout(timer); controller.abort() }
  }, [parsing, refresh])

  function showPanel(next: Panel) {
    setPanel(next)
    writeDeskState(`${deviceKey}:panel`, next)
  }

  function openConversation(session: string) {
    showPanel('chat')
    setHistoryOpen(false)
    router.replace(studyLibraryHref(id, workspace, session), { scroll: false })
  }

  useEffect(() => {
    if (conversation || !history) return
    const previous = readDeskState(`${deviceKey}:conversation`, '')
    const recent = history.find(row => row.session_id === previous) ?? history.find(row => row.binding === 'study_library')
    if (recent) router.replace(studyLibraryHref(id, workspace, recent.session_id), { scroll: false })
  }, [conversation, deviceKey, history, id, router, workspace])

  useEffect(() => {
    if (active) writeDeskState(`${deviceKey}:conversation`, active.session_id)
    setPrompt(undefined)
  }, [active?.session_id]) // eslint-disable-line react-hooks/exhaustive-deps

  async function createConversation(question?: string) {
    if (creating) return
    const epoch = recoveryPrincipalEpoch()
    setCreating(true)
    setCreateError('')
    try {
      const result = await studyRequest<{ session_id: string }>(`${base}/conversations`, workspace, {})
      if (activeWorkspaceId() !== workspace || recoveryPrincipalEpoch() !== epoch) return
      historyRead.current += 1
      setHistory(previous => [{ session_id: result.session_id, title: copy('资料库对话', 'Library conversation'), binding: 'study_library' }, ...(previous ?? [])])
      if (question) setPendingPrompt({ session: result.session_id, text: question })
      openConversation(result.session_id)
      notifySessionsChanged()
      void refreshHistory()
    } catch (reason) {
      setCreateError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      setCreating(false)
    }
  }
  const [pendingPrompt, setPendingPrompt] = useState<{ session: string; text: string }>()
  useEffect(() => {
    if (pendingPrompt?.session !== active?.session_id || !pendingPrompt) return
    setPrompt(pendingPrompt)
    setPendingPrompt(undefined)
  }, [active?.session_id, pendingPrompt])

  const course = view?.library.owner.kind === 'course' ? view.library.owner.id : ''
  const selected = view ? selectedLibrarySources(view.sources, choices) : []
  const labels = {
    sources: copy('资料', 'Sources'), chat: copy('对话', 'Conversation'), outputs: copy('成果', 'Outputs'),
  }

  return <div className="flex h-full min-h-0 min-w-0 flex-col bg-[var(--background)]">
    <header className="flex shrink-0 flex-wrap items-center gap-2 border-b border-[var(--border)] px-4 py-2 sm:px-6">
      <Link href={scopedUrl(STUDY_DESK, workspace)} className="inline-flex min-h-11 items-center gap-2 rounded-lg px-2 text-sm text-[var(--muted-foreground)] hover:bg-[var(--muted)] focus-visible:outline focus-visible:outline-2">
        <ArrowLeft size={16} aria-hidden />{copy('学习台', 'Study desk')}
      </Link>
      {view && <h1 className="order-last w-full min-w-0 break-words font-serif text-xl font-semibold sm:order-none sm:w-auto sm:flex-1">{view.library.title}</h1>}
      {view && <div className="ml-auto flex flex-wrap items-center gap-2">
        {course && <Link className={secondaryClass} href={scopedUrl(`/courses/${encodeURIComponent(course)}`, workspace)}><BookOpen size={15} aria-hidden />{copy('课程详情', 'Course details')}</Link>}
        {active?.binding === 'study_library' && <button type="button" className={secondaryClass} disabled={creating}
          aria-label={copy('新建本库对话', 'New library conversation')} onClick={() => void createConversation()}>
          <Plus size={16} aria-hidden /><span className="sr-only sm:not-sr-only">{copy('新对话', 'New chat')}</span></button>}
        <button type="button" className={secondaryClass} aria-expanded={historyOpen} onClick={() => {
          showPanel('chat'); setHistoryOpen(value => !value)
          if (!historyOpen) void refreshHistory()
        }}><History size={16} aria-hidden />{copy('对话历史', 'Conversation history')}</button>
      </div>}
    </header>
    {view && <nav aria-label={copy('资料库面板', 'Library panels')} className="flex shrink-0 gap-2 border-b border-[var(--border)] px-4 py-2 min-[1400px]:hidden">
      {panelIds.map(key => <button key={key} type="button" aria-pressed={panel === key} className={panel === key ? primaryClass : secondaryClass} onClick={() => showPanel(key)}>{labels[key]}</button>)}
    </nav>}
    {error && <div className="flex flex-wrap items-center gap-2 border-b border-[var(--border)] px-4 py-2 text-sm" role="alert">
      <p>{error}</p><button type="button" className={secondaryClass} onClick={() => void refresh()}>{copy('刷新资料', 'Refresh sources')}</button>
    </div>}
    {!view && !error && <p role="status" className="p-4">{copy('正在打开资料库…', 'Opening library…')}</p>}
    {view && <div className="flex min-h-0 min-w-0 flex-1">
      <aside aria-label={labels.sources} className={`min-h-0 overflow-y-auto overscroll-contain min-[1400px]:w-72 min-[1400px]:shrink-0 min-[1400px]:border-r min-[1400px]:border-[var(--border)] ${panel === 'sources' ? 'w-full' : 'hidden'} ${sourcesOpen ? 'min-[1400px]:block' : 'min-[1400px]:hidden'}`}>
        <LibrarySources view={view} workspace={workspace} choices={choices} applyChoices={next => {
          setChoices(next)
          writeDeskState(`${deviceKey}:choices`, next)
        }} refresh={refreshSources}
          openOriginal={source => setCitation({
            title: source.label, kind: source.kind, source_key: source.key, version: source.ref.version,
          })} />
      </aside>
      <section aria-label={labels.chat} className={`min-h-0 min-w-0 flex-1 flex-col min-[1400px]:flex ${panel === 'chat' ? 'flex' : 'hidden'}`}>
        <div className="hidden shrink-0 justify-between gap-2 border-b border-[var(--border)] px-4 py-2 min-[1400px]:flex">
          <button className={secondaryClass} aria-pressed={sourcesOpen} onClick={() => setSourcesOpen(value => !value)}>{labels.sources} · {selected.length}</button>
          <button className={secondaryClass} aria-pressed={outputsOpen} onClick={() => setOutputsOpen(value => !value)}>{copy('学习成果', 'Study outputs')}</button>
        </div>
        {historyOpen && <LibraryHistory id={id} workspace={workspace} rows={history} active={conversation}
          onOpen={openConversation} onCreate={() => void createConversation()} busy={creating} error={historyError} retry={() => void refreshHistory()} />}
        {createError && <p className="px-4 py-2 text-sm text-[var(--destructive)]" role="alert">{createError}</p>}
        {active?.binding === 'study_library' ? <LibraryConversation onSources={() => { setSourcesOpen(true); showPanel('sources') }} key={conversation} library={id} session={conversation} workspace={workspace}
          deviceKey={deviceKey} selected={selected} refreshing={refreshing || Boolean(error)} openCitation={setCitation}
          onSave={messageId => setSavedAnswer({ id: messageId, session: conversation })} prompt={prompt} /> :
          active?.binding === 'course' ? <>
            <p className="px-4 py-2 text-xs text-[var(--muted-foreground)]">{copy('旧课内对话使用原有课程资料范围。', 'This course conversation uses its original course scope.')}</p>
            <div className="min-h-0 flex-1"><LegacyChat embedded key={conversation} /></div>
          </> : <div className="space-y-3 overflow-y-auto p-4 sm:p-6">
            {conversation && historyError ? <p role="alert">{historyError}</p> :
              conversation && !history ? <p role="status">{copy('正在打开对话…', 'Opening conversation…')}</p> :
              conversation ? <p role="status">{copy('这条对话在本库中不可用。', 'This conversation is unavailable in this library.')}</p> : null}
            <button type="button" className={primaryClass} disabled={creating} onClick={() => void createConversation()}>{copy('新建本库对话', 'New library conversation')}</button>
          </div>}
      </section>
      <aside aria-label={labels.outputs} className={`min-h-0 overflow-y-auto overscroll-contain min-[1400px]:w-80 min-[1400px]:shrink-0 min-[1400px]:border-l min-[1400px]:border-[var(--border)] ${panel === 'outputs' ? 'w-full' : 'hidden'} ${outputsOpen ? 'min-[1400px]:block' : 'min-[1400px]:hidden'}`}>
        <LibraryOutputs onSources={() => { setSourcesOpen(true); showPanel('sources') }} view={view} workspace={workspace} deviceKey={deviceKey} notesRevision={notesRevision}
          openCitation={setCitation} selected={selected} citing={Boolean(citation)} refreshing={refreshing}
          refreshSources={refreshSources}
          onQuestion={text => {
            showPanel('chat')
            if (active?.binding === 'study_library') setPrompt({ text })
            else void createConversation(text)
          }} />
      </aside>
    </div>}
    {view && citation && <LibraryReader view={view} citation={citation} workspace={workspace} close={() => setCitation(null)} />}
    {view && savedAnswer && <SaveLibraryNote library={view.library.id} deviceKey={deviceKey} answer={savedAnswer} workspace={workspace}
      onClose={() => setSavedAnswer(null)} onSave={() => {
        setSavedAnswer(null)
        setNotesRevision(value => value + 1)
        setOutputsOpen(true)
        showPanel('outputs')
        void refreshSources()
      }} />}
  </div>
}
