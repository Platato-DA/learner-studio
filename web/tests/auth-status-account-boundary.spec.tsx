import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useAuthStatus } from '@/hooks/useAuthStatus'
import { fetchAuthStatus, type AuthStatus } from '@/lib/auth'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

vi.mock('@/lib/auth', () => ({ fetchAuthStatus: vi.fn() }))

const status = (user: string, surfaces?: string[], admin = false): AuthStatus => ({
  enabled: true,
  authenticated: true,
  user_id: user,
  role: admin ? 'admin' : 'user',
  learning_policy: surfaces ? {
    age_band: '13-15', locked_persona: '', allowed_capabilities: [],
    default_capability: 'chat', allowed_surfaces: surfaces,
  } : null,
})

beforeEach(() => { vi.mocked(fetchAuthStatus).mockReset(); updateRecoveryPrincipal(null) })
afterEach(() => { cleanup(); updateRecoveryPrincipal(null) })

it('hides the old permissions immediately and resolves the next account policy', async () => {
  const a = status('a', undefined, true)
  const b = status('b', ['books'])
  let resolveB!: (value: AuthStatus) => void
  vi.mocked(fetchAuthStatus).mockResolvedValueOnce(a)
    .mockImplementationOnce(() => new Promise(resolve => { resolveB = resolve }))
  updateRecoveryPrincipal(a)
  const { result } = renderHook(useAuthStatus)
  await waitFor(() => expect(result.current.isAdmin).toBe(true))

  act(() => updateRecoveryPrincipal(b))
  expect(result.current.loading).toBe(true)
  expect(result.current.isAdmin).toBe(false)
  expect(result.current.userId).toBeNull()
  await act(async () => resolveB(b))
  await waitFor(() => expect(result.current.learningPolicy?.allowedSurfaces).toEqual(['books']))
  expect(result.current.userId).toBe('b')
})

it('rejects a delayed prior-account response after a new policy is resolved', async () => {
  const a = status('a', undefined, true)
  const b = status('b', ['reading'])
  let resolveA!: (value: AuthStatus) => void
  vi.mocked(fetchAuthStatus).mockImplementationOnce(() => new Promise(resolve => { resolveA = resolve }))
    .mockResolvedValueOnce(b)
  updateRecoveryPrincipal(a)
  const { result } = renderHook(useAuthStatus)
  act(() => updateRecoveryPrincipal(b))
  await waitFor(() => expect(result.current.userId).toBe('b'))
  await act(async () => resolveA(a))
  expect(result.current.userId).toBe('b')
  expect(result.current.isAdmin).toBe(false)
  expect(result.current.learningPolicy?.allowedSurfaces).toEqual(['reading'])
})

it('rejects an old response when the same account returns after signing out', async () => {
  const stale = status('a', undefined, true)
  const current = status('a', ['books'])
  let resolveOld!: (value: AuthStatus) => void
  vi.mocked(fetchAuthStatus).mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
    .mockResolvedValueOnce(current)
  updateRecoveryPrincipal(stale)
  const { result } = renderHook(useAuthStatus)
  act(() => { updateRecoveryPrincipal(null); updateRecoveryPrincipal(current) })
  await waitFor(() => expect(result.current.learningPolicy?.allowedSurfaces).toEqual(['books']))
  await act(async () => resolveOld(stale))
  expect(result.current.isAdmin).toBe(false)
  expect(result.current.learningPolicy?.allowedSurfaces).toEqual(['books'])
})

it('settles when fetching authentication establishes the principal itself', async () => {
  const current = status('a', ['reading'])
  vi.mocked(fetchAuthStatus).mockImplementation(async () => {
    updateRecoveryPrincipal(current)
    return current
  })
  const { result } = renderHook(useAuthStatus)
  await waitFor(() => expect(result.current.loading).toBe(false))
  expect(result.current.learningPolicy?.allowedSurfaces).toEqual(['reading'])
  expect(fetchAuthStatus).toHaveBeenCalledTimes(2)
})
