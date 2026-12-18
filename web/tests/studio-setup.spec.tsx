import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import StudioSetup from '@/features/learner-studio/StudioSetup'
import { StudioSetupEntry } from '@/features/learner-studio/StudioSetupEntry'
import { recommendedSetupModels, setupCopy } from '@/features/learner-studio/setup-copy'
import type { ConnectionStatus, ModelSetupConnection, SetupProvider } from '@/lib/studio-setup-api'

const mocks = vi.hoisted(() => ({
  getStudioSetup: vi.fn(),
  saveStudioSetup: vi.fn(),
  getLocalStudyModels: vi.fn(),
  testStudyModel: vi.fn(),
  saveStudyModel: vi.fn(),
  getModelSetup: vi.fn(),
  connectStudyModel: vi.fn(),
  testSavedStudyModel: vi.fn(),
  modelSetupV1Enabled: vi.fn(),
  router: { replace: vi.fn() },
  language: vi.fn(),
  responseLanguage: vi.fn(),
  listCourses: vi.fn(),
  importFirst: vi.fn(),
  upload: vi.fn(),
  query: '',
}))

vi.mock('@/lib/studio-setup-api', async original => ({
  ...await original<typeof import('@/lib/studio-setup-api')>(),
  getStudioSetup: mocks.getStudioSetup,
  modelSetupV1Enabled: mocks.modelSetupV1Enabled,
}))
vi.mock('@/lib/model-connection-api', async original => ({
  ...await original<typeof import('@/lib/model-connection-api')>(),
  ...mocks,
}))
vi.mock('@/context/AppShellContext', () => ({
  useAppShell: () => ({ language: 'en', languageReady: true, setLanguage: mocks.language }),
}))
vi.mock('@/context/app-shell-storage', () => ({
  writeStoredResponseLanguage: mocks.responseLanguage,
}))
vi.mock('@/hooks/useAuthStatus', () => ({
  useAuthStatus: () => ({ statusAvailable: true, enabled: false, loading: false }),
}))
vi.mock('@/lib/courses-api', async original => ({
  ...await original<typeof import('@/lib/courses-api')>(),
  listCourses: mocks.listCourses,
}))
vi.mock('@/lib/course-materials-api', async original => ({
  ...await original<typeof import('@/lib/course-materials-api')>(),
  uploadCourseMaterial: mocks.upload,
  importCourseWithMaterial: mocks.importFirst,
}))
vi.mock('@/lib/workspace-scope', () => ({
  activeWorkspaceId: () => '',
  scopedUrl: (url: string) => url,
}))
vi.mock('next/navigation', () => ({
  useRouter: () => mocks.router,
  useSearchParams: () => new URLSearchParams(mocks.query),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { resolvedLanguage: 'en' },
  }),
}))

