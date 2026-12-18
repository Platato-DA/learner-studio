import type { CatalogProfile } from '@/lib/model-catalog-types'
import {
  STUDIO_SETUP_PATH as PATH, setupRequest as request,
  type ConnectionStatus, type ConnectStudyModelInput, type ConnectStudyModelResult,
  type LocalSetupProvider, type ModelSetupState, type SetupLanguage, type SetupProvider, type StudyIntent,
} from './studio-setup-api'

export * from './studio-setup-api'

function writeJson(method: 'POST' | 'PUT', body: object): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

export function saveStudioSetup(language: SetupLanguage | null, intent: StudyIntent | null) {
  return request<{ completed: boolean }>(PATH, writeJson('PUT', { language, intent }))
}

export function getLocalStudyModels(
  signal?: AbortSignal
): Promise<Record<LocalSetupProvider, string[]>> {
  return request(`${PATH}/local-models`, { signal })
}

function setupBaseUrl(provider: SetupProvider) {
  return provider.base_url.trim().replace(/\/+$/, '')
}

export function testStudyModel(provider: SetupProvider, model: string, apiKey: string) {
  return request<{ status: ConnectionStatus }>(
    `${PATH}/test`,
    writeJson('POST', {
      binding: provider.binding,
      model,
      api_key: apiKey,
      base_url: setupBaseUrl(provider),
    })
  )
}

export function saveStudyModel(
  provider: SetupProvider,
  model: string,
  apiKey: string,
  profileId: string,
  localTools?: boolean
) {
  const profile: CatalogProfile = {
    id: profileId,
    name: provider.label,
    binding: provider.binding,
    base_url: setupBaseUrl(provider),
    api_format: provider.api_format,
    api_key: apiKey,
    api_version: '',
    models: [
      {
        id: 'study-model',
        name: model,
        model,
        ...(provider.local && { capabilities: { tools: localTools === true } }),
      },
    ],
  }
  return request(
    '/api/settings/apply/provider',
    writeJson('POST', {
      service: 'llm',
      profile,
      activate: true,
      active_model_id: profile.models[0].id,
    })
  )
}

/** Select a saved account and its model together. Brand alone is ambiguous. */
export function savedSetupChoice(state: ModelSetupState | null, provider: SetupProvider) {
  const active = state?.active
  const candidates = (state?.connections ?? []).filter(
    row => row.provider === provider.binding && row.api_format === provider.api_format
  )
  const preferred = candidates.find(row => active && (active.connection_id
    ? row.connection_id === active.connection_id
    : row.profile_id === active.profile_id))
  const base = provider.binding === 'custom'
    ? preferred?.base_url ?? (candidates.length === 1 ? candidates[0].base_url : '')
    : provider.base_url
  const same = candidates.filter(row => row.base_url.replace(/\/+$/, '') === base.replace(/\/+$/, ''))
  const saved = preferred && same.includes(preferred)
    ? preferred
    : active?.provider !== provider.binding && same.length === 1 ? same[0] : undefined
  return {
    base,
    saved,
    model: saved && saved === preferred ? active?.model : saved?.models[0]?.model,
  }
}

export function connectStudyModel(input: ConnectStudyModelInput) {
  const baseUrl = input.baseUrl ?? input.provider.base_url.trim().replace(/\/+$/, '')
  return request<ConnectStudyModelResult>(
    `${PATH}/connect`,
    writeJson('POST', {
      binding: input.provider.binding,
      model: input.model,
      api_key: input.apiKey ?? '',
      base_url: baseUrl,
      api_format: input.provider.api_format || 'openai_chat',
      connection_id: input.connectionId,
      profile_id: input.profileId,
      local_tools: input.localTools,
      require_verified: input.tested === true,
    })
  )
}

export function testSavedStudyModel(input: {
  provider: SetupProvider
  model: string
  baseUrl?: string
  connectionId?: string
  profileId?: string
  recordStatus?: boolean
}) {
  return request<{ status: ConnectionStatus }>(
    `${PATH}/test`,
    writeJson('POST', {
      binding: input.provider.binding,
      model: input.model,
      base_url: input.baseUrl ?? input.provider.base_url.trim().replace(/\/+$/, ''),
      connection_id: input.connectionId,
      profile_id: input.profileId,
      api_format: input.provider.api_format,
      record_status: input.recordStatus === true,
    })
  )
}
