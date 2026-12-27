import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import CourseDetailPage from '@/app/(utility)/courses/[courseId]/page'
import { SourceConversationAction } from '@/features/learner-studio/SourceConversationAction'
import { ChatMessageList } from '@/features/chat/messages'
import { GenerateLibraryOutput } from '@/features/study-desk/GenerateLibraryOutput'
import { LibraryConversation } from '@/features/study-desk/LibraryConversation'
import { questionDraftSlot } from '@/lib/learner-composer'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import { ApiError } from '@/shared/api/errors'

const ui = vi.hoisted(() => ({
  messages: [] as object[], query: new URLSearchParams(), push: vi.fn(), saveDraft: vi.fn(),
  activate: vi.fn(), load: vi.fn(async () => []), cached: vi.fn(() => false),
  fetch: vi.fn(), retry: vi.fn(), replace: vi.fn(), recent: vi.fn(), state: vi.fn(),
}))
vi.mock('next/navigation', () => ({
  useParams: () => ({ courseId: 'physics' }), useSearchParams: () => ui.query,
  useRouter: () => ({ push: ui.push, replace: ui.replace }),
}))
vi.mock('@/features/learner-studio/CourseMaterials', () => ({
  CourseMaterials: ({ visible }: { visible: boolean }) => visible ? <div>Physics notes</div> : null,
}))
vi.mock('@/lib/courses-api', async original => ({
  ...await original<typeof import('@/lib/courses-api')>(), listCourses: async () => [], getCourseState: ui.state,
}))
vi.mock('@/lib/sample-spaces-api', () => ({ listSampleSpaces: async () => [] }))
vi.mock('@/lib/session-api', async original => ({
  ...await original<typeof import('@/lib/session-api')>(), listAllSessions: ui.recent, listSessions: ui.recent,
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (text: string) => text, i18n: { language: 'zh' } }) }))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ setActiveSessionId: ui.activate }) }))
vi.mock('@/components/access/CapabilityAccessContext', () => ({ useCapabilityAccess: () => ({ has: () => true }) }))
vi.mock('@/features/chat/ChatStateAdapter', () => ({
  useChatStateAdapter: () => ({
    state: { sessionId: 'session', workspaceId: 'desk', messages: ui.messages, lastTurnFailed: true },
    loadSession: ui.load, showCachedSession: ui.cached, resendLastMessage: ui.retry,
  }),
}))
vi.mock('@/lib/workspace-drafts', () => ({ readWorkspaceDraft: async () => null, saveWorkspaceDraft: ui.saveDraft }))
vi.mock('@/lib/api', async original => ({ ...await original<typeof import('@/lib/api')>(), apiFetch: ui.fetch }))

afterEach(() => vi.unstubAllGlobals())
beforeEach(() => {
  ui.query = new URLSearchParams()
  ui.fetch.mockReset().mockImplementation(async () => Response.json({}))
  history.replaceState(null, '', '/study-desk/course%3Aphysics?dt_workspace=desk')
})

it.each([['quizzes', '生成测验'], ['mindmaps', '生成思维导图']] as const)(
  '%s offers scoped model setup for a structured 503 and clears the link on the next result',
  async (section, label) => {
    ui.fetch
      .mockResolvedValueOnce(Response.json({ detail: { reason_code: 'model_unavailable' } }, { status: 503 }))
      .mockResolvedValueOnce(Response.json({ detail: { reason_code: 'model_timeout' } }, { status: 503 }))
      .mockResolvedValueOnce(Response.json({ status: 'model_error', reason_code: 'model_unavailable' }))
      .mockResolvedValueOnce(Response.json({ status: 'ready', id: 'output' }))
    const generated = vi.fn()
    render(<GenerateLibraryOutput section={section} library="course:physics" workspace="desk"
      selected={[]} refreshing={false} refreshSources={async () => {}} onGenerated={generated} />)
    fireEvent.click(screen.getByRole('button', { name: label }))
    expect(await screen.findByRole('alert')).toHaveTextContent('尚未连接可用模型。')
    expect(ui.fetch.mock.calls[0][0]).toBe('/api/study-libraries/course%3Aphysics/' + section + '?dt_workspace=desk')
    const link = () => screen.queryByRole('link', { name: '连接模型' })
    expect(link()).toHaveAttribute('href', '/settings/llm?dt_workspace=desk')
    const retry = () => fireEvent.click(screen.getByRole('button', { name: '重试生成' }))
    retry()
    expect(await screen.findByText('模型没有及时回复，请重试。')).toBeVisible()
    expect(link()).toBeNull()
    retry()
    expect(await screen.findByRole('link', { name: '连接模型' })).toBeVisible()
    expect(generated).not.toHaveBeenCalled()
    retry()
    expect(await screen.findByText('已生成，可在下方打开。')).toBeVisible()
    expect(link()).toBeNull()
    expect(generated).toHaveBeenCalledOnce()
  },
)

