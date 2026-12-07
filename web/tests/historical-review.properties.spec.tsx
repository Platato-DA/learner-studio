import { fireEvent, render, within } from '@testing-library/react'
import fc from 'fast-check'
import { expect, it, vi } from 'vitest'

import { CourseDraftFeedback } from '@/features/learner-studio/CourseDraftFeedback'
import StudioRetrospective from '@/features/learner-studio/StudioRetrospective'
import type { Retrospective } from '@/lib/study-reflection-api'

const api = vi.hoisted(() => ({ report: vi.fn(), feedback: vi.fn(), scope: 'study' }))
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams({ dt_workspace: api.scope }) }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'en', resolvedLanguage: 'en' } }) }))
vi.mock('@/lib/study-reflection-api', async original => ({
  ...await original<typeof import('@/lib/study-reflection-api')>(),
  getRetrospective: api.report,
}))
vi.mock('@/lib/course-humanities-api', async original => ({
  ...await original<typeof import('@/lib/course-humanities-api')>(),
  requestDraftFeedback: api.feedback,
}))

it('shows the student review dashboard only for recorded activity in the selected workspace', async () => {
  const signal = fc.oneof(fc.constant('empty'), fc.constantFrom('answers', 'reviews', 'completed', 'covered'))
  await fc.assert(fc.asyncProperty(
    signal, fc.integer({ min: 1, max: 20 }), fc.integer({ min: 0, max: 6 }),
    fc.stringMatching(/^[a-z]{1,9}$/), fc.array(fc.integer({ min: 1, max: 30 }), { maxLength: 9 }),
    async (kind, count, weekday, workspace, untouchedCourses) => {
      api.scope = workspace
      const days = Array.from({ length: 7 }, (_, i) => ({
        date: '2025-01-' + String(i + 6).padStart(2, '0'),
        answers: i === weekday && kind === 'answers' ? count : 0,
        reviews: i === weekday && kind === 'reviews' ? count : 0,
      }))
      const report: Retrospective = {
        week_start: days[0].date, week_end: days[6].date, timezone: 'UTC', days, activity_dates: [],
        independent_attempts: 0, independent_cleared: 0, assisted_attempts: 0, unknown_conditions: 0,
        review_count: kind === 'reviews' ? count : 0, due_plan_items: count, completed_plan_items: kind === 'completed' ? count : 0,
        coverage: untouchedCourses.map((total, index) => ({ course_id: String(index), course_name: 'Course ' + index, total, covered: 0 })),
        reasons: [], untagged_mistakes: 0, mistakes: [], suggestions: [],
      }
      if (kind === 'covered') report.coverage.push({ course_id: 'done', course_name: 'Prepared', total: count, covered: count })
      api.report.mockResolvedValue(report)
      const rendered = render(<StudioRetrospective />)
      const ui = within(rendered.container)
      try {
        if (kind === 'empty') {
          const action = await ui.findByRole('link', { name: 'Finish a study plan or task first' })
          expect(action).toHaveAttribute('href', '/studio/plan?dt_workspace=' + workspace)
          expect(ui.getByText('No study records to review yet')).toBeVisible()
          expect(ui.queryByText('Daily answers and reviews')).toBeNull()
        } else {
          expect(await ui.findByText('Daily answers and reviews')).toBeVisible()
          expect(ui.queryByText('No study records to review yet')).toBeNull()
          const answers = kind === 'answers' ? count : 0
          expect(ui.getByText(answers + ' answers and ' + report.review_count + ' reviews recorded.')).toBeVisible()
        }
        expect(api.report).toHaveBeenLastCalledWith(null, expect.any(AbortSignal), workspace)
      } finally {
        rendered.unmount()
      }
    },
  ), { numRuns: 35 })
})

it('explains invalid rubric lines and submits only the trimmed valid criteria', async () => {
  const text = fc.stringMatching(/^[a-zA-Z]{1,16}$/)
  await fc.assert(fc.asyncProperty(
    fc.array(text, { minLength: 1, maxLength: 12 }), fc.constantFrom('empty', 'too long', 'too many', 'valid'),
    fc.integer({ min: 0, max: 4 }),
    async (criteria, variant, blankLines) => {
      const rendered = render(<CourseDraftFeedback courseId="course" taskId="task" workspace="study"
        revision="saved" sections={[]} dirty={false} disabled={false} onFindExcerpt={() => {}} />)
      const ui = within(rendered.container)
      api.feedback.mockReset()
      api.feedback.mockResolvedValue({ revision: 'saved', feedback: [] })
      try {
        const edit = ui.getByRole('textbox')
        const lines = variant === 'too long' ? [criteria[0].padEnd(301, 'x')] :
          variant === 'too many' ? Array.from({ length: 13 }, () => criteria[0]) :
          variant === 'empty' ? [] : criteria
        const value = '\n'.repeat(blankLines) + lines.map(s => '  ' + s + '  ').join('\n')
        fireEvent.change(edit, { target: { value } })
        fireEvent.click(ui.getByRole('button', { name: 'Get rubric feedback' }))
        if (variant === 'valid') {
          expect(api.feedback).toHaveBeenCalledWith('course', 'task', {
            revision: 'saved', section_id: '', rubric: criteria, language: 'en',
          }, 'study', expect.any(AbortSignal))
          await ui.findByRole('button', { name: 'Get rubric feedback' })
          expect(edit).toHaveAttribute('aria-invalid', 'false')
        } else {
          expect(api.feedback).not.toHaveBeenCalled()
          expect(edit).toHaveAttribute('aria-invalid', 'true')
          const hint = rendered.container.querySelector('#' + edit.getAttribute('aria-describedby'))
          expect(hint).toBeVisible()
          if (variant === 'too many') expect(hint).toHaveTextContent('13')
          if (variant === 'too long') expect(hint).toHaveTextContent('line ' + (blankLines + 1))
          if (variant === 'empty') expect(hint).toHaveTextContent('Add at least one')
        }
      } finally {
        rendered.unmount()
      }
    },
  ), { numRuns: 30 })
})

