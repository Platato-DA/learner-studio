import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import StudioMethods from '@/features/learner-studio/StudioMethods'
import StudioRetrospective from '@/features/learner-studio/StudioRetrospective'
import type { Retrospective, StudyMethodCard } from '@/lib/study-reflection-api'

const mocks = vi.hoisted(() => ({
  getRetrospective: vi.fn(),
  phrasedStudySuggestion: vi.fn(),
  adoptStudySuggestion: vi.fn(),
  getStudyMethods: vi.fn(),
  saveTeachingStyle: vi.fn(),
  createStudyMethod: vi.fn(),
  deleteStudyMethod: vi.fn(),
}))

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams('dt_workspace=study-a'),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { resolvedLanguage: 'en' } }),
}))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ setLanguage: vi.fn() }) }))
vi.mock('@/lib/profile-api', () => ({ getOwnLearnerProfile: () => Promise.resolve({}) }))
vi.mock('@/shared/api/client', () => ({
  requestJson: () => Promise.resolve({ language: 'en', response_language: 'en' }),
}))
vi.mock('@/lib/study-reflection-api', () => ({
  ...mocks,
  studyMethodExportHref: (format: string) => `/api/learner/study-methods/export?format=${format}`,
}))

const report: Retrospective = {
  week_start: '2025-01-06',
  week_end: '2025-01-12',
  timezone: 'America/New_York',
  days: [
    { date: '2025-01-06', answers: 5, reviews: 2 },
    { date: '2025-01-07', answers: 1, reviews: 0 },
  ],
  activity_dates: ['2025-01-06', '2025-01-07'],
  independent_attempts: 3,
  independent_cleared: 1,
  assisted_attempts: 2,
  unknown_conditions: 1,
  review_count: 2,
  due_plan_items: 0,
  completed_plan_items: 0,
  coverage: [],
  reasons: [{ reason: 'condition', count: 3 }],
  untagged_mistakes: 0,
  mistakes: [],
  suggestions: [
    {
      id: 'suggestion-a',
      reason: 'condition',
      count: 3,
      subject_family: 'stem',
      text: { en: 'Write down the given conditions.', zh: '先列出已知条件。' },
    },
  ],
}

const emptyReport: Retrospective = {
  ...report,
  days: Array.from({ length: 7 }, (_, index) => ({
    date: `2025-01-${String(6 + index).padStart(2, '0')}`,
    answers: 0,
    reviews: 0,
  })),
  activity_dates: [],
  independent_attempts: 0,
  independent_cleared: 0,
  assisted_attempts: 0,
  unknown_conditions: 0,
  review_count: 0,
  due_plan_items: 2,
  completed_plan_items: 0,
  coverage: [{ course_id: 'course-1', course_name: 'Logic', covered: 0, total: 4 }],
  reasons: [],
  untagged_mistakes: 0,
  mistakes: [],
  suggestions: [],
}

const card: StudyMethodCard = {
  id: 'method-a',
  text: 'Write down the assumptions first.',
  subject_family: 'stem',
  created_at: '2025-01-06T12:00:00Z',
  updated_at: '2025-01-06T12:00:00Z',
  revision: 1,
  evidence: null,
}

