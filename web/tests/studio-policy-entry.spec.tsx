import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import CapabilityGate from '@/components/access/CapabilityGate'

const state = vi.hoisted(() => ({ path: '/studio', replace: vi.fn(), auth: { loading: false, learningPolicy: null as null | { allowedSurfaces: string[] } } }))
vi.mock('next/navigation', () => ({ usePathname: () => state.path, useRouter: () => ({ replace: state.replace }) }))
vi.mock('@/hooks/useAuthStatus', () => ({ useAuthStatus: () => state.auth }))
vi.mock('@/components/access/RequireCapability', () => ({ RequireCapability: ({ children }: { children: React.ReactNode }) => <>{children}</> }))
afterEach(() => { state.path = '/studio'; state.auth = { loading: false, learningPolicy: null }; vi.clearAllMocks() })

it('opens the university workspace after identity verification', () => {
  render(<CapabilityGate><p>University workspace</p></CapabilityGate>)
  expect(screen.getByText('University workspace')).toBeVisible()
})
it.each(['/studio', '/studio/setup', '/studio/plan'])('keeps restricted learning accounts on their established home from %s', async (path) => {
  state.path = path
  state.auth.learningPolicy = { allowedSurfaces: ['books'] }
  render(<CapabilityGate><p>Private task workspace</p></CapabilityGate>)
  expect(screen.queryByText('Private task workspace')).toBeNull()
  await waitFor(() => expect(state.replace).toHaveBeenCalledWith('/learning?dt_workspace='))
})
it('waits for account policy and preserves existing course URLs', () => {
  state.auth.loading = true
  const view = render(<CapabilityGate><p>Task content</p></CapabilityGate>)
  expect(screen.queryByText('Task content')).toBeNull()
  state.path = '/courses/existing'
  state.auth = { loading: false, learningPolicy: { allowedSurfaces: ['reading'] } }
  view.rerender(<CapabilityGate><p>Existing course</p></CapabilityGate>)
  expect(screen.getByText('Existing course')).toBeVisible()
  expect(state.replace).not.toHaveBeenCalled()
})
