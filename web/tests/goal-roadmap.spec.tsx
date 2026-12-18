import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { GoalRoadmap } from '@/features/learner-studio/GoalRoadmap'
import { initI18n } from '@/i18n/init'
import { ApiError } from '@/shared/api/errors'

initI18n('en')

const fixture = vi.hoisted(() => ({
  propose: vi.fn(),
  confirm: vi.fn(),
}))

vi.mock('@/lib/courses-api', () => ({
  proposeCourseRoadmap: fixture.propose,
  confirmCourseRoadmap: fixture.confirm,
}))

it('keeps a draft temporary until the learner confirms the edited units and received revision', async () => {
  fixture.propose.mockResolvedValue({
    revision: 71,
    units: [{ source: 'ai_suggestion', title: 'Start with a scatter plot', topics: ['Plotting'] }],
  })
  fixture.confirm.mockResolvedValue({})
  const onConfirmed = vi.fn(async () => undefined)
  render(<GoalRoadmap courseId="goal-1" hasRoadmap onConfirmed={onConfirmed} />)

  fireEvent.click(screen.getByRole('button', { name: 'Ask AI for a roadmap' }))
  const title = await screen.findByLabelText('Unit 1')
  expect(title).toHaveValue('Start with a scatter plot')
  expect(fixture.propose).toHaveBeenCalledWith('goal-1', 'en')
  expect(fixture.confirm).not.toHaveBeenCalled()

  fireEvent.change(title, { target: { value: 'Read a scatter plot' } })
  fireEvent.change(screen.getByLabelText('Topics (comma separated)'), {
    target: { value: 'Axes, line of best fit' },
  })
  expect(screen.getByText('Confirming replaces the saved roadmap.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Confirm roadmap' }))
  await waitFor(() =>
    expect(fixture.confirm).toHaveBeenCalledWith('goal-1', 71, [
      { title: 'Read a scatter plot', topics: ['Axes', 'line of best fit'] },
    ])
  )
  expect(onConfirmed).toHaveBeenCalledTimes(1)
  expect(await screen.findByRole('status')).toHaveTextContent('Roadmap confirmed and saved.')
})


it('does not report a model permission failure as a missing key', async () => {
  fixture.propose.mockRejectedValueOnce(
    new ApiError({ code: 'forbidden', message: 'forbidden', retryable: false, scope: 'runtime', status: 403 })
  )
  render(<GoalRoadmap courseId="goal-1" hasRoadmap onConfirmed={async () => undefined} />)
  fireEvent.click(screen.getByRole('button', { name: 'Ask AI for a roadmap' }))
  expect(
    await screen.findByText(/This account cannot use a model for roadmap suggestions/)
  ).toBeInTheDocument()
  expect(screen.getByRole('note')).toHaveTextContent(
    'This is an account permission limit, not a missing API key'
  )
  expect(screen.queryByRole('link', { name: 'Set up a model' })).not.toBeInTheDocument()
})

it('offers model setup only when the model is actually missing', async () => {
  fixture.propose.mockRejectedValueOnce(
    new ApiError({ code: 'model_not_configured', message: 'missing', retryable: false, scope: 'runtime', status: 503 })
  )
  render(<GoalRoadmap courseId="goal-1" hasRoadmap onConfirmed={async () => undefined} />)
  fireEvent.click(screen.getByRole('button', { name: 'Ask AI for a roadmap' }))
  const link = await screen.findByRole('link', { name: 'Set up a model' })
  expect(link).toHaveAttribute('href', expect.stringContaining('/studio/setup'))
  expect(screen.queryByRole('note')).not.toBeInTheDocument()
})
