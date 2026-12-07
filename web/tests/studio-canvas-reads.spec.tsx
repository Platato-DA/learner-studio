import { act, renderHook, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { useCanvasItems } from '@/features/learner-studio/canvas/canvas-store'

const fixture = vi.hoisted(() => ({
  doubts: vi.fn(),
  practice: vi.fn(async () => ({ due: 2 })),
  manual: vi.fn(async () => ({ stats: { due_count: 0 } })),
  samples: vi.fn(async () => []),
  board: vi.fn(),
  refreshBoard: vi.fn(),
}))
vi.mock('@/lib/learner-doubts-api', () => ({ listDoubts: fixture.doubts }))
vi.mock('@/lib/practice-api', () => ({ getPracticeSummary: fixture.practice }))
vi.mock('@/lib/manual-study-api', () => ({ getManualSummary: fixture.manual }))
vi.mock('@/lib/sample-spaces-api', () => ({ listSampleSpaces: fixture.samples }))
vi.mock('@/lib/task-board-store', () => ({ useTaskBoard: fixture.board, refreshTaskBoard: fixture.refreshBoard }))

it('retries just the failed canvas read and preserves its last confirmed cards on failure', async () => {
  fixture.board.mockReturnValue({
    board: { cards: [{ id: 'idea', kind: 'idea', title: 'Idea', workspace_id: '' }] },
    error: false,
  })
  const question = { id: 'question', text: 'Why?', resolved: false, created_at: 1 }
  let complete!: (value: []) => void
  fixture.doubts
    .mockRejectedValueOnce(new Error('First request unavailable'))
    .mockResolvedValueOnce([question])
    .mockRejectedValueOnce(new Error('Refresh unavailable'))
    .mockImplementationOnce(() => new Promise<[]>(resolve => { complete = resolve }))
  const { result } = renderHook(() => useCanvasItems(''))
  const cardRefs = () => result.current.items.map(item => item.ref)

  expect(result.current.doubts.pending).toBe(true)
  await waitFor(() => expect(result.current.doubts.error).toBe(true))
  expect(result.current.doubts.data).toBeUndefined()
  expect(cardRefs()).toEqual(['task:idea', 'review:due'])

  act(() => result.current.doubts.retry())
  await waitFor(() => expect(cardRefs()).toEqual(['task:idea', 'doubt:question', 'review:due']))
  act(() => result.current.doubts.retry())
  await waitFor(() => expect(result.current.doubts.error).toBe(true))
  expect(cardRefs()).toContain('doubt:question')

  act(() => result.current.doubts.retry())
  expect(result.current.doubts).toMatchObject({ pending: true, error: true })
  expect(cardRefs()).toContain('doubt:question')
  await act(async () => complete([]))
  expect(result.current.doubts).toMatchObject({ pending: false, error: false, data: [] })
  expect(cardRefs()).toEqual(['task:idea', 'review:due'])
  expect(fixture.doubts).toHaveBeenCalledTimes(4)
  expect(fixture.practice).toHaveBeenCalledTimes(1)
  expect(fixture.manual).toHaveBeenCalledTimes(1)
  expect(fixture.samples).toHaveBeenCalledTimes(1)
  expect(fixture.refreshBoard).not.toHaveBeenCalled()
})