const deepseek: SetupProvider = {
  binding: 'deepseek',
  label: 'DeepSeek',
  base_url: 'https://api.deepseek.com',
  api_format: 'openai_chat',
  local: false,
}
const dashscope: SetupProvider = {
  binding: 'dashscope',
  label: 'DashScope',
  base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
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
const custom: SetupProvider = {
  binding: 'custom',
  label: 'Custom',
  base_url: '',
  api_format: 'openai_chat',
  local: false,
}

function fakeCredential(tag: string): string {
  return `test-${tag}-${Math.random().toString(36).slice(2, 10)}`
}

const CREDENTIAL = fakeCredential('credential')

async function clickAndSettle(target: Element) {
  await act(async () => {
    fireEvent.click(target)
  })
}

async function renderSetup() {
  const view = render(<StudioSetup />)
  await act(async () => {})
  return view
}

async function openDeepseek() {
  await renderSetup()
  await clickAndSettle(screen.getByRole('button', { name: 'Connect a model (API key required)' }))
  await clickAndSettle(await screen.findByRole('button', { name: 'DeepSeek' }))
}

async function fillAndTestDeepseek(model = 'example-1') {
  fireEvent.change(screen.getByLabelText('API key'), { target: { value: CREDENTIAL } })
  fireEvent.change(screen.getByLabelText('Model ID'), { target: { value: model } })
  await clickAndSettle(screen.getByRole('button', { name: 'Test connection' }))
}

async function openCustomEndpoint() {
  await renderSetup()
  fireEvent.click(screen.getByRole('button', { name: 'Connect a model (API key required)' }))
  fireEvent.click(await screen.findByRole('button', { name: 'More providers' }))
  fireEvent.change(screen.getByLabelText('More providers'), { target: { value: 'custom' } })
  return screen.findByLabelText('Base URL')
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.query = ''
  mocks.getStudioSetup.mockResolvedValue({
    completed: false,
    configured: false,
    intent: null,
    providers: [deepseek, dashscope, lmStudio, custom],
  })
  mocks.getLocalStudyModels.mockResolvedValue({ ollama: [], lm_studio: ['local-example'] })
  mocks.testStudyModel.mockResolvedValue({ status: 'connected' })
  mocks.saveStudyModel.mockResolvedValue({})
  mocks.modelSetupV1Enabled.mockReturnValue(true)
  mocks.getModelSetup.mockResolvedValue({
    enabled: true,
    can_configure: true,
    status: 'not_configured',
    active: null,
    providers: [deepseek, dashscope, lmStudio, custom],
    connections: [],
  })
  mocks.connectStudyModel.mockImplementation(async (input: { provider: SetupProvider; model: string; tested?: boolean; localTools?: boolean }) => {
    const result = {
      saved: true,
      connection_id: 'conn-1',
      profile_id: 'llm-conn-1',
      model_id: 'model-1',
      model: input.model,
      reused_connection: false,
      reused_profile: false,
      verification: input.tested ? 'verified' : 'unverified',
      checked_at: null,
    }
    mocks.getModelSetup.mockResolvedValue({
      enabled: true,
      can_configure: true,
      status: input.tested ? 'verified' : 'saved_unverified',
      active: {
        profile_id: result.profile_id,
        model_id: result.model_id,
        profile_name: 'Study',
        model_name: input.model,
        model: input.model,
        provider: input.provider.binding,
        provider_label: input.provider.label,
        credential_configured: true,
        is_local: Boolean(input.provider.local),
        verification: result.verification,
        checked_at: null,
      },
      providers: [deepseek, dashscope, lmStudio, custom],
      connections: [],
    })
    return result
  })
  mocks.testSavedStudyModel.mockResolvedValue({ status: 'connected' })
  mocks.saveStudioSetup.mockResolvedValue({ completed: true })
  mocks.listCourses.mockResolvedValue([])
})

it('shows two peer path cards, keeps language lightweight, and focuses samples first', async () => {
  await renderSetup()

  const sample = screen.getByRole('button', { name: 'See samples first (no model needed)' })
  const connect = screen.getByRole('button', { name: 'Connect a model (API key required)' })
  expect(sample.parentElement).toBe(connect.parentElement)
  expect(sample).toHaveFocus()
  expect(screen.getByRole('group', { name: 'Language' })).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Choose your language' })).not.toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: '简体中文' }))
  expect(mocks.language).toHaveBeenCalledWith('zh')
  expect(screen.getByRole('button', { name: '先看示例（不用模型）' })).toBeInTheDocument()
})

it('uses the sample card as a direct no-model path to real sample spaces', async () => {
  await renderSetup()

  await clickAndSettle(screen.getByRole('button', { name: 'See samples first (no model needed)' }))

  await waitFor(() => expect(mocks.router.replace).toHaveBeenCalledWith('/studio#studio-samples'))
  expect(mocks.saveStudioSetup).toHaveBeenCalledWith('en', null)
  expect(mocks.testStudyModel).not.toHaveBeenCalled()
  expect(mocks.connectStudyModel).not.toHaveBeenCalled()
})

it('keeps sample and previous-step exits visible and restores focus on the start cards', async () => {
  await renderSetup()
  await clickAndSettle(screen.getByRole('button', { name: 'Connect a model (API key required)' }))

  expect(
    await screen.findByRole('heading', { name: 'Choose how to connect a model' })
  ).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Back' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'See samples first' })).toBeInTheDocument()

  await clickAndSettle(screen.getByRole('button', { name: 'DeepSeek' }))
  expect(screen.getByRole('button', { name: 'Change provider' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'See samples first' })).toBeInTheDocument()

  await clickAndSettle(screen.getByRole('button', { name: 'Change provider' }))
  await clickAndSettle(await screen.findByRole('button', { name: 'Back' }))
  expect(screen.getByRole('button', { name: 'See samples first (no model needed)' })).toHaveFocus()
})

