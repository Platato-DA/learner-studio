// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import fc from 'fast-check'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { StrictMode, useEffect, useState, type MutableRefObject, type ReactNode, type Ref } from 'react'

import { initI18n } from '@/i18n/init'
import type { ChatState, MessageItem } from '@/features/chat/ChatStateAdapter'
import type { StreamEvent } from '@/features/chat/model/protocol'
import { setPendingPrompt } from '@/lib/pending-prompt'
import { consumePendingPrompt } from '@/lib/pending-prompt'
import { stageLearnerTaskPrompt } from '@/tests/fixtures/legacy-task-prompt'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import type { StudyCourse } from '@/lib/courses-api'
import type { TaskBoard } from '@/lib/task-board-api'
import type { SelectedRecord } from '@/lib/notebook-selection-types'
import type { CourseMaterial, KnowledgePoint } from '@/lib/course-materials-api'

initI18n('en')

/**
 * Smoke coverage for the chat home surface (DT-21 top-15 gap #2).
 *
 * The page has never been imported by any vitest file, so its streaming
 * state machine and the submission-failure banner had no regression
 * protection. These tests mount the real ChatWorkspace with the
 * ChatStateAdapter mocked at its boundary: state transitions are injected
 * the way the adapter's provider would deliver them (rerender with the
 * next state), while heavy leaf surfaces (composer, message list,
 * pickers via next/dynamic) stay as capturing stubs so the file under
 * test is ChatWorkspace's own wiring.
 */

const fixture = vi.hoisted(() => ({
  adapter: {
    state: null as unknown as ChatState,
    setTools: vi.fn(),
    setCapability: vi.fn(),
    configureSession: vi.fn(),
    setKBs: vi.fn(),
    setLLMSelection: vi.fn(),
    setPersonaSelection: vi.fn(),
    setResourceSelection: vi.fn(),
    setReplyLanguageOverride: vi.fn(() => Promise.resolve()),
    sendMessage: vi.fn(),
    cancelStreamingTurn: vi.fn(),
    submitUserReply: vi.fn(async () => true),
    regenerateLastMessage: vi.fn(),
    resendLastMessage: vi.fn(),
    deleteTurn: vi.fn(),
    editMessage: vi.fn(),
    switchBranch: vi.fn(),
    newSession: vi.fn(() => 'draft:general'),
    loadSession: vi.fn(async () => []),
    showCachedSession: vi.fn(() => false),
    loadMessageTrace: vi.fn(async () => undefined),
    releaseMessageTrace: vi.fn(),
    renameSessionTitle: vi.fn(async () => undefined),
    setCourseId: vi.fn(),
  },
  routeSessionId: null as string | null,
  composerProps: null as Record<string, unknown> | null,
  listProps: null as {
    messages: MessageItem[]
    isStreaming: boolean
    canResendLastTurn: boolean
  } | null,
  setActiveSessionId: vi.fn(),
  prefillCalls: vi.fn(),
  prefillDelayMs: 0,
  initialComposerText: '',
  hasDefaultModel: false,
  search: '',
  taskBoard: null as TaskBoard | null,
  courses: [] as StudyCourse[],
  courseCatalog: null as Promise<StudyCourse[]> | null,
  diagramAvailable: false,
  notebookPicks: [] as SelectedRecord[],
  routerPush: vi.fn(),
  appLanguage: 'en',
  openSampleSpace: vi.fn(async () => 'sample-course'),
  listCourseMaterials: vi.fn(async () => ({ materials: [] as CourseMaterial[] })),
}))

const course: StudyCourse = {
  id: 'course-1',
  name: 'Linear Algebra',
  description: '',
  color: '#C65D2E',
  created_at: 1,
  updated_at: 1,
  instructions: '',
  agent_notes: '',
  default_capability: '',
  default_persona: '',
  resources: [],
  syllabus: [],
  status: 'active',
  archived_at: 0,
}

vi.mock('@/features/learner-studio/ModelConnectionCard', () => ({
  ModelConnectionCard: ({
    onClose,
    onConnected,
  }: {
    onClose?: () => void
    onConnected?: (result: unknown, state: unknown) => void
  }) =>
    (
      <div data-testid="model-connection-dialog">
        <button type="button" onClick={() => onClose?.()}>
          Close connection card
        </button>
        <button type="button" onClick={() => onConnected?.({ profile_id: 'connected', model_id: 'tested' }, {})}>
          Simulate connected
        </button>
      </div>
    ),
}))

vi.mock('@/features/chat/ChatStateAdapter', () => ({
  useChatStateAdapter: () => fixture.adapter,
}))

vi.mock('@/features/chat/controllers/useChatRouteSession', () => ({
  useChatRouteSession: () => ({
    sessionId: fixture.routeSessionId,
    router: { push: fixture.routerPush, replace: vi.fn() },
  }),
}))

vi.mock('next/navigation', async importOriginal => {
  const actual = await importOriginal<typeof import('next/navigation')>()
  return {
    ...actual,
    useSearchParams: () => new URLSearchParams(fixture.search),
  }
})

vi.mock('next/dynamic', () => ({
  default: (loader: () => Promise<unknown>) => {
    if (!String(loader).includes('NotebookRecordPicker')) return () => null
    return function NotebookPicker({ open, onApply }: { open: boolean, onApply: (records: SelectedRecord[]) => void }) {
      if (!open) return null
      return <button type="button" onClick={() => onApply(fixture.notebookPicks)}>Apply notebook picks</button>
    }
  },
}))

vi.mock('@/features/capabilities/useCapabilityCatalog', () => ({
  useCapabilityCatalog: () => {
    const capabilities = [
      {
        value: '',
        label: 'Chat',
        description: '',
        allowedTools: ['web_search', 'reason'],
        defaultTools: [],
      },
    ]
    if (fixture.diagramAvailable) capabilities.push({
      value: 'visualize', label: 'Visualize', description: '', allowedTools: [], defaultTools: [],
    })
    return { capabilities, visibleCapabilities: capabilities, isLoading: false }
  },
}))

vi.mock('@/context/AppShellContext', () => ({
  useAppShell: () => ({
    setActiveSessionId: fixture.setActiveSessionId,
    language: fixture.appLanguage,
  }),
}))

vi.mock('@/hooks/useChatWorkspaces', () => ({
  useChatWorkspaces: () => ({ workspaces: [], error: '' }),
}))

