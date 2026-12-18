import type { ApiFormat } from '@/lib/model-catalog-types'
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
  offline_trial?: boolean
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

export const STUDIO_SETUP_PATH = '/api/settings/studio-setup'

export async function setupRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetch(apiUrl(path), { ...init, cache: 'no-store' })
  // Do not reuse the response body in errors. A provider response or a validation
  // error could contain the submitted credentials.
  if (!response.ok) throw new Error(`Setup request: HTTP ${response.status}`)
  return response.json()
}

export function getStudioSetup(signal?: AbortSignal): Promise<StudioSetupState> {
  return setupRequest(STUDIO_SETUP_PATH, { signal })
}

export type ModelSetupStatus =
  | 'not_configured'
  | 'saved_unverified'
  | 'verified'
  | 'connection_failed'
  | 'permission_denied'
  | 'read_failed'

export type ModelSetupVerification = 'verified' | 'failed' | 'unverified'

export interface ModelSetupActive {
  profile_id: string
  model_id: string
  profile_name: string
  model_name: string
  model: string
  provider: string
  provider_label: string
  credential_configured: boolean
  is_local: boolean
  supports_vision?: boolean
  verification: ModelSetupVerification
  checked_at: string | null
  connection_id?: string
  can_test?: boolean
}

export interface ModelSetupConnection {
  id: string
  kind: 'connection' | 'profile'
  connection_id: string | null
  profile_id: string | null
  name: string
  provider: string
  provider_label: string
  base_url: string
  api_format: string
  local: boolean
  has_key: boolean
  credential_configured: boolean
  verification: ModelSetupVerification
  checked_at: string | null
  models: { id: string; model: string; name: string }[]
}

export interface ModelSetupState {
  offline_trial?: boolean
  enabled: boolean
  can_configure: boolean
  status: ModelSetupStatus
  active: ModelSetupActive | null
  providers: SetupProvider[]
  connections: ModelSetupConnection[]
}

export interface ConnectStudyModelInput {
  provider: SetupProvider
  model: string
  apiKey?: string
  baseUrl?: string
  connectionId?: string
  profileId?: string
  localTools?: boolean
  name?: string
  tested?: boolean
}

export interface ConnectStudyModelResult {
  saved: boolean
  connection_id: string | null
  profile_id: string
  model_id: string
  model: string
  reused_connection: boolean
  reused_profile: boolean
  verification: ModelSetupVerification
  checked_at: string | null
}

export { modelSetupV1Enabled } from './model-setup-flag'

export function getModelSetup(signal?: AbortSignal): Promise<ModelSetupState> {
  return setupRequest('/api/settings/model-setup', { signal })
}
