import { fireEvent, render, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import CourseSyllabus, { type SyllabusUnitInput } from '@/components/courses/CourseSyllabus'
import type { CourseState } from '@/lib/courses-api'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) =>
      params && 'count' in params ? `${key}:${params.count}` : key,
    i18n: { language: 'en', resolvedLanguage: 'en' },
  }),
}))

const unit = (changes: Record<string, unknown> = {}) => ({
  id: 'u-1',
  position: 0,
  title: 'Limits',
  topics: ['eps'],
  covered: false,
  wrong_questions: 0,
  ...changes,
})

const state = (units: ReturnType<typeof unit>[]): CourseState =>
  ({
    syllabus: {
      total: units.length,
      covered: units.filter(item => item.covered).length,
      next: null,
      units,
    },
  }) as unknown as CourseState

const findTextarea = (root: HTMLElement) => {
  const field = root.querySelector('textarea')
  if (!field) throw new Error('expected a textarea')
  return field as HTMLTextAreaElement
}

describe('CourseSyllabus', () => {
  it('renders weight, exam date and imported badge on a unit row', () => {
    const { getByText } = render(
      <CourseSyllabus
        state={state([unit({ weight: 40, exam_date: '2026-12-15', source: 'imported' })])}
        onSave={vi.fn()}
        onToggle={vi.fn()}
      />,
    )
    expect(getByText('learner.syllabus.weightBadge')).toBeTruthy()
    expect(getByText('2026-12-15')).toBeTruthy()
    expect(getByText('learner.syllabus.sourceImported')).toBeTruthy()
  })

  it('marks only brand-new units as manual when editing', async () => {
    const onSave = vi.fn(async (_units: SyllabusUnitInput[]) => undefined)
    const { container, getByText } = render(
      <CourseSyllabus state={state([unit()])} onSave={onSave} onToggle={vi.fn()} />,
    )
    fireEvent.click(getByText('Edit'))
    fireEvent.change(findTextarea(container), {
      target: { value: 'Limits | eps, delta\nTaylor series | expansions | w30 | 2027-05-01' },
    })
    fireEvent.click(getByText('Save'))

    await waitFor(() => expect(onSave).toHaveBeenCalled())
    const sent = onSave.mock.calls[0]![0]
    expect(sent).toHaveLength(2)
    // The matched unit keeps its id and stays silent about its source.
    expect(sent[0]).toMatchObject({ id: 'u-1', title: 'Limits', topics: ['eps', 'delta'] })
    expect(sent[0]).not.toHaveProperty('source')
    // A brand-new line is declared manual, with parsed metadata.
    expect(sent[1]).toMatchObject({
      title: 'Taylor series',
      topics: ['expansions'],
      weight: 30,
      exam_date: '2027-05-01',
      source: 'manual',
    })
  })

  it('sends source imported when an outline is confirmed', async () => {
    const onSave = vi.fn(async (_units: SyllabusUnitInput[]) => undefined)
    const { getByText, getByPlaceholderText, container } = render(
      <CourseSyllabus state={state([unit()])} onSave={onSave} onToggle={vi.fn()} />,
    )
    fireEvent.click(getByText('learner.syllabus.import'))
    fireEvent.change(getByPlaceholderText('learner.syllabus.importHint'), {
      target: { value: 'Limits | eps\nIntegrals | sums | w50' },
    })
    fireEvent.click(getByText('learner.syllabus.preview'))
    fireEvent.click(getByText('learner.syllabus.importAction:2'))

    await waitFor(() => expect(onSave).toHaveBeenCalled())
    const sent = onSave.mock.calls[0]![0]
    expect(sent).toHaveLength(2)
    expect(sent[0]).toMatchObject({ id: 'u-1', title: 'Limits', topics: ['eps'], source: 'imported' })
    expect(sent[1]).toMatchObject({
      title: 'Integrals',
      topics: ['sums'],
      weight: 50,
      source: 'imported',
    })
  })
})