const question = '没有选课程时，我怎样理解动量？\n请举例。'
function conversation(outcome: string, laterQuestion = false) {
  ui.messages = [
    { id: 1, role: 'user', content: question },
    { id: 2, parentMessageId: 1, role: 'assistant', content: '请调整后继续。', events: [{
      type: 'result', metadata: { library_id: 'course:physics', outcome_kind: outcome },
    }] },
    ...(laterQuestion ? [{ id: 3, parentMessageId: 2, role: 'user', content: '后来提交的另一题' }] : []),
  ]
  return render(<LibraryConversation library="course:physics" session="session" workspace="desk" deviceKey="desk"
    selected={[]} refreshing={false} openCitation={() => {}} onSave={() => {}} onSources={() => {}} />)
}

it('only offers the actionable retry for the latest structured refusal', async () => {
  conversation('unverified_answer')
  const retry = await screen.findByRole('button', { name: '重试一次' })
  expect(screen.queryByText('这次问答未完成。')).toBeNull()
  expect(screen.queryByRole('button', { name: '重试问答' })).toBeNull()
  fireEvent.click(retry)
  expect(ui.retry).toHaveBeenCalledOnce()
})

it('keeps generic retry for a later failed turn after an older refusal', async () => {
  conversation('unverified_answer', true)
  await screen.findByText('后来提交的另一题')
  fireEvent.click(screen.getByRole('button', { name: '重试问答' }))
  expect(ui.retry).toHaveBeenCalledOnce()
  expect(screen.queryByRole('button', { name: '重试一次' })).toBeNull()
})

it.each(['library', 'chat'])('%s keeps course selection and hands the original question to a general chat in the same workspace', async entry => {
  if (entry === 'library') {
    conversation('needs_scope')
  } else {
    render(<ChatMessageList messages={[
      { id: 1, role: 'user', content: question },
      { id: 2, role: 'assistant', parentMessageId: 1, content: '请选择课程。', events: [{
        type: 'result', source: 'study_agenda', stage: '', content: '', timestamp: 1,
        metadata: { completed: false, outcome_kind: 'needs_scope', agenda_view: 'choose_course' },
      }] },
    ]} isStreaming={false} onCopyAssistantMessage={async () => {}} onRegenerateMessage={() => {}} />)
  }
  expect(await screen.findByRole('link', { name: '选择课程' })).toHaveAttribute('href', '/courses?dt_workspace=desk')
  fireEvent.click(screen.getByRole('button', { name: '用通用问答继续' }))
  await waitFor(() => expect(ui.push).toHaveBeenCalledOnce())
  const href = new URL(ui.push.mock.calls[0][0], location.origin)
  expect(href.pathname).toBe('/chat')
  expect(href.searchParams.get('scope')).toBe('general')
  expect(href.searchParams.get('dt_workspace')).toBe('desk')
  const slot = questionDraftSlot(href.searchParams.get('draft'))
  expect(slot).toBeDefined()
  expect(ui.saveDraft).toHaveBeenCalledWith({ text: question, attachments: [] }, 'desk', slot, expect.any(Object))
})

function courseRoute(query: string) {
  history.replaceState(null, '', '/courses/physics?dt_workspace=desk&' + query)
  ui.state.mockResolvedValue({ course: { id: 'physics', name: 'Physics', kind: 'goal', status: 'active' }, resources: [] })
  ui.recent.mockResolvedValue([{ session_id: 'S2', title: 'Latest', preferences: { course_id: 'physics' } }])
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    library_id: 'course:physics', conversations: ['S2', 'S1'].map(session_id => ({ session_id, binding: 'course' })),
  })))
  ui.fetch.mockImplementation(async (url: string) => Response.json({
    session_id: url.includes('/S1?') ? 'S1' : 'S2', preferences: { course_id: 'physics' },
  }))
}

