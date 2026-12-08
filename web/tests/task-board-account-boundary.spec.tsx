import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import fc from 'fast-check'
import { afterEach, expect, it, vi } from 'vitest'
import { DEFAULT_TASK_COLORS, type TaskBoard } from '@/lib/task-board-api'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

const mocks = vi.hoisted(() => ({ get: vi.fn(), subscribe: vi.fn(() => () => undefined) }))
vi.mock('@/lib/task-board-api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/task-board-api')>('@/lib/task-board-api')
  return { ...actual, getTaskBoard: mocks.get, subscribeTaskBoardChanges: mocks.subscribe }
})
vi.mock('@/lib/auth', () => ({ fetchAuthStatus: vi.fn(async () => null) }))

import { startTaskBoardSync, useTaskBoard } from '@/lib/task-board-store'

const board = (title: string, revision = 1): TaskBoard => ({ revision, colors: DEFAULT_TASK_COLORS, session_links: [], cards: [{ id: title, title, note: '', status: 'todo', archived: false, workspace_id: '', created_at: '', updated_at: '' }] })
afterEach(() => { cleanup(); updateRecoveryPrincipal(null); vi.clearAllMocks() })

it('clears the prior account and discards its delayed board response', async () => {
  let resolveA!: (value: TaskBoard) => void
  mocks.get.mockImplementationOnce(() => new Promise<TaskBoard>(resolve => { resolveA = resolve }))
    .mockResolvedValueOnce(board('Student B'))
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'a' })
  const stop = startTaskBoardSync()
  const view = renderHook(useTaskBoard)
  try {
    act(() => updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'b' }))
    await waitFor(() => expect(view.result.current.board?.cards[0].title).toBe('Student B'))
    await act(async () => resolveA(board('Private work from A', 999)))
    expect(view.result.current.board?.cards[0].title).toBe('Student B')
    act(() => updateRecoveryPrincipal(null))
    expect(view.result.current.board).toBeNull()
  } finally { stop() }
})

it('does not fetch private tasks before account verification', () => {
  updateRecoveryPrincipal(null)
  const stop = startTaskBoardSync()
  try { expect(mocks.get).not.toHaveBeenCalled() } finally { stop() }
})

it('reloads the replaced board, including a lower revision, and rejects late reads from the original file', async () => {
  await fc.assert(fc.asyncProperty(
    fc.integer({ min: 0, max: 1000 }), fc.integer({ min: 0, max: 40 }),
    async (revision, extra) => {
      const streams: Stream[] = []
      class Stream {
        onmessage?: (event: MessageEvent) => void
        close = vi.fn()
        constructor() { streams.push(this) }
      }
      vi.stubGlobal('EventSource', Stream)
      let delayed!: (value: TaskBoard) => void
      mocks.get.mockImplementationOnce(() => new Promise<TaskBoard>(resolve => { delayed = resolve }))
        .mockResolvedValueOnce(board('Restored title', revision))
      updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'restored-reader' })
      const stop = startTaskBoardSync()
      const view = renderHook(useTaskBoard)
      try {
        act(() => streams[0].onmessage?.(new MessageEvent('message', {
          lastEventId: String(revision + extra), data: JSON.stringify(board('Original title', revision + extra)),
        })))
        expect(view.result.current.board?.cards[0].title).toBe('Original title')
        await act(async () => streams[0].onmessage?.(new MessageEvent('message', {
          lastEventId: 'restored-' + revision, data: JSON.stringify(board('Restored title', revision)),
        })))
        expect(streams[0].close).toHaveBeenCalledOnce()
        expect(streams).toHaveLength(2)
        await act(async () => delayed(board('Stale request', revision + extra + 1)))
        expect(view.result.current.board?.cards[0].title).toBe('Restored title')
        expect(view.result.current.board?.revision).toBe(revision)
      } finally {
        view.unmount()
        stop()
        updateRecoveryPrincipal(null)
        vi.unstubAllGlobals()
      }
    }
  ), { numRuns: 15, examples: [[1, 0], [3, 12]] })
})
