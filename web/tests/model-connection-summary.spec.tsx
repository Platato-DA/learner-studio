import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ModelConnectionSummary from '@/components/settings/ModelConnectionSummary'
import type { ConnectStudyModelResult, ModelSetupState, SetupProvider } from '@/lib/studio-setup-api'

const fixture = vi.hoisted(() => ({
  locale: 'en',
  enabled: true,
  getModelSetup: vi.fn(),
  testSavedStudyModel: vi.fn(),
  reloadSettings: vi.fn(),
  dialogState: null as ModelSetupState | null,
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: fixture.locale, resolvedLanguage: fixture.locale },
  }),
}))
vi.mock('@/features/settings/store/SettingsStore', () => ({
  useSettings: () => ({ reloadSettings: fixture.reloadSettings }),
}))
vi.mock('@/lib/model-connection-api', () => ({
  getModelSetup: fixture.getModelSetup,
  testSavedStudyModel: fixture.testSavedStudyModel,
  modelSetupV1Enabled: () => fixture.enabled,
}))
vi.mock('@/features/learner-studio/ModelConnectionCard', () => ({
  ModelConnectionDialog: ({
    open,
    onClose,
    onConnected,
  }: {
    open: boolean
    onClose: () => void
    onConnected?: (result: ConnectStudyModelResult, state: ModelSetupState) => void | Promise<void>
  }) =>
    open ? (
      <div data-testid="connection-dialog">
        <button type="button" onClick={onClose}>
          Close dialog
        </button>
        <button
          type="button"
          disabled={!onConnected}
          onClick={() =>
            void onConnected?.(
              {
                saved: true,
                connection_id: 'conn-1',
                profile_id: 'llm-conn-1',
                model_id: 'model-1',
                model: 'deepseek-chat',
                reused_connection: true,
                reused_profile: true,
                verification: 'verified',
                checked_at: null,
              },
              fixture.dialogState ?? state('not_configured')
            )
          }
        >
          Finish dialog
        </button>
      </div>
    ) : null,
}))
vi.mock('@/components/settings/shared', () => ({
  SettingSection: ({ title, children }: { title: string; children: React.ReactNode }) => (
    <section>
      <h2>{title}</h2>
      {children}
    </section>
  ),
}))

const deepseek: SetupProvider = {
  binding: 'deepseek',
  label: 'DeepSeek',
  base_url: 'https://api.deepseek.com',
  api_format: 'openai_chat',
  local: false,
}

function state(
  status: ModelSetupState['status'],
  changes: Partial<ModelSetupState> = {}
): ModelSetupState {
  return {
    enabled: true,
    can_configure: true,
    status,
    active: null,
    providers: [deepseek],
    connections: [],
    ...changes,
  }
}

function active(changes: Partial<NonNullable<ModelSetupState['active']>> = {}) {
  return {
    profile_id: 'llm-conn-1',
    model_id: 'model-1',
    profile_name: 'Study',
    model_name: 'deepseek-chat',
    model: 'deepseek-chat',
    provider: 'deepseek',
    provider_label: 'DeepSeek',
    credential_configured: true,
    is_local: false,
    verification: 'unverified' as const,
    checked_at: null,
    connection_id: 'conn-1',
    can_test: true,
    ...changes,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  fixture.locale = 'en'
  fixture.enabled = true
  fixture.dialogState = null
  fixture.getModelSetup.mockResolvedValue(state('not_configured'))
  fixture.testSavedStudyModel.mockResolvedValue({ status: 'connected' })
  fixture.reloadSettings.mockResolvedValue(undefined)
})

