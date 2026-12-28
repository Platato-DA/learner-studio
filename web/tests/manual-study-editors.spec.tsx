import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { PracticeEditor } from '@/components/manual-study/ManualPractice'
import { StudyLibrary } from '@/components/manual-study/StudyLibrary'
import { NoteEditor } from '@/components/manual-study/ManualNotes'
import { clearStudyDraft, manualDraftKey, readStudyDraft } from '@/lib/manual-study-drafts'
import { ManualStudyError, type ManualExercise } from '@/lib/manual-study-api'

const services = vi.hoisted(() => ({ attempt: vi.fn(), note: vi.fn(), list: vi.fn() }))
const t = (key: string) => key
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t, i18n: { language: 'en' } }) }))
vi.mock('@/lib/manual-study-api', async importOriginal => ({ ...await importOriginal<typeof import('@/lib/manual-study-api')>(), saveManualAttempt: services.attempt, saveManualNote: services.note, listManualExercises: services.list }))
let serial = 0
const identity = (kind: 'attempt' | 'note' = 'attempt') => ({ account: `editor:${++serial}`, workspace: 'current-workspace', kind })
const exercise: ManualExercise = { id: 'exercise-1', topic: 'Any subject', question: 'Explain the relationship.', revision: 3, due_at: 100, last_attempt_id: 'prior-answer', attempt_count: 2, updated_at: 1 }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(yes => { resolve = yes }); return { promise, resolve } }
function fillPractice(answer = 'First answer') {
  fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'My question' } })
  fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: answer } })
}

it('requires reflection for Again/Hard and restores the complete draft on remount', () => {
  const owner = identity()
  const first = render(<PracticeEditor identity={owner} onDone={vi.fn()} />)
  fillPractice()
  fireEvent.click(screen.getByRole('radio', { name: 'Hard · 1 day' }))
  expect(screen.getByRole('button', { name: 'Save practice' })).toBeDisabled()
  fireEvent.change(screen.getByLabelText(/Reflection/), { target: { value: 'I missed the conditions.' } })
  expect(screen.getByRole('button', { name: 'Save practice' })).toBeEnabled()
  first.unmount()
  render(<PracticeEditor identity={owner} onDone={vi.fn()} />)
  expect(screen.getByLabelText('Your answer')).toHaveValue('First answer')
  expect(screen.getByLabelText(/Reflection/)).toHaveValue('I missed the conditions.')
  expect(screen.getByRole('radio', { name: 'Hard · 1 day' })).toBeChecked()
})

it('retains the seeded task question, a changed mistake draft, and the authenticated save receipt', async () => {
  const owner = { ...identity(), entity: 'task:probability' }
  const saved = vi.fn()
  const view = render(<PracticeEditor identity={owner} question="What does P(A|B) mean?" mistake onDone={vi.fn()} onSaved={saved} />)
  expect(screen.getByLabelText('Question')).toHaveValue('What does P(A|B) mean?')
  expect(screen.getByLabelText('Tags (comma separated)')).toHaveValue('Mistakes')
  fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'When is P(A|B) defined?' } })
  fireEvent.change(screen.getByLabelText('Correction or reasoning'), { target: { value: 'When P(B) > 0.' } })
  view.unmount()
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data.tags).toEqual(['Mistakes'])
  const restored = render(<PracticeEditor identity={owner} question="Original text from the task" mistake onDone={vi.fn()} onSaved={saved} />)
  expect(screen.getByLabelText('Question')).toHaveValue('When is P(A|B) defined?')
  expect(screen.getByLabelText('Correction or reasoning')).toHaveValue('When P(B) > 0.')
  services.attempt.mockResolvedValue({ attempt: {}, exercise: { ...exercise, due_at: 1 } })
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  await waitFor(() => expect(saved).toHaveBeenCalledOnce())
  expect(services.attempt).toHaveBeenCalledWith(expect.objectContaining({ tags: ['错题'], question: 'When is P(A|B) defined?' }), owner.workspace)
  restored.unmount()
  const submitted = services.attempt.mock.calls[0][0]
  services.list.mockImplementation(async ({ tags }: { tags: string[] }) => {
    const items = tags.every(tag => submitted.tags.includes(tag)) ? [{ ...exercise, ...submitted }] : []
    return { items, total: items.length }
  })
  render(<StudyLibrary identity={owner} initialTag="Mistakes" navigate={vi.fn()} />)
  expect(await screen.findByText(submitted.question)).toBeVisible()
  expect(screen.getByText(/· Mistakes ·/)).toBeVisible()
})

