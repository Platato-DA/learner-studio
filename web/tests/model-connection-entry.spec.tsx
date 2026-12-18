import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import type { ComponentProps } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import LlmGuidanceBar from '@/components/access/LlmGuidanceBar'
import StudyPageWorkspace from '@/features/learner-studio/StudyPageWorkspace'
import { OnDemandModelConnection } from '@/features/learner-studio/OnDemandModelConnection'

const fixture = vi.hoisted(() => ({
  query: new URLSearchParams('course=math&material=notes&page=2&dt_workspace=seminar'),
  setup: vi.fn(), create: vi.fn(), replace: vi.fn(), load: vi.fn(),
  ready: Promise.withResolvers<void>(),
}))
vi.mock('next/link', () => ({
  default: ({ href, children }: ComponentProps<'a'>) => <a href={href}>{children}</a>,
}))
vi.mock('next/navigation', () => ({
  useSearchParams: () => fixture.query, usePathname: () => '/studio/study',
  useRouter: () => ({ replace: fixture.replace }),
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (s: string) => s, i18n: { language: 'en' } }) }))
vi.mock('@/components/access/CapabilityAccessContext', () => ({
  useCapabilityAccess: () => ({ loading: false, hasLlm: false }),
}))
vi.mock('@/components/common/MarkdownRenderer', () => ({ default: () => null }))
vi.mock('@/lib/studio-study-api', async load => ({
  ...await load<typeof import('@/lib/studio-study-api')>(), createStudyPage: fixture.create,
}))
vi.mock('@/lib/studio-setup-api', async load => ({
  ...await load<typeof import('@/lib/studio-setup-api')>(), getModelSetup: fixture.setup,
}))
vi.mock('@/features/learner-studio/ModelConnectionCard', async () => {
  fixture.load()
  await fixture.ready.promise
  return {
    ModelConnectionCard: ({ onConnected }: { onConnected: () => void }) =>
      <button onClick={onConnected}>Complete readback</button>,
  }
})

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  vi.clearAllMocks()
})

it('loads only on intent and discards late completion after Escape', async () => {
  const close = vi.fn(), connected = vi.fn()
  const view = render(<LlmGuidanceBar />)
  expect(fixture.load).not.toHaveBeenCalled()
  view.rerender(<OnDemandModelConnection onClose={close} onConnected={connected} />)
  const dialog = screen.getByRole('dialog', { name: 'Connect your learning assistant' })
  expect(within(dialog).getByRole('status')).toHaveTextContent('Loading connection panel')
  expect(dialog).toContainElement(document.activeElement as HTMLElement)
  await vi.waitFor(() => expect(fixture.load).toHaveBeenCalledTimes(1))
  fireEvent.keyDown(dialog, { key: 'Escape' })
  expect(close).toHaveBeenCalledTimes(1)
  view.unmount()
  await act(async () => { fixture.ready.resolve() })
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(connected).not.toHaveBeenCalled()
})

it('shares one scoped card between guidance and generation, then waits for fresh consent', async () => {
  fixture.ready.resolve()
  fixture.setup.mockResolvedValueOnce({ status: 'not_configured' }).mockResolvedValue({ status: 'verified' })
  fixture.create.mockReturnValue(new Promise(() => {}))
  render(<><LlmGuidanceBar /><StudyPageWorkspace /></>)
  const bar = screen.getByTestId('llm-guidance-bar')
  expect(within(bar).getByRole('link', { name: '先看示例' })).toHaveAttribute('href', expect.stringContaining('/studio?examples=1'))
  expect(within(bar).queryByRole('link', { name: '去配置' })).toBeNull()
  const button = within(bar).getByRole('button', { name: 'Connect' })
  button.focus()
  fireEvent.click(button)
  fireEvent.click(button)
  await screen.findByText('Complete readback')
  expect(screen.getAllByRole('dialog')).toHaveLength(1)
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
  await vi.waitFor(() => expect(button).toHaveFocus())
  const generate = screen.getByRole('button', { name: 'Generate study page' })
  act(() => { generate.click(); generate.click() })
  fireEvent.click(await screen.findByText('Complete readback'))
  expect(fixture.setup).toHaveBeenCalledTimes(1)
  expect(screen.queryByTestId('llm-guidance-bar')).toBeNull()
  expect(screen.getByText(/Confirm generation again/)).toBeVisible()
  expect(fixture.create).not.toHaveBeenCalled()
  expect(fixture.replace).not.toHaveBeenCalled()
  fireEvent.click(generate)
  await vi.waitFor(() => expect(fixture.create).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
    course_id: 'math', source: expect.objectContaining({ kind: 'page', material_id: 'notes', page: 2 }),
  }), 'seminar'))
})

it('retains the legacy scoped link with v1 disabled', () => {
  vi.stubEnv('NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1', '0')
  render(<><LlmGuidanceBar /><StudyPageWorkspace /></>)
  const bar = screen.getByTestId('llm-guidance-bar')
  expect(within(bar).getByRole('link', { name: '去配置' })).toHaveAttribute('href', expect.stringContaining('/settings/llm'))
  expect(screen.queryByRole('dialog')).toBeNull()
})