vi.mock('@/hooks/useWorkspaceBinding', () => ({
  useWorkspaceBinding: () => ({
    selectWorkspace: vi.fn(),
    error: '',
    pending: false,
  }),
}))

vi.mock('@/hooks/useComposerResources', () => ({
  useComposerResources: () => ({ skills: [], mcp: [] }),
}))

vi.mock('@/hooks/useLLMOptions', () => ({
  useLLMOptions: () => ({
    options: [],
    activeDefault: fixture.hasDefaultModel ? { profile_id: 'p', model_id: 'm' } : null,
    loading: false,
    error: '',
    refresh: vi.fn(),
  }),
}))

vi.mock('@/hooks/useContextBudget', () => ({
  useContextBudget: () => null,
}))

vi.mock('@/lib/courses-api', () => ({
  listCourses: vi.fn(async () => fixture.courseCatalog ?? fixture.courses),
}))

vi.mock('@/lib/task-board-store', () => ({
  useTaskBoard: () => ({ board: fixture.taskBoard, error: false }),
}))

vi.mock('@/lib/session-api', () => ({
  fetchSessionAskHint: vi.fn(async () => ''),
  updateSessionOrganization: vi.fn(async () => ({})),
}))

vi.mock('@/features/knowledge/api/catalog', () => ({
  listKnowledgeBases: vi.fn(async () => []),
}))

vi.mock('@/lib/subagents-api', () => ({
  getSubagentSettings: vi.fn(async () => ({ consult_budget: 3 })),
}))

vi.mock('@/lib/tools-settings', () => ({
  getEnabledOptionalTools: vi.fn(async () => []),
  invalidateEnabledOptionalToolsCache: vi.fn(),
}))

vi.mock('@/lib/sample-spaces-api', () => ({
  openSampleSpace: fixture.openSampleSpace,
}))

vi.mock('@/lib/course-materials-api', () => ({
  listCourseMaterials: fixture.listCourseMaterials,
}))

vi.mock('@/lib/notifications', () => ({
  notify: vi.fn(),
}))

vi.mock('@/lib/chat-export', () => ({
  downloadChatMarkdown: vi.fn(),
}))

vi.mock('@/components/chat/home/ChatComposer', () => ({
  default: function MockChatComposer(
    props: Record<string, unknown> & {
      isStreaming?: boolean
      sendDisabled?: boolean
      onSend?: (content: string) => void
      composerRef?: Ref<HTMLDivElement>
      prefillInputRef?: MutableRefObject<((text: string, append?: boolean) => void) | null>
      inputHeader?: ReactNode
    }
  ) {
    fixture.composerProps = props
    const [input, setInput] = useState(fixture.initialComposerText)
    useEffect(() => {
      const bridge = (text: string, append?: boolean) => {
        if (append) fixture.prefillCalls(text, true)
        else fixture.prefillCalls(text)
        setInput(existing => append && existing ? `${existing}\n\n${text}` : text)
      }
      const install = () => { if (props.prefillInputRef) props.prefillInputRef.current = bridge }
      const timer = fixture.prefillDelayMs ? setTimeout(install, fixture.prefillDelayMs) : undefined
      if (!fixture.prefillDelayMs) install()
      return () => {
        clearTimeout(timer)
        if (props.prefillInputRef?.current === bridge) props.prefillInputRef.current = null
      }
    }, [props.prefillInputRef])
    return (
      <div ref={props.composerRef} data-testid="composer" data-streaming={props.isStreaming ? 'true' : 'false'}>
        {props.inputHeader}
        <textarea aria-label="Learning message" value={input} onChange={event => setInput(event.target.value)} />
        <button type="button" disabled={props.sendDisabled} onClick={() => props.onSend?.('Explain photosynthesis')}>
          Send
        </button>
      </div>
    )
  },
}))

vi.mock('@/features/chat/messages', () => ({
  ChatMessageList: (props: {
    messages: MessageItem[]
    isStreaming: boolean
    canResendLastTurn: boolean
  }) => {
    fixture.listProps = props
    return (
      <div data-testid="message-list" data-streaming={props.isStreaming ? 'true' : 'false'}>
        {props.messages.map((message, index) => (
          <div key={message.id ?? index} data-role={message.role} data-chat-message-role={message.role}>
            {message.content}
          </div>
        ))}
      </div>
    )
  },
}))

vi.mock('@/components/chat/home/StarterSuggestions', () => ({
  default: () => <div data-testid="starter-suggestions" />,
}))

vi.mock('@/components/chat/home/TurnNavigator', () => ({
  TurnNavigator: () => null,
}))

vi.mock('@/components/chat/preview/FilePreviewDrawer', () => ({
  default: () => null,
}))

vi.mock('@/components/watching/WatchingWorkspace', () => ({
  WatchingSessionBridge: () => null,
  WatchingSurface: () => null,
}))

vi.mock('@/components/watching/WatchingPane', () => ({
  WatchingPane: () => null,
  WATCHING_ASK_EVENT: 'dt:watching-ask',
}))

const { default: ChatWorkspace } = await import('@/features/chat/components/ChatWorkspace')

function emptyChatState(): ChatState {
  return {
    sessionKey: 'draft:general',
    sessionId: null,
    sessionTitle: '',
    enabledTools: [],
    activeCapability: '',
    workspaceMode: null,
    knowledgeBases: [],
    llmSelection: null,
    masteryPathId: null,
    masterySessionMode: null,
    workspaceId: null,
    courseId: '',
    personaSelection: '',
    resourceSelection: { skills: [], mcp: [] },
    messages: [],
    isStreaming: false,
    currentStage: '',
    language: 'en',
    replyLanguageOverride: null,
    selectedBranches: {},
    lastTurnFailed: false,
    submissionFailed: false,
    submissionNeedsReview: false,
    submissionNotSaved: false,
  }
}

function streamEvent(
  type: StreamEvent['type'],
  content: string,
  extra: Partial<StreamEvent> = {}
): StreamEvent {
  return {
    type,
    source: 'chat',
    stage: 'responding',
    content,
    timestamp: Date.now() / 1000,
    ...extra,
  } as StreamEvent
}

function renderWorkspace() {
  return render(<ChatWorkspace />)
}

