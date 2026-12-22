import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import fc from 'fast-check'
import { afterEach, expect, it, vi } from 'vitest'
import { CapabilityAccessProvider, useCapabilityAccess } from '@/components/access/CapabilityAccessContext'
import LlmGuidanceBar from '@/components/access/LlmGuidanceBar'
import ChatHistorySection from '@/components/space/ChatHistorySection'
import { ChatMessageList } from '@/features/chat/messages'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

const fixture = vi.hoisted(() => ({
  settings: vi.fn(), options: vi.fn(), courses: vi.fn(), sessions: vi.fn(),
}))
vi.mock('@/lib/api', async load => ({ ...(await load<typeof import('@/lib/api')>()), apiFetch: fixture.settings }))
vi.mock('@/lib/llm-options', async load => ({ ...(await load<typeof import('@/lib/llm-options')>()), listLLMOptions: fixture.options }))
vi.mock('@/lib/courses-api', async load => ({ ...(await load<typeof import('@/lib/courses-api')>()), listCourses: fixture.courses }))
vi.mock('@/lib/session-api', async load => ({ ...(await load<typeof import('@/lib/session-api')>()), listAllSessions: fixture.sessions }))
vi.mock('@/lib/auth', async load => ({ ...(await load<typeof import('@/lib/auth')>()), fetchAuthStatus: async () => ({ enabled: false, authenticated: false }) }))
vi.mock('@/lib/learning-api', async load => ({ ...(await load<typeof import('@/lib/learning-api')>()), fetchMasteryTopicIndex: async () => [] }))
vi.mock('@/lib/reading-workspace-api', async load => ({ ...(await load<typeof import('@/lib/reading-workspace-api')>()), fetchReadingCollectionIndex: async () => [] }))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ activeSessionId: null, setActiveSessionId: () => {} }) }))
vi.mock('next/navigation', async load => ({ ...(await load<typeof import('next/navigation')>()), useRouter: () => ({ push: vi.fn() }), usePathname: () => '/chat' }))
vi.mock('react-i18next', async load => ({ ...(await load<typeof import('react-i18next')>()), useTranslation: () => ({ t: (text: string) => text, i18n: { language: 'en', resolvedLanguage: 'en' } }) }))

function ReadingAccess() {
  const { loading, has } = useCapabilityAccess()
  return <><output>{loading ? 'loading' : has('llm') ? 'allowed' : 'unavailable'}</output><LlmGuidanceBar /></>
}

afterEach(() => vi.unstubAllEnvs())

it('P0-03/P1-12 gates legacy chat using the selected model and grants and offers its model setup link', async () => {
  vi.stubEnv('NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1', '0')
  await fc.assert(fc.asyncProperty(fc.boolean(), fc.boolean(), fc.boolean(), fc.array(fc.boolean(), { maxLength: 4 }),
    async (admin, selected, configured, credentials) => {
      fixture.settings.mockResolvedValue({ ok: true, json: async () => admin ? { catalog: {} } : {} })
      fixture.options.mockResolvedValue({
        active: selected ? { profile_id: 'local', model_id: 'fixture' } : null, active_configured: configured,
        options: credentials.map((credential_configured, index) => ({ model_id: String(index), credential_configured })),
      })
      try {
        await act(async () => { render(<CapabilityAccessProvider><ReadingAccess /></CapabilityAccessProvider>) })
        const allowed = admin ? selected && configured : credentials.some(Boolean)
        expect(screen.getByRole('status')).toHaveTextContent(allowed ? 'allowed' : 'unavailable')
        const guidance = screen.queryByTestId('llm-guidance-bar')
        if (allowed) expect(guidance).toBeNull()
        else {
          expect(guidance).toHaveTextContent('尚未连接模型')
          const setup = within(guidance!).getByRole('link', { name: '去配置' })
          expect(new URL((setup as HTMLAnchorElement).href).pathname).toBe('/settings/llm')
        }
      } finally { cleanup() }
    }), { numRuns: 28 })
})

