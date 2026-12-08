import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CourseMaterials } from '@/features/learner-studio/CourseMaterials'
import type { CourseMaterial, KnowledgePoint } from '@/lib/course-materials-api'

const fixture = vi.hoisted(() => ({
  list: vi.fn(),
  pages: vi.fn(),
  page: vi.fn(),
  evidence: vi.fn(),
  replace: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => params ? `${key}:${Object.values(params).join('/')}` : key,
    i18n: { language: 'zh', resolvedLanguage: 'zh' },
  }),
}))
vi.mock('@/features/learner-studio/CoursePractice', () => ({ CoursePractice: () => null }))
vi.mock('@/features/learner-studio/CourseGlossary', () => ({ CourseGlossary: () => null }))
vi.mock('@/features/learner-studio/SourceConversationAction', () => ({ SourceConversationAction: () => null }))
vi.mock('@/lib/course-materials-api', async original => ({
  ...await original<typeof import('@/lib/course-materials-api')>(),
  listCourseMaterials: fixture.list,
  listMaterialPages: fixture.pages,
  getCourseMaterial: vi.fn(),
  confirmKnowledgePoint: vi.fn(),
  deleteCourseMaterial: vi.fn(),
  getMaterialPage: fixture.page,
  readPointEvidence: fixture.evidence,
  retryCourseMaterial: vi.fn(),
  uploadCourseMaterial: vi.fn(),
  replaceCourseMaterial: fixture.replace,
}))

const point = (changes: Partial<KnowledgePoint> = {}): KnowledgePoint => ({
  id: 'kp-1', chapter_id: '', title: '置信区间的含义', summary: 'summary', page: 2,
  evidence: [{ page: 2, start: 0, end: 20, quote: '第一行原文\n第二行原文\n第三行原文', quote_hash: 'hash', ocr: false }],
  syllabus_matches: [], status: 'candidate', confirmed_at: 0, terms: [], ...changes,
})

const material = (changes: Partial<CourseMaterial> = {}): CourseMaterial => ({
  id: 'material-1', course_id: 'course-1', filename: 'lecture.pdf', version: 'v1',
  size_bytes: 10, page_count: 3, page_kind: 'page', parser: 'text', parser_signature: 'sig',
  status: 'ready', reason: '', created_at: 0, updated_at: 0, task_id: '',
  counts: { available: 1, partial: 0, unavailable: 2, ocr: 0 }, chapters: [],
  knowledge_points: [], units: [], alignment_version: '', alignment_source: '',
  alignment_updated_at: 0, resource_id: '', ...changes,
})

beforeEach(() => {
  window.history.replaceState({}, "", "/")
  vi.clearAllMocks()
  fixture.list.mockResolvedValue({ materials: [material()], capability: null })
  fixture.pages.mockResolvedValue({ version: 'v1', pages: [] })
  fixture.page.mockResolvedValue({
    version: 'v1',
    page: { number: 2, status: 'unavailable', reason: 'image_only', characters: 0, ocr: false, images: 1, text: '' },
  })
  fixture.evidence.mockResolvedValue({
    point_id: 'kp-1', title: '置信区间的含义', material_id: 'material-1', filename: 'lecture.pdf', version: 'v1',
    status: 'candidate', page: 2, quote: '第一行原文\n第二行原文\n第三行原文', evidence: [], reason: 'ok', stale: false,
  })
})

