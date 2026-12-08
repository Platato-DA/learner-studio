import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NotebookConsole from '@/components/notebook/NotebookConsole'

const state = vi.hoisted(() => ({ selected: true, records: [{ id: 'chat-id', title: 'Saved chat' }, { id: 'record/二', title: 'Unicode note' }] }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('@/components/notebook/NotebookRecordRow', () => ({ default: ({ record, expanded }: { record: { id: string; title: string }; expanded: boolean }) => <div id={`record-${record.id}`} data-expanded={expanded}>{record.title}</div> }))
vi.mock('@/components/notebook/useNotebookLibrary', () => ({ useNotebookLibrary: () => ({ notebooks: [{ id: 'n', name: 'N' }], selectedId: state.selected ? 'n' : null, selected: state.selected ? { id: 'n', name: 'N', records: state.records } : null, loading: false, detailLoading: false, error: null, detailError: null, select: vi.fn() }) }))
beforeEach(() => { state.selected = true })
afterEach(() => window.history.replaceState(null, '', '/'))

it('opens only an existing decoded native record anchor and preserves the workspace URL', async () => {
  window.history.replaceState(null, '', '/notebooks/n?dt_workspace=workspace-a#record-record%2F%E4%BA%8C')
  render(<NotebookConsole initialNotebookId="n" />)
  await waitFor(() => expect(screen.getByText('Unicode note')).toHaveAttribute('data-expanded', 'true'))
  expect(screen.getByText('Saved chat')).toHaveAttribute('data-expanded', 'false')
  expect(window.location.search).toBe('?dt_workspace=workspace-a')
})

it('keeps the default collapsed state for absent, unknown or malformed record anchors', async () => {
  const mounted = render(<NotebookConsole initialNotebookId="n" />)
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 1)) })
  expect(screen.getByText('Saved chat')).toHaveAttribute('data-expanded', 'false')
  for (const hash of ['#record-unknown', '#record-%ZZ']) {
    await act(async () => { window.history.replaceState(null, '', `/notebooks/n${hash}`); window.dispatchEvent(new Event('hashchange')) })
    expect(screen.getByText('Saved chat')).toHaveAttribute('data-expanded', 'false')
    expect(screen.getByText('Unicode note')).toHaveAttribute('data-expanded', 'false')
  }
  mounted.unmount()
})

it('shows full-width content on mobile, returns to the list and restores keyboard focus when selecting it again', async () => {
  const mounted = render(<NotebookConsole initialNotebookId="n" />)
  const shell = mounted.container.querySelector('[data-notebook-mobile-pane]')!
  const list = screen.getByLabelText('Notebook list')
  const content = screen.getByLabelText('Notebook records')
  expect(shell).toHaveAttribute('data-notebook-mobile-pane', 'content')
  expect(list.className).toContain('hidden')
  expect(list.className).toContain('md:w-[250px]')
  expect(content.className).toContain('md:flex')
  fireEvent.click(screen.getByRole('button', { name: 'Back to notebook list' }))
  expect(shell).toHaveAttribute('data-notebook-mobile-pane', 'list')
  expect(content.className).toContain('hidden')
  const notebook = within(screen.getByRole('navigation')).getByRole('button', { name: /^N/ })
  await waitFor(() => expect(notebook).toHaveFocus())
  fireEvent.click(notebook)
  expect(shell).toHaveAttribute('data-notebook-mobile-pane', 'content')
  await waitFor(() => expect(screen.getByRole('button', { name: 'Back to notebook list' })).toHaveFocus())
})

it('starts with the list when no notebook is selected', () => {
  state.selected = false
  const mounted = render(<NotebookConsole />)
  expect(mounted.container.querySelector('[data-notebook-mobile-pane]')).toHaveAttribute('data-notebook-mobile-pane', 'list')
  expect(screen.queryByRole('button', { name: 'Back to notebook list' })).toBeNull()
})
