import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CourseMaterials } from '@/features/learner-studio/CourseMaterials'
import type { CourseMaterial, KnowledgePoint } from '@/lib/course-materials-api'

const fixture = vi.hoisted(() => ({
  list: vi.fn(),
  pages: vi.fn(),
  jobs: vi.fn(),
  pick: vi.fn(),
  realPick: null as null | ((...args: never[]) => unknown),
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
vi.mock('@/features/learner-studio/first-citation', async original => {
  const actual = await original<typeof import('@/features/learner-studio/first-citation')>()
  fixture.realPick = actual.pickFirstCitation as never
  return { ...actual, pickFirstCitation: fixture.pick }
})
// Uploads stay real so the client precheck and the fetch boundary both run.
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

const point = (id: string, quote: string): KnowledgePoint => ({
  id, chapter_id: 'chapter-1', title: id, summary: '', page: 1,
  evidence: [{ page: 1, start: 0, end: quote.length, quote, quote_hash: `hash-${id}`, ocr: false }],
  syllabus_matches: [], status: 'confirmed', confirmed_at: 0, terms: [],
})

const material = (changes: Partial<CourseMaterial> = {}): CourseMaterial => ({
  id: 'material-1', course_id: 'course-1', filename: 'lecture.pdf', version: 'v1',
  size_bytes: 10, page_count: 2, page_kind: 'page', parser: 'text', parser_signature: 'sig',
  status: 'ready', reason: '', created_at: 0, updated_at: 0, task_id: '',
  counts: { available: 2, partial: 0, unavailable: 0, ocr: 0 }, chapters: [],
  knowledge_points: [], units: [], alignment_version: '', alignment_source: '',
  alignment_updated_at: 0, resource_id: '', ...changes,
})

const file = (name: string, bytes: number) => new File([new Uint8Array(bytes)], name, { type: 'application/pdf' })

function uploadInput(): HTMLInputElement {
  return document.querySelector('input[data-course-material-upload]') as HTMLInputElement
}

// The selected material's page-rows effect resolves asynchronously after
// mount. Wait for that request and flush its setState inside act() so the
// update cannot land between wrapped interactions or during teardown,
// which React reports as an act(...) warning.
async function renderCourseMaterials() {
  const view = render(<CourseMaterials courseId="course-1" />)
  await waitFor(() => expect(fixture.pages).toHaveBeenCalled())
  await act(async () => {})
  return view
}

let fetchSpy: ReturnType<typeof vi.fn>

beforeEach(() => {
  fixture.language = 'zh'
  fixture.list.mockReset()
  fixture.list.mockResolvedValue({ materials: [material()], capability: null })
  fixture.pages.mockReset()
  fixture.pages.mockResolvedValue({ version: 'v1', pages: [] })
  fixture.jobs.mockReset()
  fixture.jobs.mockResolvedValue([])
  fixture.pick.mockReset()
  fixture.pick.mockImplementation(fixture.realPick!)
  fetchSpy = vi.fn().mockRejectedValue(new Error('offline'))
  vi.stubGlobal('fetch', fetchSpy)
})

describe('BUG-3 CourseMaterials first citation uses the shared picker', () => {
  it('selects the first citation with pickFirstCitation(readable, locale)', async () => {
    const unread = material({ id: 'unread', filename: 'unread.pdf', page_count: 0, knowledge_points: [point('unread-point', 'Never shown')] })
    const ready = material({ knowledge_points: [point('english-point', 'Variance measures spread.'), point('chinese-point', '方差衡量离散程度。')] })
    fixture.list.mockResolvedValue({ materials: [unread, ready], capability: null })
    await renderCourseMaterials()

    const aside = await screen.findByRole('complementary', { name: '第一条引文' })
    expect(within(aside).getByRole('heading', { name: 'chinese-point' })).toBeVisible()
    expect(fixture.pick).toHaveBeenCalled()
    const [materials, locale] = fixture.pick.mock.calls.at(-1)!
    expect(materials.map((item: CourseMaterial) => item.id)).toEqual(['material-1'])
    expect(locale).toBe('zh-CN')
  })

  it('renders whatever the shared picker returns', async () => {
    const ready = material({ knowledge_points: [point('first-point', '第一条。'), point('shared-choice', '第二条。')] })
    fixture.list.mockResolvedValue({ materials: [ready], capability: null })
    fixture.pick.mockImplementation((materials: CourseMaterial[]) => {
      const choice = materials[0]?.knowledge_points[1]
      return choice ? { material: materials[0], point: choice, quote: choice.evidence[0].quote, evidence: choice.evidence[0] } : null
    })
    await renderCourseMaterials()

    const aside = await screen.findByRole('complementary', { name: '第一条引文' })
    expect(within(aside).getByRole('heading', { name: 'shared-choice' })).toBeVisible()
  })
})

describe('UX-2 CourseMaterials single-file failures name the file', () => {
  it('prefixes a precheck refusal with the filename', async () => {
    await renderCourseMaterials()
    await screen.findByText('lecture.pdf')
    fireEvent.change(uploadInput(), { target: { files: [file('huge.pdf', 26_214_401)] } })

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toMatch(/^huge\.pdf · .*25 MiB/)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('prefixes a generic upload failure with the filename and keeps retry', async () => {
    await renderCourseMaterials()
    await screen.findByText('lecture.pdf')
    fireEvent.change(uploadInput(), { target: { files: [file('notes.pdf', 10)] } })

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('notes.pdf · 这个文件暂时无法读取')
    expect(within(alert).getByRole('button', { name: '重试' })).toBeVisible()
  })

  it('prefixes a server file rejection with the filename exactly once', async () => {
    fetchSpy.mockResolvedValue(Response.json({
      detail: { code: 'empty_file', message: 'The file is empty.', suffix: '.pdf' },
    }, { status: 400 }))
    await renderCourseMaterials()
    await screen.findByText('lecture.pdf')
    fireEvent.change(uploadInput(), { target: { files: [file('blank.pdf', 10)] } })

    const alert = await screen.findByRole('alert')
    await waitFor(() => expect(alert.textContent).toContain('blank.pdf · 空文件无法读取'))
    expect(alert.textContent!.split('blank.pdf')).toHaveLength(2)
  })

  it('prefixes a replacement precheck refusal with the replacement filename', async () => {
    await renderCourseMaterials()
    fireEvent.click(await screen.findByRole('button', { name: '替换此文件' }))
    fireEvent.change(screen.getByLabelText('选择替换文件'), { target: { files: [file('huge-replacement.pdf', 26_214_401)] } })

    expect(screen.getByRole('alert').textContent).toMatch(/^huge-replacement\.pdf · .*25 MiB/)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('does not double the filename when a batch failure is retried as a single upload', async () => {
    await renderCourseMaterials()
    await screen.findByText('lecture.pdf')
    fireEvent.change(uploadInput(), { target: { files: [file('one.pdf', 10), file('two.pdf', 10)] } })
    await waitFor(() => expect(screen.getAllByRole('alert')).toHaveLength(2))
    const [first] = screen.getAllByRole('alert')
    expect(first.textContent).toMatch(/^one\.pdf · /)
    fireEvent.click(within(first).getByRole('button'))
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(3))
    await waitFor(() => expect(screen.getAllByRole('alert').some(alert => /^one\.pdf · 这个文件暂时无法读取/.test(alert.textContent!))).toBe(true))
    for (const alert of screen.getAllByRole('alert')) expect(alert.textContent!.split('one.pdf').length).toBeLessThanOrEqual(2)
  })
})