describe('Stage 2 course-material evidence guidance', () => {
  it('renders the first citation with a two-line quote and opens the original through the evidence path', async () => {
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [point()] })], capability: null })
    render(<CourseMaterials courseId="course-1" />)

    const card = await screen.findByRole('complementary', { name: '第一条引文' })
    expect(card).toHaveTextContent('置信区间的含义')
    expect(card).toHaveTextContent('第一行原文')
    expect(card).toHaveTextContent('第二行原文')
    expect(card).not.toHaveTextContent('第三行原文')
    expect(card).toHaveTextContent('lecture.pdf · 第 2 页')

    fireEvent.click(within(card).getByRole('button', { name: '查看原页' }))
    await waitFor(() => expect(fixture.evidence).toHaveBeenCalledWith('course-1', 'kp-1'))
    const dialog = await screen.findByRole('dialog', { name: '原件' })
    expect(dialog).toHaveTextContent('第一行原文')
    expect(fixture.page).toHaveBeenCalledWith('course-1', 'material-1', 2)
  })

  it('marks a low-confidence OCR first citation on the card and above the quote in its evidence dialog', async () => {
    const ocrPoint = point({
      evidence: [{ page: 2, start: 0, end: 20, quote: '第一行原文\n第二行原文\n第三行原文', quote_hash: 'hash', ocr: true }],
    })
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [ocrPoint] })], capability: null })
    fixture.pages.mockResolvedValue({
      version: 'v1',
      pages: [
        { number: 1, status: 'available', reason: 'text_layer', characters: 200, ocr: false, images: 0 },
        { number: 2, status: 'partial', reason: 'ocr_low_confidence', characters: 180, ocr: true, images: 1, ocr_confidence: 0.42 },
        { number: 3, status: 'available', reason: 'text_layer', characters: 200, ocr: false, images: 0 },
      ],
    })
    fixture.page.mockResolvedValue({
      version: 'v1',
      page: { number: 2, status: 'partial', reason: 'ocr_low_confidence', characters: 180, ocr: true, images: 1, text: '识别出的页面文字' },
    })
    render(<CourseMaterials courseId="course-1" />)

    const card = await screen.findByRole('complementary', { name: '第一条引文' })
    expect(await within(card).findByText(/本页 OCR 置信度低/)).toBeVisible()
    expect(card.textContent).toContain('对照原件')
    expect(card.textContent).toContain('learner.courseMaterials.ocrConfidence:42')

    fireEvent.click(within(card).getByRole('button', { name: '查看原页' }))
    const dialog = await screen.findByRole('dialog', { name: '原件' })
    const warning = await within(dialog).findByText(/本页 OCR 置信度低/)
    expect(warning).toBeVisible()
    const quote = dialog.querySelector('blockquote')
    expect(quote).toBeTruthy()
    expect(warning.compareDocumentPosition(quote!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(dialog.textContent).toContain('learner.courseMaterials.ocrConfidence:42')
  })

  it('loads the first citation material’s page rows even when another material is selected', async () => {
    const ocrPoint = point({
      evidence: [{ page: 2, start: 0, end: 20, quote: '扫描识别出的引文。', quote_hash: 'hash', ocr: true }],
    })
    fixture.list.mockResolvedValue({
      materials: [
        material({ id: 'material-0', filename: 'text.pdf', knowledge_points: [] }),
        material({ id: 'material-1', filename: 'scan.pdf', knowledge_points: [ocrPoint] }),
      ],
      capability: null,
    })
    fixture.pages.mockImplementation(async (_course: string, materialId: string) => ({
      version: 'v1',
      pages: materialId === 'material-1'
        ? [{ number: 2, status: 'partial' as const, reason: 'ocr_low_confidence', characters: 180, ocr: true, images: 1, ocr_confidence: 0.42 }]
        : [{ number: 1, status: 'available' as const, reason: 'text_layer', characters: 200, ocr: false, images: 0 }],
    }))
    render(<CourseMaterials courseId="course-1" />)

    const card = await screen.findByRole('complementary', { name: '第一条引文' })
    expect(await within(card).findByText(/本页 OCR 置信度低/)).toBeVisible()
    expect(fixture.pages).toHaveBeenCalledWith('course-1', 'material-1')
  })

  it('uses a generic compare-with-original OCR caution when evidence is OCR but the page row is unavailable', async () => {
    const ocrPoint = point({
      evidence: [{ page: 2, start: 0, end: 20, quote: '第一行原文\n第二行原文\n第三行原文', quote_hash: 'hash', ocr: true }],
    })
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [ocrPoint] })], capability: null })
    fixture.pages.mockResolvedValue({ version: 'v1', pages: [] })
    fixture.page.mockResolvedValue({
      version: 'v1',
      page: { number: 2, status: 'available', reason: 'text_layer', characters: 180, ocr: true, images: 1, text: '识别出的页面文字' },
    })
    render(<CourseMaterials courseId="course-1" />)

    const card = await screen.findByRole('complementary', { name: '第一条引文' })
    expect(await within(card).findByText('OCR 识别结果请对照原件核对。')).toBeVisible()
    expect(card.textContent).not.toContain('OCR 置信度低')

    fireEvent.click(within(card).getByRole('button', { name: '查看原页' }))
    const dialog = await screen.findByRole('dialog', { name: '原件' })
    expect(await within(dialog).findByText('OCR 识别结果请对照原件核对。')).toBeVisible()
  })

  it('does not warn as low-confidence when the OCR page row shows a healthy confidence', async () => {
    const ocrPoint = point({
      evidence: [{ page: 2, start: 0, end: 20, quote: '第一行原文', quote_hash: 'hash', ocr: true }],
    })
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [ocrPoint] })], capability: null })
    fixture.pages.mockResolvedValue({
      version: 'v1',
      pages: [{ number: 2, status: 'available', reason: 'text_layer', characters: 200, ocr: true, images: 1, ocr_confidence: 0.91 }],
    })
    render(<CourseMaterials courseId="course-1" />)

    const card = await screen.findByRole('complementary', { name: '第一条引文' })
    await waitFor(() => expect(fixture.pages).toHaveBeenCalled())
    expect(card.textContent).not.toContain('OCR 置信度低')
    expect(card.textContent).not.toContain('OCR 识别结果请对照原件核对')
  })

  it('opens a deep-linked real citation directly at its original passage', async () => {
    window.history.replaceState({}, "", "/?citation=kp-1")
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [point()] })], capability: null })
    render(<CourseMaterials courseId="course-1" />)

    await waitFor(() => expect(fixture.evidence).toHaveBeenCalledWith('course-1', 'kp-1'))
    expect(await screen.findByRole('dialog', { name: '原件' })).toHaveTextContent('第一行原文')
  })

  it('shows the concise readable-without-points guidance instead of inventing a citation', async () => {
    render(<CourseMaterials courseId="course-1" />)
    expect(await screen.findByText('资料已可读，可直接提问查看原文出处。')).toBeVisible()
    expect(screen.queryByRole('complementary', { name: '第一条引文' })).toBeNull()
  })

  it('banners image-only pages, explains one scanned page, and keeps replacement behind precheck plus confirmation', async () => {
    fixture.pages.mockResolvedValue({
      version: 'v1',
      pages: [
        { number: 1, status: 'available', reason: 'text_layer', characters: 200, ocr: false, images: 0 },
        { number: 2, status: 'unavailable', reason: 'image_only', characters: 0, ocr: false, images: 1 },
        { number: 3, status: 'unavailable', reason: 'image_only', characters: 0, ocr: false, images: 1 },
      ],
    })
    render(<CourseMaterials courseId="course-1" />)

    expect(await screen.findByText('2/3 页为扫描图片，暂无文字层，无法生成引文。')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '第 2 页' }))
    const reader = await screen.findByRole('dialog', { name: '原件' })
    expect(reader).toHaveTextContent('这一页是扫描图片，没有文字层，暂时无法引用。')
    expect(reader.textContent).not.toContain('OCR')

    fireEvent.click(within(reader).getByRole('button', { name: '换文字版 PDF' }))
    const replacementInput = screen.getByLabelText('选择替换文件') as HTMLInputElement
    fireEvent.change(replacementInput, { target: { files: [new File([new Uint8Array(26_214_401)], 'too-large.pdf')] } })
    expect(await screen.findByRole('alert')).toHaveTextContent('25 MiB')
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(fixture.replace).not.toHaveBeenCalled()

    fireEvent.click(within(reader).getByRole('button', { name: '换文字版 PDF' }))
    const valid = new File(['text layer'], 'text-version.pdf', { type: 'application/pdf' })
    fireEvent.change(replacementInput, { target: { files: [valid] } })
    const confirmation = await screen.findByRole('alertdialog', { name: '替换此文件' })
    expect(confirmation).toHaveTextContent('text-version.pdf')
    expect(confirmation).toHaveTextContent('指向旧原件的引文会标为已失效')
    expect(fixture.replace).not.toHaveBeenCalled()
  })

  it('explains a low-confidence OCR page in actionable words and never shows the raw reason code', async () => {
    fixture.pages.mockResolvedValue({
      version: 'v1',
      pages: [
        { number: 1, status: 'available', reason: 'text_layer', characters: 200, ocr: false, images: 0 },
        { number: 2, status: 'partial', reason: 'ocr_low_confidence', characters: 180, ocr: true, images: 1, ocr_confidence: 0.42 },
        { number: 3, status: 'available', reason: 'text_layer', characters: 200, ocr: false, images: 0 },
      ],
    })
    render(<CourseMaterials courseId="course-1" />)

    // The page chip carries the localized explanation: name the low confidence,
    // point at the original, and offer the clearer-text-version way forward.
    const guidance = await screen.findByText(/OCR 置信度低/)
    expect(guidance.textContent).toContain('对照原件')
    expect(guidance.textContent).toContain('文字版')
    expect(document.body.textContent).not.toContain('ocr_low_confidence')
  })
})
