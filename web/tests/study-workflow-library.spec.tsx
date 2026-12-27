import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { StudyLibrary } from '@/components/manual-study/StudyLibrary'
import { ManualReviewEntry } from '@/components/manual-study/ManualReviewEntry'
import { capabilityForPath } from '@/lib/capability-routes'

const api = vi.hoisted(() => ({ list: vi.fn(), search: vi.fn(), update: vi.fn(), query: new URLSearchParams() }))
const t = (key: string, values?: Record<string, unknown>) => values ? key.replace(/\{\{(\w+)\}\}/g, (_, name) => String(values[name])) : key
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t, i18n: { language: 'en' } }) }))
vi.mock('next/navigation', () => ({ useSearchParams: () => api.query, useRouter: () => ({ push: vi.fn() }) }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/lib/auth', () => ({ fetchAuthStatus: vi.fn(async () => ({})) }))
vi.mock('@/features/learner-studio/shared', async original => ({ ...await original<typeof import('@/features/learner-studio/shared')>(), useRecoveryPrincipal: () => 'user:student' }))
vi.mock('@/components/common/MarkdownRenderer', () => ({ default: ({ content }: { content: string }) => <div>{content}</div> }))
vi.mock('@/components/learning/practice/PracticePage', () => ({ PracticePage: () => <div>Native page</div> }))
vi.mock('@/components/access/RequireCapability', () => ({ RequireCapability: ({ capability }: { capability: string }) => <div>Native gate: {capability}</div> }))
vi.mock('@/lib/manual-study-api', async original => ({ ...await original<typeof import('@/lib/manual-study-api')>(), listManualExercises: api.list, searchManualStudy: api.search, updateManualExercise: api.update }))
const identity = { account: 'user:test', workspace: 'workspace-a', kind: 'attempt' as const }
const exercise = (index: number, status = 'active') => ({ id: `ex-${index}`, question: `Question ${index}`, topic: '自由主题', revision: 3, due_at: 1, updated_at: 1, last_attempt_id: 'a', attempt_count: 1, tags: ['任意标签'], status })

it.each(['错题', 'Mistakes'])('accepts %s links and keeps the storage tag when reapplying an English filter', async initialTag => {
  api.list.mockResolvedValue({ total: 1, items: [{ ...exercise(1), topic: 'Physics', tags: ['错题', 'Algebra'] }] })
  render(<StudyLibrary identity={identity} initialTag={initialTag} navigate={vi.fn()} />)
  await screen.findByText(/Physics · Mistakes, Algebra/)
  expect(api.list).toHaveBeenCalledWith({ status: 'all', tags: ['错题'], offset: 0 }, identity.workspace)
  fireEvent.click(screen.getByText('Filter'))
  const tags = screen.getByLabelText('Tags (comma separated)')
  expect(tags).toHaveValue('Mistakes')
  fireEvent.change(tags, { target: { value: 'Mistakes, Algebra' } })
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }))
  await waitFor(() => expect(api.list).toHaveBeenLastCalledWith(expect.objectContaining({ tags: ['错题', 'Algebra'] }), identity.workspace))
})

it('localizes the built-in tag in search results without rewriting custom tags', async () => {
  api.search.mockResolvedValue({ total: 1, complete: true, items: [
    { kind: 'exercise', id: 'ex-1', title: 'Practice', topic: 'Physics', tags: ['错题', 'My mistakes', '错题笔记'], excerpt: 'Gravity' },
  ] })
  render(<StudyLibrary identity={identity} navigate={vi.fn()} search />)
  await screen.findByText('Practice')
  expect(screen.getByText(/Physics ·/)).toHaveTextContent('Physics · Mistakes, My mistakes, 错题笔记')
  const tags = screen.getByLabelText('Tags (comma separated)')
  await userEvent.type(tags, '错题笔记')
  expect(tags).toHaveValue('错题笔记')
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }))
  await waitFor(() => expect(api.search).toHaveBeenLastCalledWith(expect.objectContaining({ tags: ['错题笔记'] }), identity.workspace))
})