it('shows a legacy mistake tag in English and preserves custom tags when editing', async () => {
  const owner = identity()
  const previous = { ...exercise, tags: ['错题', 'Custom', 'My mistakes'] }
  render(<PracticeEditor identity={owner} exercise={previous} onDone={vi.fn()} />)
  const tags = screen.getByLabelText('Tags (comma separated)')
  expect(tags).toHaveValue('Mistakes, Custom, My mistakes')
  fireEvent.change(tags, { target: { value: 'Mistakes，Custom, My mistakes, Algebra' } })
  expect(tags).toHaveValue('Mistakes，Custom, My mistakes, Algebra')
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data.tags).toEqual(['Mistakes', 'Custom', 'My mistakes', 'Algebra'])
  fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'A new answer' } })
  services.attempt.mockResolvedValue({ attempt: {}, exercise })
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  await screen.findByText('Practice saved')
  expect(services.attempt).toHaveBeenCalledWith(expect.objectContaining({
    tags: ['错题', 'Custom', 'My mistakes', 'Algebra'],
  }), owner.workspace)
})

it.each(['attempt', 'note'] as const)('uses the library filter key when entering Mistakes in a regular %s', async kind => {
  const owner = identity(kind)
  const save = kind === 'attempt' ? services.attempt : services.note
  if (kind === 'attempt') {
    services.attempt.mockResolvedValue({ attempt: {}, exercise })
    render(<PracticeEditor identity={owner} onDone={vi.fn()} />)
    fillPractice()
  } else {
    services.note.mockResolvedValue({ id: 'note-1', revision: 1 })
    render(<NoteEditor identity={owner} notebook={{ id: 'n', name: 'Notes' }} onDone={vi.fn()} onChangeNotebook={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'Gravity' } })
    fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'Mass and weight' } })
  }
  fireEvent.change(screen.getByLabelText('Tags (comma separated)'), { target: { value: 'Mistakes, Mistakes to revisit' } })
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data.tags).toEqual(['Mistakes', 'Mistakes to revisit'])
  fireEvent.click(screen.getByRole('button', { name: kind === 'attempt' ? 'Save practice' : 'Save learning note' }))
  await screen.findByText(kind === 'attempt' ? 'Practice saved' : 'Note saved')
  expect(save).toHaveBeenCalledWith(expect.objectContaining({ tags: ['错题', 'Mistakes to revisit'] }), owner.workspace)
})

it('failed practice retries use the original request UUID; a due exercise starts with no old answer', async () => {
  services.attempt.mockRejectedValue(new ManualStudyError(503, 'offline'))
  const owner = { ...identity(), entity: exercise.id }
  render(<PracticeEditor identity={owner} exercise={exercise} onDone={vi.fn()} />)
  expect(screen.getByLabelText('Question')).toHaveValue(exercise.question)
  expect(screen.getByLabelText('Your answer')).toHaveValue('')
  fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'Independent answer' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('offline'))
  const requestId = services.attempt.mock.calls[0][0].request_id
  expect(services.attempt.mock.calls[0][0]).toMatchObject({ exercise_id: exercise.id, expected_revision: 3, answer: 'Independent answer' })
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  await waitFor(() => expect(services.attempt).toHaveBeenCalledTimes(2))
  expect(services.attempt.mock.calls[1][0].request_id).toBe(requestId)
  expect(screen.getByLabelText('Your answer')).toHaveValue('Independent answer')
})

it('a late v1 success preserves edits to question, answer, reflection, topic and rating in v2', async () => {
  const pending = deferred<{ exercise: ManualExercise }>()
  services.attempt.mockReturnValue(pending.promise)
  const owner = identity()
  render(<PracticeEditor identity={owner} onDone={vi.fn()} />)
  fillPractice()
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'Changed question' } })
  fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'Changed answer' } })
  fireEvent.change(screen.getByLabelText('Topic (optional)'), { target: { value: 'Changed topic' } })
  fireEvent.change(screen.getByLabelText(/Reflection/), { target: { value: 'Changed reflection' } })
  fireEvent.click(screen.getByRole('radio', { name: 'Easy · 7 days' }))
  const draft = readStudyDraft(manualDraftKey(owner)).entry
  await act(async () => pending.resolve({ exercise }))
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data).toEqual({ ...draft?.data, exerciseId: exercise.id, expectedRevision: exercise.revision })
  expect(screen.getByLabelText('Your answer')).toHaveValue('Changed answer')
  expect(screen.getByRole('radio', { name: 'Easy · 7 days' })).toBeChecked()
  expect(screen.queryByText('Practice saved')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  await waitFor(() => expect(services.attempt).toHaveBeenCalledTimes(2))
  expect(services.attempt.mock.calls[1][0]).toMatchObject({ exercise_id: exercise.id, expected_revision: exercise.revision,
    question: 'Changed question', answer: 'Changed answer', reflection: 'Changed reflection', topic: 'Changed topic', rating: 'easy' })
})

