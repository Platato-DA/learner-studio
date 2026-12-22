import { render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import DataMigrationSettingsSection from '@/features/settings/sections/DataMigrationSettingsSection'

const state = vi.hoisted(() => ({ language: 'zh' }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: state.language } }),
}))
vi.mock('@/hooks/useChatWorkspaces', () => ({ useChatWorkspaces: () => ({ workspaces: [] }) }))
vi.mock('@/features/settings/components/LocalDataDirectory', () => ({ default: () => null }))
vi.mock('@/features/settings/components/LearningDataDelete', () => ({ default: () => null }))
vi.mock('@/lib/workspace-scope', () => ({ activeWorkspaceId: () => 'ws-1' }))
vi.mock('@/lib/api', () => ({
  apiUrl: (path: string) => path,
  apiFetch: vi.fn(async (url: string) => ({
    ok: true,
    json: async () => url.includes('/operations')
      ? { operations: [] }
      : { features: [], historical: [], session_backend: 'sqlite' },
  })),
}))

afterEach(() => { state.language = 'zh' })

it('states the local-only API key and scanned-photo promises in Chinese', async () => {
  state.language = 'zh'
  render(<DataMigrationSettingsSection />)
  expect(await screen.findByText('API 密钥仅加密保存在本机，不会上传到第三方，也不会发往变更后的其他地址。')).toBeVisible()
  expect(screen.getByText('扫描件和图片原件仅保存在本机；只有在你主动点击确认单页视觉读图后，才会把该页图像发送给所选模型。')).toBeVisible()
})

it('states the same API key and scanned-photo promises in English', async () => {
  state.language = 'en'
  render(<DataMigrationSettingsSection />)
  expect(await screen.findByText('API keys are encrypted and kept only on this device. They are never uploaded to third parties or sent to a changed address.')).toBeVisible()
  expect(screen.getByText('Scanned pages and image originals stay only on this device. A page image is sent to your selected model only after you explicitly confirm reading that single page with a vision model.')).toBeVisible()
})
