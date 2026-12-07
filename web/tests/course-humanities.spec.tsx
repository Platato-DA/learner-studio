import React from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, test, vi } from 'vitest'
import { CourseHumanitiesAnalysis } from '@/features/learner-studio/CourseHumanitiesAnalysis'
import { CourseDraftFeedback } from '@/features/learner-studio/CourseDraftFeedback'
import type { CourseMaterial } from '@/lib/course-materials-api'

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }))

const api = vi.hoisted(() => ({
  readSourcePage: vi.fn(), analyzeSource: vi.fn(), readHumanitiesReference: vi.fn(),
  requestDraftFeedback: vi.fn(),
}))
vi.mock('@/lib/course-humanities-api', async importOriginal => ({
  ...await importOriginal<typeof import('@/lib/course-humanities-api')>(),
  ...api,
}))

const source = {
  id: 'book', filename: 'Original course reading.pdf', version: 'a'.repeat(64),
  page_count: 425, page_kind: 'page',
  chapters: [
    { id: 'intro', title: 'Introduction', start_page: 1, end_page: 419 },
    { id: 'results', title: 'Decision', start_page: 420, end_page: 425 },
  ],
} as CourseMaterial

beforeEach(() => {
  api.readSourcePage.mockImplementation(async (_course, _material, _version, page, offset) => ({
    page, offset, characters: 5000, text: page === 420 ? "The board required written approval." : "Opening principles.",
    next_offset: offset === 0 ? 4500 : null, parsed_limit: false,
  }))
})

