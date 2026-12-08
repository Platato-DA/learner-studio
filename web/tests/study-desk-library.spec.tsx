import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { LibrarySources, selectedLibrarySources } from '@/features/study-desk/LibrarySources'
import { StudyRequestError, type LibrarySource, type LibraryView } from '@/features/study-desk/api'

const fixture = vi.hoisted(() => ({ locale: 'en', request: vi.fn(), replace: vi.fn(), search: 'conversation=session-old' }))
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
