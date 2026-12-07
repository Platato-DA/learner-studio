import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { StudyBackupPanel } from '@/components/manual-study/StudyBackupPanel'
import { DataTools } from '@/components/manual-study/DataTools'
import previewFixture from './fixtures/study-backup-preview.json'

const state = vi.hoisted(() => ({ preview: vi.fn(), restore: vi.fn(), export: vi.fn(), download: vi.fn(), draftExport: vi.fn(), draftPreview: vi.fn(), draftImport: vi.fn() }))
const t = (key: string, values?: Record<string, unknown>) => values ? key.replace(/\{\{(\w+)\}\}/g, (_, name) => String(values[name] ?? '')) : key
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t, i18n: { language: 'en' } }) }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/lib/study-backup-api', () => ({ previewStudyBackup: state.preview, restoreStudyBackup: state.restore, exportStudyBackup: state.export, downloadStudyFile: state.download }))
vi.mock('@/lib/manual-study-drafts', () => ({ exportStudyDrafts: state.draftExport, previewStudyDraftImport: state.draftPreview, importStudyDrafts: state.draftImport }))
vi.mock('@/components/manual-study/shared', () => ({ buttonClass: '', primaryClass: '', inputClass: '', panelClass: '', StudyField: ({ label, children }: { label: string; children: ReactNode }) => <label>{label}{children}</label> }))
const receipt = { ...previewFixture, preview_token: 'token-1' }
const identity = { account: 'verified-user', workspace: 'scope-a', kind: 'attempt' as const }
beforeEach(() => { vi.clearAllMocks(); state.preview.mockResolvedValue(receipt); state.restore.mockResolvedValue({ workspace_id: 'restored-a', display_name: 'Restored notes', counts: receipt.counts, source_unchanged: true, coverage: {} }) })

it('inspects a local package first and requires an explicit confirmation before creating a restored workspace', async () => {
  render(<StudyBackupPanel workspace="scope-a" />)
  fireEvent.change(screen.getByLabelText('Choose learning data package'), { target: { files: [new File(['local data'], 'study.zip')] } })
  await screen.findByText('Package preview')
  expect(state.preview).toHaveBeenCalledWith(expect.any(File), 'scope-a')
  expect(state.restore).not.toHaveBeenCalled()
  const restore = screen.getByRole('button', { name: 'Restore into new workspace' })
  expect(restore).toBeDisabled()
  fireEvent.change(screen.getByLabelText('New workspace name (optional)'), { target: { value: 'My restored study' } })
  fireEvent.click(screen.getByRole('checkbox'))
  fireEvent.click(restore)
  await screen.findByRole('link', { name: 'Open restored workspace' })
  expect(state.restore).toHaveBeenCalledWith('token-1', 'My restored study', 'scope-a')
  expect(screen.getByRole('link', { name: 'Open restored workspace' })).toHaveAttribute('href', '/studio?dt_workspace=restored-a')
})

it('invalidates an old preview when a replacement package fails and does not retry restoration', async () => {
  render(<StudyBackupPanel workspace="scope-a" />)
  const input = screen.getByLabelText('Choose learning data package')
  fireEvent.change(input, { target: { files: [new File(['valid'], 'valid.zip')] } })
  await screen.findByText('Package preview')
  state.preview.mockRejectedValueOnce(new Error('Invalid package digest'))
  fireEvent.change(input, { target: { files: [new File(['invalid'], 'bad.zip')] } })
  await screen.findByText('Invalid package digest')
  expect(screen.queryByRole('button', { name: 'Restore into new workspace' })).toBeNull()
  expect(state.restore).not.toHaveBeenCalled()
})

it('shows saved questions and the separate study methods export in a version 4 preview', async () => {
  state.preview.mockResolvedValueOnce({
    ...receipt,
    schema_version: 'deeptutor-study-package/4',
    counts: { ...receipt.counts, learner_doubts: 2 },
    warnings: [
      'Study pages stay in their original workspace with their sources and conversations. Export study methods separately from Study Methods.',
    ],
  })
  render(<StudyBackupPanel workspace="scope-a" />)
  expect(screen.getByRole('link', { name: 'Export your cards separately from Study Methods' })).toHaveAttribute('href', '/studio/methods?dt_workspace=scope-a')
  fireEvent.change(screen.getByLabelText('Choose learning data package'), { target: { files: [new File(['local data'], 'study.zip')] } })
  const questionCount = await screen.findByText('Saved questions')
  expect(questionCount.nextElementSibling?.textContent).toBe('2')
  expect(screen.getByRole('status')).toHaveTextContent('Study pages stay in their original workspace')
})

it('offers own-scope export and directs hosted accounts to local recovery', async () => {
  const blob = new Blob(['export'])
  state.export.mockResolvedValueOnce(blob)
  render(<DataTools identity={identity} onDone={vi.fn()} />)
  expect(screen.queryByLabelText('Choose learning data package')).toBeNull()
  expect(screen.getByText('Preview and restore this package in a local recovery workspace.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Download learning data package' }))
  await waitFor(() => expect(state.download).toHaveBeenCalledWith(blob, expect.stringMatching(/^learning-data-/)))
  expect(state.export).toHaveBeenCalledWith('scope-a')
})

it('exports only the current draft scope and rejects a draft file from another scope without writes', async () => {
  state.draftExport.mockReturnValue({ format: 'deeptutor-study-drafts', account: 'verified-user', workspace: 'scope-a', items: [] })
  render(<DataTools identity={identity} onDone={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Download browser drafts' }))
  expect(state.draftExport).toHaveBeenCalledWith(identity)
  expect(state.download).toHaveBeenCalledWith(expect.any(Blob), expect.stringMatching(/^learning-drafts-/))
  state.draftPreview.mockImplementationOnce(() => { throw new Error('Drafts belong to a different workspace') })
  const file = new File(['{}'], 'drafts.json'); Object.defineProperty(file, 'text', { value: async () => '{}' })
  fireEvent.change(screen.getByLabelText('Choose browser draft file'), { target: { files: [file] } })
  await screen.findByText('Drafts belong to a different workspace')
  expect(state.draftImport).not.toHaveBeenCalled()
})

it('previews draft conflicts and imports only after the user chooses to keep existing text', async () => {
  const document = { format: 'deeptutor-study-drafts', version: 1 }
  state.draftPreview.mockReturnValue({ document, count: 2, conflicts: 1, items: [{ entry: { data: { question: 'Recover my question' } } }] })
  state.draftImport.mockReturnValue({ imported: 1, skipped: 1, volatile: 0 })
  render(<DataTools identity={identity} onDone={vi.fn()} />)
  const file = new File(['{}'], 'drafts.json'); Object.defineProperty(file, 'text', { value: async () => '{}' })
  fireEvent.change(screen.getByLabelText('Choose browser draft file'), { target: { files: [file] } })
  await screen.findByText('Recover my question')
  expect(state.draftImport).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Import drafts without replacing existing text' }))
  await waitFor(() => expect(state.draftImport).toHaveBeenCalledWith(document, identity))
  expect(screen.getByRole('status')).toHaveTextContent('Imported 1 drafts; kept 1 existing drafts.')
})
