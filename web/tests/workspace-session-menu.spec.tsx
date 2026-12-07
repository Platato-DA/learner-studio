// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import SessionList from '@/components/SessionList'
import OrganizedSessionList from '@/components/courses/OrganizedSessionList'
import type { SessionSummary } from '@/lib/session-api'
import type { ChatWorkspaceRegistration } from '@/lib/workspaces-api'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'en' } }) }))
afterEach(cleanup)
const workspace: ChatWorkspaceRegistration = { workspace_id: 'algebra', display_name: 'Algebra', kind: 'workspace', status: 'ready', archived: false, follows_root: true, path: '/algebra', error: '', created_at: '' }
const session: SessionSummary = { id: 'chat-1', session_id: 'chat-1', title: 'Learning algebra', created_at: 1, updated_at: 1, message_count: 1, last_message: '', preferences: { workspace_id: 'algebra' } }
function show(workspaces: ChatWorkspaceRegistration[], onOrganize = vi.fn(), running = false) {
  render(<OrganizedSessionList sessions={[session]} courses={[]} workspaces={workspaces} activeSessionId="chat-1" liveSessionIds={running ? new Set(['chat-1']) : undefined} onSelect={vi.fn()} onRename={vi.fn()} onDelete={vi.fn()} onOrganize={onOrganize} />)
  fireEvent.click(screen.getByRole('button', { name: 'Conversation actions' }))
}
it('allows removing an archived binding even when no active workspace exists', async () => {
  const move = vi.fn()
  show([{ ...workspace, archived: true }], move)
  expect(screen.getByRole('menuitem', { name: 'Algebra' })).toBeDisabled()
  await act(async () => { fireEvent.click(screen.getByRole('menuitem', { name: 'No workspace' })) })
  expect(move).toHaveBeenCalledWith('chat-1', { workspace_id: null })
})
it('disables invalid destinations and moving a running conversation', () => {
  show([{ ...workspace, status: 'invalid' }], vi.fn(), true)
  expect(screen.getByRole('menuitem', { name: 'Algebra' })).toBeDisabled()
  expect(screen.getByRole('menuitem', { name: 'No workspace' })).toBeDisabled()
})
it('shows a failed move without claiming that the conversation moved', async () => {
  show([workspace], vi.fn().mockRejectedValue(new Error('Turn is running')))
  await act(async () => { fireEvent.click(screen.getByRole('menuitem', { name: 'No workspace' })) })
  expect(await screen.findByRole('alert')).toHaveTextContent('Turn is running')
  expect(screen.getByText('Learning algebra')).toBeInTheDocument()
})


it.each(['compact', 'classic', 'grouped'] as const)('confirms the chosen chat and restores keyboard focus on cancel in %s lists', async mode => {
  const onDelete = vi.fn()
  const props = { sessions: [session], activeSessionId: null, onDelete, onSelect: vi.fn(), onRename: vi.fn() }
  if (mode === 'grouped') render(<OrganizedSessionList {...props} courses={[]} onOrganize={vi.fn()} />)
  else render(<SessionList {...props} compact={mode === 'compact'} />)
  const trigger = mode === 'grouped' ? screen.getByRole('button', { name: 'Conversation actions' })
    : screen.getByRole('button', { name: 'Delete chat' })
  const keyboard = userEvent.setup()
  trigger.focus()
  await keyboard.keyboard('{Enter}')
  if (mode === 'grouped') {
    screen.getByRole('menuitem', { name: 'Delete chat' }).focus()
    await keyboard.keyboard('{Enter}')
  }
  const dialog = screen.getByRole('alertdialog', { name: 'Delete chat' })
  expect(within(dialog).getByText(session.title)).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: 'Cancel' })).toHaveFocus()
  await act(async () => { fireEvent.keyDown(document.activeElement!, { key: 'Escape' }) })
  expect(onDelete).not.toHaveBeenCalled()
  expect(trigger).toHaveFocus()
  expect(props.onSelect).not.toHaveBeenCalled()
})

it('keeps the chosen session and offers another attempt after its deletion fails', async () => {
  let finish!: () => void
  const onDelete = vi.fn().mockRejectedValueOnce(new Error('offline'))
    .mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve }))
  render(<OrganizedSessionList sessions={[session]} courses={[]} activeSessionId={null}
    onDelete={onDelete} onSelect={vi.fn()} onRename={vi.fn()} onOrganize={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Conversation actions' }))
  fireEvent.click(screen.getByRole('menuitem', { name: 'Delete chat' }))
  const dialog = screen.getByRole('alertdialog')
  await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' })) })
  expect(within(dialog).getByRole('alert')).toHaveTextContent('Delete failed')
  fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }))
  expect(within(dialog).getByRole('button', { name: 'Deleting…' })).toBeDisabled()
  expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled()
  await act(async () => { finish() })
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  expect(onDelete.mock.calls).toEqual([['chat-1'], ['chat-1']])
})

it('closes a pending chat deletion on browser Back without deleting', () => {
  const onDelete = vi.fn()
  render(<SessionList sessions={[session]} activeSessionId={null} compact onDelete={onDelete} onSelect={vi.fn()} onRename={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Delete chat' }))
  fireEvent.popState(window)
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  expect(onDelete).not.toHaveBeenCalled()
})
