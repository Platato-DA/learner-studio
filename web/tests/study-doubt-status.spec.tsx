import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { StudyDoubtStatus } from '@/features/learner-studio/StudyDoubtStatus'
import type { LearnerDoubt } from '@/lib/learner-doubts-api'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

const props = {
  courseId: 'probability',
  doubtId: 'doubt-a',
  workspace: 'proof',
  locale: 'en',
} as const
const route = '/api/learner/doubts/doubt-a?course_id=probability&dt_workspace=proof'
const open: LearnerDoubt = {
  id: props.doubtId,
  course_id: props.courseId,
  text: 'Private learner question',
  resolved: false,
  revision: 1,
  created_at: 1,
  updated_at: 1,
  related_questions: [],
  matches: [],
}
const resolved = { ...open, resolved: true, revision: 2 }
const fetcher = vi.fn<typeof fetch>()

beforeEach(() => {
  history.replaceState({}, '', '/studio/study?dt_workspace=proof')
  updateRecoveryPrincipal({ enabled: false, authenticated: true })
  fetcher.mockReset()
  vi.stubGlobal('fetch', fetcher)
})

afterEach(() => vi.unstubAllGlobals())

it('reads the exact question and saves only after the learner explicitly marks it resolved', async () => {
  fetcher.mockResolvedValueOnce(Response.json(open)).mockResolvedValueOnce(Response.json(resolved))
  const view = render(<StudyDoubtStatus {...props} disabled />)
  const action = await screen.findByRole('button', { name: 'Mark question resolved' })
  expect(action).toBeDisabled()
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher).toHaveBeenCalledWith(route, expect.not.objectContaining({ method: 'PATCH' }))
  expect(screen.queryByText(open.text)).toBeNull()

  view.rerender(<StudyDoubtStatus {...props} />)
  fireEvent.click(action)
  expect(await screen.findByText('Question resolved')).toBeVisible()
  expect(fetcher).toHaveBeenLastCalledWith(
    route,
    expect.objectContaining({
      method: 'PATCH',
      body: JSON.stringify({ resolved: true, expected_revision: 1 }),
    })
  )
})

it('ignores a result that completes after a query-only workspace switch', async () => {
  let finish!: (response: Response) => void
  fetcher.mockResolvedValueOnce(Response.json(open)).mockReturnValueOnce(
    new Promise<Response>(resolve => { finish = resolve })
  )
  render(<StudyDoubtStatus {...props} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Mark question resolved' }))
  history.replaceState({}, '', '/studio/study?dt_workspace=other')
  await act(async () => finish(Response.json(resolved)))
  expect(screen.queryByText('Question resolved')).toBeNull()
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual([route, route])
})

it('refreshes a stale revision and waits for a second explicit confirmation', async () => {
  fetcher
    .mockResolvedValueOnce(Response.json(open))
    .mockResolvedValueOnce(Response.json({}, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ ...open, revision: 3 }))
    .mockResolvedValueOnce(Response.json({ ...resolved, revision: 4 }))
  render(<StudyDoubtStatus {...props} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Mark question resolved' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('The status could not be updated.')
  expect(fetcher).toHaveBeenCalledTimes(3)
  expect(fetcher).toHaveBeenLastCalledWith(route, expect.not.objectContaining({ method: 'PATCH' }))

  fireEvent.click(screen.getByRole('button', { name: 'Mark question resolved' }))
  expect(await screen.findByText('Question resolved')).toBeVisible()
  expect(fetcher).toHaveBeenLastCalledWith(
    route,
    expect.objectContaining({
      method: 'PATCH',
      body: JSON.stringify({ resolved: true, expected_revision: 3 }),
    })
  )
})
