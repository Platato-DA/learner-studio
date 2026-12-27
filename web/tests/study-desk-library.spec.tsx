import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { StudyDesk } from '@/features/study-desk/StudyDesk'
import { LibrarySources, selectedLibrarySources } from '@/features/study-desk/LibrarySources'
import { StudyRequestError, type LibrarySource, type LibraryView } from '@/features/study-desk/api'

const fixture = vi.hoisted(() => ({
  locale: 'en', request: vi.fn(), replace: vi.fn(), search: 'conversation=session-old',
  getSession: vi.fn(), listSessions: vi.fn(), load: vi.fn(async () => []), activate: vi.fn(), save: vi.fn(), send: vi.fn(),
}))
vi.mock('@/lib/session-api', async original => ({
  ...await original<typeof import('@/lib/session-api')>(), getSession: fixture.getSession, listSessions: fixture.listSessions,
}))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ setActiveSessionId: fixture.activate }) }))
vi.mock('@/components/access/CapabilityAccessContext', () => ({ useCapabilityAccess: () => ({ has: () => true }) }))
vi.mock('@/lib/workspace-drafts', () => ({ readWorkspaceDraft: async () => null, saveWorkspaceDraft: fixture.save }))
vi.mock('@/features/chat/ChatStateAdapter', () => ({
  useChatStateAdapter: () => {
    const sessionId = new URLSearchParams(fixture.search).get('conversation')
    return {
      state: { sessionId, workspaceId: 'study', messages: [{ id: 1, role: 'assistant', content: 'Only ' + sessionId }] },
      loadSession: fixture.load, sendMessage: fixture.send,
    }
  },
}))
vi.mock('@/features/study-desk/LibraryOutputs', () => ({
  LibraryOutputs: ({ onQuestion }: { onQuestion: (text: string) => void }) =>
    <button onClick={() => onQuestion('Practice question')}>Bring question</button>,
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (text: string) => text, i18n: { language: fixture.locale, resolvedLanguage: fixture.locale } }) }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: fixture.replace }),
  useSearchParams: () => new URLSearchParams(fixture.search),
}))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/features/study-desk/api', async original => ({
  ...await original<typeof import('@/features/study-desk/api')>(),
  studyRequest: fixture.request,
}))

const source = (changes: Partial<LibrarySource> = {}): LibrarySource => ({
  key: 'm1', kind: 'material', ref_id: 'm1', label: 'Chapter.pdf', qa_ready: true, qa_scope: 'default',
  ref: { course_id: 'statistics', material_id: 'm1', version: 'v1' },
  detail: { status: 'ready' },
  ...changes,
})

const view = (sources: LibrarySource[], links: LibraryView['links'] = []): LibraryView => ({
  library: { id: 'course:statistics', title: 'Statistics', owner: { kind: 'course', id: 'statistics' }, status: 'ready' },
  sources,
  links,
  related: [],
})

const webSource = (changes: Partial<LibrarySource> = {}): LibrarySource => ({
  key: 'web_link:l1', kind: 'web_link', ref_id: 'l1', label: '', qa_ready: true, qa_scope: 'default',
  ref: { url: 'https://example.edu/read' },
  detail: { status: 'ready' },
  ...changes,
})
const webLink = { id: 'l1', url: 'https://example.edu/read', label: 'Read page', status: 'ready', readable: true }

function renderSources(sources: LibrarySource[], initial: Record<string, boolean> = {}) {
  const applied: Record<string, boolean>[] = []
  const utils = render(<LibrarySources view={view(sources)} workspace="study" choices={initial}
    applyChoices={next => applied.push(next)} refresh={async () => {}} openOriginal={() => {}} />)
  return { applied, ...utils }
}

beforeEach(() => {
  vi.clearAllMocks()
  fixture.locale = 'en'
  fixture.search = 'conversation=session-old'
  history.replaceState(null, '', '/study-desk/x?dt_workspace=study')
})

