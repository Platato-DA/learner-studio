import { beforeEach, expect, it, vi } from 'vitest'
import { exportStudyBackup, previewStudyBackup, restoreStudyBackup } from '@/lib/study-backup-api'
import preview from './fixtures/study-backup-preview.json'

const transport = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/lib/api', () => ({ apiFetch: transport.fetch }))
beforeEach(() => transport.fetch.mockReset())
const ok = (data: unknown) => ({ ok: true, json: async () => data, blob: async () => new Blob(['local package']) })

it('pins backup export and uploaded preview to the caller workspace without model endpoints', async () => {
  transport.fetch.mockResolvedValueOnce(ok(null)).mockResolvedValueOnce(ok(preview))
  expect(await exportStudyBackup('scope a')).toBeInstanceOf(Blob)
  const file = new File(['package'], 'study.zip', { type: 'application/zip' })
  await expect(previewStudyBackup(file, 'scope a')).resolves.toMatchObject({ preview_token: preview.preview_token })
  expect(transport.fetch.mock.calls[0][0]).toBe('/api/study-backup/export?dt_workspace=scope+a')
  const [url, request] = transport.fetch.mock.calls[1]
  expect(url).toBe('/api/study-backup/preview?dt_workspace=scope+a')
  expect(request.method).toBe('POST')
  expect((request.body as FormData).get('file')).toBe(file)
})

it('requires the expected restored workspace receipt and sends confirmation with its preview token', async () => {
  transport.fetch.mockResolvedValueOnce(ok({ workspace_id: 'new-workspace', source_unchanged: true }))
  await expect(restoreStudyBackup('preview-token', ' New space ', 'source')).resolves.toMatchObject({ workspace_id: 'new-workspace' })
  expect(JSON.parse(transport.fetch.mock.calls[0][1].body)).toEqual({ preview_token: 'preview-token', workspace_name: 'New space', confirmed: true })
  transport.fetch.mockResolvedValueOnce(ok({ workspace_id: 'unverified' }))
  await expect(restoreStudyBackup('preview-token', '', 'source')).rejects.toMatchObject({ status: 502 })
})

it('retains conflicts as failures with no automatic retry and rejects an incomplete preview', async () => {
  transport.fetch.mockResolvedValueOnce({ ok: false, status: 409, json: async () => ({ detail: 'Source changed' }) })
  await expect(exportStudyBackup('source')).rejects.toMatchObject({ status: 409, message: 'Source changed' })
  expect(transport.fetch).toHaveBeenCalledTimes(1)
  transport.fetch.mockResolvedValueOnce(ok({ preview_token: 'missing-contents' }))
  await expect(previewStudyBackup(new File(['x'], 'bad.zip'), 'source')).rejects.toMatchObject({ status: 502 })
})

it('accepts the real local API ISO export date and rejects an incompatible numeric date', async () => {
  // Real loopback response; only the active preview token/expiry were replaced for this offline fixture.
  transport.fetch.mockResolvedValueOnce(ok(preview))
  await expect(previewStudyBackup(new File(['x'], 'local.zip'), '')).resolves.toMatchObject({ source: { exported_at: preview.source.exported_at } })
  transport.fetch.mockResolvedValueOnce(ok({ ...preview, source: { ...preview.source, exported_at: 123 } }))
  await expect(previewStudyBackup(new File(['x'], 'old-mock.zip'), '')).rejects.toMatchObject({ status: 502 })
})
