import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ModelConnectionCard, ModelConnectionDialog } from '@/features/learner-studio/ModelConnectionCard'
import type {
  ConnectStudyModelResult,
  ModelSetupConnection,
  ModelSetupState,
  SetupProvider,
} from '@/lib/studio-setup-api'

const fixture = vi.hoisted(() => ({
  locale: 'en',
  getModelSetup: vi.fn(),
  connectStudyModel: vi.fn(),
  testStudyModel: vi.fn(),
  testSavedStudyModel: vi.fn(),
  getLocalStudyModels: vi.fn(),
  invalidate: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: fixture.locale, resolvedLanguage: fixture.locale },
  }),
}))
vi.mock('@/lib/llm-options', () => ({ invalidateLLMOptionsCache: fixture.invalidate }))
vi.mock('@/lib/model-connection-api', async original => ({
  ...await original<typeof import('@/lib/model-connection-api')>(),
  getModelSetup: fixture.getModelSetup,
  connectStudyModel: fixture.connectStudyModel,
  testStudyModel: fixture.testStudyModel,
  testSavedStudyModel: fixture.testSavedStudyModel,
  getLocalStudyModels: fixture.getLocalStudyModels,
  modelSetupV1Enabled: () => true,
}))

const deepseek: SetupProvider = {
  binding: 'deepseek',
  label: 'DeepSeek',
  base_url: 'https://api.deepseek.com',
  api_format: 'openai_chat',
  local: false,
}
const custom: SetupProvider = {
  binding: 'custom',
  label: 'Custom',
  base_url: '',
  api_format: 'openai_chat',
  local: false,
}
const lmStudio: SetupProvider = {
  binding: 'lm_studio',
  label: 'LM Studio',
  base_url: 'http://127.0.0.1:1234/v1',
  api_format: 'openai_chat',
  local: true,
}
const providers = [deepseek, custom, lmStudio]

function fakeCredential(tag: string): string {
  return `test-${tag}-${Math.random().toString(36).slice(2, 10)}`
}

const PLACEHOLDER_CREDENTIAL = fakeCredential('placeholder')
const SECOND_CREDENTIAL = fakeCredential('second')
const NEW_CREDENTIAL = fakeCredential('new')
const KEPT_CREDENTIAL = fakeCredential('kept')
const SHORT_CREDENTIAL = fakeCredential('short')

function baseState(changes: Partial<ModelSetupState> = {}): ModelSetupState {
  return {
    enabled: true,
    can_configure: true,
    status: 'not_configured',
    active: null,
    providers,
    connections: [],
    ...changes,
  }
}

function saved(overrides: Partial<ModelSetupConnection> = {}): ModelSetupConnection {
  return {
    id: 'connection:conn-1',
    kind: 'connection',
    connection_id: 'conn-1',
    profile_id: 'llm-conn-1',
    name: 'DeepSeek',
    provider: 'deepseek',
    provider_label: 'DeepSeek',
    base_url: 'https://api.deepseek.com',
    api_format: 'openai_chat',
    local: false,
    has_key: true,
    credential_configured: true,
    verification: 'verified',
    checked_at: null,
    models: [{ id: 'model-1', model: 'deepseek-chat', name: 'deepseek-chat' }],
    ...overrides,
  }
}

function connectResult(overrides: Partial<ConnectStudyModelResult> = {}): ConnectStudyModelResult {
  return {
    saved: true,
    connection_id: 'conn-1',
    profile_id: 'llm-conn-1',
    model_id: 'model-1',
    model: 'deepseek-chat',
    reused_connection: true,
    reused_profile: true,
    verification: 'verified',
    checked_at: null,
    ...overrides,
  }
}

function freshActive(
  result: ConnectStudyModelResult,
  provider = 'deepseek'
): ModelSetupState {
  return baseState({
    status: 'verified',
    active: {
      profile_id: result.profile_id,
      model_id: result.model_id,
      profile_name: 'Study',
      model_name: result.model,
      model: result.model,
      provider,
      provider_label: 'DeepSeek',
      credential_configured: true,
      is_local: false,
      verification: 'verified',
      checked_at: null,
    },
  })
}

