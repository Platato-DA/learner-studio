import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { CapabilityAccessProvider } from '@/components/access/CapabilityAccessContext'
import LlmGuidanceBar from '@/components/access/LlmGuidanceBar'

const fixture = vi.hoisted(() => ({
  settings: vi.fn(),
  options: vi.fn(),
  samples: vi.fn(),
  pathname: { current: '/chat' },
}))
vi.mock('@/lib/sample-spaces-api', () => ({ listSampleSpaces: fixture.samples }))
vi.mock('@/lib/api', async load => ({ ...(await load<typeof import('@/lib/api')>()), apiFetch: fixture.settings }))
vi.mock('@/lib/llm-options', async load => ({ ...(await load<typeof import('@/lib/llm-options')>()), listLLMOptions: fixture.options }))
vi.mock('@/lib/auth', async load => ({ ...(await load<typeof import('@/lib/auth')>()), fetchAuthStatus: async () => ({ enabled: false, authenticated: false }) }))
vi.mock('next/navigation', async load => ({
  ...(await load<typeof import('next/navigation')>()),
  usePathname: () => fixture.pathname.current,
}))
vi.mock('react-i18next', async load => ({ ...(await load<typeof import('react-i18next')>()), useTranslation: () => ({ t: (text: string) => text, i18n: { language: 'en', resolvedLanguage: 'en' } }) }))

afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.clearAllMocks() })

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

it('still shows the legacy chat banner when v1 is off', async () => {
  vi.stubEnv('NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1', '0')
  noModel()
  fixture.pathname.current = '/chat'
  await renderBar()
  expect(screen.queryByTestId('llm-guidance-bar')).toHaveTextContent('尚未连接模型')
})

it.each(['/chat', '/chat/existing'])('leaves setup to the composer on %s', async path => {
  noModel()
  fixture.pathname.current = path
  await renderBar()
  expect(screen.queryByTestId('llm-guidance-bar')).toBeNull()
  expect(fixture.samples).not.toHaveBeenCalled()
})

it('does not flash setup on samples or carry a regular course lookup into a new course', async () => {
  noModel()
  const pending = Promise.withResolvers<{ course_id: string }[]>()
  fixture.samples.mockReturnValueOnce(pending.promise).mockResolvedValue([{ course_id: 'sample' }])
  fixture.pathname.current = '/courses/previous'
  const tree = () => <CapabilityAccessProvider><LlmGuidanceBar /></CapabilityAccessProvider>
  let view!: ReturnType<typeof render>
  await act(async () => { view = render(tree()) })
  expect(fixture.samples).toHaveBeenCalledOnce()
  expect(screen.queryByTestId('llm-guidance-bar')).toBeNull()
  fixture.pathname.current = '/courses/sample'
  await act(async () => view.rerender(tree()))
  await act(async () => pending.resolve([]))
  expect(screen.queryByTestId('llm-guidance-bar')).toBeNull()
  fixture.pathname.current = '/courses/regular'
  await act(async () => view.rerender(tree()))
  expect(screen.getByTestId('llm-guidance-bar')).toHaveTextContent('尚未连接模型')
})
