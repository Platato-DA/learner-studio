'use client'

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { manualDraftKey, writeStudyDraft } from '@/lib/manual-study-drafts'
import { randomUuid } from '@/lib/random-uuid'
import { notify } from '@/lib/notifications'
import { useRouter, useSearchParams } from 'next/navigation'
import { useTranslation } from 'react-i18next'
import Link from 'next/link'
import { ArrowUpRight, FileUp, Loader2 } from 'lucide-react'
import Modal from '@/components/common/Modal'
import { useRetryFocus } from '@/hooks/useRetryFocus'
import type { LearnerDoubt } from '@/lib/learner-doubts-api'
import { refreshTaskBoard } from '@/lib/task-board-store'
import type { TaskCard } from '@/lib/task-board-api'
import {
  clearSampleSpaces,
  openSampleSpace,
  type SampleSpace,
  type SampleSpaceKey,
} from '@/lib/sample-spaces-api'
import { browserStorage } from '@/shared/storage'
import { recoveryPrincipal, recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { studyLibraryHref } from '@/lib/study-desk-routes'
import { getStudyAgenda, type StudyAgendaSnapshot } from '@/lib/today-api'
import { getStudioSetup } from '@/lib/studio-setup-api'
import { courseScope, flushConversationDraft, GENERAL_SCOPE, recentStudySessions, studioConversationHref, studySessionScope } from '@/lib/studio-conversation'
import type { SessionSummary } from '@/lib/session-api'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useStudioCopy } from '../copy'
import { useSpaceCopy } from '../space-copy'
import { useAccountEpoch, useStudioCourses, useTodayAgenda } from '../shared'
import { sampleShelfState, useCanvasItems, type CanvasItem } from './canvas-store'
import { IdeaCanvas, type IdeaCanvasApi } from './IdeaCanvas'
import type { CaseId } from '../launch/entry-copy'
import { StudioHero, useIdeaCapture } from './StudioHero'
import { CanvasCard } from './CanvasCard'
import { CanvasDock, type CanvasFilter, type CanvasMode } from './CanvasDock'
import { DoubtSheet } from './DoubtSheet'
import { TaskDetail } from '../TaskDetail'
import { StudioQuickAsk } from '../StudioQuickAsk'
import type { CamTarget } from './use-camera'
import { relatedCards } from './related-cards'
import styles from './canvas.module.css'

/** Done and skipped board cards leave the canvas; everything else stays. */
function openOnBoard(item: CanvasItem): boolean {
  if (item.entity !== 'task' && item.entity !== 'idea') return true
  const card = item.payload as TaskCard
  return card.status !== 'done' && !card.skipped
}

type CanvasReturn = {
  card: string
  mode: CanvasMode
  filter: CanvasFilter
  scroll: number
  top?: number
  atEnd?: boolean
  ask?: boolean
}

function returnReadId(ref: string) {
  if (ref.startsWith('task:')) return 'board'
  if (ref.startsWith('doubt:')) return 'doubts'
  if (ref.startsWith('sample:')) return 'samples'
  return ref === 'review:manual' ? 'notebook' : 'practice'
}

function CanvasReadNotice({ label, error, pending, retry, hidden, focusRecovered }: {
  label: string
  error: boolean
  pending: boolean
  retry: () => void
  hidden?: boolean
  focusRecovered: () => void
}) {
  const { copy } = useStudioCopy()
  const { buttonRef, showError, retry: retryRead } = useRetryFocus({ error, pending, retry }, focusRecovered)
  if (!showError) return null
  return (
    <div className={styles.notice} aria-busy={pending} data-folded={hidden || undefined}>
      <p role="alert">{label}</p>
      <button ref={buttonRef} type="button" aria-label={`${copy.retry} · ${label}`}
        aria-disabled={pending} onClick={retryRead}>
        {pending && <Loader2 size={14} aria-hidden className="motion-safe:animate-spin" />}
        {copy.retry}
      </button>
    </div>
  )
}