it('tests and then saves only the exact draft the learner confirmed', async () => {
  await openDeepseek()
  fireEvent.change(screen.getByLabelText('API key'), { target: { value: CREDENTIAL } })
  fireEvent.change(screen.getByLabelText('Model ID'), { target: { value: 'example-1' } })
  expect(mocks.testStudyModel).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: 'Save and use this model' })).not.toBeInTheDocument()
  await clickAndSettle(screen.getByRole('button', { name: 'Test connection' }))
  await screen.findByRole('button', { name: 'Save and use this model' })
  expect(mocks.testStudyModel).toHaveBeenCalledExactlyOnceWith(
    deepseek,
    'example-1',
    CREDENTIAL
  )
  expect(mocks.connectStudyModel).not.toHaveBeenCalled()

  fireEvent.change(screen.getByLabelText('Model ID'), { target: { value: 'example-2' } })
  expect(screen.queryByRole('button', { name: 'Save and use this model' })).not.toBeInTheDocument()
  await clickAndSettle(screen.getByRole('button', { name: 'Test connection' }))
  await clickAndSettle(await screen.findByRole('button', { name: 'Save and use this model' }))
  await screen.findByRole('heading', { name: 'What are you working toward?' })
  expect(mocks.connectStudyModel).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      provider: deepseek,
      model: 'example-2',
      apiKey: CREDENTIAL,
      tested: true,
    })
  )
})

it('offers editable recommended models without forcing a preset', async () => {
  await openDeepseek()

  const modelField = screen.getByLabelText('Model ID')
  expect(modelField).toHaveAttribute('placeholder', 'deepseek-chat')
  expect(modelField).toHaveValue('deepseek-chat')
  fireEvent.focus(modelField)
  expect(await screen.findByRole('option', { name: 'deepseek-chat' })).toBeInTheDocument()
  expect(screen.getByRole('option', { name: 'deepseek-reasoner' })).toBeInTheDocument()

  fireEvent.change(modelField, { target: { value: 'manually-entered-model' } })
  expect(modelField).toHaveValue('manually-entered-model')
})

it('offers one to three editable Qwen candidates including qwen-plus', async () => {
  await renderSetup()
  await clickAndSettle(screen.getByRole('button', { name: 'Connect a model (API key required)' }))
  await clickAndSettle(
    await screen.findByRole('button', { name: 'Qwen · Alibaba Cloud Model Studio' })
  )

  for (const models of Object.values(recommendedSetupModels)) {
    expect(models.length).toBeGreaterThanOrEqual(1)
    expect(models.length).toBeLessThanOrEqual(3)
  }
  expect(recommendedSetupModels.dashscope).toContain('qwen-plus')
  const modelField = screen.getByLabelText('Model ID')
  expect(modelField).toHaveAttribute('placeholder', 'qwen-plus')
  fireEvent.focus(modelField)
  expect(await screen.findByRole('option', { name: 'qwen-plus' })).toBeInTheDocument()
  expect(screen.getByRole('option', { name: 'qwen-turbo' })).toBeInTheDocument()
  expect(screen.getByRole('option', { name: 'qwen-max' })).toBeInTheDocument()

  fireEvent.change(modelField, { target: { value: 'manual-qwen-id' } })
  expect(modelField).toHaveValue('manual-qwen-id')
})

it('explains the developer key plainly with a collapsed short detail', async () => {
  await openDeepseek()

  expect(
    screen.getByText(/pay-as-you-go developer key, not a membership account/)
  ).toBeInTheDocument()
  const summary = screen.getByText('What kind of key do I need?')
  const details = summary.closest('details')
  expect(details).not.toHaveAttribute('open')
  fireEvent.click(summary)
  expect(details).toHaveAttribute('open')
  expect(within(details as HTMLElement).getAllByRole('listitem')).toHaveLength(4)
})

