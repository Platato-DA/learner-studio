'use client'

import { useCallback, useEffect, useRef, useState, type MouseEvent } from 'react'
import Link from 'next/link'
import dynamic from 'next/dynamic'
import { useRouter, useSearchParams } from 'next/navigation'
import { ArrowLeft, BookOpen, History, Plus } from 'lucide-react'
import { notifySessionsChanged } from '@/lib/session-events'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { STUDY_DESK } from '@/lib/study-desk-routes'
import { DraftFlushError, prepareConversationSwitch, requestedConversation, deskMember, readDeskHistory, boundedRead } from '@/lib/course-resume'
import { scopedCourseId } from '@/lib/studio-conversation'
import { deskConversationHref, workbenchReturnHref } from '@/lib/workbench-routes'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { studyLibraryApi, studyRequest, type LibraryCitation, type LibraryConversationRow, type LibraryView } from './api'
import { LibraryConversation, useDeskSession } from './LibraryConversation'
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

function CourseConversation({ library, workspace, session }: { library: string; workspace: string; session: string }) {
  const { copy } = useSpaceCopy()
  const { ready, active, slow, loadError, retryLoad } = useDeskSession(library, workspace, session, 'course')
  if (loadError) return <div role="alert" className="p-4">
    {copy('无法打开指定对话。', 'Could not open this conversation.')}
    <button className={secondaryClass} onClick={retryLoad}>{copy('重试', 'Try again')}</button>
  </div>
  if (!ready || !active) return <p role="status" className="p-4">{copy('正在打开对话…', 'Opening conversation…')}
    {slow && <button type="button" className={secondaryClass} onClick={retryLoad}>{copy('重试', 'Try again')}</button>}
  </p>
  return <LegacyChat embedded deskLibrary={library} />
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
  const [pendingPrompt, setPendingPrompt] = useState<{ session: string; text: string }>()
  const [verified, setVerified] = useState<LibraryConversationRow>()
  const navigation = useRef(0)
  const viewRead = useRef(0)
  const historyRead = useRef(0)
  const requested = requestedConversation(search)
  const conversation = requested ?? ''
  const active = verified?.session_id === conversation ? verified : undefined
  const courseId = scopedCourseId(id)
  const base = studyLibraryApi(id)
  const returnTo = courseId ? workbenchReturnHref(search, workspace, courseId) : undefined

  useEffect(() => {
    setChoices(readDeskState(`${deviceKey}:choices`, {}))
    const lastPanel = readDeskState<Panel>(`${deviceKey}:panel`, 'chat')
    setPanel(requested !== null ? 'chat' : lastPanel)
    // A change of query in this library keeps the panel the learner chose.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceKey])

  const unavailable = copy('这条对话在本库中不可用。', 'This conversation is unavailable in this library.')
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const epoch = recoveryPrincipalEpoch()
    const read = ++viewRead.current
    const current = () => read === viewRead.current && !signal?.aborted &&
      activeWorkspaceId() === workspace && recoveryPrincipalEpoch() === epoch
    try {
      const next = await boundedRead(inner => studyRequest<LibraryView>(base, workspace, undefined, inner), signal)
      if (courseId && (next.library.id !== id || next.library.owner.kind !== 'course' ||
          next.library.owner.id !== courseId || next.library.status === 'archived')) {
        if (current()) { setView(null); setError(unavailable) }
        return
      }
      if (current()) { setView(next); setError('') }
    } catch (reason) {
      if (current()) setError(reason instanceof Error ? reason.message : String(reason))
    }
  }, [base, courseId, id, unavailable, workspace])

  async function refreshSources() {
    setRefreshing(true)
    try {
      await refresh()
    } finally {
      setRefreshing(false)
    }
  }

  const refreshHistory = useCallback(async (signal = new AbortController().signal) => {
    const epoch = recoveryPrincipalEpoch()
    const read = ++historyRead.current
    const current = () => read === historyRead.current && !signal.aborted &&
      activeWorkspaceId() === workspace && recoveryPrincipalEpoch() === epoch
    try {
      const next = await readDeskHistory(id, workspace, signal, inner =>
        studyRequest<{ library_id: string; conversations: LibraryConversationRow[] }>(
          `${base}/conversations`, workspace, undefined, inner))
      if (!current()) return
      const row = deskMember(next, id, workspace, conversation)
      setHistory(next.conversations)
      setVerified(row)
      setHistoryError(requested !== null && !row ? unavailable : '')
    } catch {
      if (!current()) return
      setVerified(undefined)
      setHistoryError(unavailable)
    }
  }, [base, conversation, id, requested, unavailable, workspace])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [refresh])

  useEffect(() => {
    const controller = new AbortController()
    setVerified(undefined)
    setCreating(false)
    setCreateError('')
    setHistoryError('')
    void refreshHistory(controller.signal)
    return () => {
      controller.abort()
      historyRead.current += 1
      navigation.current += 1
    }
  }, [refreshHistory])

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
    router.replace(deskConversationHref(id, workspace, session, returnTo), { scroll: false })
  }

  useEffect(() => {
    if (!view || requested !== null || !history || creating || historyError) return
    const previous = readDeskState(`${deviceKey}:conversation`, '')
    const recent = history.find(row => row.session_id === previous) ?? history.find(row => row.binding === 'study_library')
    if (recent) router.replace(deskConversationHref(id, workspace, recent.session_id, returnTo), { scroll: false })
  }, [creating, requested, deviceKey, history, historyError, id, router, workspace, view, returnTo])

  useEffect(() => {
    if (view && active) writeDeskState(`${deviceKey}:conversation`, active.session_id)
  }, [active, deviceKey, view])

  function leave(event: MouseEvent<HTMLAnchorElement>) {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    void navigateConversation(undefined, undefined, event.currentTarget.getAttribute('href')!)
  }

  async function navigateConversation(session?: string, question?: string, destination?: string) {
    if (creating) return
    const epoch = recoveryPrincipalEpoch()
    const request = ++navigation.current
    const current = () => request === navigation.current && activeWorkspaceId() === workspace && recoveryPrincipalEpoch() === epoch
    setCreating(true)
    setCreateError('')
    try {
      await prepareConversationSwitch()
      if (!current()) return
      if (destination) { router.push(destination); return }
      if (session !== undefined) {
        if (!session) { setCreateError(unavailable); return }
        openConversation(session)
        return
      }
      const result = await studyRequest<{ session_id: string }>(`${base}/conversations`, workspace, {})
      if (!current()) return
      historyRead.current += 1
      setHistory(null)
      if (question) setPendingPrompt({ session: result.session_id, text: question })
      openConversation(result.session_id)
      notifySessionsChanged()
    } catch (reason) {
      if (current()) setCreateError(reason instanceof DraftFlushError
        ? copy('草稿未保存，请检查存储空间后重试。', 'Draft not saved. Check your storage and try again.')
        : reason instanceof Error ? reason.message : String(reason))
    } finally {
      if (current()) setCreating(false)
    }
  }

  const course = view?.library.owner.kind === 'course' ? view.library.owner.id : ''
  const courseHref = course && (returnTo ?? scopedUrl(`/courses/${encodeURIComponent(course)}`, workspace))
  const selected = view ? selectedLibrarySources(view.sources, choices) : []
  const labels = {
    sources: copy('资料', 'Sources'), chat: copy('对话', 'Conversation'), outputs: copy('成果', 'Outputs'),
  }

  return <div className="flex h-full min-h-0 min-w-0 flex-col bg-[var(--background)]">
    <header className="flex shrink-0 flex-wrap items-center gap-2 border-b border-[var(--border)] px-4 py-2 sm:px-6">
      <Link onClick={leave} href={scopedUrl(STUDY_DESK, workspace)} className="inline-flex min-h-11 items-center gap-2 rounded-lg px-2 text-sm text-[var(--muted-foreground)] hover:bg-[var(--muted)] focus-visible:outline focus-visible:outline-2">
        <ArrowLeft size={16} aria-hidden />{copy('学习台', 'Study desk')}
      </Link>
      {view && <h1 className="order-last w-full min-w-0 break-words font-serif text-xl font-semibold sm:order-none sm:w-auto sm:flex-1">{view.library.title}</h1>}
      {view && <div className="ml-auto flex flex-wrap items-center gap-2">
        {courseHref && <Link onClick={leave} className={secondaryClass} href={courseHref}><BookOpen size={15} aria-hidden />{copy('课程详情', 'Course details')}</Link>}
        {active?.binding === 'study_library' && <button type="button" className={secondaryClass} disabled={creating}
          aria-label={copy('新建本库对话', 'New library conversation')} onClick={() => void navigateConversation()}>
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
        {historyOpen && <LibraryHistory onLeave={leave} returnTo={returnTo} id={id} workspace={workspace} rows={history} active={conversation}
          onOpen={session => void navigateConversation(session)} onCreate={() => void navigateConversation()} busy={creating} error={historyError} retry={() => void refreshHistory()} />}
        {createError && <p className="px-4 py-2 text-sm text-[var(--destructive)]" role="alert">{createError}</p>}
        {pendingPrompt && (pendingPrompt.session !== conversation || active?.binding !== 'study_library') &&
          <div className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
            <span>{pendingPrompt.text}</span>
            {pendingPrompt.session !== conversation && pendingPrompt.session ?
              <button className={secondaryClass} onClick={() => void navigateConversation(pendingPrompt.session)}>{copy('回到原对话', 'Return to conversation')}</button> :
              (active?.binding === 'course' || !pendingPrompt.session) &&
              <button className={secondaryClass} disabled={creating} onClick={() => void navigateConversation(undefined, pendingPrompt.text)}>
                {copy('带到新库对话', 'Use in a new library chat')}
              </button>}
            <button className={secondaryClass} onClick={() => setPendingPrompt(undefined)}>{copy('放弃问题', 'Dismiss question')}</button>
          </div>}
        {active?.binding === 'study_library' ? <LibraryConversation onSources={() => { setSourcesOpen(true); showPanel('sources') }} key={conversation} library={id} session={conversation} workspace={workspace}
          deviceKey={deviceKey} selected={selected} refreshing={refreshing || Boolean(error)} openCitation={setCitation}
          onSave={messageId => setSavedAnswer({ id: messageId, session: conversation })} prompt={pendingPrompt?.session === conversation ? pendingPrompt : undefined}
          onPromptHandled={() => setPendingPrompt(undefined)} /> :
          active?.binding === 'course' ? <>
            <p className="px-4 py-2 text-xs text-[var(--muted-foreground)]">{copy('旧课内对话使用原有课程资料范围。', 'This course conversation uses its original course scope.')}</p>
            <div className="min-h-0 flex-1"><CourseConversation key={conversation} session={conversation} library={id} workspace={workspace} /></div>
          </> : <div className="space-y-3 overflow-y-auto p-4 sm:p-6">
            {requested !== null ? (historyError ? <>
              <p role="alert">{historyError}</p>
              <button type="button" className={secondaryClass} onClick={() => void refreshHistory()}>{copy('重试', 'Try again')}</button>
            </> : <p role="status">{copy('正在打开对话…', 'Opening conversation…')}</p>) :
              <button type="button" className={primaryClass} disabled={creating} onClick={() => void navigateConversation()}>{copy('新建本库对话', 'New library conversation')}</button>}
          </div>}
      </section>
      <aside aria-label={labels.outputs} className={`min-h-0 overflow-y-auto overscroll-contain min-[1400px]:w-80 min-[1400px]:shrink-0 min-[1400px]:border-l min-[1400px]:border-[var(--border)] ${panel === 'outputs' ? 'w-full' : 'hidden'} ${outputsOpen ? 'min-[1400px]:block' : 'min-[1400px]:hidden'}`}>
        <div inert={Boolean(pendingPrompt)}><LibraryOutputs onSources={() => { setSourcesOpen(true); showPanel('sources') }} view={view} workspace={workspace} deviceKey={deviceKey} notesRevision={notesRevision}
          openCitation={setCitation} selected={selected} citing={Boolean(citation)} refreshing={refreshing}
          refreshSources={refreshSources}
          onQuestion={text => {
            showPanel('chat')
            if (pendingPrompt) return
            setPendingPrompt({ session: conversation, text })
            if (requested === null) void navigateConversation(undefined, text)
          }} /></div>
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
