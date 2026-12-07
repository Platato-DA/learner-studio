import { expect, it, vi } from 'vitest'
import { uploadMaterial } from '@/lib/reading-api'
import { createReadingWorkspace } from '@/lib/reading-workspace-api'

const fixture = vi.hoisted(() => ({ request: vi.fn() }))
vi.mock('@/lib/api', () => ({ apiFetch: fixture.request, apiUrl: (url: string) => url }))

it('binds both reading writes to the original expected account', async () => {
  const file = new File(['private A content'], 'a.txt', { type: 'text/plain' })
  // The server receives the newer B credential while the action still expects A.
  fixture.request.mockImplementation(async (_url: string, init: RequestInit) => {
    const expected = new Headers(init.headers).get('X-DeepTutor-Expected-User')
    if (expected !== 'a') throw new Error('Expected account did not reach the request')
    return { ok: false, status: 409, json: async () => ({ detail: 'Account changed' }) }
  })
  await expect(uploadMaterial(file, { expectedUserId: 'a' })).rejects.toThrow('Account changed')
  await expect(createReadingWorkspace({ title: 'Study' }, 'study', { expectedUserId: 'a' })).rejects.toThrow('Account changed')
  expect(fixture.request.mock.calls.map(([url]) => url)).toEqual([
    '/api/reading/materials', '/api/reading/workspaces?dt_workspace=study',
  ])
})

it('keeps ordinary reading uploads and collection creation compatible', async () => {
  fixture.request.mockResolvedValueOnce({ ok: true, json: async () => ({ material_id: 'new-material' }) })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ workspace: { workspace_id: 'new-collection' } }) })
  await expect(uploadMaterial(new File(['text'], 'normal.txt'), { reuse: false })).resolves.toEqual({ material_id: 'new-material' })
  await expect(createReadingWorkspace({ title: 'Study' }, 'study')).resolves.toEqual({ workspace_id: 'new-collection' })
  expect(fixture.request.mock.calls[0][0]).toBe('/api/reading/materials?reuse=false')
  for (const [, init] of fixture.request.mock.calls) {
    expect(new Headers(init.headers).has('X-DeepTutor-Expected-User')).toBe(false)
  }
})