it('uses the required plain-language Chinese key explanation with the same collapsed detail', async () => {
  await renderSetup()
  fireEvent.click(screen.getByRole('button', { name: '简体中文' }))
  await clickAndSettle(screen.getByRole('button', { name: '连接模型（需要 API Key）' }))
  await clickAndSettle(await screen.findByRole('button', { name: 'DeepSeek' }))

  expect(
    screen.getByText('这是按量计费的开发者密钥，不是网页版会员；DeepSeek/通义通常几元起。')
  ).toBeInTheDocument()
  const summary = screen.getByText('需要什么样的密钥？')
  const details = summary.closest('details')
  expect(details).not.toHaveAttribute('open')
  fireEvent.click(summary)
  expect(details).toHaveAttribute('open')
  expect(within(details as HTMLElement).getAllByRole('listitem')).toHaveLength(4)
})

it('tests and saves a custom OpenAI-compatible endpoint exactly as entered', async () => {
  const endpoint = await openCustomEndpoint()
  expect(endpoint).toHaveAttribute('placeholder', 'https://api.deepseek.com/v1')
  expect(screen.getByText('Most OpenAI-compatible endpoints end in /v1.')).toBeInTheDocument()
  fireEvent.change(endpoint, {
    target: { value: 'https://opencode.ai/zen/go/v1/' },
  })
  fireEvent.change(screen.getByLabelText('API key'), { target: { value: CREDENTIAL } })
  fireEvent.change(screen.getByLabelText('Model ID'), { target: { value: 'deepseek-v4.1-flash' } })
  await clickAndSettle(screen.getByRole('button', { name: 'Test connection' }))
  await clickAndSettle(await screen.findByRole('button', { name: 'Save and use this model' }))
  await screen.findByRole('heading', { name: 'What are you working toward?' })

  const endpointProvider = expect.objectContaining({
    binding: 'custom',
    base_url: 'https://opencode.ai/zen/go/v1/',
    api_format: 'openai_chat',
  })
  expect(mocks.testStudyModel).toHaveBeenCalledExactlyOnceWith(
    endpointProvider,
    'deepseek-v4.1-flash',
    CREDENTIAL
  )
  expect(mocks.connectStudyModel).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      provider: endpointProvider,
      model: 'deepseek-v4.1-flash',
      apiKey: CREDENTIAL,
      baseUrl: 'https://opencode.ai/zen/go/v1/',
      tested: true,
    })
  )
})

it('does not display credentials embedded in a custom endpoint', async () => {
  const endpoint = await openCustomEndpoint()

  fireEvent.change(endpoint, { target: { value: 'https://user:embedded@example.com/v1' } }) // pragma: allowlist secret
  expect(screen.getByText('Test destination: https://example.com/v1')).toBeInTheDocument()
  expect(screen.queryByText(/user:embedded/)).not.toBeInTheDocument()

  fireEvent.change(endpoint, { target: { value: '  https://user:embedded@example.com/v1  ' } }) // pragma: allowlist secret
  expect(screen.getByText('Test destination: https://example.com/v1')).toBeInTheDocument()
  expect(screen.queryByText(/user:embedded/)).not.toBeInTheDocument()

  fireEvent.change(endpoint, { target: { value: '//user:embedded@example.com/v1' } })
  expect(screen.getByText('Test destination: //example.com/v1')).toBeInTheDocument()
  expect(screen.queryByText(/user:embedded/)).not.toBeInTheDocument()

  fireEvent.change(endpoint, { target: { value: 'user:embedded@example.com/v1' } })
  expect(screen.getByText('Test destination: example.com/v1')).toBeInTheDocument()
  expect(screen.queryByText(/user:embedded/)).not.toBeInTheDocument()

  fireEvent.change(endpoint, {
    target: { value: `https://example.com/v1?api_key=${CREDENTIAL}&api-version=2025-01-01` },
  })
  expect(
    screen.getByText('Test destination: https://example.com/v1?api_key=&api-version=2025-01-01')
  ).toBeInTheDocument()
  expect(screen.queryByText(new RegExp(CREDENTIAL))).not.toBeInTheDocument()
})

