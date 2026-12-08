// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import React from 'react'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { useLearningCreation } from '@/components/learning/LibraryWorkspace'
import { ActivityLibrary } from '@/components/learning/ActivityLibrary'
import { ReadingLibraryPage } from '@/components/reading/library/ReadingLibrary'
import { MaterialLibraryPage } from '@/components/reading/library/MaterialLibrary'

const mocks = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), query: '', library: vi.fn() }))
const translation = vi.hoisted(() => ({ t: (key: string) => key, i18n: { language: 'en' } }))
vi.mock('next/navigation', () => {
  const router = { push: mocks.push, replace: mocks.replace }
  return {
    useRouter: () => router,
    usePathname: () => '/learning/books',
    useSearchParams: () => new URLSearchParams(mocks.query),
  }
})
vi.mock('react-i18next', () => ({ useTranslation: () => translation }))
vi.mock('@/hooks/useChatWorkspaces', () => ({ useChatWorkspaces: () => ({
  workspaces: [{ workspace_id: 'other', display_name: 'Other', status: 'ready' }], error: '',
}) }))
vi.mock('@/lib/learning-library', async importOriginal => ({
  ...await importOriginal<typeof import('@/lib/learning-library')>(), learningLibrary: mocks.library,
}))
function Creation({ open }: { open: () => void }) {
  const creation = useLearningCreation(open)
  return <>{creation.dialog}<button onClick={creation.begin}>New</button></>
}
beforeEach(() => {
  vi.clearAllMocks()
  mocks.query = ''
  window.history.replaceState({}, '', '/learning/books')
  mocks.library.mockResolvedValue({ items: [], unavailable_workspaces: [] })
})
it('chooses a new destination without treating the library filter as storage scope', () => {
  const open = vi.fn()
  render(<Creation open={open} />)
  fireEvent.click(screen.getByRole('button', { name: 'New' }))
  fireEvent.change(screen.getByLabelText('Save to workspace'), { target: { value: 'other' } })
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(mocks.push).toHaveBeenCalledWith('/learning/books?create=1&dt_workspace=other')
  expect(open).not.toHaveBeenCalled()
})
it('keeps the opening control as the restoration target when continuing in the same workspace', () => {
  const open = vi.fn()
  render(<Creation open={open} />)
  const opener = screen.getByRole('button', { name: 'New' })
  opener.focus()
  fireEvent.click(opener)
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(open).toHaveBeenCalledOnce()
  expect(document.activeElement).toBe(opener)
})
it('opens creation after client navigation even before window.location reflects the new query', async () => {
  const open = vi.fn()
  const view = render(<Creation open={open} />)
  mocks.query = 'create=1&dt_workspace=other'
  view.rerender(<Creation open={open} />)
  await waitFor(() => expect(open).toHaveBeenCalledOnce())
  expect(mocks.replace).toHaveBeenCalledWith('/learning/books?dt_workspace=other', { scroll: false })
})
it('keeps equal practice IDs in separate workspaces and filters without changing write scope', async () => {
  const libraryResult = { items: [
    { id: 1, question: 'Original question', content_workspace_id: '', content_workspace_name: 'Default workspace' },
    { id: 1, question: 'Other question', content_workspace_id: 'other', content_workspace_name: 'Other' },
  ], unavailable_workspaces: [] }
  let libraryPromise!: Promise<typeof libraryResult>
  let resolveLibrary!: (result: typeof libraryResult) => void
  mocks.library.mockImplementation(() => {
    libraryPromise = new Promise(resolve => { resolveLibrary = resolve })
    return libraryPromise
  })
  render(<ActivityLibrary kind="practice" onCreate={vi.fn()} />)
  await act(async () => {
    resolveLibrary(libraryResult)
    await libraryPromise.then(() => Promise.resolve())
  })
  expect(await screen.findByRole('link', { name: /Original question/ })).toHaveAttribute('href', '/learning/practice?store=1&question=1&dt_workspace=')
  expect(screen.getByRole('link', { name: /Other question/ })).toHaveAttribute('href', '/learning/practice?store=1&question=1&dt_workspace=other')
  fireEvent.change(screen.getByLabelText('Filter by workspace'), { target: { value: 'other' } })
  expect(screen.queryByRole('link', { name: /Original question/ })).toBeNull()
  expect(screen.getByRole('link', { name: /Other question/ })).toBeInTheDocument()
  expect(mocks.push).not.toHaveBeenCalled()
  expect(window.location.search).toBe('')
})

it('finds collections by their material and filters without fetching again', async () => {
  mocks.library.mockImplementation(async (kind: string) => ({
    items: kind === 'reading' ? [
      {
        workspace_id: 'math', title: 'Math collection', description: '', updated_at: 1000,
        tabs: [{ material: { title: 'Linear algebra', filename: 'basis.pdf', source_url: '', status: 'ready' } }],
      },
      { workspace_id: 'history', title: 'History collection', description: '', updated_at: 900, tabs: [] },
    ] : [],
    unavailable_workspaces: [],
  }))
  render(<ReadingLibraryPage />)
  expect(await screen.findByRole('link', { name: /Math collection/ })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: /History collection/ })).toBeInTheDocument()

  fireEvent.change(screen.getByRole('textbox', { name: 'Search collections and materials' }), {
    target: { value: ' basis.PDF ' },
  })
  expect(screen.getByRole('link', { name: /Math collection/ })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: /History collection/ })).toBeNull()
  expect(mocks.library.mock.calls.map(([kind]) => kind).sort()).toEqual(['materials', 'reading'])

  fireEvent.click(screen.getByRole('button', { name: 'Clear' }))
  expect(screen.getByRole('link', { name: /History collection/ })).toBeInTheDocument()
})

it('finds a material by link and only offers applicable filters', async () => {
  mocks.library.mockImplementation(async (kind: string) => ({
    items: kind === 'materials' ? [
      {
        material_id: 'website', title: 'Library fixture source', filename: 'page.html',
        source_url: 'https://example.test/chapter-one', source_kind: 'web', status: 'ready',
        render_mode: 'text', duration_seconds: 0, created_at: 1000,
        collections: [{ workspace_id: 'first', title: 'First collection' }],
      },
      {
        material_id: 'failed', title: 'Failed fixture source', filename: 'page.pdf',
        source_kind: 'file', status: 'failed', render_mode: 'pdf', duration_seconds: 0,
        created_at: 900, collections: [],
      },
    ] : [],
    unavailable_workspaces: [],
  }))
  render(<MaterialLibraryPage />)
  expect(await screen.findByText('Library fixture source')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /^Preparing/ })).toBeNull()
  const failed = screen.getByRole('button', { name: /^Failed\s*1$/ })
  fireEvent.click(failed)
  expect(failed).toHaveAttribute('aria-pressed', 'true')
  expect(screen.queryByText('Library fixture source')).toBeNull()

  fireEvent.click(screen.getByRole('button', { name: /^All$/ }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Search by title, file name or link' }), {
    target: { value: 'example.test/chapter-one' },
  })
  expect(screen.getByText('Library fixture source')).toBeInTheDocument()
  expect(screen.queryByText('Failed fixture source')).toBeNull()
})
