import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CourseMaterials } from '@/features/learner-studio/CourseMaterials'
import { LibrarySources } from '@/features/study-desk/LibrarySources'
import type { LibraryView } from '@/features/study-desk/api'
import { precheckCourseMaterialFile, type CourseMaterial } from '@/lib/course-materials-api'
import { courseFileRejectionCopy } from '@/features/learner-studio/upload-error-copy'

const fixture = vi.hoisted(() => ({
  list: vi.fn(),
  pages: vi.fn(),
  jobs: vi.fn(),
  studyRequest: vi.fn(),
  language: 'zh',
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: fixture.language, resolvedLanguage: fixture.language },
  }),
}))
vi.mock('@/features/learner-studio/CoursePractice', () => ({ CoursePractice: () => null }))
vi.mock('@/features/learner-studio/CourseGlossary', () => ({ CourseGlossary: () => null }))
vi.mock('@/features/learner-studio/SourceConversationAction', () => ({ SourceConversationAction: () => null }))
// NOTE: uploadCourseMaterial / replaceCourseMaterial are deliberately NOT
// mocked — the real client precheck must run so these tests exercise the same
// path the browser takes.
vi.mock('@/lib/course-materials-api', async original => ({
  ...await original<typeof import('@/lib/course-materials-api')>(),
  listCourseMaterials: fixture.list,
  listMaterialPages: fixture.pages,
  confirmKnowledgePoint: vi.fn(),
  deleteCourseMaterial: vi.fn(),
  readPointEvidence: vi.fn(),
  retryCourseMaterial: vi.fn(),
  streamMaterialJobEvents: vi.fn(),
  listMaterialJobs: fixture.jobs,
}))
// NOTE: studyRequest is the study-desk network boundary — the upload precheck
// must run before it, so a refused file is proven never to reach the wire.
vi.mock('@/features/study-desk/api', async original => ({
  ...await original<typeof import('@/features/study-desk/api')>(),
  studyRequest: fixture.studyRequest,
}))

const material = (changes: Partial<CourseMaterial> = {}): CourseMaterial => ({
  id: 'material-1', course_id: 'course-1', filename: 'lecture.pdf', version: 'v1',
  size_bytes: 10, page_count: 2, page_kind: 'page', parser: 'text', parser_signature: 'sig',
  status: 'ready', reason: '', created_at: 0, updated_at: 0, task_id: '',
  counts: { available: 2, partial: 0, unavailable: 0, ocr: 1 }, chapters: [],
  knowledge_points: [], units: [], alignment_version: '', alignment_source: '',
  alignment_updated_at: 0, resource_id: '', ...changes,
})

function bigFile(name: string, bytes: number): File {
  return new File([new Uint8Array(bytes)], name, { type: 'application/pdf' })
}

function uploadInput(): HTMLInputElement {
  const input = document.querySelector('input[data-course-material-upload]') as HTMLInputElement
  expect(input).toBeTruthy()
  return input
}

async function pickFile(input: HTMLInputElement, file: File) {
  fireEvent.change(input, { target: { files: [file] } })
}

describe('server-aligned course filename precheck', () => {
  it.each([
    ['.pdf', { code: 'unsupported_file_type', suffix: '' }],
    ['..pdf', { code: 'unsupported_file_type', suffix: '' }],
    [' ... ', { code: 'missing_filename', suffix: '' }],
    ['   ', { code: 'missing_filename', suffix: '' }],
    ['file.', { code: 'unsupported_file_type', suffix: '' }],
  ] as const)('rejects %s exactly as the sanitized server filename rules do', (name, rejection) => {
    expect(precheckCourseMaterialFile(new File(['bytes'], name))).toEqual(rejection)
  })

  it.each([
    'folder/chapter.pdf',
    'folder\\chapter.pdf',
    'foo..pdf',
    // The server's strip order is intentional: stripping the outer dots can
    // expose whitespace, and pathlib then sees `.pdf` after that leading space.
    '. .pdf',
  ])('accepts the server-equivalent sanitized suffix in %s', name => {
    expect(precheckCourseMaterialFile(new File(['bytes'], name))).toBeNull()
  })
})

