import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/shared/api/errors'
import { CourseMaterials } from '@/features/learner-studio/CourseMaterials'
import { MaterialOriginalPdfViewer } from '@/features/learner-studio/MaterialOriginalPdfViewer'
import type { CourseMaterial, KnowledgePoint } from '@/lib/course-materials-api'
import { IMPORT_INTENT_KEY } from '@/lib/workbench-entry'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { mockMaterialPdf } from './setup/material-pdf'

const fixture = vi.hoisted(() => ({
  list: vi.fn(),
  pages: vi.fn(),
  page: vi.fn(),
  evidence: vi.fn(),
  replace: vi.fn(),
  vision: vi.fn(),
  options: vi.fn(),
}))

const recipient = {
  active: null,
  options: [{
    profile_id: 'p1', model_id: 'm1', provider: 'openai', model: 'fixture-vl',
    is_local: true, credential_configured: true, supports_vision: true, vision_recipient: 'a'.repeat(64),
  }],
}
vi.mock('next/navigation', () => ({ useRouter: () => ({ replace: vi.fn() }) }))
vi.mock('@/lib/llm-options', () => ({ listLLMOptions: fixture.options }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => params ? `${key}:${Object.values(params).join('/')}` : key,
    i18n: { language: 'zh', resolvedLanguage: 'zh' },
  }),
}))
vi.mock('@/features/learner-studio/CoursePractice', () => ({ CoursePractice: () => null }))
vi.mock('@/features/learner-studio/CourseGlossary', () => ({ CourseGlossary: () => null }))
vi.mock('@/features/learner-studio/SourceConversationAction', () => ({
  SourceConversationAction: ({ label, prompt }: { label: string; prompt: string }) =>
    <button title={prompt}>{label}</button>,
}))
vi.mock('@/lib/course-materials-api', async original => ({
  ...await original<typeof import('@/lib/course-materials-api')>(),
  listCourseMaterials: fixture.list,
  listMaterialPages: fixture.pages,
  getCourseMaterial: vi.fn(),
  confirmKnowledgePoint: vi.fn(),
  deleteCourseMaterial: vi.fn(),
  getMaterialPage: fixture.page,
  readMaterialPageWithVision: fixture.vision,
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

let pdf: ReturnType<typeof mockMaterialPdf>

beforeEach(() => {
  pdf = mockMaterialPdf()
  window.history.replaceState({}, "", "/")
  vi.clearAllMocks()
  fixture.options.mockResolvedValue(recipient)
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

async function confirmRead() {
  const submit = await screen.findByRole('button', { name: '发送并读取' })
  await waitFor(() => expect(submit).toBeEnabled())
  await act(async () => { fireEvent.click(submit) })
}

describe('PDF originals', () => {
  it('reloads a changed recipient and waits for new consent before resending', async () => {
    const aliased = { ...recipient.options[0], model_name: 'Shared alias' }
    fixture.options.mockResolvedValueOnce({ active: null, options: [aliased] }).mockResolvedValueOnce({
      active: null,
      options: [{ ...aliased, model: 'new-model', is_local: false, vision_recipient: 'b'.repeat(64) }],
    })
    fixture.vision.mockRejectedValueOnce(new ApiError({
      code: 'vision_recipient_changed', status: 409, message: 'changed', scope: 'network', retryable: false,
    })).mockResolvedValueOnce({ material: material(), page: { number: 2, text: '', visual_text: 'new text', visual_read: true } })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    fireEvent.click(await reader.findByRole('button', { name: '识别本页画面' }))
    expect(await screen.findByText(/fixture-vl/)).toHaveTextContent('Shared alias')
    await confirmRead()
    const updated = within(await screen.findByRole('alertdialog'))
    expect(await updated.findByText(/new-model/)).toHaveTextContent('云端模型')
    expect(updated.getByText(/new-model/)).toHaveTextContent('Shared alias')
    expect(updated.queryByText(/fixture-vl/)).not.toBeInTheDocument()
    expect(updated.getByRole('alert')).toHaveTextContent('请重新确认接收方')
    expect(fixture.options).toHaveBeenLastCalledWith({ force: true })
    expect(fixture.vision).toHaveBeenCalledExactlyOnceWith('course-1', 'material-1', 2, 'v1', 'a'.repeat(64))
    await confirmRead()
    expect(fixture.vision).toHaveBeenLastCalledWith('course-1', 'material-1', 2, 'v1', 'b'.repeat(64))
    expect(await reader.findByRole('button', { name: '重新识别画面' })).toBeEnabled()
  })

  it.each(['', '图文讲义正文'])('confirms just the selected page, then makes its text available for study and chat (%s)', async text => {
    const pending = Promise.withResolvers<unknown>()
    fixture.vision.mockReturnValueOnce(pending.promise)
    fixture.page.mockResolvedValue({ version: 'v1', page: { number: 2, text, images: text ? 0 : 1, reason: text ? 'text_layer' : 'image_only' } })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    const read = await reader.findByRole('button', { name: '识别本页画面' })
    expect(reader.getByRole('button', { name: '带画面提问' })).toBeEnabled()
    if (!text) {
      expect(reader.queryByRole('button', { name: '就这页提问' })).toBeNull()
      expect(reader.queryByRole('link', { name: '学习这一页' })).toBeNull()
    }
    fireEvent.click(reader.getByRole('button', { name: '提取文本' }))
    fireEvent.click(read)
    const confirm = await screen.findByRole('alertdialog')
    expect(confirm).toHaveTextContent('「lecture.pdf」第 2 页')
    expect(confirm).toHaveTextContent('不含原文件名和其他页面')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Cancel' }))
    expect(fixture.vision).not.toHaveBeenCalled()
    fireEvent.click(read)
    await confirmRead()
    expect(fixture.vision).toHaveBeenCalledWith('course-1', 'material-1', 2, 'v1', 'a'.repeat(64))
    expect(reader.getByRole('button', { name: '正在识别画面…' })).toBeDisabled()
    pending.resolve({ material: material(), page: { number: 2, text, visual_text: 'μ=100', visual_read: true, reason: 'visual_read' } })
    expect(await reader.findByRole('button', { name: '重新识别画面' })).toBeEnabled()
    if (text) expect(reader.getByText(text)).toBeVisible()
    expect(reader.getByRole('note')).toHaveTextContent('由视觉模型读取，请对照原页画面核对')
    expect(reader.getByText('μ=100')).toBeVisible()
    expect(reader.getByRole('button', { name: '就这页提问' }).title).toContain('[本页画面识别]\nμ=100')
    expect(reader.getByRole('link', { name: '学习这一页' })).toBeVisible()
  })

  it('replaces rejected OCR in the open page and restores its course-level prompt', async () => {
    const blurry = {
      number: 2, status: 'partial', reason: 'ocr_low_confidence', text: '错误识别的文字',
      ocr: true, ocr_confidence: 0.42, images: 1, characters: 7,
    }
    const rescued = { ...blurry, text: '', reason: 'visual_read', visual_read: true, visual_text: 'μ=100', characters: 5 }
    fixture.pages.mockResolvedValue({ version: 'v1', pages: [blurry] })
    fixture.page.mockResolvedValue({ version: 'v1', page: blurry })
    fixture.vision.mockResolvedValueOnce({ material: material({ updated_at: 1 }), page: rescued })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    fireEvent.click(await reader.findByRole('button', { name: '提取文本' }))
    expect(reader.getByText(blurry.text)).toBeVisible()
    fixture.pages.mockResolvedValue({ version: 'v1', pages: [rescued] })
    fixture.page.mockResolvedValue({ version: 'v1', page: rescued })
    fireEvent.click(reader.getByRole('button', { name: '识别本页画面' }))
    await confirmRead()
    expect(await reader.findByText(rescued.visual_text)).toBeVisible()
    expect(reader.queryByText(blurry.text)).toBeNull()
    expect(reader.getByRole('button', { name: '就这页提问' }).title).not.toContain(blurry.text)
    const prompts = await screen.findAllByText('用这一页提问')
    for (const prompt of prompts) expect(prompt.title).toContain(rescued.visual_text)
  })

  it('keeps both text sources within the default excerpt and includes the full page on request', async () => {
    fixture.page.mockResolvedValue({ version: 'v1', page: {
      number: 2, text: '甲'.repeat(1200), visual_read: true, visual_text: '图例' + '乙'.repeat(1200),
    } })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    const ask = await reader.findByRole('button', { name: '就这页提问' })
    const excerpt = () => ask.title.split('\n\n').slice(1).join('\n\n')
    expect(excerpt()).toHaveLength(1000)
    expect(excerpt()).toContain('甲\n\n[本页画面识别]\n图例')
    fireEvent.click(reader.getByRole('button', { name: '使用整页原文' }))
    expect(excerpt()).toContain('甲'.repeat(1200))
    expect(excerpt()).toContain('乙'.repeat(1200))
  })

  it.each([
    ['vision_model_required', 422, '切换到支持图片'],
    ['vision_read_failed', 422, '请稍后重试'],
    ['vision_read_in_progress', 409, '本页正在识别'],
    ['image_unreadable', 422, '无法辨认'],
    ['version_conflict', 409, '文件已更新'],
  ] as const)('preserves previously read text after %s', async (code, status, message) => {
    fixture.page.mockResolvedValue({ version: 'v1', page: { number: 2, text: '正文', visual_text: '旧画面', visual_read: true } })
    fixture.vision.mockRejectedValueOnce(new ApiError({ code, status, message: code, scope: 'network', retryable: false }))
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    fireEvent.click(await reader.findByRole('button', { name: '提取文本' }))
    fireEvent.click(reader.getByRole('button', { name: '重新识别画面' }))
    await confirmRead()
    expect(await reader.findByRole('alert')).toHaveTextContent(message)
    expect(reader.getByText('正文')).toBeVisible()
    expect(reader.getByText('旧画面')).toBeVisible()
    if (code === 'vision_model_required') expect(reader.getByRole('link', { name: '模型设置' })).toHaveAttribute('href', expect.stringContaining('/settings/llm'))
  })

  it('shares pending bytes across page turns, cancels painting and releases the previous version', async () => {
    const download = Promise.withResolvers<Response>()
    const painting = Promise.withResolvers<void>()
    const cancel = vi.fn(() => painting.resolve())
    pdf.fetch.mockReturnValueOnce(download.promise)
    pdf.render.mockReturnValueOnce({ promise: painting.promise, cancel })
    const viewer = (page: number, version: string) => (
      <MaterialOriginalPdfViewer courseId="course-1" materialId="material-1" version={version}
        workspace="mine" filename="notes.PDF" page={page}>文字</MaterialOriginalPdfViewer>
    )
    const view = render(viewer(1, 'v1'))
    await waitFor(() => expect(pdf.fetch).toHaveBeenCalledTimes(1))
    expect(pdf.fetch.mock.calls[0][0]).toContain('dt_workspace=mine')
    view.rerender(viewer(2, 'v1'))
    download.resolve(new Response('%PDF-1.7'))
    await waitFor(() => expect(pdf.render).toHaveBeenCalledTimes(1))
    expect(pdf.fetch).toHaveBeenCalledTimes(1)
    expect(pdf.getPage.mock.calls).toEqual([[2]])
    view.rerender(viewer(3, 'v2'))
    expect(await screen.findByRole('img', { name: 'PDF 原件第 3 页' })).toBeVisible()
    expect(cancel).toHaveBeenCalledOnce()
    expect(pdf.destroy).toHaveBeenCalledOnce()
    expect(pdf.fetch.mock.calls[1][0]).toContain('version=v2')
  })

  it('renders the original once for the modal and keeps study actions and the text limit', async () => {
    const user = userEvent.setup()
    fixture.list.mockResolvedValue({ materials: [material({
      page_count: 14, knowledge_points: [point({ page: 1 })], parser: 'pymupdf', parser_signature: 'pymupdf-1.26.7|page-text-v1',
    })], capability: null })
    fixture.page.mockImplementation((_course, _material, number) => Promise.resolve({
      version: 'v1', page: { number, text: '采'.repeat(1000) + '末尾', images: 1, status: 'available' },
    }))
    render(<CourseMaterials courseId="course-1" />)
    expect(await screen.findByRole('button', { name: '重新读取' })).toBeEnabled()
    const pages = within(screen.getByRole('group', { name: '页面' }))
    await user.click(pages.getByRole('button', { name: /第 1 页/ }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    const button = (name: string) => reader.getByRole('button', { name })
    const image = (number: number) => reader.findByRole('img', { name: `PDF 原件第 ${number} 页` })
    expect(await image(1)).toHaveAttribute('width', '640')
    expect(button('原页画面')).toHaveAttribute('aria-pressed', 'true')
    expect(reader.getByRole('link', { name: '下载原件' })).toHaveAttribute('href', expect.stringContaining('#page=1'))
    expect(reader.getByRole('link', { name: '学习这一页' })).toBeVisible()
    expect(button('练一道')).toBeEnabled()
    expect(button('就这页提问').title).not.toContain('末尾')
    fireEvent.click(button('使用整页原文'))
    expect(button('就这页提问').title).toContain('末尾')
    fireEvent.click(button('放大'))
    await waitFor(() => expect(reader.getByRole('img')).toHaveAttribute('width', '800'))
    // The zoomed page scrolls inside its own viewport: the container keeps a
    // readable floor and ceiling instead of collapsing or bursting the dialog.
    const scrollBox = reader.getByRole('img').parentElement!
    expect(scrollBox).toHaveClass('overflow-auto')
    expect(scrollBox.className).toContain('min-h-[220px]')
    expect(scrollBox.className).toContain('max-h-')
    fireEvent.click(button('适应宽度，当前 125%'))
    fireEvent.click(button('提取文本'))
    expect(reader.getByText(/本页的图片或图表/)).toBeVisible()
    expect(reader.getByText(/采+末尾/)).toBeVisible()
    fireEvent.click(button('原页画面'))
    for (const number of [2, 3]) {
      fireEvent.click(button('Next page'))
      expect(await image(number)).toBeVisible()
    }
    const jump = reader.getByRole('textbox')
    await user.clear(jump)
    await user.type(jump, '1{Enter}')
    expect(await image(1)).toBeVisible()
    expect(pdf.fetch).toHaveBeenCalledTimes(1)
    const [url, options] = pdf.fetch.mock.calls[0]
    expect(url).toContain('/original?version=v1')
    expect(url).not.toContain('#')
    expect(options?.cache).toBe('no-store')
    expect(pdf.getDocument).toHaveBeenCalledTimes(1)
    await user.click(button('Close'))
    expect(pdf.destroy).toHaveBeenCalledTimes(1)
  })

  it.each(['render', 'invalid bytes', 'expired version'])('recovers from %s while keeping text and download available', async failure => {
    if (failure === 'render') pdf.render.mockImplementationOnce(() => { throw new Error('canvas failed') })
    else pdf.fetch.mockResolvedValueOnce(new Response('no PDF', { status: failure === 'expired version' ? 409 : 200 }))
    fixture.page.mockResolvedValue({ version: 'v1', page: { number: 2, text: '正常正文', images: 0 } })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    expect(await reader.findByRole('alert')).toHaveTextContent('无法显示 PDF')
    expect(reader.getByRole('link', { name: '下载原件' })).toBeVisible()
    if (failure !== 'render') expect(pdf.getDocument).not.toHaveBeenCalled()
    if (failure === 'render') {
      fireEvent.click(reader.getByRole('button', { name: '提取文本' }))
      expect(reader.getByText('正常正文')).toBeVisible()
    } else {
      fireEvent.click(reader.getByRole('button', { name: '重试' }))
      expect(await reader.findByRole('img')).toBeVisible()
    }
  })

  it('rejects a different page even on a matching material version', async () => {
    fixture.page.mockResolvedValue({ version: 'v1', page: { number: 1, text: '其他页', images: 0 } })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    expect(await reader.findByText(/这段引文与已保存的原件不一致/)).toBeVisible()
    expect(reader.queryByText('其他页')).toBeNull()
    expect(pdf.fetch).not.toHaveBeenCalled()
  })

  it.each(['pptx', 'docx', 'txt', 'md', 'png'])('keeps %s in the existing text reader', async extension => {
    fixture.list.mockResolvedValue({ materials: [material({ filename: `notes.${extension}` })], capability: null })
    fixture.page.mockResolvedValue({ version: 'v1', page: { number: 2, text: '已有原文', images: 2 } })
    render(<CourseMaterials courseId="course-1" />)
    fireEvent.click(await screen.findByRole('button', { name: '第 2 页' }))
    const reader = within(await screen.findByRole('dialog', { name: '原件' }))
    expect(await reader.findByText('已有原文')).toBeVisible()
    expect(reader.queryByRole('button', { name: '原页画面' })).toBeNull()
    expect(reader.queryByRole('button', { name: '识别本页画面' })).toBeNull()
    expect(reader.queryByRole('button', { name: '带画面提问' })).toBeNull()
    expect(reader.queryByText(/本页的图片或图表/)).toBeNull()
    expect(pdf.fetch).not.toHaveBeenCalled()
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

  it('does not substitute an unrelated quotation after deliberate selection or a missing link', async () => {
    const withQuotes = material({ id: 'm1', filename: 'cited.pdf', knowledge_points: [point({})] })
    const empty = material({ id: 'm2', filename: 'notes.pdf', knowledge_points: [] })
    fixture.list.mockResolvedValue({ materials: [withQuotes, empty], capability: null })
    const { rerender } = render(<CourseMaterials courseId="course-1" />)
    expect(await screen.findByRole('complementary', { name: '第一条引文' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'notes.pdf' }))
    expect(screen.queryByRole('complementary', { name: '第一条引文' })).toBeNull()
    expect(screen.getByRole('button', { name: 'notes.pdf' })).toHaveAttribute('aria-pressed', 'true')
    rerender(<CourseMaterials courseId="course-1" action={{ kind: 'read', materialId: 'removed', page: 1 }} />)
    expect(await screen.findByText(/这段引文与已保存的原件不一致/)).toBeVisible()
    expect(screen.queryByRole('complementary', { name: '第一条引文' })).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'cited.pdf' }))
    expect(await screen.findByRole('complementary', { name: '第一条引文' })).toBeVisible()
  })

  it.each([
    'material=material-1&version=v2&page=2',
    'material=material-1&version=v1&point=kp-1&page=1',
    'material=material-1&point=foreign',
    'material=material-1&version=v1&page=0',
    'material=material-1&page=4',
    'material=material-1&page=two',
    'material=material-1&material=foreign&page=2',
    'citation=missing',
  ])('requires an explicit file choice before showing any evidence for %s', async query => {
    window.history.replaceState({}, '', '/courses/course-1?' + query + '#materials')
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [point()] })], capability: null })
    const readiness = vi.fn()
    const practice = vi.fn(() => <div>Practice</div>)
    render(<CourseMaterials courseId="course-1" renderPractice={practice} onReadinessChange={readiness} />)
    expect(await screen.findByText(/请重新选择文件/)).toBeVisible()
    expect(screen.queryByRole('complementary', { name: '第一条引文' })).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.queryByText(/第一行原文/)).toBeNull()
    expect(readiness).toHaveBeenLastCalledWith(expect.objectContaining({ ready: false, readableMaterial: undefined }))
    expect(practice).not.toHaveBeenCalled()
    expect(fixture.page).not.toHaveBeenCalled()
    expect(fixture.evidence).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'lecture.pdf' }))
    expect(await screen.findByRole('complementary', { name: '第一条引文' })).toBeVisible()
    expect(screen.getByText('Practice')).toBeVisible()
    expect(window.location.search).toBe('?material=material-1')
    expect(screen.queryByText(/请重新选择文件/)).toBeNull()
  })

  it('withdraws the reader and current citation if the linked page changed after the list arrived', async () => {
    window.history.replaceState({}, '', '/courses/course-1?material=material-1&page=2&version=v1')
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [point()] })], capability: null })
    const late = Promise.withResolvers<unknown>()
    fixture.page.mockReturnValueOnce(late.promise)
    const practice = () => <div>Current practice</div>
    render(<CourseMaterials courseId="course-1" renderPractice={practice} />)
    await screen.findByRole('dialog', { name: '原件' })
    await act(async () => late.resolve({ version: 'v2', page: { number: 2, text: 'Replacement content' } }))
    expect(await screen.findByText(/请重新选择文件/)).toBeVisible()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.queryByRole('complementary', { name: '第一条引文' })).toBeNull()
    expect(screen.queryByText('Current practice')).toBeNull()
    expect(document.body.textContent).not.toContain('Replacement content')
    const latest = Promise.withResolvers<unknown>()
    fixture.list.mockReturnValueOnce(latest.promise)
    fireEvent.click(screen.getByRole('button', { name: '选择当前版本' }))
    expect(screen.queryByRole('complementary', { name: '第一条引文' })).toBeNull()
    expect(screen.queryByText('Current practice')).toBeNull()
    await act(async () => latest.resolve({
      materials: [material({ version: 'v2', knowledge_points: [point({ title: '当前版本的新引文' })] })],
      capability: null,
    }))
    expect(await screen.findByRole('complementary', { name: '第一条引文' })).toHaveTextContent('当前版本的新引文')
    expect(screen.getByText('Current practice')).toBeVisible()
  })

  it('ignores a late page list after a different file is selected', async () => {
    const late = Promise.withResolvers<unknown>()
    fixture.list.mockResolvedValue({ materials: [material({ knowledge_points: [point()] }), material({ id: 'm2', filename: 'notes.pdf' })], capability: null })
    const { rerender } = render(<CourseMaterials courseId="course-1" />)
    await screen.findByRole('button', { name: 'notes.pdf' })
    await waitFor(() => expect(fixture.pages).toHaveBeenCalledTimes(1))
    fixture.pages.mockReturnValueOnce(late.promise)
    rerender(<CourseMaterials courseId="course-1" action={{ kind: 'read', materialId: 'material-1' }} />)
    await waitFor(() => expect(fixture.pages).toHaveBeenCalledTimes(2))
    fireEvent.click(screen.getByRole('button', { name: 'notes.pdf' }))
    late.resolve({ version: 'v1', pages: [{ number: 2, status: 'available' }] })
    await waitFor(() => expect(fixture.pages).toHaveBeenCalledWith('course-1', 'm2'))
    expect(screen.getByRole('button', { name: 'notes.pdf' })).toHaveAttribute('aria-pressed', 'true')
    expect(fixture.page).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).toBeNull()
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

  it('syncs the first citation to the selected material and truncates a 197-char filename', async () => {
    const longName = `week-01-${'采'.repeat(185)}.pdf`
    expect(longName.length).toBe(197)
    const first = material({
      id: 'material-0', filename: longName,
      knowledge_points: [point({ id: 'kp-a', title: '第一份材料的要点' })],
    })
    const second = material({
      id: 'material-1', filename: 'short.pdf',
      knowledge_points: [point({ id: 'kp-b', title: '第二份材料的要点' })],
    })
    fixture.list.mockResolvedValue({ materials: [first, second], capability: null })
    render(<CourseMaterials courseId="course-1" />)

    const card = await screen.findByRole('complementary', { name: '第一条引文' })
    expect(card).toHaveTextContent('第一份材料的要点')
    // A long filename ellipsizes in place and keeps the full name on hover,
    // instead of wrapping into a tall row or overflowing towards the chat.
    const pill = screen.getByRole('button', { name: longName })
    expect(pill).toHaveClass('truncate')
    expect(pill).not.toHaveAttribute('title')
    const describedBy = pill.getAttribute('aria-describedby')
    expect(describedBy).toBeTruthy()
    expect(document.getElementById(describedBy!)).toHaveTextContent(longName)
    // The selected-material heading and the citation card source line keep the
    // native full-text hint because they are static text; the interactive pill
    // uses the shared tooltip instead.
    const named = screen.getAllByTitle(longName)
    expect(named.length).toBeGreaterThanOrEqual(2)
    for (const element of named) expect(element).toHaveClass('truncate')

    fireEvent.click(screen.getByRole('button', { name: 'short.pdf' }))
    expect(await screen.findByRole('complementary', { name: '第一条引文' })).toHaveTextContent('第二份材料的要点')
    expect(screen.getByRole('complementary', { name: '第一条引文' })).not.toHaveTextContent('第一份材料的要点')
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

function singleImport(extra = '', overrides = {}) {
  const file = material({ filename: 'new.md', page_kind: 'block' })
  fixture.list.mockResolvedValue({ materials: [file] })
  const page = { number: 1, status: 'available', reason: 'text_layer', ocr: false, text: '演示课开放，周末除外。' }
  fixture.pages.mockResolvedValue({ version: file.version, pages: [page] })
  fixture.page.mockResolvedValue({ version: file.version, page })
  window.history.replaceState({}, '', '/courses/course-1?material=material-1' + extra)
  sessionStorage.setItem(IMPORT_INTENT_KEY, JSON.stringify({
    workspace: '', principalEpoch: recoveryPrincipalEpoch(), courseId: file.course_id,
    materialId: file.id, requestId: 'single', createdAt: Date.now(), ...overrides,
  }))
  pdf.fetch.mockImplementation(async (_url, init) => {
    const { op, request_id, run_id, rev, origin, change } = JSON.parse(String(init?.body))
    const reveal = op === 'reveal'
    return Response.json({
      schema: 'lab-artifact.v1', request_id, run_id, rev, origin, change, mode: 'teaching',
      binding_ref: 'b'.repeat(64), rule_ref: null, prompt: '补全这句话。', profile: null,
      response: { kind: 'self_check' }, view: { kind: 'cloze', page: 1, page_kind: 'block', left: '演示课开放，周末', right: '。' },
      state: reveal ? 'await_acceptance' : 'await_prediction',
      allowed: reveal ? ['dismiss'] : ['predict', 'reveal', 'dismiss'],
      ...(reveal ? { comparison: { original: '除外', source_verified: true } } : {}),
    })
  })
  return render(<CourseMaterials courseId={file.course_id} view="materials" />)
}

it('automatically masks a newly imported text, verifies against its source and consumes the marker once', async () => {
  const view = singleImport()
  const dialog = await screen.findByRole('dialog', { name: '学习工作台' })
  const blank = await within(dialog).findByRole('img', { name: '已遮住的词' })
  expect(blank.parentElement).toHaveTextContent('。')
  expect(dialog).toHaveTextContent('new.md')
  expect(dialog).not.toHaveTextContent('除外')
  expect(sessionStorage.getItem(IMPORT_INTENT_KEY)).toBeNull()
  fireEvent.click(within(dialog).getByRole('button', { name: '对照原句' }))
  await within(dialog).findByText(/已核对原文/)
  expect(dialog).toHaveTextContent('演示课开放，周末除外。')
  expect(fixture.vision).not.toHaveBeenCalled()
  expect(pdf.fetch.mock.calls.map(([url, init]) => [url, init?.method, JSON.parse(String(init?.body)).op]))
    .toEqual(['prepare', 'reveal'].map(op => ['/api/reasoning-labs/preview', 'POST', op]))
  fireEvent(window, new PopStateEvent('popstate'))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.getByRole('button', { name: '拿这句考我' })).toBeVisible()
  view.unmount()
  render(<CourseMaterials courseId="course-1" view="materials" />)
  await screen.findByRole('button', { name: '拿这句考我' })
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(pdf.fetch).toHaveBeenCalledTimes(2)
})

it.each([
  ['&conversation=S', {}], ['&citation=P', {}], ['', { principalEpoch: -1 }],
  ['', { workspace: 'other' }], ['', { courseId: 'other' }], ['', { materialId: 'other' }], ['', { createdAt: 1 }],
] as const)('does not launch a conflicting or stale import %s %o', async (query, overrides) => {
  singleImport(query, overrides)
  await waitFor(() => expect(sessionStorage.getItem(IMPORT_INTENT_KEY)).toBeNull())
  await waitFor(() => expect(fixture.list).toHaveBeenCalled())
  expect(screen.queryByRole('dialog', { name: '学习工作台' })).toBeNull()
  expect(pdf.fetch).not.toHaveBeenCalled()
})

it.each([401, 403, 404])('discards the open self-check and material on a background HTTP %i', async status => {
  singleImport()
  await screen.findByRole('img', { name: '已遮住的词' })
  fixture.list.mockRejectedValue(new ApiError({ status, code: 'denied', message: 'denied', scope: 'network', retryable: false }))
  fireEvent(window, new Event('focus'))
  await screen.findByText('无权限或课程不存在')
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(document.body.textContent).not.toContain('new.md')
  expect(document.body.textContent).not.toContain('演示课')
})