async function settleClick(element: Element) {
  await act(async () => {
    fireEvent.click(element)
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  fixture.locale = 'en'
  fixture.getModelSetup.mockResolvedValue(baseState())
  fixture.connectStudyModel.mockResolvedValue(connectResult())
  fixture.testStudyModel.mockResolvedValue({ status: 'connected' })
  fixture.testSavedStudyModel.mockResolvedValue({ status: 'connected' })
  fixture.getLocalStudyModels.mockResolvedValue({ ollama: [], lm_studio: ['local-example'] })
})

describe('ModelConnectionCard', () => {
  it('shows the dialog title, description, recommended model and hides the built-in address until advanced', async () => {
    render(<ModelConnectionDialog open onClose={() => {}} />)
    expect(await screen.findByRole('dialog')).toHaveTextContent('Connect your learning assistant')
    expect(
      screen.getByText(
        'Explaining this question needs an AI connection. You can keep reading the handout or try practice examples.'
      )
    ).toBeInTheDocument()
    const model = screen.getByRole('combobox', { name: 'Model' })
    expect(model).toHaveValue('deepseek-chat')
    expect(screen.queryByText('https://api.deepseek.com')).not.toBeInTheDocument()
    await settleClick(screen.getByRole('button', { name: 'Advanced settings' }))
    expect(screen.getByText('https://api.deepseek.com')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Get API key' })).toHaveAttribute(
      'href',
      'https://platform.deepseek.com/api_keys'
    )
  })

  it('asks for a required model name when Custom is chosen with an empty model field', async () => {
    fixture.locale = 'zh'
    render(<ModelConnectionDialog open onClose={() => {}} />)
    await screen.findByRole('dialog')
    fireEvent.change(await screen.findByLabelText('服务商'), { target: { value: 'custom' } })
    const model = screen.getByRole('combobox', { name: '模型' })
    expect(model).toHaveValue('')
    expect(screen.getByText('请填写该服务商支持的模型名称（必填）')).toBeInTheDocument()
    expect(screen.queryByText('已预填一个推荐模型，可随时改成服务商支持的其它模型。')).toBeNull()
    fireEvent.change(model, { target: { value: 'my-custom-model' } })
    expect(screen.queryByText('请填写该服务商支持的模型名称（必填）')).toBeNull()
    expect(screen.getByText('已预填一个推荐模型，可随时改成服务商支持的其它模型。')).toBeInTheDocument()
  })

  it('runs one test request per click, saves once, reads back and reports connected', async () => {
    const result = connectResult()
    fixture.getModelSetup
      .mockResolvedValueOnce(baseState())
      .mockResolvedValueOnce(freshActive(result))
    let resolveTest!: (value: { status: string }) => void
    fixture.testStudyModel.mockReturnValueOnce(
      new Promise(resolve => {
        resolveTest = resolve
      })
    )
    const onConnected = vi.fn()
    render(<ModelConnectionCard onConnected={onConnected} onClose={() => {}} />)
    await screen.findByLabelText('API key')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: PLACEHOLDER_CREDENTIAL } })
    const button = screen.getByRole('button', { name: 'Test and connect' })
    expect(fixture.testStudyModel).not.toHaveBeenCalled()
    await act(async () => {
      fireEvent.click(button)
      fireEvent.click(button)
    })
    expect(fixture.testStudyModel).toHaveBeenCalledTimes(1)
    expect(fixture.testStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({ binding: 'deepseek', base_url: 'https://api.deepseek.com' }),
      'deepseek-chat',
      PLACEHOLDER_CREDENTIAL
    )
    await act(async () => {
      resolveTest({ status: 'connected' })
    })
    await waitFor(() => expect(onConnected).toHaveBeenCalledTimes(1))
    expect(fixture.connectStudyModel).toHaveBeenCalledTimes(1)
    expect(fixture.connectStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({
        provider: expect.objectContaining({ binding: 'deepseek' }),
        model: 'deepseek-chat',
        apiKey: PLACEHOLDER_CREDENTIAL,
        tested: true,
      })
    )
    expect(fixture.getModelSetup).toHaveBeenCalledTimes(2)
    expect(screen.getByText('Connected — ready to send')).toBeInTheDocument()
    expect(fixture.invalidate).toHaveBeenCalledTimes(1)
  })

  it('reuses a saved connection without echoing or requesting its key', async () => {
    const connection = saved()
    const result = connectResult()
    fixture.getModelSetup
      .mockResolvedValueOnce(baseState({ status: 'saved_unverified', connections: [connection] }))
      .mockResolvedValueOnce(freshActive(result))
    const onConnected = vi.fn()
    render(<ModelConnectionCard onConnected={onConnected} onClose={() => {}} />)
    const radio = await screen.findByRole('radio', {
      name: /Use saved connection: DeepSeek · deepseek-chat · Verified/,
    })
    expect(radio).toBeChecked()
    expect(screen.queryByLabelText('API key')).not.toBeInTheDocument()
    expect(screen.getByText('Uses the key saved on the server; it is never shown here.')).toBeInTheDocument()
    await settleClick(screen.getByRole('button', { name: 'Test and connect' }))
    await waitFor(() => expect(onConnected).toHaveBeenCalledTimes(1))
    expect(fixture.testStudyModel).not.toHaveBeenCalled()
    expect(fixture.testSavedStudyModel).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        provider: expect.objectContaining({ binding: 'deepseek' }),
        model: 'deepseek-chat',
        baseUrl: 'https://api.deepseek.com',
        connectionId: 'conn-1',
        recordStatus: false,
      })
    )
    expect(fixture.connectStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({
        provider: expect.objectContaining({ binding: 'deepseek' }),
        connectionId: 'conn-1',
        apiKey: undefined,
        tested: true,
      })
    )
  })

  it('lets a second account pick its saved connection or enter a new key', async () => {
    const first = saved()
    const second = saved({
      id: 'connection:conn-2',
      connection_id: 'conn-2',
      profile_id: 'llm-conn-2',
      name: 'Second account',
      models: [{ id: 'model-2', model: 'deepseek-reasoner', name: 'deepseek-reasoner' }],
      verification: 'unverified',
    })
    const result = connectResult({ connection_id: null, profile_id: 'llm-new', model_id: 'model-new' })
    fixture.getModelSetup
      .mockResolvedValueOnce(baseState({ connections: [first, second] }))
      .mockResolvedValue(baseState({ status: 'verified', active: freshActive(result).active }))
    fixture.connectStudyModel.mockResolvedValue(result)
    render(<ModelConnectionCard onConnected={() => {}} onClose={() => {}} />)
    const secondRadio = await screen.findByRole('radio', { name: /Second account · deepseek-reasoner/ })
    await settleClick(secondRadio)
    await settleClick(screen.getByRole('radio', { name: 'Use a new key' }))
    const keyInput = screen.getByLabelText('API key')
    expect(keyInput).toHaveValue('')
    fireEvent.change(keyInput, { target: { value: SECOND_CREDENTIAL } })
    await settleClick(screen.getByRole('button', { name: 'Test and connect' }))
    await waitFor(() => expect(fixture.connectStudyModel).toHaveBeenCalledTimes(1))
    expect(fixture.testStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({ binding: 'deepseek' }),
      'deepseek-reasoner',
      SECOND_CREDENTIAL
    )
    expect(fixture.connectStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({ apiKey: SECOND_CREDENTIAL, connectionId: undefined })
    )
  })

  it('drops a saved connection and old key when a custom domain changes', async () => {
    const connection = saved({
      id: 'connection:custom-1',
      connection_id: 'custom-1',
      profile_id: 'llm-custom-1',
      name: 'Custom',
      provider: 'custom',
      provider_label: 'Custom',
      base_url: 'https://old.example.com/v1',
      models: [{ id: 'm-old', model: 'old-model', name: 'old-model' }],
    })
    fixture.getModelSetup.mockResolvedValue(baseState({ connections: [connection] }))
    render(<ModelConnectionCard onClose={() => {}} />)
    await screen.findByLabelText('Provider')
    fireEvent.change(screen.getByLabelText('Provider'), { target: { value: 'custom' } })
    const baseUrl = screen.getByLabelText('Base URL') as HTMLInputElement
    expect(baseUrl.value).toBe('https://old.example.com/v1')
    expect(screen.queryByLabelText('API key')).not.toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Use saved connection: Custom · old-model/ })).toBeChecked()
    fireEvent.change(baseUrl, { target: { value: 'https://new.example.com/v1' } })
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    const keyInput = screen.getByLabelText('API key')
    expect(keyInput).toHaveValue('')
    expect(screen.getByRole('button', { name: 'Test and connect' })).toBeDisabled()
    fireEvent.change(keyInput, { target: { value: NEW_CREDENTIAL } })
    await settleClick(screen.getByRole('button', { name: 'Test and connect' }))
    await waitFor(() => expect(fixture.connectStudyModel).toHaveBeenCalledTimes(1))
    expect(fixture.testStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({ binding: 'custom', base_url: 'https://new.example.com/v1' }),
      'old-model',
      NEW_CREDENTIAL
    )
    expect(fixture.connectStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({ baseUrl: 'https://new.example.com/v1', apiKey: NEW_CREDENTIAL, connectionId: undefined })
    )
  })

  it('keeps Escape working if the disabled test button drops focus on failure', async () => {
    const close = vi.fn()
    const pending = Promise.withResolvers<{ status: string }>()
    fixture.testStudyModel.mockReturnValueOnce(pending.promise)
    render(<ModelConnectionDialog open onClose={close} />)
    fireEvent.change(await screen.findByLabelText('API key'), { target: { value: SHORT_CREDENTIAL } })
    const button = screen.getByRole('button', { name: 'Test and connect' })
    button.focus()
    // jsdom does not blur a control on disable. Reproduce the browser's
    // body focus before the pending test resolves.
    act(() => { button.click(); button.blur() })
    expect(button).toBeDisabled()
    expect(document.activeElement).toBe(document.body)
    await act(async () => { pending.resolve({ status: 'auth_error' }) })
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveFocus()
    fireEvent.keyDown(alert, { key: 'Escape' })
    expect(close).toHaveBeenCalledTimes(1)
    expect(fixture.connectStudyModel).not.toHaveBeenCalled()
  })

  it('keeps the entered key and model after a failed test and does not save', async () => {
    fixture.testStudyModel.mockResolvedValue({ status: 'auth_error' })
    render(<ModelConnectionCard onClose={() => {}} />)
    await screen.findByLabelText('API key')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: KEPT_CREDENTIAL } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Model' }), { target: { value: 'my-model' } })
    await settleClick(screen.getByRole('button', { name: 'Test and connect' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveAttribute('data-connection-status', 'auth_error')
    expect(screen.getByLabelText('API key')).toHaveValue(KEPT_CREDENTIAL)
    expect(screen.getByRole('combobox', { name: 'Model' })).toHaveValue('my-model')
    expect(fixture.connectStudyModel).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Test and connect' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Not now' })).toBeEnabled()
  })

  it('retries only the save after a save failure and never re-runs the test', async () => {
    const result = connectResult()
    fixture.getModelSetup
      .mockResolvedValueOnce(baseState())
      .mockResolvedValueOnce(freshActive(result))
    fixture.connectStudyModel
      .mockRejectedValueOnce(new Error('Setup request: HTTP 500'))
      .mockResolvedValueOnce(result)
    const onConnected = vi.fn()
    render(<ModelConnectionCard onConnected={onConnected} onClose={() => {}} />)
    await screen.findByLabelText('API key')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: PLACEHOLDER_CREDENTIAL } })
    await settleClick(screen.getByRole('button', { name: 'Test and connect' }))
    const failed = await screen.findByRole('alert')
    expect(failed).toHaveAttribute('data-model-save-failed')
    expect(failed).toHaveTextContent(
      'The connection test passed, but saving failed. Your settings are still here; retry saving.'
    )
    expect(fixture.testStudyModel).toHaveBeenCalledTimes(1)
    expect(fixture.connectStudyModel).toHaveBeenCalledTimes(1)
    await settleClick(screen.getByRole('button', { name: 'Retry save' }))
    await waitFor(() => expect(onConnected).toHaveBeenCalledTimes(1))
    expect(fixture.testStudyModel).toHaveBeenCalledTimes(1)
    expect(fixture.connectStudyModel).toHaveBeenCalledTimes(2)
  })

  it('keeps the settings when the read-back does not match and lets the student retry saving', async () => {
    const result = connectResult()
    const mismatched = freshActive(result)
    mismatched.active = { ...mismatched.active!, profile_id: 'llm-other' }
    fixture.getModelSetup
      .mockResolvedValueOnce(baseState())
      .mockResolvedValueOnce(mismatched)
      .mockResolvedValueOnce(freshActive(result))
    render(<ModelConnectionCard onConnected={() => {}} onClose={() => {}} />)
    await screen.findByLabelText('API key')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: PLACEHOLDER_CREDENTIAL } })
    await settleClick(screen.getByRole('button', { name: 'Test and connect' }))
    const failed = await screen.findByRole('alert')
    expect(failed).toHaveTextContent(
      'The saved model does not match what was tested. Retry saving.'
    )
    await settleClick(screen.getByRole('button', { name: 'Retry save' }))
    await screen.findByText('Connected — ready to send')
    expect(fixture.testStudyModel).toHaveBeenCalledTimes(1)
  })

  it('offers retry and a way out when status cannot be read', async () => {
    fixture.getModelSetup
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(baseState())
    const onClose = vi.fn()
    render(<ModelConnectionCard onClose={onClose} />)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Could not read the connection status.')
    expect(screen.getByRole('button', { name: 'Not now' })).toBeEnabled()
    await settleClick(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByLabelText('Provider')).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('shows the administrator-managed notice for an account without permission', async () => {
    fixture.getModelSetup.mockResolvedValue(
      baseState({ can_configure: false, status: 'permission_denied' })
    )
    const onClose = vi.fn()
    render(<ModelConnectionCard onClose={onClose} />)
    expect(
      await screen.findByText(/managed by an administrator and cannot be changed here/)
    ).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Provider' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('API key')).not.toBeInTheDocument()
    await settleClick(screen.getByRole('button', { name: 'Not now' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('uses the required Chinese labels', async () => {
    fixture.locale = 'zh'
    render(<ModelConnectionDialog open onClose={() => {}} />)
    expect(await screen.findByRole('dialog')).toHaveTextContent('连接学习助手')
    expect(
      await screen.findByText('讲解这道题需要连接 AI。你也可以继续看讲义、做示例题。')
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '测试并连接' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '稍后再说' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '高级设置' })).toBeInTheDocument()
    expect(screen.getByText(/测试会发送一条短消息确认连接/)).toBeInTheDocument()
  })

  it('tests a local model with no key and no key input', async () => {
    fixture.getModelSetup.mockResolvedValue(baseState())
    render(<ModelConnectionCard onClose={() => {}} />)
    await screen.findByLabelText('Provider')
    fireEvent.change(screen.getByLabelText('Provider'), { target: { value: 'lm_studio' } })
    expect(screen.getByLabelText('API key (if your local server requires one)')).toBeInTheDocument()
    expect(screen.getByText('Local models do not need an API key.')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', { name: 'Model' }), {
      target: { value: 'local-example' },
    })
    await settleClick(screen.getByRole('button', { name: 'Test and connect' }))
    await waitFor(() => expect(fixture.testStudyModel).toHaveBeenCalledTimes(1))
    expect(fixture.testStudyModel).toHaveBeenCalledWith(
      expect.objectContaining({ binding: 'lm_studio', local: true }),
      'local-example',
      ''
    )
  })
})