it('a response after an account/workspace switch cannot clear or update the newly opened editor', async () => {
  const pending = deferred<{ exercise: ManualExercise }>()
  services.attempt.mockReturnValue(pending.promise)
  const oldOwner = identity()
  const old = render(<PracticeEditor identity={oldOwner} onDone={vi.fn()} />)
  fillPractice()
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  old.unmount()
  const nextOwner = { ...identity(), workspace: 'other-workspace' }
  render(<PracticeEditor identity={nextOwner} onDone={vi.fn()} />)
  fillPractice('Other account answer')
  const captured = readStudyDraft(manualDraftKey(nextOwner)).entry
  await act(async () => pending.resolve({ exercise }))
  expect(screen.getByLabelText('Your answer')).toHaveValue('Other account answer')
  expect(readStudyDraft(manualDraftKey(nextOwner)).entry).toEqual(captured)
})

it('manual notes preserve all fields and the original request UUID on failure, including 409', async () => {
  services.note.mockRejectedValue(new ManualStudyError(409, 'changed'))
  const owner = { ...identity('note'), notebook: 'native', record: 'existing' }
  render(<NoteEditor identity={owner} notebook={{ id: 'native', name: 'My notebook' }} record={{ id: 'existing', type: 'manual', title: 'Original', output: 'Original body', user_query: '', revision: 2 }} onDone={vi.fn()} onChangeNotebook={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'New title' } })
  fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'New body' } })
  fireEvent.change(screen.getByLabelText('Topic (optional)'), { target: { value: 'Philosophy' } })
  fireEvent.click(screen.getByRole('checkbox'))
  fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('A newer version exists'))
  expect(screen.getByLabelText('Note content (Markdown)')).toHaveValue('New body')
  expect(services.note.mock.calls[0][0]).toMatchObject({ notebookId: 'native', recordId: 'existing', expectedRevision: 2, title: 'New title', output: 'New body', topic: 'Philosophy', containsAiContent: true })
  const requestId = services.note.mock.calls[0][0].requestId
  fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  await waitFor(() => expect(services.note).toHaveBeenCalledTimes(2))
  expect(services.note.mock.calls[1][0].requestId).toBe(requestId)
})

it('late note success clears only its snapshot, never a newer note or another notebook target', async () => {
  const pending = deferred<{ id: string }>()
  services.note.mockReturnValue(pending.promise)
  const owner = { ...identity('note'), notebook: 'n1' }
  const editor = render(<NoteEditor identity={owner} notebook={{ id: 'n1', name: 'One' }} onDone={vi.fn()} onChangeNotebook={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'Title' } })
  fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'First body' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'Second body' } })
  editor.unmount()
  const other = { ...owner, notebook: 'n2' }
  render(<NoteEditor identity={other} notebook={{ id: 'n2', name: 'Two' }} onDone={vi.fn()} onChangeNotebook={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'Target two' } })
  const newTarget = readStudyDraft(manualDraftKey(other)).entry
  await act(async () => pending.resolve({ id: 'saved' }))
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data.output).toBe('Second body')
  expect(readStudyDraft(manualDraftKey(other)).entry).toEqual(newTarget)
  expect(screen.getByLabelText('Note title')).toHaveValue('Target two')
  expect(clearStudyDraft(manualDraftKey(owner), 'wrong-id')).toBe(false)
})

it.each([false, true])('late note success binds new text to the saved record/revision rather than creating a duplicate (existing=%s)', async existing => {
  const pending = deferred<{ id: string; revision: number }>()
  services.note.mockReturnValueOnce(pending.promise).mockResolvedValue({ id: 'saved-native-record', revision: 5 })
  const owner = { ...identity('note'), notebook: 'native', record: existing ? 'saved-native-record' : 'new' }
  const record = existing ? { id: 'saved-native-record', type: 'manual', title: 'Old title', output: 'Old body', user_query: '', revision: 3 } : undefined
  render(<NoteEditor identity={owner} notebook={{ id: 'native', name: 'My notes' }} record={record} onDone={vi.fn()} onChangeNotebook={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'First title' } })
  fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'First body' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'Second title' } })
  fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'Second body' } })
  fireEvent.change(screen.getByLabelText('Topic (optional)'), { target: { value: 'New topic' } })
  fireEvent.click(screen.getByRole('checkbox'))
  await act(async () => pending.resolve({ id: 'saved-native-record', revision: 4 }))
  expect(screen.getByLabelText('Note content (Markdown)')).toHaveValue('Second body')
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data).toMatchObject({ title: 'Second title', output: 'Second body', topic: 'New topic', containsAiContent: true, recordId: 'saved-native-record', expectedRevision: 4 })
  fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  await waitFor(() => expect(services.note).toHaveBeenCalledTimes(2))
  expect(services.note.mock.calls[1][0]).toMatchObject({ recordId: 'saved-native-record', expectedRevision: 4, output: 'Second body', title: 'Second title', containsAiContent: true })
  expect(services.note.mock.calls[1][0].requestId).not.toBe(services.note.mock.calls[0][0].requestId)
})

