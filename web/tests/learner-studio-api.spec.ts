import { beforeEach, expect, it, vi } from 'vitest'
import { confirmTaskSuggestion, createTaskCard, subscribeTaskBoardChanges, updateTaskSources } from '@/lib/task-board-api'
import { listCourses } from '@/lib/courses-api'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import { invalidateClientCache } from '@/lib/client-cache'

const fixture = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/shared/api/client', () => ({ apiFetch: fixture.fetch, apiUrl: (path: string) => path }))

const response = (value: unknown) => ({ ok: true, json: async () => value }) as Response

beforeEach(() => {
  vi.clearAllMocks()
  invalidateClientCache('courses:')
  history.replaceState(null, '', '/studio?dt_workspace=study')
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'a' })
})

it('rejects an old-account mutation even when the same account returns before its response', async () => {
  let finish!: (value: Response) => void
  fixture.fetch.mockReturnValue(new Promise<Response>(resolve => { finish = resolve }))
  const changed = vi.fn()
  const stop = subscribeTaskBoardChanges(changed)
  const pending = createTaskCard('Private task')
  updateRecoveryPrincipal(null)
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'a' })
  finish(response({ cards: [], session_links: [], revision: 3 }))
  await expect(pending).rejects.toMatchObject({ status: 401 })
  expect(changed).not.toHaveBeenCalled()
  stop()
})

it('saves selected source versions with the task version guard', async () => {
  const original = { kind: 'local_original' as const, kb_ref: 'kb', document_key: 'course.md', source_digest: 'a'.repeat(64) }
  fixture.fetch.mockResolvedValue(response({ cards: [{ id: 'task/1', sources: [original] }], revision: 2 }))
  const result = await updateTaskSources('task/1', [original], 'version-1')
  expect(fixture.fetch).toHaveBeenCalledWith('/api/task-board/cards/task%2F1/sources', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sources: [original], expected_updated_at: 'version-1' }),
  })
  expect(result.cards[0].sources).toEqual([original])
})

it('publishes a confirmed board only when the receipt matches the task and suggestion', async () => {
  const changed = vi.fn()
  const stop = subscribeTaskBoardChanges(changed)
  try {
    const board = { cards: [{ id: 'task-1' }], revision: 3 }
    fixture.fetch.mockResolvedValueOnce(response({ suggestion: { id: 'different', task_id: 'task-1', applied_updated_at: 'version-2' }, board, replayed: false }))
    await expect(confirmTaskSuggestion('task-1', 'proposal-1')).rejects.toMatchObject({ status: 502 })
    expect(changed).not.toHaveBeenCalled()
    fixture.fetch.mockResolvedValueOnce(response({ suggestion: { id: 'proposal-1', task_id: 'task-1', applied_updated_at: 'version-2' }, board, replayed: true }))
    await expect(confirmTaskSuggestion('task-1', 'proposal-1')).resolves.toMatchObject({ replayed: true })
    expect(fixture.fetch).toHaveBeenLastCalledWith('/api/task-board/cards/task-1/suggestions/proposal-1/confirm', { method: 'POST' })
    expect(changed).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ revision: 3 }))
  } finally { stop() }
})

it('loads an explicitly scoped course list and caches it only within the account boundary', async () => {
  fixture.fetch.mockResolvedValue(response({ courses: [{ id: 'course-a', name: 'Private course A' }] }))
  expect((await listCourses({ workspaceId: 'other' }))[0].name).toBe('Private course A')
  expect(fixture.fetch.mock.calls[0][0]).toBe('/api/courses?dt_workspace=other')
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'b' })
  fixture.fetch.mockResolvedValue(response({ courses: [{ id: 'course-b', name: 'Course B' }] }))
  expect((await listCourses({ workspaceId: 'other' }))[0].name).toBe('Course B')
  expect(fixture.fetch).toHaveBeenCalledTimes(2)
})

it('does not return late private courses after an account change', async () => {
  let finish!: (value: Response) => void
  fixture.fetch.mockReturnValue(new Promise<Response>(resolve => { finish = resolve }))
  const pending = listCourses({ force: true, workspaceId: 'study' })
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'b' })
  finish(response({ courses: [{ id: 'private-a', name: 'Private course A' }] }))
  await expect(pending).rejects.toThrow('active account changed')
})