export function CanvasHome({ scope, wide = true, defaultScatter = wide, onAsk, onLaunch }: {
  scope: string; wide?: boolean; defaultScatter?: boolean; onAsk?: () => void; onLaunch?: (id: CaseId) => void
}) {
  const router = useRouter()
  const query = useSearchParams()
  const { t } = useTranslation()
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const { items, board, boardError, doubts, practice, manualReview, samples, move } = useCanvasItems(scope)
  const capture = useIdeaCapture(scope)
  const [boardRetrying, setBoardRetrying] = useState(false)
  const courseState = useStudioCourses(scope)
  const todayState = useTodayAgenda()
  const accountEpoch = useAccountEpoch()
  const cam = useRef<IdeaCanvasApi | null>(null)
  const heroAnchor = useRef<HTMLDivElement>(null)
  const dockAnchor = useRef<HTMLDivElement>(null)
  const homeRef = useRef<HTMLDivElement>(null)
  const feedScroll = useRef<HTMLDivElement>(null)
  const feedAtEnd = useRef(false)
  const feedHeight = useRef(0)
  const filterControl = useRef<HTMLSelectElement>(null)
  const questionControl = useRef<HTMLButtonElement>(null)
  const examplesControl = useRef<HTMLButtonElement>(null)
  const examplesBody = useRef<HTMLDivElement>(null)
  const storedCamera = useRef<CamTarget | undefined>(undefined)
  const scrollOffset = useRef(0)
  const pendingReturn = useRef<CanvasReturn | null>(null)
  const positionedReturn = useRef(false)
  const keepCurrentFocus = useRef(false)
  const canvasKey = recoveryPrincipal()
    ? `learner-studio.canvas:${JSON.stringify([recoveryPrincipal(), scope])}`
    : ''
  const samplesCollapseKey = recoveryPrincipal()
    ? `learner-studio.samples-collapsed:${JSON.stringify([recoveryPrincipal(), scope])}`
    : ''
  const heroInput = useRef<HTMLInputElement | null>(null)
  const [chosenMode, setMode] = useState<CanvasMode | null>(null)
  const mode = wide ? chosenMode ?? (defaultScatter ? 'scatter' : 'feed') : 'feed'
  const [filter, setFilter] = useState<CanvasFilter>('all')
  const [otherAlertsOpen, setOtherAlertsOpen] = useState(false)
  const clearReturn = useCallback(() => {
    pendingReturn.current = null
    positionedReturn.current = false
    feedScroll.current?.removeAttribute('data-return-anchor')
  }, [])
  useLayoutEffect(() => {
    clearReturn()
    keepCurrentFocus.current = false
    if (!canvasKey) return
    const raw = browserStorage.readRaw('session', canvasKey)
    if (!raw) return
    try {
      const value = JSON.parse(raw)
      const savedMode = value.mode === 'scatter' || value.mode === 'feed' ? value.mode : null
      if (typeof value.card === 'string') {
        pendingReturn.current = value.destination ?? {
          card: value.card, mode: savedMode ?? mode, filter: value.filter, scroll: value.scroll ?? 0,
        }
      }
      if (pendingReturn.current) setMode(pendingReturn.current.mode)
      else if (wide && savedMode) setMode(savedMode)
      if (['all', 'task', 'idea', 'doubt', 'review'].includes(value.filter)) setFilter(value.filter)
      if (typeof value.scroll === 'number') scrollOffset.current = value.scroll
      if (value.camera && ['x', 'y', 's'].every(key => Number.isFinite(value.camera[key]))) {
        storedCamera.current = value.camera
        cam.current?.restore(value.camera)
      }
    } catch { /* The canvas can open with its default view. */ }
  // Read once for each account/workspace. View toggles save independently.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canvasKey])

  useLayoutEffect(() => {
    const feed = feedScroll.current
    if (!feed) return
    feed.scrollTop = scrollOffset.current
    const maintainEnd = () => {
      feedHeight.current = feed.clientHeight
      if (feedAtEnd.current) feed.scrollTop = feed.scrollHeight - feedHeight.current
      scrollOffset.current = feed.scrollTop
    }
    maintainEnd()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(maintainEnd)
    observer.observe(feed)
    return () => observer.disconnect()
  }, [filter, mode])

  const [doubtSheet, setDoubtSheet] = useState(false)
  const doubtInvoker = useRef<HTMLElement | null>(null)
  const askingCard = useRef(false)
  const [ideaId, setIdeaId] = useState<string | null>(null)
  const [captured, setCaptured] = useState<{ id?: string } | null>(null)
  const [doubtId, setDoubtId] = useState<string | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const [examplesOpen, setExamplesOpen] = useState(false)
  const [samplesCollapsed, setSamplesCollapsed] = useState(false)
  useEffect(() => {
    if (!samplesCollapseKey) return
    setSamplesCollapsed(browserStorage.readRaw('local', samplesCollapseKey) === '1')
  }, [samplesCollapseKey])
  const [related, setRelated] = useState<string[]>([])
  const [agenda, setAgenda] = useState<StudyAgendaSnapshot | null>(null)
  const [agendaFailed, setAgendaFailed] = useState(false)
  const [agendaAttempt, setAgendaAttempt] = useState(0)
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [sessionsFailed, setSessionsFailed] = useState(false)
  const [sessionsAttempt, setSessionsAttempt] = useState(0)
  const [sampleBusy, setSampleBusy] = useState<SampleSpaceKey | 'clear' | null>(null)
  const [clearOpen, setClearOpen] = useState(false)
  const [sampleNotice, setSampleNotice] = useState<{ message: string; error: boolean } | null>(null)
  const [setupConfigured, setSetupConfigured] = useState<boolean | null>(null)
  // A ref carries the busy flag so a double fire (CTA + card click) inside one
  // render window still sees the in-flight request.
  const sampleBusyRef = useRef<SampleSpaceKey | 'clear' | null>(null)
  // Links like /studio?doubt_course=<id>#studio-doubts (course page "Record a
  // question") still land on the wall. Read the URL only after mount so the
  // prerendered /studio page hydrates identically.
  useEffect(() => {
    const deepLink = () => {
      const params = new URLSearchParams(window.location.search)
      if (params.has('doubt_course') || params.has('doubt') || window.location.hash === '#studio-doubts') {
        setDoubtId(params.get('doubt'))
        setDoubtSheet(true)
      }
      if (params.has('examples') || window.location.hash === '#studio-samples') setExamplesOpen(true)
    }
    deepLink()
    window.addEventListener('hashchange', deepLink)
    return () => window.removeEventListener('hashchange', deepLink)
  }, [query])
  useEffect(() => {
    const controller = new AbortController()
    void getStudioSetup(controller.signal)
      .then(state => {
        if (!controller.signal.aborted) setSetupConfigured(state.configured)
      })
      .catch(() => {
        // Keep the import-first layout when setup status cannot be read.
      })
    return () => controller.abort()
  }, [accountEpoch, scope])

  useEffect(() => {
    const controller = new AbortController()
    void getStudyAgenda(scope, controller.signal)
      .then(value => {
        if (controller.signal.aborted) return
        setAgenda(value)
        setAgendaFailed(value.tasks === null)
      })
      .catch(() => { if (!controller.signal.aborted) setAgendaFailed(true) })
    return () => controller.abort()
  }, [scope, board?.revision, agendaAttempt])
  const conversationId = query.get('conversation')
  useEffect(() => {
    let current = true
    void recentStudySessions(scope, Boolean(conversationId)).then(rows => {
      if (current) { setSessions(rows); setSessionsFailed(false) }
    }).catch(() => { if (current) setSessionsFailed(true) })
    return () => { current = false }
  }, [scope, conversationId, sessionsAttempt])

  const courses = useMemo(
    () => courseState.courses.filter(course => course.status !== 'archived'),
    [courseState.courses],
  )
  const courseNames = useMemo(
    () => new Map(courseState.courses.map(course => [course.id, course.name])),
    [courseState.courses],
  )

  const recent = sessions.find(session => !session.preferences?.course_id
    || courses.some(course => course.id === session.preferences?.course_id))
  const recentName = courses.find(course => course.id === recent?.preferences?.course_id)?.name
  const recentLibrary = recent
    ? recent.preferences?.study_library_id || (recent.preferences?.course_id ? `course:${recent.preferences.course_id}` : '')
    : ''

  const openTasks = useMemo(() => items.filter(item => item.entity === 'task' && openOnBoard(item)), [items])
  const fresh = board !== null && !courseState.loading && !courseState.error
    && courses.length === 0 && openTasks.length === 0 && !todayState.agenda?.courses.length
  const headline = fresh
    ? ux('一份课件，一个目标。从你卡住的地方开始。', 'Bring a handout or a goal. Start where you got stuck.')
    : ux('今天的学习', 'Today’s study')
  const due = agenda?.tasks?.filter(task => task.due_today || task.overdue).length
  const nextTask = agenda?.tasks?.filter(task => task.status === 'doing')
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0]

  const sampleSpaces = useMemo(
    () => items
      .filter(item => item.entity === 'sample')
      .map(item => item.payload as SampleSpace),
    [items],
  )
  const shelf = useMemo(
    () => sampleShelfState(
      sampleSpaces,
      [
        ...courses.map(course => course.id),
        ...(todayState.agenda?.courses ?? []).map(course => course.course_id),
      ],
      samplesCollapsed,
    ),
    [sampleSpaces, courses, todayState.agenda, samplesCollapsed],
  )
  const samplesReady = board !== null && !courseState.loading && !courseState.error
  const showSamples = samplesReady && shelf.show

  const shown = useMemo(
    () => items.filter(item =>
      openOnBoard(item) &&
      (item.entity === 'sample'
        ? showSamples && filter === 'all' && !shelf.openedKeys.has((item.payload as SampleSpace).key)
        : filter === 'all' || item.entity === filter)),
    [items, filter, showSamples, shelf.openedKeys],
  )
  const feed = useMemo(
    () => [...shown].sort((a, b) => {
      const rank = (ref: string) => related.includes(ref) ? related.indexOf(ref) : related.length
      return rank(a.ref) - rank(b.ref) || Date.parse(b.createdAt) - Date.parse(a.createdAt)
    }),
    [related, shown],
  )

  // Sample opens/clears resolve asynchronously: bail if the workspace or the
  // signed-in principal moved on while the request was in flight.
  const currentHere = () =>
    scope === activeWorkspaceId() && accountEpoch === recoveryPrincipalEpoch()

  const openSample = async (item: CanvasItem) => {
    const sample = item.payload as SampleSpace
    if (sampleBusyRef.current || !currentHere()) return
    sampleBusyRef.current = sample.key
    setSampleBusy(sample.key)
    setSampleNotice(null)
    const showCitation = fresh && setupConfigured !== true
    try {
      const id = await openSampleSpace(sample.key, scope)
      if (currentHere()) {
        if (samplesCollapseKey) browserStorage.removeRaw('local', samplesCollapseKey)
        const course = `/courses/${encodeURIComponent(id)}`
        router.push(scopedUrl(showCitation ? `${course}#materials` : course, scope))
      }
    } catch {
      if (currentHere()) {
        setSampleNotice({ message: copy.canvas.sampleOpenError, error: true })
      }
    } finally {
      sampleBusyRef.current = null
      setSampleBusy(null)
    }
  }

  const onSamplesChanged = () => {
    courseState.retry()
    todayState.retry()
    void refreshTaskBoard()
    doubts.retry()
    practice.retry()
    manualReview.retry()
    samples.retry()
  }

  const clearSamples = async () => {
    if (sampleBusyRef.current || !currentHere()) return
    sampleBusyRef.current = 'clear'
    setSampleBusy('clear')
    setSampleNotice(null)
    try {
      const result = await clearSampleSpaces(scope)
      if (!currentHere()) return
      setSampleNotice({
        message: result.retained.length ? copy.canvas.clearSamplesKept : copy.canvas.clearSamplesDone,
        error: false,
      })
      setClearOpen(false)
      setSamplesCollapsed(true)
      if (samplesCollapseKey) browserStorage.writeRaw('local', samplesCollapseKey, '1')
      onSamplesChanged()
    } catch {
      if (currentHere()) {
        setSampleNotice({ message: copy.canvas.clearSamplesError, error: true })
      }
    } finally {
      sampleBusyRef.current = null
      setSampleBusy(null)
    }
  }

  const openItem = (item: CanvasItem, invoker?: HTMLElement) => {
    if (item.entity === 'sample') {
      void openSample(item)
      return
    }
    if (item.entity === 'idea') {
      invoker?.focus({ preventScroll: true })
      setIdeaId((item.payload as TaskCard).id)
      return
    }
    if (item.entity === 'doubt') {
      doubtInvoker.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      setDoubtId((item.payload as LearnerDoubt).id)
      setDoubtSheet(true)
      return
    }
    if (item.href) persistView(item.ref)
    if (item.href) router.push(scopedUrl(item.entity === 'task' ? `${item.href}?from=canvas` : item.href, scope))
  }

  const askAboutItem = async (item: CanvasItem) => {
    if (askingCard.current) return
    const object = item.payload as TaskCard | LearnerDoubt
    const course = courses.find(row => row.id === object.course_id)
    if (object.course_id && !course) {
      setSampleNotice({ message: ux('这张卡所属的课程暂时不可用。', 'This card’s course is unavailable.'), error: true })
      return
    }
    const target = course ? courseScope(course.id) : GENERAL_SCOPE
    const assertCurrent = () => {
      if (!currentHere()) throw new DOMException('The conversation scope changed', 'AbortError')
    }
    askingCard.current = true
    try {
      await flushConversationDraft()
      const rows = await recentStudySessions(scope, true).catch(() => [])
      const session = rows.find(row => studySessionScope(row) === target)
      assertCurrent()
      if (!wide) persistView(item.ref, chosenMode, filter, true)
      onAsk?.()
      router.push(studioConversationHref({ workspace: scope, scope: target, sessionId: session?.session_id, embedded: wide, card: item.ref }), { scroll: false })
    } catch {
      if (currentHere()) setSampleNotice({ message: ux('暂时无法打开对话，请重试。', 'Could not open the conversation. Try again.'), error: true })
    } finally {
      askingCard.current = false
    }
  }

  const renderCard = (item: CanvasItem, onOpen?: (invoker: HTMLButtonElement) => void) => {
    if (item.entity === 'sample') {
      const sample = item.payload as SampleSpace
      return (
        <CanvasCard
          item={item}
          sampleOpening={sampleBusy === sample.key}
          onSampleOpen={() => openItem(item)}
        />
      )
    }
    let courseName: string | undefined
    let statusColor: string | undefined
    if (item.entity === 'task' || item.entity === 'idea') {
      const card = item.payload as TaskCard
      courseName = card.course_id ? courseNames.get(card.course_id) : undefined
      statusColor = board?.colors?.[card.status]
    } else if (item.entity === 'doubt') {
      courseName = courseNames.get((item.payload as LearnerDoubt).course_id)
    }
    return <CanvasCard item={item} courseName={courseName} statusColor={statusColor}
      onOpen={onOpen}
      onAsk={item.entity !== 'review' ? () => void askAboutItem(item) : undefined} />
  }

  const focusCapture = () => {
    capture.setNote(true)
    if (mode === 'scatter') cam.current?.home()
    setTimeout(() => heroInput.current?.focus(), 0)
  }

  const waitingForBoard = board === null && !boardError
  const taskFilter = filter === 'all' || filter === 'idea' || filter === 'task'
  const reviewFilter = filter === 'all' || filter === 'review'
  const focusFilter = () => filterControl.current?.focus({ preventScroll: true })
  const focusQuestions = () => questionControl.current?.focus({ preventScroll: true })
  const focusExamples = () => {
    if (examplesControl.current) examplesControl.current.focus()
    else focusFilter()
  }
  const reads = [
    {
      id: 'board',
      label: board ? copy.loadFailure : copy.canvas.boardLoadError,
      data: board ?? undefined,
      error: boardError,
      pending: waitingForBoard || boardRetrying,
      relevant: taskFilter,
      focusRecovered: focusFilter,
      retry: async () => {
        setBoardRetrying(true)
        try { await refreshTaskBoard() }
        finally { setBoardRetrying(false) }
      },
    },
    { ...doubts, id: 'doubts', label: copy.canvas.doubtsLoadError, relevant: filter === 'all' || filter === 'doubt', focusRecovered: focusQuestions },
    { ...practice, id: 'practice', label: copy.canvas.practiceLoadError, relevant: reviewFilter, focusRecovered: focusFilter },
    { ...manualReview, id: 'notebook', label: copy.canvas.manualReviewLoadError, relevant: reviewFilter, focusRecovered: focusFilter },
    ...(showSamples && filter === 'all' ? [{
      ...samples, id: 'samples', label: copy.canvas.samplesLoadError, relevant: true, focusRecovered: focusExamples,
    }] : []),
  ]
  const otherAlerts = reads.filter(source => !source.relevant && source.error).length
  const foldOtherAlerts = otherAlerts > 1
  const unconfirmed = reads.filter(source => source.relevant && source.data === undefined)
  const waiting = unconfirmed.some(source => source.pending) || (filter === 'all' && courseState.loading)
  const filterFailed = unconfirmed.some(source => source.error) || (filter === 'all' && courseState.error)

  const findCard = (ref: string) => {
    const selector = mode === 'feed' ? '[data-feed-card]' : '[data-node]'
    return Array.from(homeRef.current?.querySelectorAll<HTMLElement>(selector) ?? [])
      .find(node => node.dataset.node === ref || node.dataset.feedCard === ref)
  }
  const persistView = (card?: string, nextMode = chosenMode, nextFilter = filter, ask = false) => {
    if (!canvasKey) return
    const feed = feedScroll.current
    const scroll = feed?.scrollTop ?? scrollOffset.current
    const element = card && feed ? findCard(card) : null
    const destination = card ? {
      card, mode, filter, scroll, ask, atEnd: feedAtEnd.current,
      top: element && feed ? element.getBoundingClientRect().top - feed.getBoundingClientRect().top : undefined,
    } : pendingReturn.current
    browserStorage.writeRaw('session', canvasKey, JSON.stringify({
      mode: nextMode, filter: nextFilter, scroll,
      camera: cam.current?.snapshot() ?? storedCamera.current,
      card: destination?.card, destination,
    }))
  }
  const cancelReturn = () => {
    if (!pendingReturn.current) return
    clearReturn()
    persistView()
  }
  const changeMode = (value: CanvasMode) => {
    clearReturn()
    setMode(value)
    persistView(undefined, value)
  }
  const changeFilter = (value: CanvasFilter) => {
    if (value === 'mistake') {
      router.push(scopedUrl('/learning/today?' + new URLSearchParams({ view: 'library', status: 'all', tag: t('Mistakes') }), scope))
      return
    }
    clearReturn()
    setFilter(value)
    persistView(undefined, chosenMode, value)
  }
  const persistViewRef = useRef(persistView)
  persistViewRef.current = persistView
  const saveForNavigation = useRef(() => {})
  saveForNavigation.current = () => {
    // A wide embedded conversation can expand into its own route.
    const card = wide ? query.get('card') : null
    const element = card ? findCard(card) : null
    const viewport = feedScroll.current?.getBoundingClientRect()
    const bounds = element?.getBoundingClientRect()
    const visible = bounds && (!viewport || (bounds.top < viewport.bottom && bounds.bottom > viewport.top))
    if (card && visible) persistView(card, chosenMode, filter, true)
    else persistView()
  }
  useEffect(() => {
    const save = () => persistViewRef.current()
    const saveBeforeNavigation = () => saveForNavigation.current()
    window.addEventListener('pagehide', save)
    window.addEventListener('deeptutor:before-workspace-switch', saveBeforeNavigation)
    return () => {
      window.removeEventListener('pagehide', save)
      window.removeEventListener('deeptutor:before-workspace-switch', saveBeforeNavigation)
    }
  }, [])
  useEffect(() => {
    const onFocus = (event: FocusEvent) => {
      if (!pendingReturn.current) return
      if (event.target instanceof HTMLElement && feedScroll.current?.contains(event.target)) {
        clearReturn()
        persistViewRef.current()
      } else {
        keepCurrentFocus.current = true
      }
    }
    document.addEventListener('focusin', onFocus)
    return () => document.removeEventListener('focusin', onFocus)
  }, [clearReturn])
  useLayoutEffect(() => {
    const destination = pendingReturn.current
    if (!destination || destination.mode !== mode || destination.filter !== filter) return
    const element = shown.some(item => item.ref === destination.card) ? findCard(destination.card) : null
    const owner = reads.find(read => read.id === returnReadId(destination.card))
    // Only the card's own read can tell us whether a missing card is gone.
    const checkingSamples = destination.card.startsWith('sample:') && (waiting || filterFailed)
    if (!element && (owner?.pending || owner?.error || checkingSamples)) return
    if (!element && positionedReturn.current) {
      cancelReturn()
      return
    }
    const feed = feedScroll.current
    const keepAnchor = Boolean(feed && element && reads.some(read => read.relevant && (read.pending || read.error)))
    if (keepAnchor) feed?.setAttribute('data-return-anchor', '')
    if (feed) {
      const top = element && destination.top !== undefined
        ? feed.scrollTop + element.getBoundingClientRect().top - feed.getBoundingClientRect().top - destination.top
        : destination.scroll
      feed.scrollTop = destination.atEnd ? feed.scrollHeight - feed.clientHeight : top
      scrollOffset.current = feed.scrollTop
      feedAtEnd.current = Boolean(destination.atEnd)
    }
    const firstPosition = !positionedReturn.current
    pendingReturn.current = null
    if (firstPosition && !keepCurrentFocus.current && document.activeElement === document.body) {
      element?.querySelector<HTMLElement>(destination.ask ? '[data-card-ask]' : '[data-idea-open], [role="button"]')
        ?.focus({ preventScroll: true })
    }
    // Keep the positioned card steady while another source can still insert rows above it.
    if (keepAnchor && feed && element) {
      positionedReturn.current = true
      pendingReturn.current = destination.top === undefined
        ? { ...destination, top: element.getBoundingClientRect().top - feed.getBoundingClientRect().top }
        : destination
    } else {
      clearReturn()
      persistView()
    }
  })

  const dockStatus = <>
    {reads.map(({ id, relevant, label, error, pending, retry, focusRecovered }) => (
      <CanvasReadNotice key={id} label={label} error={error} pending={pending} retry={retry}
        focusRecovered={focusRecovered} hidden={foldOtherAlerts && !otherAlertsOpen && !relevant} />
    ))}
    {foldOtherAlerts && <div className={styles.notice}>
      <button type="button" aria-expanded={otherAlertsOpen} onClick={() => setOtherAlertsOpen(value => !value)}>
        {copy.canvas.otherReadErrors(otherAlerts)}
      </button>
    </div>}
    {!shown.length && (waiting ? (
      <p className={styles.notice} role="status">{copy.canvas.loading}</p>
    ) : !filterFailed ? (
      <div className={styles.notice}>
        <p role="status">{filter === 'all' ? copy.canvas.empty : ux('这个筛选下没有卡片。', 'No cards match this filter.')}</p>
        {filter !== 'all' && <button type="button" onClick={() => changeFilter('all')}>
          {ux('显示全部', 'Show all')}
        </button>}
      </div>
    ) : null)}
    {sampleNotice && !examplesOpen && <p className={styles.notice} role={sampleNotice.error ? 'alert' : 'status'}>
      {sampleNotice.message}
    </p>}
  </>

  const clearLabel = copy.canvas.clearSamples
  const importFirst = setupConfigured !== false
  const importAction = (
    <button className={fresh && importFirst ? styles.primaryAction : undefined} type="button" onClick={() => setImportOpen(true)}>
      <FileUp size={15} aria-hidden />{fresh ? ux('导入第一份课件', 'Import your first handout') : ux('导入课件', 'Import courseware')}
    </button>
  )
  const examplesAction = (fresh || !recent && !nextTask) ? (
    <button ref={examplesControl} className={fresh && !importFirst ? styles.primaryAction : undefined} type="button" onClick={() => setExamplesOpen(true)}>
      {ux('试用示例', 'Try examples')}
    </button>
  ) : null
  const hero = (
    <StudioHero onLaunch={onLaunch} onMistake={() => {
      const query = new URLSearchParams({ view: 'practice', kind: 'mistake' })
      if (capture.text.trim()) {
        const owner = recoveryPrincipal()
        if (!owner) { notify(ux('暂时无法读取账户，请重试。', 'Account unavailable. Try again.'), { tone: 'error' }); return }
        try {
          const id = randomUuid()
          writeStudyDraft(manualDraftKey({ account: owner, workspace: scope, kind: 'attempt', entity: 'mistake:' + id }), { topic: '', question: capture.text.trim(), tags: [t('Mistakes')], rating: 'good' })
          query.set('draft', id)
        } catch { notify(ux('草稿保存失败，请重试。', 'Could not save this draft. Try again.'), { tone: 'error' }); return }
        capture.setText('')
      }
      router.push(scopedUrl('/learning/today?' + query, scope))
    }} capture={capture} stats={headline} inputRef={heroInput} onCaptured={(text, id) => {
      setCaptured({ id })
      const ref = id ? `task:${id}` : null
      const matches = relatedCards(text, shown.filter(item => item.ref !== ref))
      setRelated(ref ? [ref, ...matches] : matches)
    }}>
      <div className={styles.heroFacts}>
        {agendaFailed ? (
          <button type="button" onClick={() => setAgendaAttempt(value => value + 1)}>{ux('任务读取失败，重试', 'Tasks unavailable. Retry')}</button>
        ) : due !== undefined && due > 0 ? (
          <Link href={scopedUrl('/studio/plan?agenda=today', scope)}>
            {ux(`${due} 项今天到期或已逾期`, `${due} due today or overdue`)} <ArrowUpRight size={13} aria-hidden />
          </Link>
        ) : null}
        {sessionsFailed && <button type="button" onClick={() => setSessionsAttempt(value => value + 1)}>
          {ux('学习记录读取失败，重试', 'Could not load recent study. Retry')}
        </button>}
        {recent ? (
          <Link className={styles.primaryAction} href={recentLibrary ? studyLibraryHref(recentLibrary, scope, recent.session_id) : studioConversationHref({ workspace: scope, scope: studySessionScope(recent), sessionId: recent.session_id, embedded: wide })}
            onClick={recentLibrary ? undefined : onAsk}>{ux('继续上次学习', 'Continue last study')}{recentName ? ` · ${recentName}` : ''} <ArrowUpRight size={13} aria-hidden /></Link>
        ) : nextTask ? (
          <Link className={styles.primaryAction} href={scopedUrl(`/tasks/${encodeURIComponent(nextTask.id)}`, scope)}>{ux('继续任务', 'Resume task')} · {nextTask.title} <ArrowUpRight size={13} aria-hidden /></Link>
        ) : null}
      </div>
      <div className={styles.heroActions} id="studio-samples">
        {importFirst ? <>{importAction}{examplesAction}</> : <>{examplesAction}{importAction}</>}
        {fresh && <Link href={scopedUrl('/courses?new=goal', scope)}>{ux('新建自学目标', 'Create a self-study goal')}</Link>}
      </div>
      {captured && <p role="status" data-capture-status className={styles.related}>
        {ux('已记下', 'Idea saved')}
        {captured.id && <button type="button" onClick={() => setIdeaId(captured.id ?? null)}>{ux('查看这张', 'View idea')}</button>}
        {related.length > 0 && <button type="button" onClick={() => {
          setRelated([])
          setCaptured(null)
        }}>{ux('完成', 'Done')}</button>}
      </p>}
    </StudioHero>
  )

  return (
    <div className={styles.root}>
      <div ref={homeRef} className={styles.home} data-mode={mode}>
        {mode === 'feed' ? (
          <div ref={feedScroll} className={styles.wallScroll} onWheel={cancelReturn} onTouchMove={cancelReturn}
            onKeyDown={event => {
              if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(event.key)) cancelReturn()
            }}
            onScroll={event => {
              const feed = event.currentTarget
              // A resizing dock can generate scroll events before the observer
              // reapplies the end anchor against the new viewport.
              if (feed.clientHeight === feedHeight.current) {
                if (positionedReturn.current && Math.abs(feed.scrollTop - scrollOffset.current) > 1) cancelReturn()
                const maximum = feed.scrollHeight - feedHeight.current
                feedAtEnd.current = maximum > 0 && maximum - feed.scrollTop <= 2
              }
              scrollOffset.current = feed.scrollTop
            }}>
            <div className={styles.feedHero}>
              {hero}
            </div>
            {(['review', 'records'] as const).map(group => {
              const cards = feed.filter(item => (item.entity === 'review') === (group === 'review'))
              if (!cards.length) return null
              return <section key={group} className={styles.feedSection} aria-label={group === 'review' ? ux('待复习', 'Due for review') : ux('学习记录', 'Study records')}>
                {filter === 'all' && <h2>{group === 'review' ? ux('待复习', 'Due for review') : ux('最近记录', 'Recent records')}</h2>}
                <div className={styles.wall}>
                  {cards.map(item => (
                    <div key={item.ref} className={styles.wallCell} data-feed-card={item.ref}
                      data-captured={captured?.id && item.ref === `task:${captured.id}` || undefined}>
                      {renderCard(item, invoker => openItem(item, invoker))}
                    </div>
                  ))}
                </div>
              </section>
            })}
          </div>
        ) : (
          <>
            <IdeaCanvas
              items={shown}
              initialLoading={waiting}
              cam={cam}
              related={related}
              captured={captured?.id ? `task:${captured.id}` : undefined}
              hero={heroAnchor}
              dock={dockAnchor}
              renderOverflow={count => (
                <button type="button" className={styles.overflow} onClick={() => {
                  scrollOffset.current = 0
                  feedAtEnd.current = false
                  changeMode('feed')
                }}>
                  {ux('另有 ' + count + ' 张卡片，查看列表', count + ' more · View list')}
                </button>
              )}
              persistedCamera={storedCamera}
              renderCard={renderCard}
              onOpen={openItem}
              onMove={async (item, pos) => {
                const ok = await move(item, pos)
                if (!ok) {
                  setSampleNotice({ message: copy.canvas.moveError, error: true })
                } else if (sampleNotice?.message === copy.canvas.moveError) {
                  setSampleNotice(null)
                }
                return ok
              }}
            />
            <div ref={heroAnchor} className={styles.heroAnchor} data-canvas-hero>{hero}</div>
          </>
        )}
        <Modal isOpen={ideaId !== null} onClose={() => setIdeaId(null)} title={copy.kinds.idea}>
          {ideaId && <TaskDetail taskId={ideaId} onClose={() => setIdeaId(null)} />}
        </Modal>
        <CanvasDock
          dockRef={dockAnchor}
          mode={mode}
          onMode={wide ? changeMode : undefined}
          filter={filter}
          onFilter={changeFilter}
          onCapture={focusCapture}
          onOpenDoubts={event => {
            doubtInvoker.current = event.currentTarget
            setDoubtId(null)
            setDoubtSheet(true)
          }}
          obscured={doubtSheet}
          cam={cam}
          filterRef={filterControl}
          doubtsRef={questionControl}
          status={dockStatus}
        />
        <DoubtSheet
          open={doubtSheet}
          onClose={() => {
            setDoubtSheet(false)
            doubts.retry()
          }}
          courses={courseState.courses}
          workspace={scope}
          doubtId={doubtId}
          invokerRef={doubtInvoker}
        />
        <Modal isOpen={importOpen} onClose={() => setImportOpen(false)} title={ux('导入课件', 'Import courseware')}>
          <StudioQuickAsk importOnly courses={courses} />
        </Modal>
        <Modal isOpen={examplesOpen} onClose={() => setExamplesOpen(false)} title={ux('示例学习空间', 'Example study spaces')}>
          <div ref={examplesBody} role="region" aria-label={ux('示例', 'Examples')} tabIndex={-1}>
            <CanvasReadNotice {...samples} label={copy.canvas.samplesLoadError}
              focusRecovered={() => examplesBody.current?.focus({ preventScroll: true })} />
            {sampleSpaces.length ? (
              <div className="grid gap-3 sm:grid-cols-2">
                {items.filter(item => item.entity === 'sample').map(item => <div key={item.ref}>{renderCard(item)}</div>)}
              </div>
            ) : !samples.error && <p role="status">{samples.pending ? copy.canvas.samplesLoading : copy.canvas.samplesEmpty}</p>}
            {sampleSpaces.some(sample => sample.course_id) && (
              <button className="mt-3 underline" type="button" onClick={() => setClearOpen(true)} disabled={sampleBusy !== null}>
                {clearLabel}
              </button>
            )}
            {sampleNotice && <p role={sampleNotice.error ? 'alert' : 'status'}>{sampleNotice.message}</p>}
          </div>
        </Modal>
        <ConfirmDialog
          open={clearOpen}
          title={clearLabel}
          confirmLabel={clearLabel}
          tone="danger"
          busy={sampleBusy === 'clear'}
          onCancel={() => setClearOpen(false)}
          onConfirm={() => void clearSamples()}
        >
          {copy.canvas.clearSamplesBody}
          {sampleNotice?.error ? (
            <p role="alert" className="mt-2 text-[var(--destructive)]">{sampleNotice.message}</p>
          ) : null}
        </ConfirmDialog>
      </div>
    </div>
  )
}
