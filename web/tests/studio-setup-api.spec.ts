import { beforeEach, expect, it, vi } from 'vitest'

import { saveStudyModel, testStudyModel, type SetupProvider } from '@/lib/studio-setup-api'

const mocks = vi.hoisted(() => ({ fetch: vi.fn() }))

vi.mock('@/shared/api/client', () => ({
  apiUrl: (path: string) => path,
  apiFetch: (...args: unknown[]) => mocks.fetch(...args),
}))

const custom: SetupProvider = {
  binding: 'custom',
  label: 'Custom',
  base_url: 'https://opencode.ai/zen/go/v1/',
  api_format: 'openai_chat',
  local: false,
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.fetch.mockResolvedValue({ ok: true, json: async () => ({ status: 'connected' }) })
})

it('posts the custom endpoint trimmed but otherwise unchanged to test and save', async () => {
  await testStudyModel(custom, 'deepseek-v4.1-flash', 'credential-fixture')
  await saveStudyModel(custom, 'deepseek-v4.1-flash', 'credential-fixture', 'profile-1')

  const testBody = JSON.parse(String(mocks.fetch.mock.calls[0][1]?.body))
  expect(testBody).toEqual({
    binding: 'custom',
    model: 'deepseek-v4.1-flash',
    api_key: 'credential-fixture', // pragma: allowlist secret
    base_url: 'https://opencode.ai/zen/go/v1',
  })

  const saveBody = JSON.parse(String(mocks.fetch.mock.calls[1][1]?.body))
  expect(saveBody.profile).toEqual(
    expect.objectContaining({
      binding: 'custom',
      base_url: 'https://opencode.ai/zen/go/v1',
      api_format: 'openai_chat',
    })
  )
  expect(saveBody.profile.models[0].model).toBe('deepseek-v4.1-flash')
})

it('passes through the network_error classification supplied by the backend', async () => {
  mocks.fetch.mockResolvedValueOnce({
    ok: true,
    json: async () => ({ status: 'network_error' }),
  })

  await expect(
    testStudyModel(custom, 'deepseek-v4.1-flash', 'credential-fixture')
  ).resolves.toEqual({
    status: 'network_error',
  })
})

it('does not reuse response bodies or credentials in request errors', async () => {
  mocks.fetch.mockResolvedValueOnce({
    ok: false,
    status: 502,
    json: async () => ({ detail: 'credential-fixture echoed by a broken upstream' }),
  })

  let message = ''
  try {
    await testStudyModel(custom, 'deepseek-v4.1-flash', 'credential-fixture')
  } catch (error) {
    message = error instanceof Error ? error.message : String(error)
  }
  expect(message).toBe('Setup request: HTTP 502')
  expect(message).not.toContain('credential-fixture')
  expect(mocks.fetch.mock.calls[0][1]?.headers).toEqual({ 'Content-Type': 'application/json' })
  expect(mocks.fetch.mock.calls[0][1]?.headers).not.toHaveProperty('Authorization')
})
