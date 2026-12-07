import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import { LibraryOutputs } from '@/features/study-desk/LibraryOutputs'
import type { LibraryView } from '@/features/study-desk/api'

const fixture = vi.hoisted(() => ({
  request: vi.fn(),
  locale: 'en',
  push: vi.fn(),
}))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (text: string) => text, i18n: { language: fixture.locale, resolvedLanguage: fixture.locale } }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: fixture.push, replace: vi.fn() }), useSearchParams: () => new URLSearchParams() }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ language: fixture.locale === 'zh' ? 'zh' : 'en' }) }))
vi.mock('@/components/common/MarkdownRenderer', () => ({ default: ({ content }: { content: string }) => <div>{content}</div> }))
vi.mock('@/components/common/Modal', () => ({ default: ({ children, title }: { children: ReactNode; title: string }) => <div aria-label={title}>{children}</div> }))
vi.mock('@/features/chat/messages/CourseCitationCards', () => ({ CourseCitationSources: () => null }))
vi.mock('@/features/learner-studio/CourseCitationDialog', () => ({ CourseCitationDialog: () => null }))
vi.mock('@/features/study-desk/api', async original => ({
  ...await original<typeof import('@/features/study-desk/api')>(),
  studyRequest: fixture.request,
}))

const owner = { kind: 'course' as const, id: 'statistics' }

const view = (changes: Partial<LibraryView> = {}): LibraryView => ({
  library: { id: 'course:statistics', title: 'Statistics materials', owner, status: 'ready' },
  sources: [],
  links: [],
  related: [],
  ...changes,
})




async function settle() {
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
}

function renderOutputs(next: LibraryView, selected = next.sources) {
  return render(<LibraryOutputs view={next} workspace="study" deviceKey="test-desk" notesRevision={0}
    openCitation={() => {}} onQuestion={() => {}} selected={selected} citing={false}
    refreshSources={async () => {}} refreshing={false} />)
}

beforeEach(() => {
  vi.clearAllMocks()
  fixture.locale = 'en'
  history.replaceState(null, '', '/study-desk/course%3Astatistics?dt_workspace=study')
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'learner' })
  fixture.request.mockImplementation(async (path: string) => {
    if (path.endsWith('/notes')) return { notebook_id: 'nb-primary', records: [] }
    throw new Error(`unexpected request ${path}`)
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('study desk outputs panel', () => {
  it('labels notes from linked notebooks without mislabeling library notes', async () => {
    fixture.request.mockImplementation(async (path: string) => {
      if (path === '/api/study-libraries/course%3Astatistics/notes') {
        return { notebook_id: 'nb-primary', records: [{ id: 'n1', title: 'Own note', citations: [], created_at: 2 }] }
      }
      if (path === '/api/study-libraries/notebook%3Anb-linked/notes') {
        return { notebook_id: 'nb-linked', records: [{ id: 'n2', title: 'Linked note', citations: [], created_at: 1 }] }
      }
      throw new Error(`unexpected request ${path}`)
    })
    renderOutputs(view({
      sources: [
        { key: 'nb1', kind: 'notebook', ref_id: 'nb-linked', label: 'Probability reading notes', qa_ready: true, qa_scope: 'default', ref: { notebook_id: 'nb-linked' } },
      ],
    }))
    expect(await screen.findByText('Linked note')).toBeVisible()
    expect(screen.getByText('Probability reading notes')).toBeVisible()
    const own = screen.getByText('Own note')
    expect(own).toBeVisible()
    expect(within(own.closest('button')!).queryByText(/reading notes/)).toBeNull()
    await settle()
  })

  it('keeps the same request id after a lost receipt and shows model recovery for a refused note', async () => {
    const ids: string[] = []
    fixture.request.mockImplementation(async (path: string, _scope: string, body?: { request_id: string }) => {
      if (!path.endsWith('/generate')) return { notebook_id: 'nb', records: [] }
      ids.push(body!.request_id)
      if (ids.length === 1) throw new Error('connection closed before the receipt')
      return { status: 'model_error', reason_code: 'model_unavailable' }
    })
    renderOutputs(view({ sources: [{ key: 'page', kind: 'material', ref_id: 'm1', label: 'Limits',
      qa_ready: true, qa_scope: 'default', ref: { material_id: 'm1', course_id: 'statistics', version: 'v' } }] }))
    const generate = screen.getByRole('button', { name: 'Generate notes' })
    fireEvent.click(generate)
    expect(await screen.findByText('Saving was not confirmed. Try again.')).toBeVisible()
    fireEvent.click(generate)
    expect(await screen.findByRole('link', { name: 'Connect a model' })).toHaveAttribute('href', expect.stringContaining('/settings/llm'))
    expect(ids).toHaveLength(2)
    expect(ids[1]).toBe(ids[0])
    expect(screen.queryByText('Note saved.')).toBeNull()
  })

  it('saves a manual note with an idempotent request and rereads the notebook', async () => {
    let saved = false
    fixture.request.mockImplementation(async (path: string, scope: string, body?: { title: string; body: string; request_id: string }) => {
      expect(scope).toBe('study')
      if (path.endsWith('/outputs/notes')) {
        expect(body).toMatchObject({ title: 'Limits', body: 'A limit is a value.', request_id: expect.stringMatching(/^[a-f0-9-]{36}$/) })
        saved = true
        return { status: 'ready', notebook_id: 'nb', record_id: 'r1' }
      }
      return { notebook_id: 'nb', records: saved ? [{ id: 'r1', title: 'Limits', output: 'A limit is a value.', citations: [] }] : [] }
    })
    renderOutputs(view({ related: [{ kind: 'mastery_path', ref_id: 'old', label: 'Retired path' }] }))
    fireEvent.click(screen.getByRole('button', { name: 'New note' }))
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Limits' } })
    fireEvent.change(screen.getByLabelText('Note text'), { target: { value: 'A limit is a value.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save note' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Limits' }))
    expect(await screen.findByRole('button', { name: 'Export Markdown' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Retired path' })).toBeNull()
  })


})