it('unmounts the old course and question before the next account resolves access', async () => {
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'first' })
  courseRoute('material=M#materials')
  const view = render(<CourseDetailPage />)
  await screen.findByText('Physics notes')
  const question = screen.getByRole('textbox')
  fireEvent.change(question, { target: { value: 'Private question' } })
  let deny!: (error: Error) => void
  ui.state.mockImplementationOnce(() => new Promise((_, reject) => { deny = reject }))
  act(() => updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'second' }))
  expect(question).not.toBeInTheDocument()
  expect(document.body.textContent).not.toContain('Physics')
  await act(async () => deny(new ApiError({ status: 403, code: 'denied', message: 'denied', scope: 'network', retryable: false })))
  expect(screen.getByRole('alert')).toHaveTextContent('无权限或课程不存在')
  expect(screen.getByRole('link', { name: 'Back to Courses' })).toBeVisible()
  expect(document.body.innerHTML).not.toMatch(/Physics|Private question/)
  view.unmount()
  updateRecoveryPrincipal(null)
})

it.each(['focus', 'pageshow', 'popstate'])('removes an inaccessible course on %s without a navigation remount', async event => {
  courseRoute('material=M#materials')
  ui.fetch.mockResolvedValue(Response.json({ enabled: true, authenticated: false }))
  render(<CourseDetailPage />)
  await screen.findByText('Physics notes')
  ui.state.mockRejectedValueOnce(new ApiError({ status: 404, code: 'gone', message: 'gone', scope: 'network', retryable: false }))
  fireEvent(window, new Event(event))
  await screen.findByText('无权限或课程不存在')
  expect(document.body.textContent).not.toContain('Physics')
})

it('keeps a goal material in focus and opens only the requested conversation on demand', async () => {
  courseRoute('material=M&page=4&conversation=S1&answer=2')
  render(<CourseDetailPage />)
  expect(await screen.findByText('Physics notes')).toBeVisible()
  expect(ui.replace).not.toHaveBeenCalled()
  expect(screen.queryByText('Latest')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '打开指定对话' }))
  await waitFor(() => expect(ui.replace).toHaveBeenCalledOnce())
  const url = new URL(ui.replace.mock.calls[0][0], location.origin)
  expect(url.pathname).toBe('/study-desk/course%3Aphysics')
  expect(url.searchParams.get('conversation')).toBe('S1')
  expect(fetch).not.toHaveBeenCalled()
  expect(ui.fetch).not.toHaveBeenCalled()
  expect(url.searchParams.get('answer')).toBe('2')
  expect(url.searchParams.get('return')).toBe('/courses/physics?material=M&page=4&dt_workspace=desk')
  expect(ui.recent).not.toHaveBeenCalled()
})

it('blocks on a failed draft and retries the exact original target', async () => {
  courseRoute('conversation=S1')
  window.addEventListener('deeptutor:before-workspace-switch', event => {
    (event as CustomEvent<Promise<void>[]>).detail.push(Promise.reject(new Error('full')))
  }, { once: true })
  render(<CourseDetailPage />)
  expect(await screen.findByRole('alert')).toHaveTextContent('草稿未保存')
  expect(ui.replace).not.toHaveBeenCalled()
  expect(fetch).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '重试' }))
  await waitFor(() => expect(ui.replace).toHaveBeenCalledWith(expect.stringContaining('view=desk&conversation=S1&')))
})

it.each(['conversation=', 'conversation=S1&conversation=S2', 'conversation=S1&workspace=other'])(
  'stops at an unavailable course link %s until the learner leaves', async query => {
    courseRoute(query + '&answer=7#tasks')
    render(<CourseDetailPage />)
    await screen.findByRole('alert')
    expect(ui.replace).not.toHaveBeenCalled()
    expect(ui.recent).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: '留在课程' }))
    expect(ui.replace).toHaveBeenCalledWith('/courses/physics?dt_workspace=desk#tasks', { scroll: false })
  },
)