it('makes all 25 due exercises reachable without duplicate or missing pages', async () => {
  api.list.mockImplementation(async (filter: { offset?: number }) => ({ total: 25, items: Array.from({ length: filter.offset ? 5 : 20 }, (_, n) => exercise((filter.offset || 0) + n + 1)) }))
  render(<StudyLibrary identity={identity} initialStatus="due" navigate={vi.fn()} />)
  await screen.findByText('Question 20')
  expect(screen.getByText('25 records')).toBeVisible()
  expect(screen.queryByText('Question 21')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  await screen.findByText('Question 25')
  expect(screen.queryByText('Question 1')).toBeNull()
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  expect(api.list.mock.calls[1]).toEqual([{ status: 'due', offset: 20 }, 'workspace-a'])
  fireEvent.click(screen.getByRole('button', { name: 'Previous' }))
  await screen.findByText('Question 1')
  expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
})

it('submits keyword/topic/tag/status filters and uses revision guards for recoverable status updates', async () => {
  api.list.mockResolvedValue({ items: [exercise(1)], total: 1 })
  api.update.mockResolvedValue({ exercise: exercise(1, 'paused') })
  render(<StudyLibrary identity={identity} navigate={vi.fn()} />)
  await screen.findByText('Question 1')
  fireEvent.click(screen.getByText('Filter'))
  fireEvent.change(screen.getByLabelText('Keywords'), { target: { value: '关系' } })
  fireEvent.change(screen.getByLabelText('Topic filter'), { target: { value: '音乐' } })
  fireEvent.change(screen.getByLabelText('Tags (comma separated)'), { target: { value: '阅读, 例题' } })
  fireEvent.change(screen.getByLabelText('Review status'), { target: { value: 'all' } })
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }))
  await waitFor(() => expect(api.list).toHaveBeenLastCalledWith({ q: '关系', topic: '音乐', tags: ['阅读', '例题'], status: 'all', kind: 'all', offset: 0 }, 'workspace-a'))
  await screen.findByRole('button', { name: 'Pause reviews' })
  fireEvent.click(screen.getByRole('button', { name: 'Pause reviews' }))
  await waitFor(() => expect(api.update).toHaveBeenCalledWith('ex-1', { expected_revision: 3, status: 'paused' }, 'workspace-a'))
})

it('returns to a valid first page when archiving removes the last row of a later page', async () => {
  let archived = false
  api.list.mockImplementation(async (filter: { offset?: number }) => ({ total: archived ? 20 : 21, items: filter.offset ? (archived ? [] : [exercise(21)]) : Array.from({ length: 20 }, (_, index) => exercise(index + 1)) }))
  api.update.mockImplementation(async () => { archived = true; return { exercise: exercise(21, 'archived') } })
  render(<StudyLibrary identity={identity} navigate={vi.fn()} />)
  await screen.findByText('Question 20')
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  await screen.findByText('Question 21')
  fireEvent.click(screen.getByRole('button', { name: 'Archive exercise' }))
  await screen.findByText('Question 1')
  expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
  expect(screen.getByText('20 records')).toBeVisible()
  expect(screen.queryByText('21–20 / 20')).toBeNull()
})

it('opens a search hit in another native notebook and marks partial counts honestly', async () => {
  api.search.mockResolvedValue({ total: 1, complete: false, errors: ['corrupt notebook'], items: [{ kind: 'note', record_type: 'manual', id: 'record-2', notebook_id: 'other-notebook', notebook_name: '跨本笔记', title: 'Found note', topic: '艺术', tags: ['自建'], excerpt: 'Keyword here' }] })
  const navigate = vi.fn()
  render(<StudyLibrary identity={identity} navigate={navigate} search />)
  await screen.findByText('Found note')
  expect(screen.getByRole('alert')).toHaveTextContent('Some notebooks could not be read')
  fireEvent.click(screen.getByRole('button', { name: 'Open' }))
  expect(navigate).toHaveBeenCalledWith('note', { notebook: 'other-notebook', record: 'record-2' })
})

it('drops a late result from the prior workspace', async () => {
  let old!: (value: unknown) => void
  api.list.mockReturnValueOnce(new Promise(resolve => { old = resolve })).mockResolvedValue({ total: 1, items: [exercise(2)] })
  const mounted = render(<StudyLibrary identity={identity} navigate={vi.fn()} />)
  mounted.rerender(<StudyLibrary identity={{ ...identity, workspace: 'workspace-b' }} navigate={vi.fn()} />)
  await screen.findByText('Question 2')
  await act(async () => old({ total: 1, items: [exercise(1)] }))
  expect(screen.queryByText('Question 1')).toBeNull()
})

it('opens nonmanual notebook results in the native record view with their workspace and exact record anchor', async () => {
  api.search.mockResolvedValue({ total: 1, complete: true, errors: [], items: [{ kind: 'note', record_type: 'chat', id: 'chat-record', notebook_id: 'native-n', title: 'Saved chat', topic: '', tags: [], excerpt: 'Saved body' }] })
  render(<StudyLibrary identity={identity} navigate={vi.fn()} search />)
  const link = await screen.findByRole('link', { name: 'Open' })
  expect(link).toHaveAttribute('href', '/notebooks/native-n?dt_workspace=workspace-a#record-chat-record')
})

it('opens manual review without a model and keeps the native practice branch gated', async () => {
  api.list.mockResolvedValue({ items: [exercise(1)], total: 1 })
  api.query = new URLSearchParams('dt_workspace=w')
  const mounted = render(<ManualReviewEntry />)
  expect(screen.getByRole('link', { name: 'All due manual exercises' })).toHaveAttribute('href', '/learning/today?view=library&status=due&dt_workspace=w')
  expect(await screen.findByText('Question 1')).toBeVisible()
  expect(capabilityForPath('/learning/practice')).toBeNull()
  expect(capabilityForPath('/learning/practice/unknown')).toBe('llm')
  expect(capabilityForPath('/learning/mastery')).toBe('llm')
  api.query = new URLSearchParams('source=native')
  mounted.rerender(<ManualReviewEntry />)
  expect(screen.getByText('Native gate: llm')).toBeVisible()
})