describe('ModelConnectionSummary', () => {
  it('summarizes an unconfigured model with one connect action and no secret fields', async () => {
    render(<ModelConnectionSummary />)
    await waitFor(() =>
      expect(document.querySelector('[data-model-summary-status-label="not_configured"]')).toHaveTextContent(
        'No model connected'
      )
    )
    expect(screen.getByText('Current model')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Connect learning assistant' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Test connection/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.getByText('No model is connected yet. Connect one when you need AI help; you can keep reading handouts or try practice examples.')).toBeInTheDocument()
  })

  it.each([
    ['saved_unverified', 'Saved, not verified yet'],
    ['verified', 'Verified'],
    ['connection_failed', 'Connection failed'],
    ['not_configured', 'No model connected'],
  ] as const)('shows the %s status', async (status, label) => {
    fixture.getModelSetup.mockResolvedValue(
      state(status, {
        active: status === 'not_configured' ? null : active({ verification: status === 'connection_failed' ? 'failed' : status === 'verified' ? 'verified' : 'unverified' }),
      })
    )
    render(<ModelConnectionSummary />)
    await waitFor(() =>
      expect(document.querySelector(`[data-model-summary-status-label="${status}"]`)).toHaveTextContent(
        label
      )
    )
    if (status === 'not_configured') {
      expect(screen.getByRole('button', { name: 'Connect learning assistant' })).toBeInTheDocument()
    } else {
      expect(screen.getByText('DeepSeek · deepseek-chat')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Change connection' })).toBeInTheDocument()
    }
  })

  it('distinguishes permission denied without offering configuration controls', async () => {
    fixture.getModelSetup.mockResolvedValue(
      state('permission_denied', {
        can_configure: false,
        active: active({ can_test: false }),
      })
    )
    render(<ModelConnectionSummary />)
    expect(await screen.findByText('Not permitted')).toBeInTheDocument()
    expect(screen.getByText('This account cannot use or change model connections; a model is assigned by an administrator.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Change connection' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Connect learning assistant' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Test connection|Test again/ })).not.toBeInTheDocument()
  })

  it('shows a read failure state with retry and keeps saved settings untouched', async () => {
    fixture.getModelSetup
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(state('verified', { active: active({ verification: 'verified' }) }))
    render(<ModelConnectionSummary />)
    expect(await screen.findByText('Could not read status')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Could not read the connection status right now. Your saved settings are unaffected; you can retry.'
    )
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    })
    expect(await screen.findByText('Verified')).toBeInTheDocument()
  })

  it('tests a saved connection only on click, once, then re-reads status and refreshes', async () => {
    let resolveTest!: (value: { status: string }) => void
    fixture.getModelSetup
      .mockResolvedValueOnce(state('saved_unverified', { active: active() }))
      .mockResolvedValueOnce(state('verified', { active: active({ verification: 'verified' }) }))
    fixture.testSavedStudyModel.mockReturnValueOnce(
      new Promise(resolve => {
        resolveTest = resolve
      })
    )
    render(<ModelConnectionSummary />)
    const button = await screen.findByRole('button', { name: 'Test connection' })
    expect(fixture.testSavedStudyModel).not.toHaveBeenCalled()
    await act(async () => {
      fireEvent.click(button)
      fireEvent.click(button)
    })
    expect(fixture.testSavedStudyModel).toHaveBeenCalledTimes(1)
    expect(fixture.testSavedStudyModel).toHaveBeenCalledWith({
      provider: deepseek,
      model: 'deepseek-chat',
      connectionId: 'conn-1',
      profileId: undefined,
      recordStatus: true,
    })
    await act(async () => {
      resolveTest({ status: 'connected' })
    })
    expect(await screen.findByText('Connection test passed.')).toBeInTheDocument()
    expect(screen.getByText('Verified')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Test again' })).toBeInTheDocument()
  })

  it('uses the saved profile id for a legacy connection and reports a failed test without dropping it', async () => {
    fixture.getModelSetup
      .mockResolvedValueOnce(
        state('connection_failed', {
          active: active({ connection_id: undefined, profile_id: 'llm-legacy', verification: 'failed' }),
        })
      )
      .mockResolvedValueOnce(
        state('connection_failed', {
          active: active({ connection_id: undefined, profile_id: 'llm-legacy', verification: 'failed' }),
        })
      )
    fixture.testSavedStudyModel.mockResolvedValue({ status: 'auth_error' })
    render(<ModelConnectionSummary />)
    const button = await screen.findByRole('button', { name: 'Test connection' })
    await act(async () => {
      fireEvent.click(button)
    })
    expect(fixture.testSavedStudyModel).toHaveBeenCalledWith({
      provider: deepseek,
      model: 'deepseek-chat',
      connectionId: undefined,
      profileId: 'llm-legacy',
      recordStatus: true,
    })
    expect(await screen.findByText(/Connection test failed:/)).toBeInTheDocument()
    expect(screen.getByText('DeepSeek · deepseek-chat')).toBeInTheDocument()
  })

  it('opens the shared connection dialog and reloads settings after connecting', async () => {
    const fresh = state('verified', { active: active({ verification: 'verified' }) })
    fixture.dialogState = fresh
    render(<ModelConnectionSummary />)
    await screen.findByRole('button', { name: 'Connect learning assistant' })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Connect learning assistant' }))
    })
    expect(screen.getByTestId('connection-dialog')).toBeInTheDocument()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Finish dialog' }))
    })
    await waitFor(() => expect(fixture.reloadSettings).toHaveBeenCalledTimes(1))
    expect(screen.queryByTestId('connection-dialog')).not.toBeInTheDocument()
    expect(screen.getByText('Verified')).toBeInTheDocument()
  })

  it('renders Chinese status copy and hides itself when the v1 flag is off', async () => {
    fixture.locale = 'zh'
    fixture.getModelSetup.mockResolvedValue(state('saved_unverified', { active: active() }))
    const view = render(<ModelConnectionSummary />)
    expect(await screen.findByText('已保存，尚未验证')).toBeInTheDocument()
    expect(screen.getByText('当前模型')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '更换连接' })).toBeInTheDocument()
    view.unmount()
    fixture.enabled = false
    fixture.getModelSetup.mockClear()
    const hidden = render(<ModelConnectionSummary />)
    expect(hidden.container).toBeEmptyDOMElement()
    expect(fixture.getModelSetup).not.toHaveBeenCalled()
  })
})
