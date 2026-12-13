import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { CapabilityAccessProvider } from '@/components/access/CapabilityAccessContext'
import LlmGuidanceBar from '@/components/access/LlmGuidanceBar'

const fixture = vi.hoisted(() => ({
  settings: vi.fn(),
  options: vi.fn(),
  pathname: { current: '/chat' },
}))
vi.mock('@/lib/api', async load => ({ ...(await load<typeof import('@/lib/api')>()), apiFetch: fixture.settings }))
vi.mock('@/lib/llm-options', async load => ({ ...(await load<typeof import('@/lib/llm-options')>()), listLLMOptions: fixture.options }))
vi.mock('@/lib/auth', async load => ({ ...(await load<typeof import('@/lib/auth')>()), fetchAuthStatus: async () => ({ enabled: false, authenticated: false }) }))
vi.mock('next/navigation', async load => ({
  ...(await load<typeof import('next/navigation')>()),
  usePathname: () => fixture.pathname.current,
}))
vi.mock('react-i18next', async load => ({ ...(await load<typeof import('react-i18next')>()), useTranslation: () => ({ t: (text: string) => text, i18n: { language: 'en', resolvedLanguage: 'en' } }) }))

afterEach(() => cleanup())

async function renderBar() {
  await act(async () => { render(<CapabilityAccessProvider><LlmGuidanceBar /></CapabilityAccessProvider>) })
}

function noModel() {
  fixture.settings.mockResolvedValue({ ok: true, json: async () => ({}) })
  fixture.options.mockResolvedValue({ active: null, active_configured: false, options: [] })
}

it('keeps the full-width banner off the studio home first screen', async () => {
  noModel()
  fixture.pathname.current = '/studio'
  await renderBar()
  expect(screen.queryByTestId('llm-guidance-bar')).toBeNull()
})

it('still shows the banner on another learning route when no model is connected', async () => {
  noModel()
  fixture.pathname.current = '/chat'
  await renderBar()
  expect(screen.queryByTestId('llm-guidance-bar')).toHaveTextContent('尚未连接模型')
})