it('lists installed local models as editable suggestions and can test one with no key', async () => {
  await renderSetup()
  fireEvent.click(screen.getByRole('button', { name: 'Connect a model (API key required)' }))
  fireEvent.click(await screen.findByRole('button', { name: 'LM Studio' }))
  expect(mocks.getLocalStudyModels).not.toHaveBeenCalled()
  await clickAndSettle(screen.getByRole('button', { name: 'Detect installed models' }))
  const localModel = screen.getByLabelText('Model ID')
  expect(localModel).toHaveValue('')
  fireEvent.focus(localModel)
  await clickAndSettle(await screen.findByRole('option', { name: 'local-example' }))
  expect(localModel).toHaveValue('local-example')

  const capability = screen.getByRole('checkbox', { name: 'This model supports tool calling' })
  expect(capability).not.toBeChecked()
  await clickAndSettle(screen.getByRole('button', { name: 'Test connection' }))
  const save = await screen.findByRole('button', { name: 'Save and use this model' })
  fireEvent.click(capability)
  await clickAndSettle(save)
  await screen.findByRole('heading', { name: 'What are you working toward?' })
  expect(mocks.testStudyModel).toHaveBeenCalledExactlyOnceWith(lmStudio, 'local-example', '')
  expect(mocks.connectStudyModel).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      provider: lmStudio,
      model: 'local-example',
      apiKey: '',
      localTools: true,
      tested: true,
    })
  )
})

const errorStatuses = [
  'auth_error',
  'model_not_found',
  'network_error',
  'timeout',
  'rate_limited',
  'invalid_url',
  'empty',
  'unsupported',
  'failed',
] as const satisfies readonly ConnectionStatus[]

it.each(errorStatuses)(
  'shows an actionable %s recovery without echoing credentials',
  async status => {
    mocks.testStudyModel.mockResolvedValueOnce({ status })
    await openDeepseek()
    await fillAndTestDeepseek()

    const alert = await screen.findByRole('alert')
    expect(within(alert).getByText('Next step')).toBeInTheDocument()
    expect(within(alert).getByText(setupCopy.en.statuses[status])).toBeInTheDocument()
    expect(
      within(alert).queryByText(new RegExp(`${CREDENTIAL}|Authorization`, 'i'))
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change provider' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'See samples first' })).toBeInTheDocument()
  }
)

it('uses the provider and sample exits shown with a connection error', async () => {
  mocks.testStudyModel.mockResolvedValueOnce({ status: 'network_error' })
  await openDeepseek()
  await fillAndTestDeepseek()
  await screen.findByRole('alert')

  await clickAndSettle(screen.getByRole('button', { name: 'Change provider' }))
  expect(
    await screen.findByRole('heading', { name: 'Choose how to connect a model' })
  ).toBeInTheDocument()

  await clickAndSettle(screen.getByRole('button', { name: 'See samples first' }))
  await waitFor(() => expect(mocks.router.replace).toHaveBeenCalledWith('/studio#studio-samples'))
})

it.each(['empty', 'unsupported'] as const)(
  'offers a clearly marked save-anyway exit for %s without changing the save contract',
  async status => {
    mocks.testStudyModel.mockResolvedValueOnce({ status })
    await openDeepseek()
    await fillAndTestDeepseek('candidate-model')

    const alert = await screen.findByRole('alert')
    const saveAnyway = within(alert).getByRole('button', {
      name: 'Save anyway (automatic test did not pass; retry later)',
    })
    expect(
      screen.queryByRole('button', { name: 'Save and use this model' })
    ).not.toBeInTheDocument()
    await clickAndSettle(saveAnyway)

    await screen.findByRole('heading', { name: 'What are you working toward?' })
    expect(mocks.connectStudyModel).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        provider: deepseek,
        model: 'candidate-model',
        apiKey: CREDENTIAL,
        tested: false,
      })
    )
  }
)

it('shows the required Chinese save-anyway exit and saves through the same contract', async () => {
  mocks.testStudyModel.mockResolvedValueOnce({ status: 'empty' })
  await renderSetup()
  fireEvent.click(screen.getByRole('button', { name: '简体中文' }))
  await clickAndSettle(screen.getByRole('button', { name: '连接模型（需要 API Key）' }))
  await clickAndSettle(await screen.findByRole('button', { name: 'DeepSeek' }))
  fireEvent.change(screen.getByLabelText('API 密钥'), { target: { value: CREDENTIAL } })
  fireEvent.change(screen.getByLabelText('模型 ID'), { target: { value: 'candidate-model' } })
  await clickAndSettle(screen.getByRole('button', { name: '测试连接' }))

  const alert = await screen.findByRole('alert')
  await clickAndSettle(
    within(alert).getByRole('button', { name: '仍保存配置（未通过自动测试，可稍后再试）' })
  )

  await screen.findByRole('heading', { name: '你现在主要想学什么？' })
  expect(mocks.connectStudyModel).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      provider: deepseek,
      model: 'candidate-model',
      apiKey: CREDENTIAL,
      tested: false,
    })
  )
})