it('requires explicit confirmation before discarding a conflicted-server draft and returning to reload the latest record', async () => {
  services.note.mockRejectedValue(new ManualStudyError(409, 'changed'))
  const owner = { ...identity('note'), notebook: 'native' }
  const done = vi.fn()
  render(<NoteEditor identity={owner} notebook={{ id: 'native', name: 'My notes' }} onDone={done} onChangeNotebook={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'Keep until confirmed' } })
  fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'Private work' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button', { name: 'Discard this draft' }))
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data.output).toBe('Private work')
  expect(done).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Discard draft and return' }))
  await waitFor(() => expect(done).toHaveBeenCalledTimes(1))
  expect(readStudyDraft(manualDraftKey(owner)).entry).toBeUndefined()
})

it.each(['note', 'attempt'] as const)('a late response from an unmounted %s editor cannot bind a newly started draft after discard', async kind => {
  const pending = deferred<{ id: string; revision: number; exercise: ManualExercise }>()
  const owner = identity(kind)
  const Editor = () => kind === 'note'
    ? <NoteEditor identity={owner} notebook={{ id: 'same-book', name: 'Same book' }} onDone={vi.fn()} onChangeNotebook={vi.fn()} />
    : <PracticeEditor identity={owner} onDone={vi.fn()} />
  if (kind === 'note') services.note.mockReturnValue(pending.promise)
  else services.attempt.mockReturnValue(pending.promise)
  const old = render(<Editor />)
  if (kind === 'note') {
    fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'Old note' } })
    fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'Old content' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  } else { fillPractice(); fireEvent.click(screen.getByRole('button', { name: 'Save practice' })) }
  const oldDraft = readStudyDraft(manualDraftKey(owner)).entry!
  old.unmount()
  clearStudyDraft(manualDraftKey(owner), oldDraft.requestId)
  render(<Editor />)
  if (kind === 'note') {
    fireEvent.change(screen.getByLabelText('Note title'), { target: { value: 'Entirely new note' } })
    fireEvent.change(screen.getByLabelText('Note content (Markdown)'), { target: { value: 'Entirely new content' } })
  } else fillPractice('Entirely new answer')
  const fresh = readStudyDraft(manualDraftKey(owner)).entry!
  await act(async () => pending.resolve({ id: 'old-saved-record', revision: 1, exercise }))
  expect(readStudyDraft(manualDraftKey(owner)).entry).toEqual(fresh)
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data.recordId).toBeUndefined()
  expect(readStudyDraft(manualDraftKey(owner)).entry?.data.exerciseId).toBeUndefined()
})

it('disables saving in a second editor sharing the same pending draft, preventing duplicate creates', async () => {
  const pending = deferred<{ id: string; revision: number }>()
  services.note.mockReturnValue(pending.promise)
  const owner = identity('note')
  render(<><NoteEditor identity={owner} notebook={{ id: 'n', name: 'N' }} onDone={vi.fn()} onChangeNotebook={vi.fn()} /><NoteEditor identity={owner} notebook={{ id: 'n', name: 'N' }} onDone={vi.fn()} onChangeNotebook={vi.fn()} /></>)
  fireEvent.change(screen.getAllByLabelText('Note title')[0], { target: { value: 'Shared' } })
  fireEvent.change(screen.getAllByLabelText('Note content (Markdown)')[0], { target: { value: 'Shared content' } })
  fireEvent.click(screen.getAllByRole('button', { name: 'Save learning note' })[0])
  for (const button of screen.getAllByRole('button', { name: 'Saving…' })) expect(button).toBeDisabled()
  expect(services.note).toHaveBeenCalledTimes(1)
  await act(async () => pending.resolve({ id: 'single-saved-note', revision: 1 }))
})

it('keeps the practice action bar in normal flow on short or zoomed viewports', () => {
  render(<PracticeEditor identity={identity()} mistake onDone={vi.fn()} />)
  const bar = screen.getByRole('button', { name: 'Save practice' }).closest('.manual-practice-actions')
  expect(bar).not.toBeNull()
  expect(bar?.className).not.toMatch(/\bsticky\b/)
  expect(bar?.className).not.toMatch(/\bbottom-0\b/)
})
