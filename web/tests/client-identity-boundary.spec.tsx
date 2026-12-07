import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import FilePreviewDrawer from '@/components/chat/preview/FilePreviewDrawer'
import { invalidateClientCache, withClientCache } from '@/lib/client-cache'
import { readingCollectionRoute } from '@/lib/learning-routes'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import { deleteSession, listSessions, searchSessions } from '@/lib/session-api'

const fixture = vi.hoisted(() => ({
  request: vi.fn(), upload: vi.fn(), create: vi.fn(), push: vi.fn(), clearDraft: vi.fn(),
}))

vi.mock('@/lib/api', () => ({ apiFetch: fixture.request, apiUrl: (url: string) => url }))
vi.mock('@/lib/reading-api', () => ({ uploadMaterial: fixture.upload }))
vi.mock('@/lib/reading-workspace-api', () => ({ createReadingWorkspace: fixture.create }))
vi.mock('@/lib/failed-submissions', () => ({ clearFailedSubmission: fixture.clearDraft }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: fixture.push }) }))
vi.mock('next/dynamic', () => ({ default: () => () => null }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))

const account = (user_id: string) => ({ enabled: true, authenticated: true, user_id })
const attachment = { filename: 'private-a.txt', url: '/files/attachments/a/id/private-a.txt' }
const json = (value: unknown) => ({ ok: true, status: 200, json: async () => value })

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(finish => { resolve = finish })
  return { promise, resolve }
}

beforeEach(() => {
  invalidateClientCache('')
  updateRecoveryPrincipal(account('a'))
  window.history.replaceState(null, '', '/chat?dt_workspace=study')
})

afterEach(() => {
  cleanup()
  updateRecoveryPrincipal(null)
})

it('does not reuse another account or a previous login lifetime in the same workspace', async () => {
  fixture.request.mockResolvedValueOnce(json({ sessions: [{ title: 'A private title' }] }))
    .mockResolvedValueOnce(json({ sessions: [{ title: 'B title' }] }))
    .mockResolvedValueOnce(json({ sessions: [{ title: 'A fresh title' }] }))
  expect(await listSessions()).toEqual([{ title: 'A private title' }])
  expect(await listSessions()).toEqual([{ title: 'A private title' }])
  expect(fixture.request).toHaveBeenCalledTimes(1)

  updateRecoveryPrincipal(account('b'))
  expect(await listSessions()).toEqual([{ title: 'B title' }])
  updateRecoveryPrincipal(account('a'))
  expect(await listSessions()).toEqual([{ title: 'A fresh title' }])
  expect(fixture.request).toHaveBeenCalledTimes(3)
})

it('discards an in-flight cache loader across a workspace switch', async () => {
  const original = deferred<string>()
  const pending = withClientCache('scope-boundary', () => original.promise)
  const refused = expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  window.history.replaceState(null, '', '/chat?dt_workspace=second')
  expect(await withClientCache('scope-boundary', async () => 'second result')).toBe('second result')
  original.resolve('first private result')
  await refused
})

it('discards a response whose JSON body finished reading after an account change', async () => {
  const body = deferred<unknown>()
  const read = vi.fn(() => body.promise)
  fixture.request.mockResolvedValueOnce({ ok: true, status: 200, json: read })
  const pending = searchSessions('A private phrase')
  const refused = expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  await waitFor(() => expect(read).toHaveBeenCalledOnce())
  updateRecoveryPrincipal(account('b'))
  body.resolve({ sessions: [{ title: 'A private result' }], total: 1 })
  await refused
})

it('does not clear another account recovery draft after a late delete response', async () => {
  const response = deferred<unknown>()
  fixture.request.mockReturnValueOnce(response.promise)
  const pending = deleteSession('shared-session-id')
  const refused = expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  updateRecoveryPrincipal(account('b'))
  response.resolve(json({ deleted: true }))
  await refused
  expect(fixture.clearDraft).not.toHaveBeenCalled()
})

it('hides the retained attachment and stops a pending blob before upload on account switch', async () => {
  const blob = deferred<Blob>()
  const read = vi.fn(() => blob.promise)
  fixture.request.mockResolvedValueOnce({ ok: true, blob: read })
  render(<FilePreviewDrawer open source={attachment} onClose={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Open in Immersive Reading' }))
  await waitFor(() => expect(read).toHaveBeenCalledOnce())

  act(() => updateRecoveryPrincipal(account('b')))
  expect(screen.queryByText(attachment.filename)).toBeNull()
  await act(async () => blob.resolve(new Blob(['A private text'])))
  expect(fixture.upload).not.toHaveBeenCalled()
  expect(fixture.create).not.toHaveBeenCalled()
})

it('does not use a late upload receipt after signing out and back in', async () => {
  const upload = deferred<unknown>()
  fixture.request.mockResolvedValueOnce({ ok: true, blob: async () => new Blob(['A text']) })
  fixture.upload.mockReturnValueOnce(upload.promise)
  render(<FilePreviewDrawer open source={attachment} onClose={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Open in Immersive Reading' }))
  await waitFor(() => expect(fixture.upload).toHaveBeenCalledOnce())

  act(() => { updateRecoveryPrincipal(null); updateRecoveryPrincipal(account('a')) })
  await act(async () => upload.resolve({ title: 'A text', material_id: 'old-receipt' }))
  expect(fixture.create).not.toHaveBeenCalled()
  expect(fixture.push).not.toHaveBeenCalled()
})

it('opens a verified account attachment in its original content workspace', async () => {
  fixture.request.mockResolvedValueOnce({ ok: true, blob: async () => new Blob(['A text']) })
  fixture.upload.mockResolvedValueOnce({ title: 'A text', material_id: 'material-a' })
  fixture.create.mockResolvedValueOnce({ workspace_id: 'reader-a' })
  render(<FilePreviewDrawer open source={attachment} onClose={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Open in Immersive Reading' }))
  await waitFor(() => expect(fixture.push).toHaveBeenCalledWith(readingCollectionRoute('reader-a', 'study')))
  expect(fixture.upload).toHaveBeenCalledWith(expect.any(File), { expectedUserId: 'a' })
  expect(fixture.create).toHaveBeenCalledWith({ title: 'A text', material_ids: ['material-a'] }, 'study', { expectedUserId: 'a' })
})