const correctiveStatuses = [
  'auth_error',
  'model_not_found',
  'network_error',
  'timeout',
  'rate_limited',
  'invalid_url',
  'failed',
] as const

it.each(correctiveStatuses)('does not offer save-anyway for corrective %s', async status => {
  mocks.testStudyModel.mockResolvedValueOnce({ status })
  await openDeepseek()
  await fillAndTestDeepseek()

  const alert = await screen.findByRole('alert')
  expect(
    within(alert).queryByRole('button', {
      name: 'Save anyway (automatic test did not pass; retry later)',
    })
  ).not.toBeInTheDocument()
})

it('allows Today even when setup preferences fail to save', async () => {
  mocks.saveStudioSetup.mockRejectedValueOnce(new Error('Backend unavailable'))
  await renderSetup()
  await clickAndSettle(screen.getByRole('button', { name: 'See samples first (no model needed)' }))
  expect(await screen.findByRole('link', { name: 'Go to Today without saving' })).toHaveAttribute(
    'href',
    '/studio?setup=skip'
  )
  expect(mocks.testStudyModel).not.toHaveBeenCalled()
})

it('opens the final-step picker directly and reuses the import request on upload retry', async () => {
  mocks.importFirst.mockRejectedValueOnce(new Error('Network unavailable'))
    .mockResolvedValueOnce({ course: { id: 'imported' }, material: { id: 'material-1' } })
  await openDeepseek()
  await fillAndTestDeepseek()
  await clickAndSettle(screen.getByRole('button', { name: 'Save and use this model' }))
  await clickAndSettle(screen.getByRole('button', { name: 'Keep up with a course' }))
  await clickAndSettle(screen.getByRole('button', { name: 'Continue' }))

  const picker = screen.getByLabelText('Choose courseware file')
  const open = vi.spyOn(picker, 'click')
  fireEvent.click(screen.getByRole('button', { name: 'Import my first material' }))
  expect(open).toHaveBeenCalledTimes(1)
  fireEvent.change(picker, { target: { files: [] } })
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  for (const file of [
    new File(['%PDF'], '.pdf'),
    new File([new Uint8Array(26_214_401)], 'too-large.pdf'),
  ]) {
    fireEvent.change(picker, { target: { files: [file] } })
    expect(screen.getByRole('alert')).toBeVisible()
  }
  expect(mocks.saveStudioSetup).not.toHaveBeenCalled()
  expect(mocks.importFirst).not.toHaveBeenCalled()
  expect(mocks.upload).not.toHaveBeenCalled()
  expect(mocks.router.replace).not.toHaveBeenCalled()

  const file = new File(['Readable handout'], 'Physics.txt')
  fireEvent.change(picker, { target: { files: [file] } })
  const retry = await screen.findByRole('button', { name: 'Retry upload' })
  expect(mocks.saveStudioSetup).toHaveBeenCalledExactlyOnceWith('en', 'course')
  expect(mocks.importFirst).toHaveBeenCalledExactlyOnceWith(file, expect.objectContaining({ name: 'Physics' }), expect.any(String))
  expect(mocks.router.replace).not.toHaveBeenCalled()
  await clickAndSettle(retry)
  expect(mocks.importFirst).toHaveBeenCalledTimes(2)
  expect(mocks.importFirst.mock.calls[1]).toEqual(mocks.importFirst.mock.calls[0])
  expect(mocks.upload).not.toHaveBeenCalled()
  expect(mocks.connectStudyModel).toHaveBeenCalledTimes(1)
  expect(mocks.saveStudioSetup).toHaveBeenCalledTimes(1)
  expect(mocks.router.replace).toHaveBeenCalledExactlyOnceWith('/courses/imported?material=material-1')
})

