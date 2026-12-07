import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import { CourseTasks } from '@/features/learner-studio/CourseTasks'

vi.mock('@/hooks/useAuthStatus', () => ({ useAuthStatus: () => ({ loading: false, learningPolicy: null }) }))
vi.mock('@/lib/auth', () => ({ fetchAuthStatus: vi.fn(async () => null) }))
vi.mock('@/lib/task-board-api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/task-board-api')>('@/lib/task-board-api')
  return { ...actual, getTaskBoard: vi.fn(async () => ({ revision: 1, colors: actual.DEFAULT_TASK_COLORS, session_links: [], cards: [
    { id: 'math-task', title: 'Limits revision', course_id: 'calculus', note: '', status: 'todo', archived: false, workspace_id: 'math', created_at: '', updated_at: '' },
    { id: 'other-task', title: 'Other workspace draft', course_id: 'calculus', note: '', status: 'todo', archived: false, workspace_id: '', created_at: '', updated_at: '' },
  ] })) }
})
vi.mock('@/features/learner-studio/copy', async () => ({
  useStudioCopy: () => ({ locale: 'en', copy: { tasks: 'My tasks', newTask: 'New task', noTasksBody: 'Create a task', loading: 'Loading tasks', retry: 'Retry', loadFailure: 'Failed', kinds: { understand: 'Understand' }, statuses: { todo: 'Not started' }, evidenceStates: { unverified: 'Unverified' }, continue: 'Continue', noNext: 'Choose a step' } }),
}))
afterEach(() => { cleanup(); updateRecoveryPrincipal(null); window.history.replaceState({}, '', '/') })

it('loads tasks outside the workspace layout and preserves the course content scope', async () => {
  window.history.replaceState({}, '', '/courses/calculus?dt_workspace=math')
  updateRecoveryPrincipal({ enabled: false, authenticated: true })
  render(<CourseTasks courseId="calculus" courseName="Calculus" />)
  const link = await screen.findByRole('link', { name: 'Limits revision' })
  expect(link).toHaveAttribute('href', '/tasks/math-task?dt_workspace=math')
  expect(screen.queryByText('Other workspace draft')).toBeNull()
  expect(screen.queryByText('Loading tasks')).toBeNull()
  expect(screen.getByRole('link', { name: 'New task' })).toHaveAttribute('href', '/tasks?course=calculus&dt_workspace=math')
})
