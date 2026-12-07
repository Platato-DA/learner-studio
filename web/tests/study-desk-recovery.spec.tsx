import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatMessageList } from '@/features/chat/messages'
import { GenerateLibraryOutput } from '@/features/study-desk/GenerateLibraryOutput'
import { LibraryConversation } from '@/features/study-desk/LibraryConversation'
import { questionDraftSlot } from '@/lib/learner-composer'

const ui = vi.hoisted(() => ({
  messages: [] as object[], query: new URLSearchParams(), push: vi.fn(), saveDraft: vi.fn(),
  activate: vi.fn(), load: vi.fn(async () => []), cached: vi.fn(() => false),
  fetch: vi.fn(), retry: vi.fn(),
}))
vi.mock('next/navigation', () => ({ useSearchParams: () => ui.query, useRouter: () => ({ push: ui.push }) }))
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

beforeEach(() => {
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
