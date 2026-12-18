import { beforeEach, expect, it, vi } from 'vitest'

import {
  connectStudyModel,
  getModelSetup,
  modelSetupV1Enabled,
  saveStudyModel,
  savedSetupChoice,
  type ModelSetupState,
  testSavedStudyModel,
  testStudyModel,
  type SetupProvider,
} from '@/lib/model-connection-api'

const mocks = vi.hoisted(() => ({ fetch: vi.fn() }))

function fakeCredential(tag: string): string {
  return `test-${tag}-${Math.random().toString(36).slice(2, 10)}`
}

const CREDENTIAL = fakeCredential('credential')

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
  await testStudyModel(custom, 'deepseek-v4.1-flash', CREDENTIAL)
  await saveStudyModel(custom, 'deepseek-v4.1-flash', CREDENTIAL, 'profile-1')

  const testBody = JSON.parse(String(mocks.fetch.mock.calls[0][1]?.body))
  expect(testBody).toEqual({
    binding: 'custom',
    model: 'deepseek-v4.1-flash',
    api_key: CREDENTIAL,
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
    testStudyModel(custom, 'deepseek-v4.1-flash', CREDENTIAL)
  ).resolves.toEqual({
    status: 'network_error',
  })
})

it('does not reuse response bodies or credentials in request errors', async () => {
  mocks.fetch.mockResolvedValueOnce({
    ok: false,
    status: 502,
    json: async () => ({ detail: `${CREDENTIAL} echoed by a broken upstream` }),
  })

  let message = ''
  try {
    await testStudyModel(custom, 'deepseek-v4.1-flash', CREDENTIAL)
  } catch (error) {
    message = error instanceof Error ? error.message : String(error)
  }
  expect(message).toBe('Setup request: HTTP 502')
  expect(message).not.toContain(CREDENTIAL)
  expect(mocks.fetch.mock.calls[0][1]?.headers).toEqual({ 'Content-Type': 'application/json' })
  expect(mocks.fetch.mock.calls[0][1]?.headers).not.toHaveProperty('Authorization')
})


it('reads the redacted model setup state and omits credentials from errors', async () => {
  mocks.fetch.mockResolvedValueOnce({
    ok: true,
    json: async () => ({ enabled: true, can_configure: true, status: 'not_configured', active: null, providers: [], connections: [] }),
  })
  await expect(getModelSetup()).resolves.toEqual(
    expect.objectContaining({ status: 'not_configured', connections: [] })
  )
  expect(mocks.fetch.mock.calls[0][0]).toBe('/api/settings/model-setup')
  expect(mocks.fetch.mock.calls[0][1]?.cache).toBe('no-store')

  mocks.fetch.mockResolvedValueOnce({
    ok: false,
    status: 403,
    json: async () => ({ detail: `${CREDENTIAL} leaked` }),
  })
  await expect(getModelSetup()).rejects.toThrow('Setup request: HTTP 403')
})

it('connects through the shared connection contract without sending empty optional ids', async () => {
  mocks.fetch.mockResolvedValueOnce({
    ok: true,
    json: async () => ({
      saved: true,
      connection_id: 'conn-1',
      profile_id: 'llm-conn-1',
      model_id: 'model-1',
      model: 'deepseek-chat',
      reused_connection: false,
      reused_profile: false,
      verification: 'verified',
      checked_at: null,
    }),
  })
  await connectStudyModel({
    provider: custom,
    model: 'deepseek-chat',
    apiKey: CREDENTIAL,
    baseUrl: 'https://api.example.com/v1/',
    tested: true,
  })
  const body = JSON.parse(String(mocks.fetch.mock.calls[0][1]?.body))
  expect(mocks.fetch.mock.calls[0][0]).toBe('/api/settings/studio-setup/connect')
  expect(body).toEqual({
    binding: 'custom',
    model: 'deepseek-chat',
    api_key: CREDENTIAL,
    base_url: 'https://api.example.com/v1/',
    api_format: 'openai_chat',
    require_verified: true,
  })

  await connectStudyModel({
    provider: custom,
    model: 'deepseek-chat',
    connectionId: 'conn-1',
    tested: false,
  })
  const savedBody = JSON.parse(String(mocks.fetch.mock.calls[1][1]?.body))
  expect(savedBody).toEqual(
    expect.objectContaining({
      api_key: '',
      connection_id: 'conn-1',
      base_url: 'https://opencode.ai/zen/go/v1',
      require_verified: false,
    })
  )
  expect(savedBody).not.toHaveProperty('profile_id')
})

it('tests a saved connection using the server-resolved credential contract', async () => {
  mocks.fetch.mockResolvedValueOnce({ ok: true, json: async () => ({ status: 'connected' }) })
  await testSavedStudyModel({
    provider: custom,
    model: 'deepseek-chat',
    baseUrl: 'https://api.example.com/v1',
    connectionId: 'conn-1',
    recordStatus: true,
  })
  const body = JSON.parse(String(mocks.fetch.mock.calls[0][1]?.body))
  expect(mocks.fetch.mock.calls[0][0]).toBe('/api/settings/studio-setup/test')
  expect(body).toEqual({
    binding: 'custom',
    model: 'deepseek-chat',
    base_url: 'https://api.example.com/v1',
    connection_id: 'conn-1',
    api_format: 'openai_chat',
    record_status: true,
  })
  expect(body).not.toHaveProperty('api_key')
})

it('lets the model setup v1 flag turn off through the environment', () => {
  vi.stubEnv('NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1', '')
  expect(modelSetupV1Enabled()).toBe(true)
  for (const value of ['0', 'false', 'NO', ' off ']) {
    vi.stubEnv('NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1', value)
    expect(modelSetupV1Enabled()).toBe(false)
  }
  vi.unstubAllEnvs()
})


it('keeps the actual account and model together and refuses ambiguous brand matches', () => {
  const connections = ['a', 'b'].map(id => ({
    id,
    provider: 'custom',
    base_url: custom.base_url,
    api_format: custom.api_format,
    profile_id: id,
    models: [{ model: id + '-first' }],
  }))
  const active = { provider: 'custom', profile_id: 'b', model: 'b-second' }
  const state = { connections, active } as ModelSetupState
  expect(savedSetupChoice(state, custom)).toMatchObject({ saved: { id: 'b' }, model: 'b-second' })
  expect(savedSetupChoice({ ...state, active: null }, custom).saved).toBeUndefined()
})
