import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import NotebookRecordRow from '@/components/notebook/NotebookRecordRow'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('@/components/common/MarkdownRenderer', () => ({ default: () => null }))

it('identifies a manual note in the native notebook and opens its draft-aware revision editor', () => {
  const edit = vi.fn()
  const oldInlineEdit = vi.fn()
  render(<NotebookRecordRow record={{ id: 'native-manual', type: 'manual', title: 'A general note', output: 'Body', user_query: '', revision: 3 }} currentNotebookId="native-book" notebooks={[]} expanded={false} onToggle={vi.fn()} onEdit={oldInlineEdit} onEditManual={edit} onDelete={vi.fn()} onRelocate={vi.fn()} onOpenSession={vi.fn()} />)
  expect(screen.getByText('Learning note')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Edit record' }))
  expect(edit).toHaveBeenCalledTimes(1)
  expect(oldInlineEdit).not.toHaveBeenCalled()
  expect(screen.queryByLabelText('Record title')).toBeNull()
})