describe('library source selection', () => {
  it('selects all, clears, and isolates one source through the choice state', () => {
    const rows = [source(), source({ key: 'm2', ref_id: 'm2', label: 'Slides.pptx' })]
    const { applied } = renderSources(rows)
    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))
    expect(applied.at(-1)).toEqual({ m1: false, m2: false })
    fireEvent.click(screen.getAllByRole('button', { name: 'Only this one' })[1])
    expect(applied.at(-1)).toEqual({ m1: false, m2: true })
    fireEvent.click(screen.getByRole('button', { name: 'Select all' }))
    expect(applied.at(-1)).toEqual({})
  })

  it('hides batch controls for a single source and keeps per-row checkboxes', () => {
    const { applied } = renderSources([source()])
    expect(screen.queryByRole('button', { name: 'Select all' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Only this one' })).toBeNull()
    fireEvent.click(screen.getByRole('checkbox', { name: /Chapter\.pdf/ }))
    expect(applied.at(-1)).toEqual({ m1: false })
  })

  it('disables unreadable sources instead of offering batch selection for them', () => {
    renderSources([source({ qa_ready: false, detail: { status: 'parsing' } }), source({ key: 'm2', ref_id: 'm2', label: 'Slides.pptx' })])
    expect(screen.getByRole('checkbox', { name: /Chapter\.pdf/ })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Select all' })).toBeNull()
  })
})

describe('library source failure copy', () => {
  it.each([
    ['text_layer', /no copyable text layer/i],
    ['time_budget', /timed out/i],
    ['encrypted', /encrypted/i],
    ['corrupt', /corrupt/i],
  ] as const)('explains %s with an actionable sentence', (reason, pattern) => {
    renderSources([source({ qa_ready: false, detail: { status: 'failed', reason } })])
    expect(screen.getByText(pattern)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Retry reading' })).toBeVisible()
  })

  it('offers recovery for unknown failures and exposes the original diagnostic on demand', () => {
    renderSources([source({ qa_ready: false, detail: { status: 'failed', reason: 'future_reason_x' } })])
    expect(screen.getByText(/Not available for questions yet/)).toBeVisible()
    fireEvent.click(screen.getByText('Diagnostic details'))
    expect(screen.getByText('future_reason_x')).toBeVisible()
  })

  it('labels failure copy in Chinese', () => {
    fixture.locale = 'zh'
    renderSources([source({ qa_ready: false, detail: { status: 'failed', reason: 'time_budget' } })])
    expect(screen.getByText(/解析超时/)).toBeVisible()
  })
})

describe('library import upload failures', () => {
  it('drops multiple originals into the open library without following the file URL', async () => {
    fixture.request.mockResolvedValueOnce({}).mockResolvedValueOnce({})
    const { container } = renderSources([])
    const files = [new File(['note'], 'lecture.txt'), new File(['photo'], 'page.jpg')]
    expect(fireEvent.drop(container.firstElementChild!, { dataTransfer: { types: ['Files'], files } })).toBe(false)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Imported 2 / 2'))
    expect(fixture.request.mock.calls.map(call => (call[2] as FormData).get('file'))).toEqual(files)
  })

  function chooseUpload(file: File) {
    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    expect(input).toBeTruthy()
    fireEvent.change(input, { target: { files: [file] } })
  }

  it('preserves a structured detail code and its string/number params on StudyRequestError', async () => {
    const actual = await vi.importActual<typeof import('@/features/study-desk/api')>('@/features/study-desk/api')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({
      detail: {
        code: 'unsupported_file_type',
        message: 'Unsupported file type: .key',
        suffix: '.key',
        max_bytes: 26_214_400,
        ignored_boolean: true,
        ignored_object: { nested: true },
      },
    }, { status: 400 })))
    try {
      await expect(actual.studyRequest('/api/study-libraries/course%3Astatistics/imports', 'study')).rejects.toMatchObject({
        message: 'Unsupported file type: .key',
        status: 400,
        code: 'unsupported_file_type',
        details: { suffix: '.key', max_bytes: 26_214_400 },
      })
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('localizes a server unsupported_file_type rejection instead of showing the raw English detail', async () => {
    fixture.request.mockRejectedValueOnce(new StudyRequestError('Unsupported file type: .key', 400, {
      code: 'unsupported_file_type',
      details: { suffix: '.key' },
    }))
    renderSources([])
    chooseUpload(new File(['readable bytes'], 'chapter.pdf', { type: 'application/pdf' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('.key cannot be read yet')
    expect(alert).toHaveTextContent('Use PDF, DOCX, PPTX, Markdown, plain text, JPG, PNG or WebP instead.')
    expect(alert).not.toHaveTextContent('Unsupported file type: .key')
  })

  it('localizes the same coded server rejection in Chinese', async () => {
    fixture.locale = 'zh'
    fixture.request.mockRejectedValueOnce(new StudyRequestError('Unsupported file type: .key', 400, {
      code: 'unsupported_file_type',
      details: { suffix: '.key' },
    }))
    renderSources([])
    chooseUpload(new File(['readable bytes'], 'chapter.pdf', { type: 'application/pdf' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('暂时无法读取.key格式的文件')
    expect(alert).toHaveTextContent('可另存为 PDF、DOCX、PPTX、Markdown、纯文本或 JPG、PNG、WebP 图片。')
    expect(alert).not.toHaveTextContent('Unsupported file type: .key')
  })

  it('uses a localized generic upload fallback for non-coded failures', async () => {
    fixture.request.mockRejectedValueOnce(new StudyRequestError('Raw backend detail: parser exploded', 500))
    renderSources([])
    chooseUpload(new File(['readable bytes'], 'chapter.pdf', { type: 'application/pdf' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('The material could not be uploaded. Try again.')
    expect(alert).not.toHaveTextContent('Raw backend detail')
  })
})

describe('mixed material and web page selection', () => {
  function renderMixed(initial: Record<string, boolean> = {}) {
    const applied: Record<string, boolean>[] = []
    render(<LibrarySources
      view={view([source(), source({ key: 'm2', ref_id: 'm2', label: 'Slides.pptx' }), webSource()], [webLink])}
      workspace="study" choices={initial}
      applyChoices={next => applied.push(next)} refresh={async () => {}} openOriginal={() => {}} />)
    return { applied }
  }

  it('clear-all excludes the read web page from the final scope', () => {
    const { applied } = renderMixed()
    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))
    expect(applied.at(-1)).toEqual({ m1: false, m2: false, 'web_link:l1': false })
    const scope = selectedLibrarySources(
      [source(), source({ key: 'm2', ref_id: 'm2' }), webSource()], applied.at(-1)!,
    )
    expect(scope).toHaveLength(0)
  })

  it('only-this on a material unselects the read web page in the final scope', () => {
    const { applied } = renderMixed()
    fireEvent.click(screen.getAllByRole('button', { name: 'Only this one' })[0])
    expect(applied.at(-1)).toEqual({ m1: true, m2: false, 'web_link:l1': false })
    const scope = selectedLibrarySources(
      [source(), source({ key: 'm2', ref_id: 'm2' }), webSource()], applied.at(-1)!,
    )
    expect(scope.map(row => row.key)).toEqual(['m1'])
  })

  it('offers only-this on the web page row itself', () => {
    const { applied } = renderMixed()
    const onlyButtons = screen.getAllByRole('button', { name: 'Only this one' })
    expect(onlyButtons).toHaveLength(3)
    fireEvent.click(onlyButtons[2])
    expect(applied.at(-1)).toEqual({ m1: false, m2: false, 'web_link:l1': true })
  })

  it('keeps default-checked web pages in scope when nothing was overridden', () => {
    const scope = selectedLibrarySources([source(), webSource()], {})
    expect(scope.map(row => row.key)).toEqual(['m1', 'web_link:l1'])
  })
})

describe('explicit course desk', () => {
  const id = 'course:statistics'
  const desk = '/study-desk/course%3Astatistics?view=desk'
  function route(session: string) {
    fixture.search = 'view=desk&dt_workspace=study' + session
    history.replaceState(null, '', desk.split('?')[0] + '?' + fixture.search)
  }
  function open(session: string, ids = ['S2', 'S1']) {
    route(session)
    fixture.request.mockImplementation(async (url, _workspace, body) => {
      if (!url.endsWith('/conversations')) return view([])
      if (body) {
        ids.unshift('created')
        return { session_id: 'created' }
      }
      return { library_id: id, conversations: ids.map(session_id => ({ session_id, title: session_id, binding: 'study_library' })) }
    })
    fixture.getSession.mockImplementation(async session_id => ({ session_id, preferences: { study_library_id: id } }))
    return render(<StudyDesk libraryId={id} />)
  }

  it('loads S1 despite newer S2 and uses the same desk URL for ordinary clicks and new tabs', async () => {
    open('&conversation=S1')
    expect(await screen.findByText('Only S1')).toBeVisible()
    expect(screen.queryByText('Only S2')).toBeNull()
    expect(fixture.load).toHaveBeenCalledWith('S1', expect.objectContaining({ signal: expect.any(AbortSignal) }))
    fireEvent.click(screen.getByRole('button', { name: 'Conversation history' }))
    const link = await screen.findByRole('link', { name: 'S2' })
    const href = desk + '&conversation=S2&dt_workspace=study'
    expect(link).toHaveAttribute('href', href)
    link.addEventListener('click', event => event.preventDefault(), { once: true })
    fireEvent.click(link, { ctrlKey: true })
    expect(fixture.replace).not.toHaveBeenCalled()
    fireEvent.click(link)
    await waitFor(() => expect(fixture.replace).toHaveBeenCalledWith(href, { scroll: false }))
  })

  it('keeps this course on the desk from all history without redirecting another workspace', async () => {
    fixture.listSessions.mockResolvedValue([
      { session_id: 'S2', title: 'Here', content_workspace_id: 'study', preferences: { course_id: 'statistics' } },
      { session_id: 'S3', title: 'Elsewhere', content_workspace_id: 'other', preferences: { course_id: 'statistics' } },
    ])
    open('&conversation=S1')
    await screen.findByText('Only S1')
    fireEvent.click(screen.getByRole('button', { name: 'Conversation history' }))
    fireEvent.click(screen.getByRole('button', { name: 'All history' }))
    const link = await screen.findByRole('link', { name: 'Here' })
    const href = desk + '&conversation=S2&dt_workspace=study'
    expect(link).toHaveAttribute('href', href)
    expect(screen.getByRole('link', { name: 'Elsewhere' })).toHaveAttribute('href', '/chat/S3?dt_workspace=other')
    fireEvent.click(link)
    await waitFor(() => expect(fixture.replace).toHaveBeenCalledWith(href, { scroll: false }))
  })

  it('restores the remembered SID on the explicit desk', async () => {
    sessionStorage.setItem('study-desk:[null,"study"]:course:statistics:conversation', JSON.stringify('S1'))
    open('')
    await waitFor(() => expect(fixture.replace).toHaveBeenCalledWith(desk + '&conversation=S1&dt_workspace=study', { scroll: false }))
    expect(fixture.request.mock.calls.some(call => call[2])).toBe(false)
  })

  it.each(['&conversation=', '&conversation=S1&conversation=S2', '&conversation=missing'])(
    'will not restore another session or create a conversation on %s', async search => {
      open(search)
      expect(await screen.findByRole('alert')).toHaveTextContent('unavailable')
      expect(fixture.replace).not.toHaveBeenCalled()
      expect(fixture.load).not.toHaveBeenCalled()
      expect(fixture.request.mock.calls.some(call => call[2])).toBe(false)
    },
  )

  it('uses a cleaned course return and keeps the current draft when switching fails', async () => {
    const back = '/courses/statistics?material=M&page=2&conversation=S1&answer=8#materials'
    open('&conversation=S1&return=' + encodeURIComponent(back))
    await screen.findByText('Only S1')
    expect(screen.getByRole('link', { name: 'Course details' })).toHaveAttribute(
      'href', '/courses/statistics?material=M&page=2&dt_workspace=study#materials')
    fixture.save.mockRejectedValueOnce(new Error('full'))
    fireEvent.change(screen.getByRole('textbox', { name: 'Question' }), { target: { value: 'Still here' } })
    await screen.findByText('Draft storage is unavailable.')
    fireEvent.click(screen.getByRole('button', { name: 'Conversation history' }))
    fireEvent.click(await screen.findByRole('link', { name: 'S2' }))
    await screen.findByText('Draft not saved. Check your storage and try again.')
    expect(screen.getByDisplayValue('Still here')).toBeVisible()
    expect(fixture.replace).not.toHaveBeenCalled()
  })

  it('discards an earlier desk detail even when the server ignores cancellation', async () => {
    const page = open('&conversation=S1')
    let finish!: () => void
    fixture.load.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve([]) }))
    await waitFor(() => expect(fixture.load).toHaveBeenCalledOnce())
    expect(screen.queryByText('Only S1')).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
    route('&conversation=S2')
    page.rerender(<StudyDesk libraryId={id} />)
    expect(await screen.findByText('Only S2')).toBeVisible()
    await act(async () => finish())
    expect(screen.queryByText('Only S1')).toBeNull()
    expect(fixture.load).toHaveBeenCalledTimes(2)
    expect(fixture.getSession).not.toHaveBeenCalled()
    expect(fixture.activate).toHaveBeenCalledExactlyOnceWith('S2')
  })

  it('retains the question while loading and offers insertion beside an existing draft', async () => {
    let finish!: () => void
    fixture.load.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve([]) }))
    open('&conversation=S1')
    fireEvent.click(await screen.findByText('Bring question'))
    await waitFor(() => expect(finish).toBeDefined())
    await act(async () => finish())
    const input = await screen.findByDisplayValue('Practice question')
    fireEvent.change(input, { target: { value: 'Original' } })
    fireEvent.click(screen.getByText('Bring question'))
    expect(input).toHaveValue('Original')
    await act(async () => { fireEvent.click(screen.getByText('Insert question')) })
    expect(input).toHaveValue('Original\n\nPractice question')
    expect(fixture.send).not.toHaveBeenCalled()
  })

  it('keeps the material return on history links and drops the previous answer', async () => {
    open('&conversation=S1&answer=3&return=' + encodeURIComponent('/courses/statistics?material=M&page=2'))
    await screen.findByText('Only S1')
    fireEvent.click(screen.getByRole('button', { name: 'Conversation history' }))
    const url = new URL((await screen.findByRole('link', { name: 'S2' })).getAttribute('href')!, location.origin)
    expect(url.searchParams.get('return')).toBe('/courses/statistics?material=M&page=2&dt_workspace=study')
    expect(url.searchParams.has('answer')).toBe(false)
  })

  it('retains a pending question across creation and the next history read, once and unsent', async () => {
    const page = open('', [])
    fireEvent.click(await screen.findByText('Bring question'))
    await waitFor(() => expect(fixture.replace).toHaveBeenCalledWith(desk + '&conversation=created&dt_workspace=study', { scroll: false }))
    route('&conversation=created')
    page.rerender(<StudyDesk libraryId={id} />)
    expect(await screen.findByDisplayValue('Practice question')).toBeVisible()
    expect(fixture.save).toHaveBeenCalledWith({ text: 'Practice question', attachments: [] }, 'study',
      'study-desk:course:statistics:created', expect.any(Object))
    fireEvent.change(screen.getByRole('textbox', { name: 'Question' }), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Conversation history' }))
    await screen.findByRole('link', { name: 'created' })
    expect(screen.getByRole('textbox', { name: 'Question' })).toHaveValue('')
    expect(fixture.send).not.toHaveBeenCalled()
  })
})
