// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, fireEvent, render, screen } from '@testing-library/react'
import { useState, type ReactNode } from 'react'
import { expect, it, vi } from 'vitest'
import { WorkspaceNavigation } from '@/components/workspaces/WorkspaceNavigation'
import { WorkspaceRuntimeBoundary } from '@/components/workspaces/WorkspaceRuntimeBoundary'
import { selectWorkspace } from '@/lib/workspace-scope'
import { invalidateClientCache, withClientCache } from '@/lib/client-cache'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import UtilityLayout from '@/app/(utility)/layout'

const fixture = vi.hoisted(() => ({ push: vi.fn(), query: new URLSearchParams() }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: fixture.push }),
  useSearchParams: () => fixture.query,
  usePathname: () => '/chat',
}))
vi.mock('@/components/layout/AppShell', () => ({ default: ({ children }: { children: ReactNode }) => children }))
vi.mock('@/components/sidebar/UtilitySidebar', () => ({ default: () => null }))
vi.mock('@/components/access/CapabilityAccessContext', () => ({
  CapabilityAccessProvider: ({ children }: { children: ReactNode }) => children,
  useCapabilityAccess: () => ({ loading: false, hasLlm: true }),
}))
vi.mock('@/components/access/CapabilityGate', () => ({ default: ({ children }: { children: ReactNode }) => children }))

it('waits for draft persistence and uses client navigation for cross-workspace links', async () => {
  window.history.replaceState(null, '', '/chat?dt_workspace=first')
  let saved!: () => void
  const saving = new Promise<void>(resolve => { saved = resolve })
  const save = (event: Event) => (event as CustomEvent<Promise<void>[]>).detail.push(saving)
  window.addEventListener('deeptutor:before-workspace-switch', save)
  render(<><WorkspaceNavigation /><a href="/chat?dt_workspace=second">Second workspace</a></>)
  fireEvent.click(screen.getByText('Second workspace'))
  expect(fixture.push).not.toHaveBeenCalled()
  await act(async () => saved())
  expect(fixture.push).toHaveBeenCalledWith('/chat?dt_workspace=second')
  // A real document navigation would change location; only the router is called.
  expect(window.location.search).toBe('?dt_workspace=first')
  window.removeEventListener('deeptutor:before-workspace-switch', save)
})

it('lets the latest navigation win when several switches await a draft', async () => {
  render(<WorkspaceNavigation />)
  const first = selectWorkspace('first', '/chat')
  const second = selectWorkspace('second', '/learning')
  await Promise.all([first, second])
  expect(fixture.push).toHaveBeenCalledExactlyOnceWith('/learning?dt_workspace=second')
})

it('resets content for query-only switches and back navigation, but retains it within one workspace', () => {
  function Content() {
    const [value, setValue] = useState('')
    return <input aria-label="Local state" value={value} onChange={event => setValue(event.target.value)} />
  }
  fixture.query = new URLSearchParams('dt_workspace=first')
  const view = render(<WorkspaceRuntimeBoundary><Content /></WorkspaceRuntimeBoundary>)
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'First workspace only' } })
  fixture.query = new URLSearchParams('dt_workspace=first&tab=files')
  view.rerender(<WorkspaceRuntimeBoundary><Content /></WorkspaceRuntimeBoundary>)
  expect(screen.getByRole('textbox')).toHaveValue('First workspace only')
  for (const scope of ['second', 'first']) {
    fixture.query = new URLSearchParams(`dt_workspace=${scope}`)
    view.rerender(<WorkspaceRuntimeBoundary><Content /></WorkspaceRuntimeBoundary>)
    expect(screen.getByRole('textbox')).toHaveValue('')
  }
})

it('does not let invalidated in-flight requests overwrite fresh cache entries', async () => {
  updateRecoveryPrincipal({ enabled: false, authenticated: false })
  let finishOld!: (value: string) => void
  const old = withClientCache('scope-regression', () => new Promise<string>(resolve => { finishOld = resolve }))
  invalidateClientCache('scope-regression')
  await withClientCache('scope-regression', async () => 'fresh')
  finishOld('stale')
  await old
  expect(await withClientCache('scope-regression', async () => 'unexpected')).toBe('fresh')
  updateRecoveryPrincipal(null)
})

it('remounts the course surface when a restored copy has the same path but a different workspace', () => {
  function Course({ label }: { label: string }) {
    const [input, setInput] = useState('')
    return <input aria-label={label} value={input} onChange={event => setInput(event.target.value)} />
  }
  window.history.replaceState(null, '', '/courses/same-id?dt_workspace=original')
  fixture.query = new URLSearchParams(window.location.search)
  const view = render(<UtilityLayout><Course label="Course note" /></UtilityLayout>)
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Original workspace note' } })

  window.history.replaceState(null, '', '/courses/same-id?dt_workspace=restored')
  fixture.query = new URLSearchParams(window.location.search)
  view.rerender(<UtilityLayout><Course label="Course note" /></UtilityLayout>)
  expect(screen.getByRole('textbox')).toHaveValue('')
})
