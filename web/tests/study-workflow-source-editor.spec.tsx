import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { StudySources, StudyRelationsPanel } from '@/components/manual-study/StudyLinks'
import { StudyMarkdownEditor } from '@/components/manual-study/StudyMarkdownEditor'
import { AttemptNoteAction } from '@/components/manual-study/AttemptNoteAction'
import { manualDraftKey, readStudyDraft } from '@/lib/manual-study-drafts'
import realRelations from './fixtures/study-relations-sources.json'

const api = vi.hoisted(() => ({ libraries: vi.fn(), files: vi.fn(), resolve: vi.fn(), check: vi.fn(), notebooks: vi.fn(), relations: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('next/link', () => ({ default: ({ href, children }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a href={href}>{children}</a> }))
vi.mock('@/components/common/MarkdownRenderer', () => ({ default: ({ content }: { content: string }) => <article data-testid="markdown-preview">{content}</article> }))
vi.mock('@/lib/manual-study-api', async original => ({ ...await original<typeof import('@/lib/manual-study-api')>(), getStudySourceLibraries: api.libraries, getStudySourceFiles: api.files, resolveStudySource: api.resolve, checkStudySources: api.check, getStudyRelations: api.relations }))
vi.mock('@/lib/notebook-api', () => ({ listNotebooks: api.notebooks }))
afterEach(() => vi.unstubAllGlobals())
const source = { kind: 'local_original' as const, kb_ref: 'account:kb:test', document_key: 'readme.txt', source_digest: 'a'.repeat(64), origin_account: 'c'.repeat(64) }

it('chooses only account/current-workspace files and persists a server-resolved version without fake text pages', async () => {
  api.libraries.mockResolvedValue({ items: [{ id: 'account-kb', name: 'Account' }, { id: 'here', name: 'Here', content_workspace_id: 'current' }, { id: 'foreign', name: 'Foreign', content_workspace_id: 'elsewhere' }] })
  api.files.mockResolvedValue({ files: [{ name: 'readme.txt' }, { name: 'book.pdf' }] })
  api.resolve.mockResolvedValue({ source_ref: source, title: 'readme.txt' })
  const change = vi.fn()
  render(<StudySources sources={[]} onChange={change} workspace="current" />)
  fireEvent.click(screen.getByRole('button', { name: 'Link an original file' }))
  await screen.findByRole('option', { name: 'Here' })
  expect(screen.queryByRole('option', { name: 'Foreign' })).toBeNull()
  fireEvent.change(screen.getByLabelText('Source library'), { target: { value: 'account-kb' } })
  await screen.findByRole('option', { name: 'readme.txt' })
  fireEvent.change(screen.getByLabelText('Original file'), { target: { value: 'readme.txt' } })
  expect(screen.queryByLabelText('Physical PDF page (optional)')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Confirm source link' }))
  await waitFor(() => expect(change).toHaveBeenCalledWith([source]))
  expect(api.resolve).toHaveBeenCalledWith('account-kb', 'readme.txt', undefined, 'current')
})

it('keeps a stale original link and rejects a replacement URL with another digest', async () => {
  api.check.mockResolvedValue({ items: [{ source_ref: source, available: true, url: `/api/knowledge-bases/k/files/readme.txt?source_digest=${'b'.repeat(64)}` }] })
  render(<StudySources sources={[source]} workspace="current" />)
  fireEvent.click(screen.getByRole('button', { name: 'Check saved original' }))
  await screen.findByRole('alert')
  expect(screen.getByText('readme.txt')).toBeVisible()
  expect(screen.queryByRole('link', { name: 'Open verified original' })).toBeNull()
  api.check.mockResolvedValue({ items: [{ source_ref: source, available: true, url: `/api/knowledge-bases/k/files/readme.txt?source_digest=${source.source_digest}` }] })
  fireEvent.click(screen.getByRole('button', { name: 'Check saved original' }))
  await screen.findByRole('link', { name: 'Open verified original' })
  expect(screen.getByRole('link', { name: 'Open verified original' }).getAttribute('href')).toContain(`source_digest=${source.source_digest}`)
})

it('keeps old references without an account marker visible but never substitutes the current account', async () => {
  const { origin_account: _origin, ...legacy } = source
  expect(_origin).toHaveLength(64)
  api.check.mockResolvedValue({ items: [{ source_ref: { ...source, origin_account: 'd'.repeat(64) }, available: true, url: `/api/knowledge-bases/k/files/readme.txt?source_digest=${source.source_digest}` }] })
  render(<StudySources sources={[legacy]} workspace="current" />)
  expect(screen.getByText('This older source link must be selected again before it can be opened.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Check saved original' }))
  await screen.findByRole('alert')
  expect(api.check).toHaveBeenCalledWith([legacy], 'current')
  expect(screen.queryByRole('link', { name: 'Open verified original' })).toBeNull()
})

it('never appends an old source resolution into an unmounted editor', async () => {
  let resolve!: (value: unknown) => void
  api.libraries.mockResolvedValue({ items: [{ id: 'k', name: 'Library' }] })
  api.files.mockResolvedValue({ files: [{ name: 'readme.txt' }] })
  api.resolve.mockReturnValue(new Promise(yes => { resolve = yes }))
  const change = vi.fn()
  const mounted = render(<StudySources sources={[]} onChange={change} workspace="current" />)
  fireEvent.click(screen.getByRole('button', { name: 'Link an original file' }))
  await screen.findByRole('option', { name: 'Library' })
  fireEvent.change(screen.getByLabelText('Source library'), { target: { value: 'k' } })
  await screen.findByRole('option', { name: 'readme.txt' })
  fireEvent.change(screen.getByLabelText('Original file'), { target: { value: 'readme.txt' } })
  fireEvent.click(screen.getByRole('button', { name: 'Confirm source link' }))
  mounted.unmount()
  await act(async () => resolve({ source_ref: source }))
  expect(change).not.toHaveBeenCalled()
})

it.each([
  ['book.pdf', 'Physical PDF page (optional)'],
  ['lecture.pptx', 'Slide'],
])('sends a chosen location in %s as a zero-based server location', async (document, label) => {
  api.libraries.mockResolvedValue({ items: [{ id: 'k', name: 'Course library' }] })
  api.files.mockResolvedValue({ files: [{ name: document }, { name: 'lecture.docx' }] })
  api.resolve.mockResolvedValue({ source_ref: { ...source, document_key: document, page_index: 2 } })
  const change = vi.fn()
  render(<StudySources sources={[]} onChange={change} workspace="current" />)
  fireEvent.click(screen.getByRole('button', { name: 'Link an original file' }))
  await screen.findByRole('option', { name: 'Course library' })
  fireEvent.change(screen.getByLabelText('Source library'), { target: { value: 'k' } })
  await screen.findByRole('option', { name: document })
  expect(screen.getByRole('option', { name: 'lecture.docx' })).toBeVisible()
  fireEvent.change(screen.getByLabelText('Original file'), { target: { value: document } })
  fireEvent.change(screen.getByLabelText(label), { target: { value: '3' } })
  fireEvent.click(screen.getByRole('button', { name: 'Confirm source link' }))
  await waitFor(() => expect(api.resolve).toHaveBeenCalledWith('k', document, 2, 'current'))
  await waitFor(() => expect(change).toHaveBeenCalledWith([{ ...source, document_key: document, page_index: 2 }]))
})

it('inserts formatting at the selection and previews the exact same formula, code, table and Chinese text', () => {
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => { callback(); return 1 })
  const text = '中文长文 $x^2$\n```js\nconst x = 1\n```\n| A | B |\n| - | - |\n| 一 | 二 |'
  const change = vi.fn()
  const mounted = render(<StudyMarkdownEditor label="Body" value={text} onChange={change} />)
  const input = screen.getByLabelText('Body') as HTMLTextAreaElement
  input.setSelectionRange(0, 2)
  fireEvent.click(screen.getByRole('button', { name: 'Heading' }))
  expect(change).toHaveBeenCalledWith('## ' + text)
  mounted.rerender(<StudyMarkdownEditor label="Body" value={'## ' + text} onChange={change} />)
  fireEvent.click(screen.getByRole('button', { name: 'Preview' }))
  expect(screen.getByTestId('markdown-preview').textContent).toBe('## ' + text)
  fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
  expect(screen.getByLabelText('Body')).toHaveValue('## ' + text)
})

it('requires preview confirmation before creating a linked note draft from a human attempt', async () => {
  api.notebooks.mockResolvedValue([{ id: 'n', name: 'My notes' }])
  const identity = { account: 'user:conversion', workspace: 'current', kind: 'attempt' as const }
  const navigate = vi.fn()
  const attempt = { id: 'attempt-1', exercise_id: 'exercise-1', revision: 1, topic: '自建主题', question: 'Question?', answer: 'My own answer', reflection: 'My own reflection', rating: 'good' as const, created_at: 1, due_at: 2, source: 'self_assessment' as const }
  render(<AttemptNoteAction attempt={attempt} identity={identity} navigate={navigate} />)
  fireEvent.click(screen.getByRole('button', { name: 'Make a note from my answer' }))
  await screen.findByRole('option', { name: 'My notes' })
  fireEvent.change(screen.getByLabelText('Choose a notebook'), { target: { value: 'n' } })
  expect(screen.getByRole('button', { name: 'Confirm and open note draft' })).toBeDisabled()
  expect(screen.getByTestId('markdown-preview')).toHaveTextContent('My own answer')
  fireEvent.click(screen.getByRole('checkbox'))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm and open note draft' }))
  const draft = readStudyDraft(manualDraftKey({ ...identity, kind: 'note', notebook: 'n', entity: 'attempt:attempt-1' })).entry
  expect(draft?.data).toMatchObject({ relatedExercises: ['exercise-1'], relatedAttempts: ['attempt-1'], containsAiContent: false })
  expect(draft?.data.output).toContain('My own reflection')
  expect(navigate).toHaveBeenCalledWith('note', { notebook: 'n', from_attempt: 'attempt-1' })
})

it('links a related answer to its exact immutable attempt instead of only the first history page', async () => {
  api.relations.mockResolvedValue({ notes: [], exercises: [], attempts: [{ id: 'old-attempt-25', exercise_id: 'same-exercise', question: 'An older answer' }], sources: [], complete: true, errors: [] })
  render(<StudyRelationsPanel kind="note" id="n" notebookId="book" workspace="current" />)
  const link = await screen.findByRole('link', { name: 'Answer history: An older answer' })
  expect(link).toHaveAttribute('href', '/learning/today?view=attempt&attempt=old-attempt-25&dt_workspace=current')
})

it('renders the actual ASGI relations source-check wrappers and keeps stale references without opening replacement content', async () => {
  api.relations.mockResolvedValue(realRelations)
  render(<StudyRelationsPanel kind="exercise" id="synthetic" workspace="current" />)
  await screen.findByText('current.md')
  expect(screen.getByText('changed.txt')).toBeVisible()
  expect(screen.getByText('Original changed or unavailable. The saved reference has been kept.')).toHaveAttribute('role', 'alert')
  expect(screen.getAllByRole('button', { name: 'Check saved original' })).toHaveLength(2)
  expect(screen.queryByRole('link', { name: 'Open verified original' })).toBeNull()
})