describe('course material file rejection UX (zh)', () => {
  let fetchSpy: ReturnType<typeof vi.fn>

  beforeEach(() => {
    fixture.language = 'zh'
    fixture.list.mockReset()
    fixture.list.mockResolvedValue({ materials: [material()], capability: null })
    fixture.pages.mockReset()
    fixture.pages.mockResolvedValue({ version: 'v1', pages: [] })
    fixture.jobs.mockReset()
    fixture.jobs.mockResolvedValue([])
    fetchSpy = vi.fn().mockRejectedValue(new Error('network must not be touched'))
    vi.stubGlobal('fetch', fetchSpy)
  })

  it('an oversized upload shows the three-way actionable zh copy, offers no retry, and never transmits', async () => {
    let deliver!: (result: { materials: CourseMaterial[]; capability: null }) => void
    fixture.list.mockReturnValueOnce(new Promise(resolve => { deliver = resolve }))
    render(<CourseMaterials courseId="course-1" />)
    await waitFor(() => expect(fixture.list).toHaveBeenCalled())
    await pickFile(uploadInput(), bigFile('huge.pdf', 26_214_401))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('拆分章节')
    expect(alert.textContent).toContain('压缩 PDF 并保留文字层')
    expect(alert.textContent).toContain('更小的文本版')
    expect(alert.textContent).toContain('25 MiB')
    expect(alert.textContent).not.toContain('File is larger than') // no raw English backend strings
    // A rejection can only fail again on retry — no retry affordance inside the alert.
    expect(alert.querySelector('button')).toBeNull()
    expect(fetchSpy).not.toHaveBeenCalled()

    await act(async () => deliver({ materials: [material()], capability: null }))
    expect(screen.getByText('lecture.pdf')).toBeVisible()
    expect(screen.getByRole('alert')).toHaveTextContent(/25 MiB.*拆分章节.*保留文字层.*更小的文本版/)
    await pickFile(uploadInput(), bigFile('ready.pdf', 10))
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByRole('alert')).not.toHaveTextContent('25 MiB'))
  })

  it('keeps replacement preflight feedback through a list refresh without opening confirmation', async () => {
    fixture.language = 'en'
    const view = render(<CourseMaterials courseId="course-1" />)
    await screen.findByText('lecture.pdf')
    let deliver!: (result: { materials: CourseMaterial[]; capability: null }) => void
    fixture.list.mockReturnValueOnce(new Promise(resolve => { deliver = resolve }))
    fixture.language = 'zh'
    view.rerender(<CourseMaterials courseId="course-1" />)

    fireEvent.click(screen.getByRole('button', { name: '替换此文件' }))
    await pickFile(screen.getByLabelText('选择替换文件') as HTMLInputElement, bigFile('huge.pdf', 26_214_401))
    expect(screen.getByRole('alert')).toHaveTextContent(/25 MiB.*拆分章节.*保留文字层.*更小的文本版/)
    await act(async () => deliver({ materials: [material()], capability: null }))
    expect(screen.getByRole('alert')).toHaveTextContent(/25 MiB.*拆分章节.*保留文字层.*更小的文本版/)
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('keeps list and upload retries tied to their own requests', async () => {
    fixture.list.mockRejectedValueOnce(new Error('List unavailable'))
    render(<CourseMaterials courseId="course-1" />)
    const listAlert = await screen.findByRole('alert')
    await pickFile(uploadInput(), bigFile('notes.pdf', 10))
    await waitFor(() => expect(screen.getAllByRole('alert')).toHaveLength(2))
    const uploadFailure = screen.getAllByRole('alert').find(alert => alert !== listAlert)!
    fireEvent.click(within(listAlert).getByRole('button'))
    await waitFor(() => expect(listAlert).not.toBeInTheDocument())
    expect(uploadFailure).toBeVisible()
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    fireEvent.click(within(uploadFailure).getByRole('button'))
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(2))
    expect(fixture.list).toHaveBeenCalledTimes(2)
  })

  it('an unsupported file type is refused before transmission with conversion guidance', async () => {
    render(<CourseMaterials courseId="course-1" />)
    await waitFor(() => expect(fixture.list).toHaveBeenCalled())
    await pickFile(uploadInput(), bigFile('slides.key', 100))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('.key')
    expect(alert.textContent).toContain('PDF')
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('exactly 25 MiB passes the client precheck (only the network mock sees it)', async () => {
    fetchSpy.mockResolvedValue(new Response(JSON.stringify({
      detail: { code: 'unexpected', message: 'stop here — parsing is irrelevant for this test' },
    }), { status: 400, headers: { 'Content-Type': 'application/json' } }))
    render(<CourseMaterials courseId="course-1" />)
    await waitFor(() => expect(fixture.list).toHaveBeenCalled())
    await pickFile(uploadInput(), bigFile('limit.pdf', 26_214_400))

    await waitFor(() => expect(fetchSpy).toHaveBeenCalled())
  })

  it('checks the server capability before asking to replace an original', async () => {
    fixture.list.mockResolvedValue({
      materials: [material()],
      capability: { max_bytes: 1024, max_pages: 200, formats: ['.pdf'], ocr: false },
    })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '替换此文件' }))
    await pickFile(screen.getByLabelText('选择替换文件') as HTMLInputElement, bigFile('new.pdf', 1025))

    expect(screen.getByRole('alert')).toHaveTextContent(/1,024 字节.*拆分章节/)
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(screen.getByText('lecture.pdf')).toBeVisible()
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('localizes a stale replacement and refreshes the original without writing again', async () => {
    fetchSpy.mockResolvedValueOnce(Response.json({
      detail: 'The original file has changed. Check the current file before replacing it.',
    }, { status: 409 })).mockResolvedValueOnce(Response.json({
      material: material({ filename: 'server.pdf', version: 'v2' }),
    }))
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '替换此文件' }))
    await pickFile(screen.getByLabelText('选择替换文件') as HTMLInputElement, bigFile('new.pdf', 1024))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '替换' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('已从服务器刷新当前原件')
    expect(alert).toHaveTextContent('请确认原件后再选择替换文件')
    expect(alert).not.toHaveTextContent('The original file has changed')
    expect(screen.getByText('server.pdf')).toBeVisible()
    expect(fetchSpy).toHaveBeenCalledTimes(2)
    expect(fetchSpy.mock.calls[0][1]).toMatchObject({ method: 'PUT' })
    expect(fetchSpy.mock.calls[1][1]).not.toHaveProperty('method', 'PUT')
  })

  it('retries only the readback when both a replacement receipt and the first read are lost', async () => {
    fetchSpy.mockRejectedValueOnce(new Error('Replacement response lost'))
      .mockRejectedValueOnce(new Error('Readback unavailable'))
      .mockResolvedValueOnce(Response.json({ material: material({ filename: 'server.pdf', version: 'v2' }) }))
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '替换此文件' }))
    await pickFile(screen.getByLabelText('选择替换文件') as HTMLInputElement, bigFile('new.pdf', 10))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '替换' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('请重试读取当前原件')
    fireEvent.click(within(alert).getByRole('button'))
    expect(await screen.findByText('server.pdf')).toBeVisible()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(fetchSpy.mock.calls.map(([, options]) => options?.method ?? 'GET')).toEqual(['PUT', 'GET', 'GET'])
  })

  it('rejection copy covers every server code in both languages without raw backend text', () => {
    const zh = (a: string) => a
    const en = (_a: string, b: string) => b
    for (const rejection of [
      { code: 'file_too_large', suffix: '.pdf' },
      { code: 'empty_file', suffix: '.pdf' },
      { code: 'unsupported_file_type', suffix: '.key' },
      { code: 'legacy_file_type', suffix: '.ppt', target: '.pptx' },
      { code: 'missing_filename', suffix: '' },
    ] as const) {
      for (const ux of [zh, en]) {
        const copy = courseFileRejectionCopy(rejection, ux as (a: string, b: string) => string)
        expect(copy.length).toBeGreaterThan(10)
      }
    }
    expect(courseFileRejectionCopy({ code: 'legacy_file_type', suffix: '.doc', target: '.docx' }, zh as never)).toContain('.docx')
  })
})

