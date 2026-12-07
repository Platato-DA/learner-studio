import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { TodayStudy } from '@/components/manual-study/TodayStudy'
import { ManualStudyError } from '@/lib/manual-study-api'
import { ManualNotes } from '@/components/manual-study/ManualNotes'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

const state = vi.hoisted(() => ({ auth: vi.fn(), summary: vi.fn(), history: vi.fn(), exercise: vi.fn(), notebooks: vi.fn(), notebook: vi.fn(), create: vi.fn(), push: vi.fn(), replace: vi.fn(), query: new URLSearchParams() }))
const t = (key: string, values?: Record<string, unknown>) => values ? key.replace(/\{\{(\w+)\}\}/g, (_, k) => String(values[k] || '')) : key
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t, i18n: { language: 'en' } }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: state.push, replace: state.replace }), useSearchParams: () => state.query }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/lib/auth', () => ({ fetchAuthStatus: state.auth }))
vi.mock('@/lib/manual-study-api', async importOriginal => ({ ...await importOriginal<typeof import('@/lib/manual-study-api')>(), getManualSummary: state.summary, listManualAttempts: state.history, getManualExercise: state.exercise }))
vi.mock('@/lib/notebook-api', () => ({ listNotebooks: state.notebooks, getNotebook: state.notebook, createNotebook: state.create }))

beforeEach(() => {
  state.query = new URLSearchParams({ view: 'overview' })
  window.history.replaceState(null, '', '/learning/today?view=overview')
  updateRecoveryPrincipal(null)
  state.auth.mockImplementation(async () => {
    const status = { enabled: false, authenticated: false }
    updateRecoveryPrincipal(status)
    return status
  })
  state.summary.mockResolvedValue({ stats: { attempt_count: 0, exercise_count: 0, due_count: 0, notes_count: 0, today_count: 0 }, due: [], recent_attempts: [], recent_notes: [] })
})

it('sends a bare client-side visit to today home with its workspace intact', async () => {
  state.query = new URLSearchParams({ dt_workspace: 'workspace-a' })
  window.history.replaceState(null, '', '/learning/today?dt_workspace=workspace-a')
  render(<TodayStudy />)
  await waitFor(() => expect(state.replace).toHaveBeenCalledWith('/studio?dt_workspace=workspace-a'))
  expect(screen.queryByRole('heading')).toBeNull()
})

it('shows real zero counts and empty states with no invented subject, mastery or learning history', async () => {
  state.query.set('dt_workspace', 'workspace-a')
  render(<TodayStudy />)
  await screen.findByText('No practice attempts yet. Begin with a question from any subject.')
  expect(screen.getByText('Nothing is due. Start a practice to build your review schedule.')).toBeVisible()
  expect(screen.getByText('No learning notes yet. Write down an idea, a reading, or a question.')).toBeVisible()
  expect(screen.getAllByText('0')).toHaveLength(4)
  expect(state.summary).toHaveBeenCalledWith(Intl.DateTimeFormat().resolvedOptions().timeZone, 'workspace-a')
  fireEvent.click(screen.getByRole('button', { name: 'Start practice' }))
  expect(location.pathname + location.search).toBe('/learning/today?view=practice&dt_workspace=workspace-a')
  expect(state.push).not.toHaveBeenCalled()
  expect(state.history).not.toHaveBeenCalled()
})

it('does not open draft or records under a made-up local-admin identity when authentication is unavailable', async () => {
  state.auth.mockResolvedValue(null)
  render(<TodayStudy />)
  await screen.findByText('Your account could not be verified. Drafts and learning records stay closed until it is available.')
  expect(state.summary).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: 'Save practice' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
})

it('unmounts private scoped data when the verified account becomes unavailable', async () => {
  render(<TodayStudy />)
  await screen.findByText('Today’s records')
  act(() => updateRecoveryPrincipal(null))
  expect(screen.queryByText('Today’s records')).toBeNull()
  expect(screen.queryByText('No learning notes yet. Write down an idea, a reading, or a question.')).toBeNull()
})

it('keeps manual entry points available when the summary fails, without replacing errors with invented empty data', async () => {
  state.summary.mockRejectedValue(new ManualStudyError(409, 'A saved notebook is unreadable'))
  render(<TodayStudy />)
  await screen.findByRole('alert')
  expect(screen.getByRole('alert')).not.toHaveTextContent('A newer version exists')
  expect(screen.queryByText('No practice attempts yet. Begin with a question from any subject.')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Write a note' }))
  expect(location.pathname + location.search).toBe('/learning/today?view=note&dt_workspace=')
  expect(screen.getByRole('button', { name: 'Start practice' })).toBeEnabled()
})

it('marks unknown note counts incomplete and does not invent answer bodies from lightweight summary rows', async () => {
  state.summary.mockResolvedValue({ stats: { attempt_count: 1, exercise_count: 1, due_count: 25, notes_count: null, today_count: null }, stats_known: { notes_count: 3 }, counts_complete: { notes_count: false, today_count: false }, errors: ['unreadable notebook'], due: [], recent_notes: [], recent_attempts: [{ id: 'a', exercise_id: 'e', question: 'Lightweight question', topic: '' }] })
  render(<TodayStudy />)
  await screen.findByText('Lightweight question')
  expect(screen.getAllByText('Incomplete')).toHaveLength(2)
  expect(screen.getByRole('alert')).toHaveTextContent('Some notebooks could not be read')
  expect(screen.queryByText('Your answer')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'View all due exercises' }))
  expect(location.pathname + location.search).toBe('/learning/today?status=due&view=library&dt_workspace=')
})

it('marks the current subview without repeating the overview introduction', async () => {
  state.query.set('view', 'note')
  state.notebooks.mockResolvedValue([])
  render(<TodayStudy />)
  await screen.findByRole('heading', { name: 'Choose a notebook' })
  const nav = screen.getByRole('navigation', { name: 'Today’s learning' })
  expect(within(nav).getByRole('button', { name: 'Write a note' })).toHaveAttribute('aria-current', 'page')
  expect(within(nav).getByRole('button', { name: 'Overview' })).not.toHaveAttribute('aria-current')
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  expect(screen.queryByText('Practice, reflect, and keep your learning notes — in any subject.')).toBeNull()
})

it('selects or explicitly creates a native notebook without auto-creation or a parallel notes store', async () => {
  state.notebooks.mockResolvedValue([{ id: 'native-one', name: 'My general notes' }])
  state.create.mockResolvedValue({ id: 'native-two', name: 'New general notes' })
  const select = vi.fn()
  render(<ManualNotes identity={{ account: 'verified-user', workspace: 'scope-one', kind: 'note' }} onSelectNotebook={select} onDone={vi.fn()} />)
  await screen.findByRole('button', { name: 'My general notes' })
  expect(state.create).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'My general notes' }))
  expect(select).toHaveBeenCalledWith('native-one')
  fireEvent.click(screen.getByRole('button', { name: 'Create a notebook' }))
  fireEvent.change(screen.getByLabelText('Notebook name'), { target: { value: 'New general notes' } })
  fireEvent.click(screen.getByRole('button', { name: 'Create and select notebook' }))
  await waitFor(() => expect(select).toHaveBeenCalledWith('native-two'))
  expect(state.create).toHaveBeenCalledWith({ name: 'New general notes' }, 'scope-one')
})