it('discards a late S1 handoff after navigation to S2', async () => {
  courseRoute('conversation=S1')
  let finish!: () => void
  window.addEventListener('deeptutor:before-workspace-switch', event => {
    (event as CustomEvent<Promise<void>[]>).detail.push(new Promise(resolve => { finish = resolve }))
  }, { once: true })
  render(<CourseDetailPage />)
  await waitFor(() => expect(finish).toBeDefined())
  act(() => {
    history.replaceState(null, '', '/courses/physics?dt_workspace=desk&conversation=S2')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  await waitFor(() => expect(ui.replace).toHaveBeenCalledWith(expect.stringContaining('view=desk&conversation=S2&')))
  await act(async () => finish())
  expect(ui.replace).toHaveBeenCalledOnce()
})

it('source actions stage a draft for the explicit SID without consulting recent conversations', async () => {
  courseRoute('material=M&conversation=S1')
  render(<SourceConversationAction courseId="physics" workspace="desk" label="Ask" prompt="My question" />)
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  await waitFor(() => expect(ui.push).toHaveBeenCalledWith(expect.stringContaining('view=desk&conversation=S1&')))
  expect(ui.recent).not.toHaveBeenCalled()
  expect(ui.saveDraft).toHaveBeenCalledOnce()
  const draft = new URL(ui.push.mock.calls[0][0], location.origin).searchParams.get('draft')
  expect(questionDraftSlot(draft)).toBeDefined()
  expect(ui.saveDraft.mock.calls[0][2]).toBe('study-desk:course:physics:S1' + questionDraftSlot(draft))
})

it('isolates text and image attachments by explicit SID without appending to a previous draft', async () => {
  for (const session of ['S1', 'S2']) {
    courseRoute('material=M&conversation=' + session)
    const image = { filename: session + '.jpg', base64: session, source: {
      kind: 'course_page_snapshot' as const, courseId: 'physics', materialId: 'M', version: 'v1', page: 1, snapshotId: session,
    } }
    const surface = render(<SourceConversationAction courseId="physics" workspace="desk" label="Attach"
      prompt={session} pageImage={async () => image} />)
    fireEvent.click(screen.getByRole('button', { name: 'Attach' }))
    await waitFor(() => expect(ui.push).toHaveBeenCalledWith(expect.stringContaining('conversation=' + session)))
    const [draft, workspace, slot, options] = ui.saveDraft.mock.calls.at(-1)!
    expect([draft, workspace]).toEqual([{ text: session, attachments: [image] }, 'desk'])
    expect(slot).toMatch(new RegExp('^study-desk:course:physics:' + session + '/question-draft/'))
    expect(options.append).toBeUndefined()
    surface.unmount()
  }
  expect(ui.saveDraft).toHaveBeenCalledTimes(2)
})

it('keeps the verified library conversation when an answer is missing from the visible branch', async () => {
  ui.query.set('answer', '404')
  conversation('unverified_answer')
  expect(await screen.findByText('这条回答在当前对话分支中不可用。')).toBeVisible()
  expect(screen.getByText('请调整后继续。')).toBeVisible()
  expect(ui.cached).not.toHaveBeenCalled()
})

it('opens a library-bound SID with the same material return and answer', async () => {
  courseRoute('conversation=S1&material=M&page=3&answer=2#materials')
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    library_id: 'course:physics', conversations: [{ session_id: 'S1', binding: 'study_library' }],
  })))
  ui.fetch.mockResolvedValueOnce(Response.json({ session_id: 'S1', preferences: { study_library_id: 'course:physics' } }))
  render(<CourseDetailPage />)
  fireEvent.click(await screen.findByRole('button', { name: '打开指定对话' }))
  await waitFor(() => expect(ui.replace).toHaveBeenCalledOnce())
  const url = new URL(ui.replace.mock.calls[0][0], location.origin)
  expect(url.pathname).toBe('/study-desk/course%3Aphysics')
  expect(url.searchParams.get('view')).toBe('desk')
  expect(url.searchParams.get('conversation')).toBe('S1')
  expect(url.searchParams.get('answer')).toBe('2')
  expect(url.searchParams.get('return')).toBe('/courses/physics?material=M&page=3&dt_workspace=desk#materials')
})

it('anchors only a visible assistant answer, even without a citation', async () => {
  ui.query.set('answer', '2')
  const scroll = vi.fn()
  Object.defineProperty(Element.prototype, 'scrollIntoView', { configurable: true, value: scroll })
  try {
    conversation('unverified_answer')
    await waitFor(() => expect(scroll).toHaveBeenCalledOnce())
    expect(scroll.mock.contexts[0]).toHaveAttribute('data-answer', '2')
  } finally {
    Reflect.deleteProperty(Element.prototype, 'scrollIntoView')
  }
})
