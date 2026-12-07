import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import fc from 'fast-check'
import { expect, it, vi } from 'vitest'
import KnowledgePage from '@/components/knowledge/KnowledgePage'
import { STUDIO_ROUTE_CHANGED } from '@/hooks/useCloseOnNavigation'

const page = vi.hoisted(() => ({
  create: vi.fn(), setError: vi.fn(), replace: vi.fn(),
  search: new URLSearchParams(), params: {}, providers: [], kbs: [],
  policy: { source_reading: true, extensions: ['.pdf', '.md', '.txt'], max_files: 12, max_file_size_bytes: 5242880 },
}))
vi.mock('next/navigation', () => ({
  useParams: () => page.params, useRouter: () => ({ replace: page.replace }), useSearchParams: () => page.search,
}))
vi.mock('@/lib/api', () => ({
  apiUrl: (url: string) => url, apiFetch: async () => new Response(null, { status: 404 }),
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('@/hooks/useKnowledgeBases', () => ({ useKnowledgeBases: () => ({
  createKb: page.create, kbs: page.kbs, providers: page.providers, uploadPolicy: page.policy, setError: page.setError,
}) }))
vi.mock('@/components/knowledge/KnowledgeHome', () => ({
  default: ({ onCreate }: { onCreate: () => void }) => <button onClick={onCreate}>New originals</button>,
}))

it('P11 leaves an already submitted import running and keeps a newer form when its delayed receipt arrives', async () => {
  await fc.assert(fc.asyncProperty(fc.constantFrom('query', 'hash', 'back'), fc.stringMatching(/^[a-z]{1,10}$/), fc.boolean(), async (action, stem, succeeds) => {
    window.history.replaceState({}, '', '/knowledge-bases')
    const receipt = Promise.withResolvers<{ id: string }>()
    page.create.mockReset().mockReturnValueOnce(receipt.promise)
    page.setError.mockClear()
    page.replace.mockClear()
    const view = render(<KnowledgePage />)
    const field = () => screen.findByRole('textbox', { name: 'Knowledge base name' })
    const start = async (name: string) => {
      fireEvent.click(screen.getByRole('button', { name: 'New originals' }))
      fireEvent.change(await field(), { target: { value: name } })
    }
    try {
      const firstName = stem + '-first'
      await start(firstName)
      fireEvent.click(screen.getByRole('button', { name: 'Create' }))
      await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled())
      expect(page.create).toHaveBeenCalledTimes(1)
      expect(page.create.mock.calls[0][0].name).toBe(firstName)
      act(() => {
        if (action === 'query') {
          window.history.replaceState({}, '', '?filter=originals')
          window.dispatchEvent(new Event(STUDIO_ROUTE_CHANGED))
        } else if (action === 'hash') {
          window.history.replaceState({}, '', '#another-source')
          window.dispatchEvent(new HashChangeEvent('hashchange'))
        } else window.dispatchEvent(new PopStateEvent('popstate'))
      })
      expect(screen.queryByRole('dialog')).toBeNull()
      const nextName = stem + '-second'
      await start(nextName)
      page.replace.mockClear()
      await act(async () => {
        if (succeeds) receipt.resolve({ id: 'account:kb:' + firstName })
        else receipt.reject(new Error('Original upload could not finish'))
      })
      expect(await field()).toHaveValue(nextName)
      expect(page.create).toHaveBeenCalledTimes(1)
      expect(page.replace).not.toHaveBeenCalled()
      expect(page.setError).not.toHaveBeenCalled()
    } finally {
      await act(async () => receipt.resolve({ id: 'archived' }))
      view.unmount()
      window.history.replaceState({}, '', '/')
    }
  }), { numRuns: 6, examples: [['query', 'first', true], ['hash', 'second', false], ['back', 'third', true]] })
})

it('continues to open the new collection when the student stays with a successful import', async () => {
  page.create.mockReset().mockResolvedValue({ id: 'account:kb:stayed' })
  page.replace.mockClear()
  window.history.replaceState({}, '', '/knowledge-bases')
  const view = render(<KnowledgePage />)
  try {
    fireEvent.click(screen.getByRole('button', { name: 'New originals' }))
    fireEvent.change(await screen.findByRole('textbox', { name: 'Knowledge base name' }), { target: { value: 'stayed' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(page.replace).toHaveBeenCalledWith('/knowledge-bases/account%3Akb%3Astayed', { scroll: false }))
    expect(page.create).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('dialog')).toBeNull()
  } finally {
    view.unmount()
    window.history.replaceState({}, '', '/')
  }
})
