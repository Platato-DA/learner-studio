import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { StudyCourse } from '@/lib/courses-api'
import type { LearnerDoubt } from '@/lib/learner-doubts-api'
import { StudioDoubtWall } from '@/features/learner-studio/StudioDoubtWall'
import { DoubtSheet } from '@/features/learner-studio/canvas/DoubtSheet'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

const fixture = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
}))
vi.mock('@/lib/learner-doubts-api', async original => ({
  ...(await original<typeof import('@/lib/learner-doubts-api')>()),
  listDoubts: fixture.list,
  createDoubt: fixture.create,
  setDoubtResolved: fixture.update,
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (value: string) => value, i18n: { language: 'en' } }),
}))

const course = { id: 'math', name: 'Probability', status: 'active' } as StudyCourse
const question: LearnerDoubt = {
  id: 'doubt-abc',
  course_id: course.id,
  text: 'Why is the joint probability divided?',
  resolved: false,
  revision: 1,
  created_at: 1,
  updated_at: 1,
  related_questions: [{ id: 'older', text: 'What is joint probability?' }],
  matches: [
    {
      point_id: 'point1',
      material_id: 'file1',
      title: 'Conditional probability',
      filename: 'lecture.pdf',
      page: 3,
      page_kind: 'page',
      version: 'sha256',
      matched_by: 'title',
    },
  ],
}

beforeEach(() => {
  history.replaceState({}, '', '/studio?dt_workspace=proof')
  updateRecoveryPrincipal({ enabled: false, authenticated: true })
  fixture.list.mockResolvedValue([])
})

async function draftUnderDialog() {
  const close = vi.fn()
  render(<>
    <DoubtSheet open courses={[course]} workspace="proof" invokerRef={{ current: null }} onClose={close} />
    <dialog open aria-label="Workbench"><button>All experiments</button><input type="number" /></dialog>
  </>)
  await screen.findByText('No open questions right now.')
  fireEvent.change(screen.getByLabelText('Record a question'), { target: { value: question.text } })
  return { close, dialog: screen.getByRole('dialog', { name: 'Workbench' }) as HTMLDialogElement }
}

it('leaves Escape to a native dialog and ignores held or composing keys after it closes', async () => {
  const { close, dialog } = await draftUnderDialog()
  for (const control of dialog.querySelectorAll<HTMLElement>('button, input')) {
    control.focus()
    expect(fireEvent.keyDown(control, { key: 'Escape' })).toBe(true)
  }
  dialog.open = false
  fireEvent.keyDown(document, { key: 'Escape', repeat: true })
  fireEvent.keyDown(document, { key: 'Escape', isComposing: true })
  expect(close).not.toHaveBeenCalled()
  expect(screen.getByLabelText('Record a question')).toHaveValue(question.text)
  fireEvent.keyDown(document, { key: 'Escape' })
  expect(close).toHaveBeenCalledTimes(1)
})

it.each(['another page', 'the sheet alone'])('reserves only the workbench Back for its dialog, then closes on Back with %s', async next => {
  const { close, dialog } = await draftUnderDialog()
  fireEvent(window, new PopStateEvent('popstate'))
  expect(close).not.toHaveBeenCalled()
  expect(screen.getByLabelText('Record a question')).toHaveValue(question.text)
  if (next === 'another page') history.replaceState({}, '', '/courses')
  else dialog.open = false
  fireEvent(window, new PopStateEvent('popstate'))
  expect(close).toHaveBeenCalledTimes(1)
})

it('records a question with provenance and opens study by id, then resolves and reopens it', async () => {
  fixture.create.mockResolvedValue(question)
  const resolved = { ...question, resolved: true, revision: 2, matches: [], related_questions: [] }
  fixture.update.mockResolvedValueOnce(resolved).mockResolvedValueOnce({ ...question, revision: 3 })
  render(<StudioDoubtWall workspace="proof" courses={[course]} />)
  await screen.findByText('No open questions right now.')

  fireEvent.change(screen.getByLabelText('Record a question'), { target: { value: question.text } })
  fireEvent.click(screen.getByRole('button', { name: 'Save question' }))
  await waitFor(() =>
    expect(fixture.create).toHaveBeenCalledWith(course.id, question.text, 'proof')
  )
  expect(await screen.findByText('Possibly related knowledge points')).toBeVisible()
  expect(screen.getByText('Earlier questions with similar keywords')).toBeVisible()
  expect(screen.getByText('What is joint probability?')).toBeVisible()
  expect(screen.getByRole('link', { name: /Title match/ })).toHaveAttribute(
    'href',
    '/api/courses/math/materials/file1/original?version=sha256&dt_workspace=proof#page=3'
  )
  expect(screen.getByRole('link', { name: 'Study this question' })).toHaveAttribute(
    'href',
    '/studio/study?course=math&doubt=doubt-abc&dt_workspace=proof'
  )
  fireEvent.click(screen.getByRole('button', { name: 'Mark resolved' }))
  await waitFor(() => expect(fixture.update).toHaveBeenCalledWith(question, true, 'proof'))
  await screen.findByText('No open questions right now.')
  fireEvent.click(screen.getByRole('button', { name: 'Resolved' }))
  expect(screen.queryByRole('link', { name: 'Study this question' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Reopen' }))
  await waitFor(() => expect(fixture.update).toHaveBeenCalledWith(resolved, false, 'proof'))
  fireEvent.click(screen.getByRole('button', { name: 'Open' }))
  expect(await screen.findByText(question.text)).toBeVisible()
})

it('ignores a queued response after switching the URL-only workspace', async () => {
  let settle!: (value: LearnerDoubt) => void
  fixture.create.mockReturnValueOnce(
    new Promise<LearnerDoubt>(resolve => {
      settle = resolve
    })
  )
  render(<StudioDoubtWall workspace="proof" courses={[course]} />)
  await screen.findByText('No open questions right now.')
  fireEvent.change(screen.getByLabelText('Record a question'), { target: { value: question.text } })
  fireEvent.click(screen.getByRole('button', { name: 'Save question' }))
  history.replaceState({}, '', '/studio?dt_workspace=other')
  await act(async () => settle(question))
  expect(screen.queryByRole('link', { name: 'Study this question' })).toBeNull()
})

it('prefills the explicitly linked course and keeps the typed question on a failed write', async () => {
  history.replaceState({}, '', '/studio?dt_workspace=proof&doubt_course=math')
  fixture.create.mockRejectedValue(new Error('Unavailable'))
  render(
    <StudioDoubtWall
      workspace="proof"
      courses={[course, { ...course, id: 'law', name: 'Contract law' }]}
    />
  )
  expect(screen.getByLabelText('Learning space for this question')).toHaveValue(course.id)
  await screen.findByText('No open questions right now.')
  fireEvent.change(screen.getByLabelText('Record a question'), { target: { value: question.text } })
  fireEvent.click(screen.getByRole('button', { name: 'Save question' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Your text is still here.')
  expect(screen.getByLabelText('Record a question')).toHaveValue(question.text)
})