/** Move the mocked adapter to its next state the way its provider would. */
function applyState(patch: Partial<ChatState>) {
  fixture.adapter.state = { ...fixture.adapter.state, ...patch }
}

describe('ChatWorkspace smoke', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    fixture.adapter.sendMessage.mockResolvedValue(true)
    fixture.routeSessionId = null
    fixture.composerProps = null
    fixture.listProps = null
    fixture.adapter.state = emptyChatState()
    fixture.prefillDelayMs = 0
    fixture.initialComposerText = ''
    fixture.hasDefaultModel = false
    sessionStorage.clear()
    fixture.search = ''
    fixture.taskBoard = null
    fixture.courses = []
    fixture.courseCatalog = null
    fixture.diagramAvailable = false
    fixture.notebookPicks = []
    fixture.appLanguage = 'en'
    fixture.openSampleSpace.mockResolvedValue('sample-course')
    fixture.listCourseMaterials.mockResolvedValue({ materials: [] })
    history.replaceState(null, '', '/chat')
    updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'learner-a' })
  })

  it.each([
    { course: 'saved-course', capability: 'chat', scope: 'course:saved-course' },
    { course: '', capability: 'chat', scope: 'general' },
    { course: '', capability: 'study_agenda', scope: 'agenda' },
  ])('resolves a bare session bookmark without showing the previous scope: $scope', async ({ course, capability, scope }) => {
    fixture.routeSessionId = 'durable'
    fixture.search = 'dt_workspace=study&return=%2Ftasks&card=prior-card'
    history.replaceState({ navigation: 'kept' }, '', '/chat/durable?' + fixture.search + '#note')
    applyState({ sessionId: 'previous', sessionKey: 'previous', workspaceId: 'study', courseId: 'previous-course' })
    let finish!: (value: never[]) => void
    fixture.adapter.loadSession.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const view = renderWorkspace()
    await waitFor(() => expect(fixture.adapter.loadSession).toHaveBeenCalled())
    expect(screen.queryByRole('textbox', { name: 'Learning message' })).toBeNull()
    expect(new URL(location.href).searchParams.has('scope')).toBe(false)
    applyState({ sessionId: 'durable', sessionKey: 'durable', workspaceId: 'study', courseId: course, activeCapability: capability })
    await act(async () => { finish([]) })
    view.rerender(<ChatWorkspace />)
    await waitFor(() => expect(new URL(location.href).searchParams.get('scope')).toBe(scope))
    expect(new URL(location.href).searchParams.get('return')).toBe('/tasks')
    expect(new URL(location.href).searchParams.get('card')).toBe('prior-card')
    expect(location.hash).toBe('#note')
    expect(history.state.navigation).toBe('kept')
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toBeVisible()
  })

  it.each([
    { requested: 'course:next-course', course: 'next-course', agenda: false },
    { requested: 'general', course: '', agenda: false },
    { requested: 'agenda', course: '', agenda: true },
  ])('uses the requested scope while the previous session is still in memory: $requested', async ({ requested, course, agenda }) => {
    fixture.routeSessionId = 'next'
    fixture.search = new URLSearchParams({ scope: requested, dt_workspace: 'study' }).toString()
    history.replaceState(null, '', '/chat/next?' + fixture.search)
    applyState({ sessionId: 'previous', sessionKey: 'previous', workspaceId: 'study', courseId: 'old-course',
      activeCapability: agenda ? 'chat' : 'study_agenda' })
    let finish!: (value: never[]) => void
    fixture.adapter.loadSession.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const view = renderWorkspace()
    await waitFor(() => expect(fixture.adapter.loadSession).toHaveBeenCalled())
    expect(fixture.composerProps).toMatchObject({ courseId: course, agendaOnly: agenda, sendDisabled: true })
    expect(fixture.composerProps?.onSelectCourse).toBeUndefined()
    expect(new URL(location.href).searchParams.get('scope')).toBe(requested)
    applyState({ sessionId: 'next', sessionKey: 'next', workspaceId: 'study', courseId: course,
      activeCapability: agenda ? 'study_agenda' : 'chat' })
    await act(async () => { finish([]) })
    view.rerender(<ChatWorkspace />)
    await waitFor(() => expect(fixture.composerProps).toMatchObject({ courseId: course, agendaOnly: agenda }))
  })

  it('corrects a stale scope on the loaded session in browser history without replacing its transcript', async () => {
    fixture.routeSessionId = 'durable'
    fixture.search = 'scope=course%3Awrong&course=wrong&dt_workspace=study'
    history.replaceState(null, '', '/chat/durable?' + fixture.search)
    applyState({ sessionId: 'durable', sessionKey: 'durable', workspaceId: 'study', courseId: 'saved-course' })
    renderWorkspace()
    await waitFor(() => expect(new URL(location.href).searchParams.get('scope')).toBe('course:saved-course'))
    expect(location.pathname).toBe('/chat/durable')
    expect(new URL(location.href).searchParams.get('course')).toBeNull()
    expect(new URL(location.href).searchParams.get('dt_workspace')).toBe('study')
  })

  it('links a no-model chat to setup in the same workspace and keeps a configured chat in place', async () => {
    fixture.search = 'from=studio&scope=general&dt_workspace=seminar'
    applyState({ workspaceId: 'seminar' })
    const view = renderWorkspace()
    const setup = await screen.findByRole('link', { name: 'Set up a model' })
    expect(setup).toHaveAttribute('href', '/settings/llm?dt_workspace=seminar')
    expect(fixture.composerProps?.sendDisabled).toBe(true)

    applyState({ llmSelection: { model_id: 'fixture-model', profile_id: 'fixture-profile' } })
    view.rerender(<ChatWorkspace />)
    expect(screen.queryByRole('link', { name: 'Set up a model' })).toBeNull()
    await waitFor(() => expect(fixture.composerProps?.sendDisabled).toBe(false))
  })

  it('P0-04 directs no-model conversations from any workspace or course to their own setup', async () => {
    const token = fc.stringMatching(/^[a-zA-Z0-9_-]{1,12}$/)
    await fc.assert(fc.asyncProperty(token, token, fc.boolean(), async (workspace, courseId, scopedCourse) => {
      const scope = scopedCourse ? 'course:' + courseId : 'general'
      fixture.courses = [{ ...course, id: courseId }]
      fixture.search = new URLSearchParams({ from: 'studio', scope, dt_workspace: workspace }).toString()
      fixture.adapter.state = { ...emptyChatState(), workspaceId: workspace, courseId: scopedCourse ? courseId : '' }
      history.replaceState(null, '', '/chat?' + fixture.search)
      const surface = renderWorkspace()
      try {
        const setup = within(surface.container)
        const link = await setup.findByRole('link', { name: 'Set up a model' })
        const href = new URL((link as HTMLAnchorElement).href)
        expect([href.pathname, href.searchParams.get('dt_workspace')]).toEqual(['/settings/llm', workspace])
        expect(fixture.composerProps?.sendDisabled).toBe(true)
        applyState({ llmSelection: { model_id: 'fixture-model', profile_id: 'fixture-profile' } })
        surface.rerender(<ChatWorkspace />)
        expect(setup.queryByRole('link', { name: 'Set up a model' })).toBeNull()
      } finally { surface.unmount() }
    }), { numRuns: 12 })
  })

  it('UX-1 answers a blocked no-model send by pointing at the model notice and keeping the draft', async () => {
    fixture.search = 'from=studio&scope=general&dt_workspace=seminar'
    applyState({ workspaceId: 'seminar' })
    renderWorkspace()
    await screen.findByRole('link', { name: 'Set up a model' })
    const input = screen.getByRole('textbox', { name: 'Learning message' })
    fireEvent.change(input, { target: { value: 'Why does Bayes work?' } })
    expect(screen.queryByText('Set up a model before sending. Your draft is kept.')).toBeNull()

    const blocked = fixture.composerProps?.onSendBlocked as (() => void) | undefined
    expect(blocked).toBeTypeOf('function')
    expect(fixture.composerProps?.sendBlockedHint).toBe('Set up a model before sending.')
    act(() => blocked?.())
    const feedback = screen.getByText('Set up a model before sending. Your draft is kept.')
    expect(feedback).toBeVisible()
    const notice = feedback.closest('[data-model-setup-notice]')
    expect(notice).toHaveAttribute('data-attention', 'true')
    expect(notice).toHaveClass('turn-flash')
    expect(input).toHaveValue('Why does Bayes work?')
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()

    // A second attempt replays the attention cue instead of staying silent.
    act(() => blocked?.())
    const replayed = screen.getByText('Set up a model before sending. Your draft is kept.').closest('[data-model-setup-notice]')
    expect(replayed).not.toBe(notice)
    expect(replayed).toHaveClass('turn-flash')
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('holds a draft in an existing session when the saved connection is gone', async () => {
    fixture.routeSessionId = 'durable'
    applyState({ sessionId: 'durable', sessionKey: 'durable', llmSelection: { profile_id: 'gone', model_id: 'old' } })
    renderWorkspace()
    const setup = await screen.findByRole('link', { name: 'Set up a model' })
    expect(fixture.composerProps?.sendDisabled).toBe(true)
    fireEvent.click(setup)
    expect(await screen.findByTestId('model-connection-dialog')).toBeVisible()
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('keeps a bare /chat first question local until connection and confirmation', async () => {
    renderWorkspace()
    await screen.findByRole('link', { name: 'Set up a model' })
    const input = screen.getByRole('textbox', { name: 'Learning message' })
    fireEvent.change(input, { target: { value: 'Explain this page' } })
    expect(fixture.composerProps?.sendDisabled).toBe(true)
    act(() => (fixture.composerProps?.onSendBlocked as () => void)())
    expect(await screen.findByTestId('model-connection-dialog')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Simulate connected' }))
    expect(fixture.adapter.setLLMSelection).toHaveBeenCalledWith({ profile_id: 'connected', model_id: 'tested' })
    expect(input).toHaveValue('Explain this page')
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('opens the connection card on demand, keeps the draft and never auto-sends', async () => {
    fixture.search = 'from=studio&scope=general&dt_workspace=seminar'
    applyState({ workspaceId: 'seminar' })
    const view = renderWorkspace()
    await screen.findByRole('link', { name: 'Set up a model' })
    const input = screen.getByRole('textbox', { name: 'Learning message' })
    fireEvent.change(input, { target: { value: 'Why does Bayes work?' } })

    const blocked = fixture.composerProps?.onSendBlocked as (() => void) | undefined
    act(() => blocked?.())
    expect(await screen.findByTestId('model-connection-dialog')).toBeInTheDocument()
    expect(input).toHaveValue('Why does Bayes work?')
    fireEvent.click(screen.getByRole('button', { name: 'Close connection card' }))
    expect(screen.queryByTestId('model-connection-dialog')).toBeNull()
    expect(input).toHaveValue('Why does Bayes work?')

    fireEvent.click(screen.getByRole('link', { name: 'Set up a model' }))
    expect(await screen.findByTestId('model-connection-dialog')).toBeInTheDocument()
    fixture.search = 'from=studio&scope=course%3Acourse-2&course=course-2&dt_workspace=study'
    history.replaceState(null, '', '/chat?' + fixture.search)
    applyState({ workspaceId: 'study', courseId: 'course-2' })
    view.rerender(<ChatWorkspace />)
    await waitFor(() => expect(screen.queryByTestId('model-connection-dialog')).toBeNull())
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('returns to the question with a connected notice after setup and clears it on scope change', async () => {
    fixture.search = 'from=studio&scope=general&dt_workspace=seminar'
    applyState({ workspaceId: 'seminar' })
    const view = renderWorkspace()
    await screen.findByRole('link', { name: 'Set up a model' })
    const input = screen.getByRole('textbox', { name: 'Learning message' })
    fireEvent.change(input, { target: { value: 'Why does Bayes work?' } })
    const blocked = fixture.composerProps?.onSendBlocked as (() => void) | undefined
    act(() => blocked?.())
    fireEvent.click(await screen.findByRole('button', { name: 'Simulate connected' }))
    expect(screen.queryByTestId('model-connection-dialog')).toBeNull()
    expect(screen.getByText('Connected — ready to send')).toBeVisible()
    expect(input).toHaveValue('Why does Bayes work?')
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()

    fixture.search = 'from=studio&scope=course%3Acourse-2&course=course-2&dt_workspace=study'
    history.replaceState(null, '', '/chat?' + fixture.search)
    applyState({ workspaceId: 'study', courseId: 'course-2' })
    view.rerender(<ChatWorkspace />)
    await waitFor(() => expect(screen.queryByText('Connected — ready to send')).toBeNull())
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('does not offer the no-model send cue once a model is configured', async () => {
    fixture.search = 'from=studio&scope=general&dt_workspace=seminar'
    applyState({ workspaceId: 'seminar', llmSelection: { model_id: 'fixture-model', profile_id: 'fixture-profile' } })
    renderWorkspace()
    await waitFor(() => expect(fixture.composerProps?.sendDisabled).toBe(false))
    expect(fixture.composerProps?.onSendBlocked).toBeUndefined()
  })

  it.each([
    { language: 'en', expected: 'kp-en' },
    { language: 'zh-CN', expected: 'kp-zh' },
  ])('BUG-3 deep-links the same language-aware first citation as the course page: $language', async ({ language, expected }) => {
    fixture.appLanguage = language
    fixture.search = 'from=studio&scope=general&dt_workspace=seminar'
    applyState({ workspaceId: 'seminar' })
    const knowledgePoint = (id: string, page: number, quote: string) => ({
      id, chapter_id: 'chapter-1', title: id, summary: '', page, status: 'confirmed', confirmed_at: 0,
      terms: [], syllabus_matches: [],
      evidence: [{ page, start: 0, end: quote.length, quote, quote_hash: 'hash-' + id, ocr: false }],
    }) as unknown as KnowledgePoint
    fixture.listCourseMaterials.mockResolvedValue({ materials: [{
      id: 'material-1', course_id: 'sample-course', page_count: 4,
      knowledge_points: [
        knowledgePoint('kp-zh', 1, '条件概率是在已知一个事件发生后重新度量不确定性。'),
        knowledgePoint('kp-en', 2, 'Conditional probability means updating uncertainty.'),
      ],
    } as unknown as CourseMaterial] })
    renderWorkspace()
    const sample = await screen.findByRole('button', { name: language === 'en' ? 'See one sample citation →' : '先看一条示例引文 →' })
    fireEvent.click(sample)
    await waitFor(() => expect(fixture.routerPush).toHaveBeenCalledOnce())
    expect(fixture.openSampleSpace).toHaveBeenCalledWith('probability', 'seminar')
    expect(fixture.listCourseMaterials).toHaveBeenCalledWith('sample-course')
    const target = new URL(fixture.routerPush.mock.calls[0][0] as string, 'http://localhost')
    expect(target.pathname).toBe('/courses/sample-course')
    expect(target.searchParams.get('citation')).toBe(expected)
    expect(target.searchParams.get('dt_workspace')).toBe('seminar')
    expect(target.hash).toBe('#materials')
  })

  it('keeps notebook choices added while a language change delays the send', async () => {
    fixture.hasDefaultModel = true
    const record = {
      id: 'before', title: 'First note', notebookId: 'study-notes', notebookName: 'Study notes',
      user_query: '', output: '', type: 'chat',
    };
    const added = { ...record, id: 'after', title: 'New note' };
    let saveLanguage!: () => void;
    fixture.adapter.setReplyLanguageOverride.mockReturnValueOnce(new Promise<void>((resolve) => { saveLanguage = resolve; }));
    renderWorkspace();
    fixture.notebookPicks = [record];
    act(() => (fixture.composerProps?.onSelectNotebookPicker as () => void)());
    const apply = await screen.findByRole('button', { name: 'Apply notebook picks' });
    fireEvent.click(apply);
    act(() => (fixture.composerProps?.onReplyLanguageChange as (value: string) => void)('fr'));
    const admission = (fixture.composerProps?.onSend as (value: string) => Promise<boolean>)('Explain this note');
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled();
    fixture.notebookPicks = [record, added];
    fireEvent.click(apply);
    await act(async () => {
      saveLanguage();
      expect(await admission).toBe(true);
    });
    expect(fixture.adapter.sendMessage.mock.calls[0]?.[3]).toEqual([{ notebook_id: 'study-notes', record_ids: ['before'] }]);
    expect(fixture.composerProps?.selectedNotebookRecords).toEqual([added]);
  });

  function enterTask(workspace = 'study') {
    fixture.search = `task=task-one&dt_workspace=${workspace}&capability=chat`
    history.replaceState(null, '', `/chat?${fixture.search}`)
    fixture.adapter.state = { ...emptyChatState(), workspaceId: workspace }
  }

  function readyTask(workspace = 'study'): TaskBoard {
    return { cards: [{ id: 'task-one', title: 'A private task', note: '', status: 'todo', archived: false, workspace_id: workspace, created_at: '2026-11-03T10:00:00Z', updated_at: '2026-11-03T10:00:00Z' }], session_links: [], colors: { todo: '', doing: '', done: '' }, revision: 1 }
  }

  it.each([false, true])('delivers an editable hand-off once with StrictMode %s', async strict => {
    setPendingPrompt('Work on my learning task', 'chat')
    render(strict ? <StrictMode><ChatWorkspace /></StrictMode> : <ChatWorkspace />)
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('Work on my learning task'))
    expect(fixture.prefillCalls).toHaveBeenCalledOnce()
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('survives StrictMode cleanup while the composer bridge is still loading', async () => {
    vi.useFakeTimers()
    try {
      fixture.prefillDelayMs = 100
      setPendingPrompt('Keep this task context', 'chat')
      render(<StrictMode><ChatWorkspace /></StrictMode>)
      await act(async () => { await vi.advanceTimersByTimeAsync(150) })
      expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('Keep this task context')
      expect(fixture.prefillCalls).toHaveBeenCalledOnce()
      expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
    } finally { vi.useRealTimers() }
  })

  it('preserves text typed before a delayed hand-off bridge becomes ready', async () => {
    vi.useFakeTimers()
    try {
      fixture.prefillDelayMs = 100
      setPendingPrompt('Suggested task context', 'chat')
      render(<StrictMode><ChatWorkspace /></StrictMode>)
      fireEvent.change(screen.getByRole('textbox', { name: 'Learning message' }), { target: { value: 'My own question' } })
      await act(async () => { await vi.advanceTimersByTimeAsync(150) })
      expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('My own question')
      expect(fixture.prefillCalls).not.toHaveBeenCalled()
    } finally { vi.useRealTimers() }
  })

  it('preserves a restored composer draft instead of replacing it with a hand-off', async () => {
    fixture.initialComposerText = 'A draft I already wrote'
    setPendingPrompt('Suggested task context', 'chat')
    render(<StrictMode><ChatWorkspace /></StrictMode>)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)) })
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('A draft I already wrote')
    expect(fixture.prefillCalls).not.toHaveBeenCalled()
  })

  it('keeps a legacy private task prompt out of the composer after task admission', async () => {
    enterTask()
    stageLearnerTaskPrompt('task-one', 'study', 'Private task context')
    const view = render(<StrictMode><ChatWorkspace /></StrictMode>)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)) })
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('')
    fixture.taskBoard = readyTask()
    view.rerender(<StrictMode><ChatWorkspace /></StrictMode>)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)) })
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('')
    expect(fixture.prefillCalls).not.toHaveBeenCalled()
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('never falls back to a generic hand-off for a task URL', async () => {
    enterTask()
    fixture.taskBoard = readyTask()
    setPendingPrompt('A different generic hand-off', 'chat')
    render(<StrictMode><ChatWorkspace /></StrictMode>)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)) })
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('')
    expect(consumePendingPrompt('chat')).toBe('A different generic hand-off')
  })

  it('does not inject another workspace task context', async () => {
    stageLearnerTaskPrompt('task-one', 'study', 'Study workspace private context')
    enterTask('other')
    fixture.taskBoard = readyTask('other')
    render(<StrictMode><ChatWorkspace /></StrictMode>)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)) })
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('')
    expect(fixture.prefillCalls).not.toHaveBeenCalled()
  })

  it.each(['different account', 'same account after sign-out'])('invalidates a consumed task prompt awaiting its bridge after %s', async change => {
    vi.useFakeTimers()
    try {
      enterTask()
      fixture.taskBoard = readyTask()
      fixture.prefillDelayMs = 100
      stageLearnerTaskPrompt('task-one', 'study', 'Account A private artifact')
      render(<StrictMode><ChatWorkspace /></StrictMode>)
      await act(async () => { await vi.advanceTimersByTimeAsync(0) })
      await act(async () => {
        updateRecoveryPrincipal(null)
        updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: change === 'different account' ? 'learner-b' : 'learner-a' })
      })
      await act(async () => { await vi.advanceTimersByTimeAsync(200) })
      expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('')
      expect(fixture.prefillCalls).not.toHaveBeenCalled()
    } finally { vi.useRealTimers() }
  })

  it('renders the empty draft home and bootstraps a new session', async () => {
    fixture.hasDefaultModel = true
    const view = renderWorkspace()

    // The draft session is created once on mount (no session id in the URL).
    await waitFor(() => expect(fixture.adapter.newSession).toHaveBeenCalledTimes(1))
    expect(fixture.adapter.newSession).toHaveBeenCalledWith({
      workspaceId: null,
    })

    // Empty home: greeting heading, starter suggestions, idle composer.
    const heading = screen.getByRole('heading', { level: 1 })
    expect(heading.textContent).toMatch(
      /What would you like to learn|Good morning|Good afternoon|Good evening|It's late|Morning —|Afternoon —|Evening —|Burning the midnight/
    )
    expect(screen.getByTestId('starter-suggestions')).toBeInTheDocument()
    expect(screen.getByTestId('composer')).toHaveAttribute('data-streaming', 'false')
    expect(screen.queryByTestId('message-list')).toBeNull()

    // Export actions become available once there is a conversation to save.
    expect(screen.queryByRole('button', { name: 'Download Markdown' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save to Notebook' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Markdown note' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Activity' })).toBeEnabled()

    // The active session is published to the app shell for the sidebar.
    expect(fixture.setActiveSessionId).toHaveBeenCalledWith(null)

    // A first send goes through the adapter's sendMessage.
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    })
    expect(fixture.adapter.sendMessage).toHaveBeenCalledWith(
      'Explain photosynthesis',
      [],
      expect.objectContaining({ _course_id: '' }),
      [],
      [],
      expect.anything(),
      [],
      undefined,
      []
    )
    view.unmount()
  })

  it('walks the streaming turn: sent → streaming → done', async () => {
    const view = renderWorkspace()
    await waitFor(() => expect(fixture.adapter.newSession).toHaveBeenCalled())

    // The adapter applies the optimistic user row once the turn starts.
    applyState({
      sessionId: 's-1',
      isStreaming: true,
      messages: [
        { id: 1, role: 'user', content: 'Explain photosynthesis' },
        { id: 2, role: 'assistant', content: '', events: [] },
      ],
    })
    view.rerender(<ChatWorkspace />)

    expect(screen.getByTestId('message-list')).toHaveAttribute('data-streaming', 'true')
    expect(
      within(screen.getByTestId('message-list')).getByText('Explain photosynthesis')
    ).toBeInTheDocument()
    expect(screen.getByTestId('composer')).toHaveAttribute('data-streaming', 'true')

    // Stream deltas land on the assistant row's event log.
    applyState({
      messages: [
        { id: 1, role: 'user', content: 'Explain photosynthesis' },
        {
          id: 2,
          role: 'assistant',
          content: 'Plants convert',
          events: [streamEvent('content', 'Plants convert')],
        },
      ],
    })
    view.rerender(<ChatWorkspace />)
    expect(
      within(screen.getByTestId('message-list')).getByText('Plants convert')
    ).toBeInTheDocument()
    expect(fixture.listProps?.messages[1].events).toHaveLength(1)

    // The turn settles: streaming flags drop on both surfaces.
    applyState({
      isStreaming: false,
      messages: [
        { id: 1, role: 'user', content: 'Explain photosynthesis' },
        {
          id: 2,
          role: 'assistant',
          content: 'Plants convert sunlight into sugar.',
          events: [
            streamEvent('content', 'Plants convert'),
            streamEvent('done', '', { metadata: { status: 'completed' } }),
          ],
        },
      ],
    })
    view.rerender(<ChatWorkspace />)
    expect(screen.getByTestId('message-list')).toHaveAttribute('data-streaming', 'false')
    expect(screen.getByTestId('composer')).toHaveAttribute('data-streaming', 'false')
    expect(screen.getByRole('button', { name: 'Download Markdown' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Save to Notebook' })).toBeEnabled()
    // No error banner while the turn is healthy.
    expect(screen.queryByRole('alert')).toBeNull()
    view.unmount()
  })

  /**
   * BUG-2 / CAND-04 through the real workspace wiring. jsdom cannot lay out,
   * so the scrollport and the answer row report the geometry measured on a
   * 720 px tall window; the assertion is where the answer's first line lands.
   */
  function mockTranscriptGeometry(geometry: { clientHeight: number, answerTop: number, answerHeight: number }) {
    const scrollHeight = geometry.answerTop + geometry.answerHeight + 48
    let scrollTop = 0
    const isRoot = (element: Element) => element.hasAttribute('data-chat-scroll-root')
    vi.spyOn(Element.prototype, 'clientHeight', 'get').mockImplementation(function (this: Element) {
      return isRoot(this) ? geometry.clientHeight : 0
    })
    vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockImplementation(function (this: Element) {
      return isRoot(this) ? scrollHeight : 0
    })
    vi.spyOn(Element.prototype, 'scrollTop', 'get').mockImplementation(function (this: Element) {
      return isRoot(this) ? scrollTop : 0
    })
    vi.spyOn(Element.prototype, 'scrollTop', 'set').mockImplementation(function (this: Element, value: number) {
      if (isRoot(this)) scrollTop = Math.max(0, Math.min(value, scrollHeight - geometry.clientHeight))
    })
    const original = Element.prototype.getBoundingClientRect
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      if (isRoot(this)) return new DOMRect(0, 0, 900, geometry.clientHeight)
      const rows = this.parentElement?.querySelectorAll('[data-chat-message-role]')
      if (this.hasAttribute('data-chat-message-role') && rows?.[rows.length - 1] === this) {
        return new DOMRect(0, geometry.answerTop - scrollTop, 900, geometry.answerHeight)
      }
      return original.call(this)
    })
    return {
      answerTopInViewport: () => geometry.answerTop - scrollTop,
      bottom: scrollHeight - geometry.clientHeight,
      scrollTop: () => scrollTop,
    }
  }

  it.each([
    { screen: '900x720', clientHeight: 404 },
    { screen: '720x720', clientHeight: 352 },
  ])('BUG-2 settles a failed answer with its explanation readable on $screen', async ({ clientHeight }) => {
    const layout = mockTranscriptGeometry({ clientHeight, answerTop: 124, answerHeight: clientHeight + 40 })
    const view = renderWorkspace()
    await waitFor(() => expect(fixture.adapter.newSession).toHaveBeenCalled())
    applyState({
      sessionId: 's-1',
      isStreaming: true,
      messages: [
        { id: 1, role: 'user', content: 'Explain conditional probability' },
        { id: 2, role: 'assistant', content: '', events: [] },
      ],
    })
    view.rerender(<ChatWorkspace />)
    // While the turn streams the transcript follows its live end.
    expect(layout.scrollTop()).toBe(layout.bottom)

    applyState({
      isStreaming: false,
      lastTurnFailed: true,
      messages: [
        { id: 1, role: 'user', content: 'Explain conditional probability' },
        { id: 2, role: 'assistant', content: '', events: [streamEvent('error', 'The answer could not be generated.')] },
      ],
    })
    view.rerender(<ChatWorkspace />)
    expect(layout.answerTopInViewport()).toBe(56)
    expect(layout.scrollTop()).toBeLessThan(layout.bottom)
    view.unmount()
  })

  it('BUG-2 keeps a long successful reply in a long conversation at the live end', async () => {
    const layout = mockTranscriptGeometry({ clientHeight: 404, answerTop: 6400, answerHeight: 1800 })
    const view = renderWorkspace()
    await waitFor(() => expect(fixture.adapter.newSession).toHaveBeenCalled())
    const earlier = Array.from({ length: 12 }, (_, index) => ({
      id: index + 1, role: index % 2 ? 'assistant' : 'user', content: 'Earlier turn ' + index,
    }) as MessageItem)
    applyState({
      sessionId: 's-1',
      isStreaming: true,
      messages: [...earlier, { id: 13, role: 'user', content: 'Prove it' }, { id: 14, role: 'assistant', content: 'Step one', events: [] }],
    })
    view.rerender(<ChatWorkspace />)
    applyState({
      isStreaming: false,
      messages: [...earlier, { id: 13, role: 'user', content: 'Prove it' }, { id: 14, role: 'assistant', content: 'Step one, step two.', events: [] }],
    })
    view.rerender(<ChatWorkspace />)
    expect(layout.scrollTop()).toBe(layout.bottom)
    view.unmount()
  })

  it('shows the submission-failure banner and resends from it', async () => {
    const view = renderWorkspace()
    await waitFor(() => expect(fixture.adapter.newSession).toHaveBeenCalled())

    applyState({
      sessionId: 's-1',
      submissionFailed: true,
      lastTurnFailed: true,
      messages: [
        { id: 1, role: 'user', content: 'Explain photosynthesis' },
        {
          id: 2,
          role: 'user',
          content: 'Hello offline',
          failedSubmission: true,
        },
      ],
    })
    view.rerender(<ChatWorkspace />)

    const banner = screen.getByRole('alert')
    expect(banner).toHaveAttribute('data-submission-error', 'true')
    expect(banner).toHaveTextContent(
      "Couldn't reach the server. Please check your connection and retry."
    )
    // The unsent row renders as part of the transcript, marked by its flag.
    expect(fixture.listProps?.messages.at(-1)?.failedSubmission).toBe(true)

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Resend' }))
    })
    expect(fixture.adapter.resendLastMessage).toHaveBeenCalledTimes(1)

    // The degraded variant (recovered text, lost context) explains itself
    // and offers no resend that would drop the missing context.
    applyState({ submissionNeedsReview: true })
    view.rerender(<ChatWorkspace />)
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Message text was saved, but its attachments or settings could not be restored. Copy it and send again.'
    )
    expect(screen.queryByRole('button', { name: 'Resend' })).toBeNull()
    view.unmount()
  })

  it('surfaces a retryable failure when the URL session cannot be loaded', async () => {
    fixture.routeSessionId = 's-404'
    fixture.adapter.loadSession.mockRejectedValue(new Error('gone'))
    const view = renderWorkspace()

    // Loading overlay first, then the terminal, retryable failure state.
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(fixture.adapter.loadSession).toHaveBeenCalledWith(
      's-404',
      expect.objectContaining({ revalidate: false })
    )

    fixture.adapter.loadSession.mockResolvedValue([])
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    })
    await waitFor(() => expect(fixture.adapter.loadSession).toHaveBeenCalledTimes(2))
    view.unmount()
  })

  it('offers the course follow-ups and only pre-fills the composer', async () => {
    fixture.hasDefaultModel = true
    fixture.courses = [course]
    fixture.adapter.state = { ...emptyChatState(), courseId: course.id }
    renderWorkspace()

    await waitFor(() => expect(fixture.composerProps?.courses).toEqual([course]))
    expect(screen.getByRole('button', { name: 'Explain it another way' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Give an example' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Test me' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Give an example' }))

    // The chip writes the question into the field; the send stays the student's.
    await waitFor(() =>
      expect(fixture.prefillCalls).toHaveBeenCalledWith('Give me an example of this.')
    )
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue(
      'Give me an example of this.'
    )
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('sends the selected teaching mode with the real course-bound chat request', async () => {
    fixture.hasDefaultModel = true
    fixture.courses = [course]
    fixture.adapter.state = { ...emptyChatState(), courseId: course.id }
    renderWorkspace()

    fireEvent.change(await screen.findByRole('combobox', { name: 'How to help' }), { target: { value: 'hint' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    })

    expect(fixture.adapter.sendMessage.mock.calls[0]?.[2]).toMatchObject({
      _course_id: course.id,
      teaching_mode: 'hint',
    })
  })

  it('leaves the saved teaching preference to the tutor when no override is selected', async () => {
    fixture.hasDefaultModel = true
    fixture.courses = [course]
    fixture.adapter.state = { ...emptyChatState(), courseId: course.id }
    renderWorkspace()

    const select = await screen.findByRole('combobox', { name: 'How to help' })
    expect(select).toHaveValue('')
    expect(screen.getByRole('option', { name: 'Teach it back' })).toBeInTheDocument()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    })
    expect(fixture.adapter.sendMessage.mock.calls[0]?.[2]._course_id).toBe(course.id)
    expect(fixture.adapter.sendMessage.mock.calls[0]?.[2]).not.toHaveProperty('teaching_mode')
  })

  it('returns to the tutor and keeps the draft when preparing a step question', async () => {
    fixture.courses = [{ ...course, subject_family: 'stem' }]
    fixture.initialComposerText = 'My current draft'
    fixture.adapter.state = {
      ...emptyChatState(), courseId: course.id,
      messages: [
        { id: 1, parentMessageId: null, role: 'user', content: 'Differentiate x squared' },
        { id: 2, parentMessageId: 1, role: 'assistant', content: '1. Apply the power rule.\n2. Reduce the exponent.', events: [
          streamEvent('result', '', { metadata: { course_citations: { course_id: course.id, knowledge_basis: 'general', citations: [] } } }),
        ] },
      ],
    }
    renderWorkspace()
    const tab = await screen.findByRole('button', { name: 'Learning card' })
    fireEvent.click(tab)
    fireEvent.click(screen.getByRole('button', { name: 'Why this step? · 2' }))
    expect(tab).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue(
      'My current draft\n\nWhy is step 2 valid? Please explain the rule and when it applies.\n\nReduce the exponent.'
    )
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Prepare a diagram' })).toBeNull()
  })

  it('prepares the available visualization workflow without submitting it', async () => {
    fixture.hasDefaultModel = true
    fixture.courses = [{ ...course, subject_family: 'stem' }]
    fixture.diagramAvailable = true
    fixture.adapter.state = {
      ...emptyChatState(), courseId: course.id,
      messages: [
        { id: 1, parentMessageId: null, role: 'user', content: 'Explain a tangent line' },
        { id: 2, parentMessageId: 1, role: 'assistant', content: 'A tangent line shows a curve’s slope nearby.', events: [
          streamEvent('result', '', { metadata: { course_citations: { course_id: course.id, knowledge_basis: 'general', citations: [] } } }),
        ] },
      ],
    }
    renderWorkspace()
    fireEvent.click(await screen.findByRole('button', { name: 'Prepare a diagram' }))
    expect(fixture.adapter.setCapability).toHaveBeenCalledWith('visualize')
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue(
      'Create a diagram to explain the concept in the last answer.'
    )
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()
  })

  it('holds the first send until the route-selected course and workspace have been applied', async () => {
    fixture.hasDefaultModel = true
    let resolveCourses!: (courses: StudyCourse[]) => void
    fixture.courseCatalog = new Promise(resolve => { resolveCourses = resolve })
    fixture.search = `course=${course.id}&dt_workspace=study`
    // The Next router already sees the new URL while the document still has
    // the previous URL, as can happen during client-side navigation.
    expect(window.location.search).toBe('')
    fixture.adapter.newSession.mockReturnValueOnce('draft:linked')
    fixture.initialComposerText = 'Explain this lesson'
    const view = renderWorkspace()

    expect(fixture.adapter.newSession).toHaveBeenCalledWith({ workspaceId: 'study', courseId: course.id })
    expect(await screen.findByText('Opening this learning space…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: 'Learning message' })).toHaveValue('Explain this lesson')
    expect(fixture.adapter.sendMessage).not.toHaveBeenCalled()

    applyState({ sessionKey: 'draft:linked', workspaceId: 'study', courseId: course.id })
    view.rerender(<ChatWorkspace />)
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    await act(async () => { resolveCourses([course]) })
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })) })
    expect(fixture.adapter.sendMessage.mock.calls.at(-1)?.[2]).toMatchObject({ _course_id: course.id })
  })

  it('keeps the course follow-ups out of general chat and out of a streaming turn', async () => {
    fixture.hasDefaultModel = true
    fixture.courses = [course]
    const view = renderWorkspace()
    await waitFor(() => expect(fixture.composerProps?.courses).toEqual([course]))
    expect(screen.queryByRole('button', { name: 'Explain it another way' })).toBeNull()

    applyState({ courseId: course.id, isStreaming: true })
    view.rerender(<ChatWorkspace />)
    expect(screen.queryByRole('button', { name: 'Explain it another way' })).toBeNull()

    applyState({ isStreaming: false })
    view.rerender(<ChatWorkspace />)
    expect(screen.getByRole('button', { name: 'Explain it another way' })).toBeInTheDocument()
    view.unmount()
  })
})