describe('study-desk library upload precheck (zh)', () => {
  const libraryView = (): LibraryView => ({
    library: { id: 'course:statistics', title: '统计学', owner: { kind: 'course', id: 'statistics' }, status: 'ready' },
    sources: [],
    links: [],
    related: [],
  })

  function renderLibrarySources() {
    return render(<LibrarySources view={libraryView()} workspace="study" choices={{}}
      applyChoices={() => {}} refresh={async () => {}} openOriginal={() => {}} />)
  }

  function libraryUploadInput(): HTMLInputElement {
    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    expect(input).toBeTruthy()
    return input
  }

  beforeEach(() => {
    fixture.studyRequest.mockReset()
    fixture.studyRequest.mockResolvedValue({ created: true })
  })

  it('refuses an oversized file with the actionable zh copy and never transmits it', async () => {
    renderLibrarySources()
    fireEvent.change(libraryUploadInput(), { target: { files: [bigFile('huge.pdf', 26_214_401)] } })

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('25 MiB')
    expect(alert.textContent).toContain('拆分章节')
    expect(alert.textContent).toContain('压缩 PDF 并保留文字层')
    expect(alert.textContent).not.toContain('File is larger than')
    expect(fixture.studyRequest).not.toHaveBeenCalled()
  })

  it('refuses an unsupported file type before transmission', async () => {
    renderLibrarySources()
    fireEvent.change(libraryUploadInput(), { target: { files: [bigFile('slides.key', 100)] } })

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('.key')
    expect(fixture.studyRequest).not.toHaveBeenCalled()
  })

  it('sends a file that passes the precheck to the library imports endpoint', async () => {
    renderLibrarySources()
    fireEvent.change(libraryUploadInput(), { target: { files: [bigFile('chapter.pdf', 1024)] } })

    await waitFor(() => expect(fixture.studyRequest).toHaveBeenCalledTimes(1))
    const [path, , body] = fixture.studyRequest.mock.calls[0] as unknown as [string, string, FormData]
    expect(path).toBe('/api/study-libraries/course%3Astatistics/imports')
    expect(body).toBeInstanceOf(FormData)
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