it('offers one local recovery for a missing model, then waits for manual resend', () => {
  const connect = vi.fn(), resend = vi.fn()
  const tree = (action: (() => void) | null) => <ChatMessageList messages={[
    { id: 1, role: 'user', content: 'Explain', requestSnapshot: { content: 'Explain', enabledTools: [], knowledgeBases: [], language: 'en' } },
    { id: 2, parentMessageId: 1, role: 'assistant', content: '', events: [
      { type: 'error', stage: '', source: 'chat', timestamp: 1, content: '',
        metadata: { turn_terminal: true, error_code: 'llm_not_configured', retryable: false } },
    ] },
  ]} isStreaming={false} onConnectModel={action} canResendLastTurn onResendLastTurn={resend}
    onCopyAssistantMessage={vi.fn()} onRegenerateMessage={vi.fn()} onDeleteTurn={vi.fn()} />
  const view = render(tree(connect))
  try {
    fireEvent.click(screen.getByRole('button', { name: 'Set up a model' }))
    expect(connect).toHaveBeenCalledOnce()
    expect(screen.queryByRole('button', { name: 'Resend' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Configure model' })).toBeNull()
    expect(screen.getByRole('link', { name: 'View examples' })).toHaveAttribute('href', '/studio?examples=1&dt_workspace=')
    view.rerender(tree(null))
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByText('No model is connected yet')).toBeNull()
    expect(resend).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Resend' }))
    expect(resend).toHaveBeenCalledOnce()
  } finally { cleanup() }
})

it('P0-03/P1-15 renders a saved provider failure with its actionable reason and no raw provider payload', () => {
  const reasons = {
    llm_not_configured: 'No model is connected yet', auth_failed: 'rejected the configured credentials',
    rate_limited: 'rate limiting', timeout: 'timed out', model_not_found: 'model was not found',
  }
  fc.assert(fc.property(fc.constantFrom(...Object.keys(reasons) as (keyof typeof reasons)[]), fc.string({ maxLength: 48 }),
    (code, detail) => {
      const raw = JSON.stringify({ private_marker: detail })
      try {
        render(<ChatMessageList messages={[
          { id: 1, role: 'user', content: 'Help', events: [] },
          { id: 2, parentMessageId: 1, role: 'assistant', content: '', events: [
            { type: 'error', content: raw, stage: '', source: 'chat', timestamp: 1,
              metadata: { turn_terminal: true, status: 'failed', error_code: code, detail: raw, retryable: code !== 'llm_not_configured' } },
          ] },
        ]} isStreaming={false} onCopyAssistantMessage={vi.fn()} onRegenerateMessage={vi.fn()} />)
        const alert = screen.getByRole('alert')
        expect(alert).toHaveTextContent(reasons[code])
        expect(document.body).not.toHaveTextContent('private_marker')
        if (code === 'llm_not_configured') expect(within(alert).getByRole('link', { name: 'Configure model' })).toHaveAttribute('href', '/settings/general')
        else expect(within(alert).getByRole('button', { name: 'Retry' })).toBeEnabled()
      } finally { cleanup() }
    }), { numRuns: 28 })
})

it('P2-12 filters the real history list by an available course across changes and uncategorized sessions', async () => {
  await fc.assert(fc.asyncProperty(fc.integer({ min: 1, max: 4 }), fc.array(fc.nat(4), { minLength: 1, maxLength: 8 }),
    fc.array(fc.nat(5), { minLength: 1, maxLength: 4 }), async (count, assignments, changes) => {
      const courses = Array.from({ length: count }, (_, index) => ({ id: 'c' + index, name: 'Course ' + index, status: 'active' }))
      const rows = assignments.map((n, index) => ({
        id: 's' + index, session_id: 's' + index, title: 'Session row ' + index, created_at: 1, updated_at: 2,
        message_count: 1, last_message: '', preferences: { course_id: n < count ? courses[n].id : '' },
      }))
      fixture.courses.mockResolvedValue(courses)
      fixture.sessions.mockResolvedValue(rows)
      updateRecoveryPrincipal({ enabled: false, authenticated: false })
      try {
        await act(async () => { render(<ChatHistorySection />) })
        const picker = screen.getByRole('combobox', { name: 'Filter by course' })
        for (const course of courses) expect(within(picker).getByRole('option', { name: course.name })).toHaveValue(course.id)
        for (const choice of changes) {
          const selected = choice === count ? 'unclassified' : choice > count ? 'all' : courses[choice].id
          fireEvent.change(picker, { target: { value: selected } })
          for (const row of rows) {
            const shown = selected === 'all' || (row.preferences.course_id || 'unclassified') === selected
            expect(Boolean(screen.queryByText(row.title))).toBe(shown)
          }
        }
      } finally { cleanup() }
    }), { numRuns: 18 })
})
