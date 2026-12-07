import type { ApiFormat, CatalogProfile } from '@/lib/model-catalog-types'
import { apiFetch, apiUrl } from '@/shared/api/client'

export type SetupLanguage = 'zh' | 'en'
export type StudyIntent = 'course' | 'exam' | 'goal'
export type LocalSetupProvider = 'ollama' | 'lm_studio'

export interface SetupProvider {
  binding: string
  label: string
  base_url: string
  api_format: ApiFormat
  local: boolean
}

export interface StudioSetupState {
  completed: boolean
  configured: boolean
  intent: StudyIntent | null
  providers: SetupProvider[]
}

export type ConnectionStatus =
  | 'connected'
  | 'auth_error'
  | 'model_not_found'
  | 'network_error'
  | 'rate_limited'
  | 'timeout'
  | 'empty'
  | 'unsupported'
  | 'invalid_url'
  | 'failed'

const PATH = '/api/settings/studio-setup'

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetch(apiUrl(path), { ...init, cache: 'no-store' })
  // Do not reuse the response body in errors. A provider response or a validation
  // error could contain the submitted credentials.
  if (!response.ok) throw new Error(`Setup request: HTTP ${response.status}`)
  return response.json()
}

function writeJson(method: 'POST' | 'PUT', body: object): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

export function getStudioSetup(signal?: AbortSignal): Promise<StudioSetupState> {
  return request(PATH, { signal })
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