describe('weekly reflection and methods', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getRetrospective.mockResolvedValue(report)
    mocks.phrasedStudySuggestion.mockResolvedValue({
      text: 'List the conditions before beginning.',
      source: 'ai',
    })
    mocks.adoptStudySuggestion.mockResolvedValue(card)
    mocks.getStudyMethods.mockResolvedValue({ teaching_style: 'explain', cards: [] })
    mocks.saveTeachingStyle.mockResolvedValue({ teaching_style: 'hint', cards: [] })
    mocks.createStudyMethod.mockResolvedValue(card)
    mocks.deleteStudyMethod.mockResolvedValue(undefined)
  })

  it('shows measured counts and writes the exact edited proposal only after confirmation', async () => {
    render(<StudioRetrospective />)
    expect(await screen.findByText('6 answers and 2 reviews recorded.')).toBeVisible()
    expect(screen.getByText('1/3')).toBeVisible()
    expect(screen.getByText(/3 recorded/)).toBeVisible()
    expect(mocks.phrasedStudySuggestion).not.toHaveBeenCalled()
    expect(mocks.adoptStudySuggestion).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Refine with AI' }))
    expect(await screen.findByText('List the conditions before beginning.')).toBeVisible()
    expect(mocks.phrasedStudySuggestion).toHaveBeenCalledWith(
      'suggestion-a',
      report,
      'en',
      'study-a'
    )
    expect(mocks.adoptStudySuggestion).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Add to my methods' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Method text' }), {
      target: { value: card.text },
    })
    expect(mocks.adoptStudySuggestion).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm saving method' }))
    await waitFor(() =>
      expect(mocks.adoptStudySuggestion).toHaveBeenCalledWith(
        'suggestion-a',
        card.text,
        report,
        'en',
        'study-a'
      )
    )
    expect(await screen.findByRole('link', { name: 'Open methods' })).toHaveAttribute(
      'href',
      '/studio/methods?dt_workspace=study-a'
    )
  })

  it('shows one guidance action instead of an all-zero dashboard when there is no real study data', async () => {
    mocks.getRetrospective.mockResolvedValue(emptyReport)
    render(<StudioRetrospective />)
    const action = await screen.findByRole('link', { name: 'Finish a study plan or task first' })
    expect(action).toHaveAttribute('href', '/studio/plan?dt_workspace=study-a')
    expect(screen.getByText('No study records to review yet')).toBeVisible()
    expect(screen.queryByText('Daily answers and reviews')).not.toBeInTheDocument()
    expect(screen.queryByText('Active days')).not.toBeInTheDocument()
  })

  it('keeps loading and failure distinct from the true empty state', async () => {
    let finish: (value: Retrospective) => void = () => {}
    mocks.getRetrospective.mockImplementationOnce(
      () => new Promise<Retrospective>(resolve => { finish = resolve })
    )
    const first = render(<StudioRetrospective />)
    expect(await screen.findByText('Reading your study history…')).toBeVisible()
    expect(screen.queryByText('No study records to review yet')).not.toBeInTheDocument()
    finish(emptyReport)
    expect(await screen.findByText('No study records to review yet')).toBeVisible()
    first.unmount()

    mocks.getRetrospective.mockRejectedValueOnce(new Error('offline'))
    render(<StudioRetrospective />)
    expect(await screen.findByText('Couldn’t load the review.')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
    expect(screen.queryByText('No study records to review yet')).not.toBeInTheDocument()
  })

  it('changes teaching style and can create, export and explicitly delete a subject method', async () => {
    render(<StudioMethods />)
    expect(await screen.findByRole('link', { name: 'Export SKILL.md' })).toHaveAttribute(
      'href',
      '/api/learner/study-methods/export?format=skill'
    )
    fireEvent.click(screen.getByRole('button', { name: 'Give me a hint' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Give me a hint' })).toHaveAttribute(
        'aria-pressed',
        'true'
      )
    )

    fireEvent.click(screen.getByRole('button', { name: 'Add method card' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Method text' }), {
      target: { value: card.text },
    })
    fireEvent.change(screen.getByRole('combobox', { name: 'Applies to' }), {
      target: { value: 'stem' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save method card' }))
    const deleteButton = await screen.findByRole('button', { name: 'Delete' })
    expect(screen.getByText(card.text)).toBeVisible()
    expect(mocks.createStudyMethod).toHaveBeenCalledWith(card.text, 'stem')
    fireEvent.click(deleteButton)
    expect(mocks.deleteStudyMethod).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm deletion' }))
    await waitFor(() => expect(screen.queryByText(card.text)).not.toBeInTheDocument())
  })
})
