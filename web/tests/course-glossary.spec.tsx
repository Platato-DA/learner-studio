import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CourseGlossary } from '@/features/learner-studio/CourseGlossary'
import type { CourseGlossary as CourseGlossaryModel } from '@/lib/course-materials-api'

const fixture = vi.hoisted(() => ({
  get: vi.fn(),
  set: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) =>
      params ? `${key}:${Object.values(params).join('/')}` : key,
    i18n: { language: 'en', resolvedLanguage: 'en' },
  }),
}))
vi.mock('@/lib/course-materials-api', () => ({
  getCourseGlossary: fixture.get,
  setGlossaryTranslation: fixture.set,
}))

const glossary: CourseGlossaryModel = {
  course_id: 'course-1',
  suggested: 1,
  entries: [
    {
      term: 'chain rule',
      language: 'en',
      origin: 'derived',
      sources: [{ material_id: 'mat-1', filename: 'lecture.pdf', material_label: 'lecture.pdf · v1', point_id: 'kp-1', page: 2 }],
      translations: [
        { text: '链式法则', kind: 'original', language: 'zh', updated_at: null },
        { text: '链式法则（chain rule）', kind: 'suggested', language: 'zh', updated_at: 1 },
      ],
    },
  ],
}

beforeEach(() => {
  fixture.get.mockReset()
  fixture.set.mockReset()
})

describe('CourseGlossary', () => {
  it('renders derived terms with language, origin and translations', async () => {
    fixture.get.mockResolvedValue(glossary)
    const { getByText } = render(<CourseGlossary courseId="course-1" />)

    await waitFor(() => expect(getByText('chain rule')).toBeTruthy())
    expect(getByText('链式法则')).toBeTruthy()
    expect(getByText('链式法则（chain rule）')).toBeTruthy()
    expect(getByText('lecture.pdf · v1 · 2')).toBeTruthy()
  })

  it('adds a suggestion through the API', async () => {
    fixture.get.mockResolvedValue(glossary)
    fixture.set.mockResolvedValue(glossary)
    const { getByPlaceholderText, getByText } = render(<CourseGlossary courseId="course-1" />)

    await waitFor(() => expect(getByText('chain rule')).toBeTruthy())
    fireEvent.change(getByPlaceholderText('learner.courseGlossary.addPlaceholder'), { target: { value: 'integral' } })
    fireEvent.change(getByPlaceholderText('learner.courseGlossary.translationPlaceholder'), { target: { value: '积分' } })
    fireEvent.click(getByText('learner.courseGlossary.add'))

    await waitFor(() =>
      expect(fixture.set).toHaveBeenCalledWith('course-1', 'integral', '积分'),
    )
  })

  it('sends an empty translation to delete a suggestion', async () => {
    fixture.get.mockResolvedValue(glossary)
    fixture.set.mockResolvedValue({ ...glossary, suggested: 0, entries: [{ ...glossary.entries[0], translations: glossary.entries[0].translations.slice(0, 1) }] })
    const { getByLabelText, getByText } = render(<CourseGlossary courseId="course-1" />)

    await waitFor(() => expect(getByText('chain rule')).toBeTruthy())
    fireEvent.click(getByLabelText('learner.courseGlossary.remove: chain rule'))
    expect(fixture.set).not.toHaveBeenCalled()
    const dialog = screen.getByRole('alertdialog', { name: 'Remove your translation' })
    expect(within(dialog).getByText('链式法则（chain rule）')).toBeVisible()
    fireEvent.click(within(dialog).getByRole('button', { name: 'learner.courseGlossary.remove' }))

    await waitFor(() =>
      expect(fixture.set).toHaveBeenCalledWith('course-1', 'chain rule', ''),
    )
  })

  it('preserves a private edit during material refresh and when saving fails', async () => {
    fixture.get.mockResolvedValueOnce(glossary).mockResolvedValueOnce({
      ...glossary,
      entries: [{ ...glossary.entries[0], term: 'new material term', translations: [] }],
    })
    fixture.set.mockRejectedValueOnce(new Error('Unavailable')).mockResolvedValueOnce(glossary)
    const view = render(<CourseGlossary courseId="course-1" refreshKey="v1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'learner.courseGlossary.edit: chain rule' }))
    const edit = screen.getByRole('textbox', { name: 'learner.courseGlossary.translationPlaceholder: chain rule' })
    fireEvent.change(edit, { target: { value: '自己的理解' } })
    view.rerender(<CourseGlossary courseId="course-1" refreshKey="v2" />)
    await screen.findByText('new material term')
    expect(edit).toHaveValue('自己的理解')
    expect(edit).toHaveFocus()

    fireEvent.click(screen.getByRole('button', { name: 'learner.courseGlossary.save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('learner.courseGlossary.saveFailed')
    expect(edit).toHaveValue('自己的理解')
    fireEvent.click(screen.getByRole('button', { name: 'learner.courseGlossary.save' }))
    expect(await screen.findByText('learner.courseGlossary.saved')).toBeVisible()
    expect(fixture.set).toHaveBeenLastCalledWith('course-1', 'chain rule', '自己的理解')
  })
})