test('navigates a long original, explicitly requests analysis, and rechecks a source citation', async () => {
  api.analyzeSource.mockResolvedValue({
    concepts: ['Offer', 'Acceptance'], external_literature: 'unverified', next: null,
    fields: [{
      key: 'definition_1', text: 'Approval is part of the specified procedure.',
      references: [{ point_id: 'span_proof', material_id: 'book', filename: source.filename, page: 420, page_kind: 'page', version: source.version }],
    }],
  })
  api.readHumanitiesReference.mockResolvedValue({ reason: 'ok', stale: false, quote: 'The board required written approval.' })

  render(<CourseHumanitiesAnalysis courseId="contracts" material={source} workspace="learning-ws" active />)
  await screen.findByText('Opening principles.')
  fireEvent.change(screen.getByLabelText('Chapter or section'), { target: { value: 'results' } })
  await screen.findByText('The board required written approval.')
  const study = screen.getByRole('link', { name: 'Study this page' })
  expect(study.getAttribute('href')).toContain('page=420')
  expect(study.getAttribute('href')).toContain('version=' + source.version)
  expect(study.getAttribute('href')).toContain('dt_workspace=learning-ws')
  fireEvent.click(screen.getByRole('button', { name: 'Continue this page' }))
  await waitFor(() => expect(api.readSourcePage).toHaveBeenLastCalledWith('contracts', 'book', source.version, 420, 4500, 'learning-ws', expect.any(AbortSignal)))
  await screen.findByText('Analyze this excerpt')
  expect(api.analyzeSource).not.toHaveBeenCalled()

  fireEvent.change(screen.getByLabelText('Analysis format'), { target: { value: 'compare' } })
  expect(screen.getByRole('button', { name: 'Generate analysis', hidden: true })).toBeDisabled()
  expect(screen.getByText('Enter at least two distinct concepts.')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Enter 2–3 concepts separated by commas'), { target: { value: 'Offer, offer' } })
  expect(screen.getByText('Concepts must be distinct.')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Enter 2–3 concepts separated by commas'), { target: { value: 'Offer, Acceptance' } })
  expect(screen.queryByText('Concepts must be distinct.')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Generate analysis', hidden: true }))
  await screen.findByText('Approval is part of the specified procedure.')
  const linkLabel = screen.getByText(`${source.filename} · Page 420`)
  const details = linkLabel.closest('details') as HTMLDetailsElement
  details.open = true
  fireEvent(details, new Event('toggle'))
  await waitFor(() => expect(api.readHumanitiesReference).toHaveBeenCalledWith(
    'contracts', expect.objectContaining({ point_id: 'span_proof' }), 'learning-ws', expect.any(AbortSignal),
  ))
})

test('rubric review sends the selected saved revision, shows weighted scores, and finds a literal draft excerpt', async () => {
  api.requestDraftFeedback.mockResolvedValue({
    revision: 'saved-revision',
    feedback: [{
      criterion: 'Connect evidence and claim', excerpt: 'The sample changed.',
      observation: 'The draft gives a fact.', next_step: 'Explain its connection to the result.',
      score: 0.25, weight: 2, score_basis: 'model',
    }, {
      criterion: 'Uses counterexample', excerpt: null,
      observation: 'No counterexample is examined.', next_step: 'Test one boundary case.',
    }],
    summary: {
      score: 1, max_score: 3, normalized_score: 0.333,
      weaknesses: [
        { criterion_index: 1, criterion: 'Connect evidence and claim', score: 0.25, weight: 2, reason: 'below_threshold' },
        { criterion_index: 2, criterion: 'Uses counterexample', score: 0.5, weight: 1, reason: 'below_threshold' },
      ],
    },
  })
  const find = vi.fn()
  const props = {
    courseId: 'contracts', taskId: 'draft', workspace: 'learning-ws', revision: 'saved-revision',
    sections: [{ id: 'analysis', title: 'Analysis', body: 'The sample changed.' }],
    disabled: false, onFindExcerpt: find,
  }
  const { rerender } = render(<CourseDraftFeedback {...props} dirty />)
  fireEvent.change(screen.getByLabelText('Paste up to 12 rubric criteria, one per line'), {
    target: { value: 'Connect evidence and claim\nUses counterexample' },
  })
  const button = screen.getByRole('button', { name: 'Get rubric feedback', hidden: true })
  expect(button).toBeDisabled()
  expect(api.requestDraftFeedback).not.toHaveBeenCalled()

  rerender(<CourseDraftFeedback {...props} dirty={false} />)
  fireEvent.change(screen.getByLabelText('Review scope'), { target: { value: 'analysis' } })
  fireEvent.click(button)
  await screen.findByText('The sample changed.')
  expect(api.requestDraftFeedback).toHaveBeenCalledWith('contracts', 'draft', {
    revision: 'saved-revision', section_id: 'analysis',
    rubric: ['Connect evidence and claim', 'Uses counterexample'], language: 'en',
  }, 'learning-ws', expect.any(AbortSignal))

  const summary = screen.getByTestId('rubric-feedback-summary')
  expect(summary.textContent).toContain('Total 33% (1/3)')
  expect(summary.textContent).toContain('Needs work: 1. Connect evidence and claim (25%); 2. Uses counterexample (50%)')
  expect(screen.getByText('Score 25% · weight 2')).toBeTruthy()
  expect(screen.getByText(/Score 50% · weight 1/).textContent).toContain('no explicit score; counted as partial')
  fireEvent.click(screen.getByRole('button', { name: 'Find in draft', hidden: true }))
  expect(find).toHaveBeenCalledWith('The sample changed.')
})

test('rubric validation is inline instead of a silently disabled submit', async () => {
  api.requestDraftFeedback.mockResolvedValue({ revision: 'saved-revision', feedback: [], summary: { score: 0, max_score: 1, normalized_score: 0, weaknesses: [] } })
  const props = {
    courseId: 'contracts', taskId: 'draft', workspace: 'learning-ws', revision: 'saved-revision',
    sections: [], disabled: false, onFindExcerpt: vi.fn(),
  }
  render(<CourseDraftFeedback {...props} dirty={false} />)
  const input = screen.getByLabelText('Paste up to 12 rubric criteria, one per line')
  const button = screen.getByRole('button', { name: 'Get rubric feedback', hidden: true })

  expect(button).not.toBeDisabled()
  fireEvent.click(button)
  expect(await screen.findByText('Add at least one rubric criterion.')).toBeTruthy()
  expect(api.requestDraftFeedback).not.toHaveBeenCalled()

  fireEvent.change(input, { target: { value: Array.from({ length: 13 }, (_, index) => `Criterion ${index + 1}`).join('\n') } })
  expect(screen.getByText('Use at most 12 criteria; there are currently 13.')).toBeTruthy()
  fireEvent.change(input, { target: { value: 'Valid criterion' } })
  expect(screen.queryByText(/Use at most 12 criteria/)).toBeNull()
  fireEvent.click(button)
  await waitFor(() => expect(api.requestDraftFeedback).toHaveBeenCalledTimes(1))
})