it('lands on the existing canvas in a fresh workspace under model setup v1', async () => {
  render(
    <StudioSetupEntry>
      <p>Today content</p>
    </StudioSetupEntry>
  )
  expect(await screen.findByText('Today content')).toBeVisible()
  expect(mocks.router.replace).not.toHaveBeenCalled()
})

it('opens the guide automatically only in a fresh workspace when the v1 flag is off', async () => {
  mocks.modelSetupV1Enabled.mockReturnValue(false)
  const view = render(
    <StudioSetupEntry>
      <p>Today content</p>
    </StudioSetupEntry>
  )
  await waitFor(() => expect(mocks.router.replace).toHaveBeenCalledExactlyOnceWith('/studio/setup'))
  view.unmount()
  mocks.router.replace.mockClear()
  mocks.listCourses.mockResolvedValue([{ id: 'existing-course' }])
  render(
    <StudioSetupEntry>
      <p>Today content</p>
    </StudioSetupEntry>
  )
  expect(await screen.findByText('Today content')).toBeVisible()
  expect(mocks.router.replace).not.toHaveBeenCalled()
})


it('reuses a matching saved connection in the manual guide without asking for the key again', async () => {
  const connection: ModelSetupConnection = {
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
  }
  mocks.getModelSetup.mockResolvedValue({
    enabled: true,
    can_configure: true,
    status: 'verified',
    active: null,
    providers: [deepseek, dashscope, lmStudio, custom],
    connections: [connection],
  })
  mocks.testSavedStudyModel.mockResolvedValue({ status: 'connected' })
  mocks.connectStudyModel.mockImplementation(async () => {
    const result = {
      saved: true,
      connection_id: 'conn-1',
      profile_id: 'llm-conn-1',
      model_id: 'model-1',
      model: 'deepseek-chat',
      reused_connection: true,
      reused_profile: true,
      verification: 'verified',
      checked_at: null,
    }
    mocks.getModelSetup.mockResolvedValue({
      enabled: true,
      can_configure: true,
      status: 'verified',
      active: {
        profile_id: result.profile_id,
        model_id: result.model_id,
        profile_name: 'Study',
        model_name: result.model,
        model: result.model,
        provider: 'deepseek',
        provider_label: 'DeepSeek',
        credential_configured: true,
        is_local: false,
        verification: 'verified',
        checked_at: null,
      },
      providers: [deepseek, dashscope, lmStudio, custom],
      connections: [connection],
    })
    return result
  })
  await openDeepseek()
  expect(screen.getByRole('group', { name: 'Use a saved connection' })).toBeInTheDocument()
  expect(screen.queryByLabelText('API key')).not.toBeInTheDocument()
  expect(
    screen.getByText('Uses the key saved on the server; it is never shown here.')
  ).toBeInTheDocument()
  expect(screen.getByLabelText('Model ID')).toHaveValue('deepseek-chat')
  await clickAndSettle(screen.getByRole('button', { name: 'Test connection' }))
  await clickAndSettle(await screen.findByRole('button', { name: 'Save and use this model' }))
  await screen.findByRole('heading', { name: 'What are you working toward?' })
  expect(mocks.testStudyModel).not.toHaveBeenCalled()
  expect(mocks.testSavedStudyModel).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      model: 'deepseek-chat',
      baseUrl: 'https://api.deepseek.com',
      connectionId: 'conn-1',
      recordStatus: false,
    })
  )
  expect(mocks.connectStudyModel).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      connectionId: 'conn-1',
      apiKey: undefined,
      tested: true,
    })
  )
})

it('keeps the legacy setup flow and saved-config readback behind the v1 flag', async () => {
  mocks.modelSetupV1Enabled.mockReturnValue(false)
  await openDeepseek()
  expect(screen.getByLabelText('Model ID')).toHaveValue('')
  await fillAndTestDeepseek()
  await clickAndSettle(await screen.findByRole('button', { name: 'Save and use this model' }))
  await screen.findByRole('heading', { name: 'What are you working toward?' })
  expect(mocks.saveStudyModel).toHaveBeenCalledExactlyOnceWith(
    deepseek,
    'example-1',
    CREDENTIAL,
    expect.any(String),
    undefined
  )
  expect(mocks.connectStudyModel).not.toHaveBeenCalled()
  expect(mocks.getModelSetup).not.toHaveBeenCalled()
})
