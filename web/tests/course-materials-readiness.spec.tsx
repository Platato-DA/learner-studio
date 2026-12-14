import fc from 'fast-check'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { CourseMaterials, type CourseMaterialsReadiness } from '@/features/learner-studio/CourseMaterials'
import { primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import type { CourseMaterial, KnowledgePoint } from '@/lib/course-materials-api'

const fixture = vi.hoisted(() => ({ language: 'en', list: vi.fn(), pages: vi.fn(), page: vi.fn(), retry: vi.fn(), reading: vi.fn(), onReadiness: vi.fn() }))

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/lib/llm-options', () => ({ listLLMOptions: async () => ({
  active: null,
  options: [{
    profile_id: 'p1', model_id: 'm1', provider: 'openai', model: 'fixture-vl',
    is_local: true, credential_configured: true, supports_vision: true, vision_recipient: 'a'.repeat(64),
  }],
}) }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (text: string) => text, i18n: { language: fixture.language, resolvedLanguage: fixture.language } }),
}))
vi.mock('@/features/learner-studio/CoursePractice', () => ({ CoursePractice: () => null }))
vi.mock('@/lib/course-materials-api', async original => ({
  ...await original<typeof import('@/lib/course-materials-api')>(),
  listCourseMaterials: fixture.list,
  listMaterialPages: fixture.pages,
  getCourseMaterial: vi.fn(),
  confirmKnowledgePoint: vi.fn(),
  deleteCourseMaterial: vi.fn(),
  getMaterialPage: fixture.page,
  readPointEvidence: fixture.reading,
  retryCourseMaterial: fixture.retry,
  uploadCourseMaterial: vi.fn(),
}))

const point: KnowledgePoint = {
  id: 'kp-1', chapter_id: '', title: 'A claim', summary: 'What the page says', page: 1,
  evidence: [], syllabus_matches: [], status: 'candidate', confirmed_at: 0, terms: [],
}

const material = (changes: Partial<CourseMaterial> = {}): CourseMaterial => ({
  id: 'material-1', course_id: 'course-1', filename: 'lecture.pdf', version: 'v1',
  size_bytes: 10, page_count: 1, page_kind: 'page', parser: 'text', parser_signature: 'sig',
  status: 'ready', reason: '', created_at: 0, updated_at: 0, task_id: '',
  counts: { available: 1, partial: 0, unavailable: 0, ocr: 0 }, chapters: [],
  knowledge_points: [point], units: [], alignment_version: '', alignment_source: '',
  alignment_updated_at: 0, resource_id: '', ...changes,
})

beforeEach(() => {
  fixture.language = 'en'
  fixture.list.mockReset()
  fixture.pages.mockReset().mockResolvedValue({ pages: [] })
  fixture.page.mockReset()
  fixture.retry.mockReset()
  fixture.onReadiness.mockReset()
})

const expectReadiness = async (expected: Partial<CourseMaterialsReadiness>) => {
  await waitFor(() => expect(fixture.onReadiness).toHaveBeenCalledWith(expect.objectContaining(expected)))
}

it('keeps course study closed when there is no material', async () => {
  fixture.list.mockResolvedValue({ materials: [], capability: null })
  render(<CourseMaterials courseId="course-1" onReadinessChange={fixture.onReadiness} />)
  await expectReadiness({ courseId: 'course-1', ready: false, busy: false, reason: 'no-materials', knowledgePointCount: 0 })
})

it('opens course study once any material yields a knowledge point', async () => {
  fixture.list.mockResolvedValue({ materials: [material()], capability: { formats: ['pdf'], max_pages: 400, ocr: false } })
  render(<CourseMaterials courseId="course-1" onReadinessChange={fixture.onReadiness} />)
  await expectReadiness({ courseId: 'course-1', ready: true, busy: false, reason: null, knowledgePointCount: 1 })
})

it('keeps the first readable point while a second file is still parsing', async () => {
  fixture.list.mockResolvedValue({
    materials: [material(), material({ id: 'material-2', filename: 'notes.docx', status: 'queued', page_count: 0, counts: { available: 0, partial: 0, unavailable: 0, ocr: 0 }, knowledge_points: [] })],
    capability: null,
  })
  render(<CourseMaterials courseId="course-1" onReadinessChange={fixture.onReadiness} />)
  await expectReadiness({ courseId: 'course-1', ready: true, busy: true, reason: null, knowledgePointCount: 1 })
})

it('waits for a readable point when the first file is still parsing', async () => {
  fixture.list.mockResolvedValue({ materials: [material({ status: 'queued', page_count: 0, counts: { available: 0, partial: 0, unavailable: 0, ocr: 0 }, knowledge_points: [] })], capability: null })
  render(<CourseMaterials courseId="course-1" onReadinessChange={fixture.onReadiness} />)
  await expectReadiness({ courseId: 'course-1', ready: false, busy: true, reason: 'processing', knowledgePointCount: 0 })
})


it('P1 exposes page-grounded questions and reread from either tab even with zero knowledge points', async () => {
  await fc.assert(fc.asyncProperty(fc.integer({ min: 1, max: 400 }), fc.constantFrom('materials' as const, 'points' as const),
    fc.constantFrom('ready' as const, 'partial' as const),
    async (count, view, status) => {
      fixture.onReadiness.mockClear()
      fixture.list.mockResolvedValue({ materials: [material({ status, page_count: count, knowledge_points: [],
        counts: { available: count - 1, partial: 1, unavailable: 0, ocr: 0 } })], capability: null })
      const surface = render(<CourseMaterials courseId="course-1" view={view} onReadinessChange={fixture.onReadiness} />)
      try {
        await expectReadiness({ ready: true, reason: null, knowledgePointCount: 0 })
        expect(within(surface.container).getByRole('button', { name: 'Read again' })).toBeEnabled()
      } finally { surface.unmount() }
    }), { numRuns: 18 })
})

it.each(['materials', 'points'] as const)('keeps a readable page actionable in %s while other files are queued or parsing', async view => {
  for (const pendingFirst of [false, true]) {
    const ready = material({ knowledge_points: [] })
    const pending = (status: 'queued' | 'parsing') => material({
      id: status, filename: status + '.pdf', status, page_count: 0, knowledge_points: [],
      counts: { available: 0, partial: 0, unavailable: 0, ocr: 0 },
    })
    const reading = [pending('queued'), pending('parsing')]
    fixture.list.mockResolvedValue({ materials: pendingFirst ? [...reading, ready] : [ready, ...reading], capability: null })
    fixture.pages.mockResolvedValue({ version: ready.version, pages: [{ number: 1, status: 'available' }] })
    fixture.page.mockResolvedValue({ version: ready.version, page: { number: 1, status: 'available', text: 'The page is already readable.' } })
    const surface = render(<CourseMaterials courseId="course-1" view={view} onReadinessChange={fixture.onReadiness} />)
    try {
      await expectReadiness({ ready: true, busy: true, knowledgePointCount: 0, readableMaterial: { id: ready.id, filename: ready.filename } })
      const section = within(surface.container)
      expect(await section.findByRole('button', { name: 'Ask about this page' })).toBeEnabled()
      expect(fixture.page).toHaveBeenCalledWith('course-1', ready.id, 1)
      if (pendingFirst) fireEvent.click(section.getByRole('button', { name: ready.filename }))
      expect(section.getByRole('button', { name: 'Read again' })).toBeEnabled()
    } finally { surface.unmount() }
  }
})

it.each(['queued', 'parsing'] as const)('keeps the last verified page during a same-version %s reread', async status => {
  for (const view of ['materials', 'points'] as const) {
    const saved = material({ status, knowledge_points: [] })
    const page = { number: 1, status: 'available', text: 'An existing passage from version one.' }
    fixture.list.mockResolvedValue({ materials: [saved], capability: null })
    fixture.pages.mockResolvedValue({ version: saved.version, pages: [page] })
    fixture.page.mockResolvedValue({ version: saved.version, page })
    const surface = render(<CourseMaterials courseId="course-1" view={view} onReadinessChange={fixture.onReadiness} />)
    try {
      await expectReadiness({ ready: true, busy: true, reason: null, knowledgePointCount: 0 })
      const section = within(surface.container)
      expect(await section.findByRole('button', { name: 'Ask about this page' })).toBeEnabled()
      const reread = section.getByRole('button', { name: 'Read again' })
      expect(reread).toBeVisible()
      expect(reread).toBeDisabled()
      expect(reread).toHaveAttribute('aria-busy', 'true')
      fireEvent.click(reread)
      expect(fixture.retry).not.toHaveBeenCalled()
      if (view === 'materials') expect(section.getByRole('button', { name: 'Page 1' })).toBeEnabled()
    } finally { surface.unmount() }
  }
})

it('P1 keeps reread visible without submitting duplicate jobs during a first read or a reread', async () => {
  await fc.assert(fc.asyncProperty(
    fc.constantFrom('queued' as const, 'parsing' as const),
    fc.integer({ min: 0, max: 8 }),
    fc.array(fc.constantFrom('materials' as const, 'points' as const), { minLength: 1, maxLength: 4 }),
    async (status, savedPages, tabs) => {
      const reading = material({ status, page_count: savedPages, knowledge_points: [],
        counts: { available: savedPages, partial: 0, unavailable: 0, ocr: 0 } })
      fixture.list.mockResolvedValue({ materials: [reading], capability: null })
      fixture.retry.mockClear()
      const surface = render(<CourseMaterials courseId="course-1" view={tabs[0]} />)
      try {
        for (const view of tabs) {
          surface.rerender(<CourseMaterials courseId="course-1" view={view} />)
          const retry = await within(surface.container).findByRole('button', { name: 'Read again' })
          expect(retry).toBeVisible()
          expect(retry).toBeDisabled()
          fireEvent.click(retry)
          expect(fixture.retry).not.toHaveBeenCalled()
        }
      } finally { surface.unmount() }
    },
  ), { numRuns: 12 })
})

it.each(['page-list', 'page-text', 'low-confidence'] as const)('withholds the original-page question for a changed %s reply', async change => {
  const saved = material({ knowledge_points: [] })
  const row = { number: 1, status: 'partial', reason: change === 'low-confidence' ? 'ocr_low_confidence' : '' }
  fixture.list.mockResolvedValue({ materials: [saved], capability: null })
  fixture.pages.mockResolvedValue({ version: change === 'page-list' ? 'new-version' : saved.version, pages: [row] })
  fixture.page.mockResolvedValue({ version: change === 'page-text' ? 'new-version' : saved.version, page: { ...row, text: 'A different text.' } })
  const surface = render(<CourseMaterials courseId="course-1" view="points" onReadinessChange={fixture.onReadiness} />)
  await expectReadiness({ ready: true, busy: false })
  await waitFor(() => expect(fixture.pages).toHaveBeenCalledWith('course-1', saved.id))
  if (change === 'page-text') await waitFor(() => expect(fixture.page).toHaveBeenCalled())
  else expect(fixture.page).not.toHaveBeenCalled()
  expect(within(surface.container).queryByRole('button', { name: 'Ask about this page' })).toBeNull()
})

it.each(['awaiting_vision', 'failed'] as const)('keeps a saved photo local in %s until its current version is confirmed', async status => {
  const photo = material({ filename: 'notes.jpg', status, version: 'photo-v2', reason: 'vision_consent_required',
    page_count: 0, counts: { available: 0, partial: 0, unavailable: 0, ocr: 0 }, knowledge_points: [] })
  fixture.list.mockResolvedValue({ materials: [photo], capability: null })
  fixture.retry.mockResolvedValue({ material: { ...photo, status: 'ready' }, job: null })
  render(<CourseMaterials courseId="course-1" view="materials" onReadinessChange={fixture.onReadiness} />)
  const read = await screen.findByRole('button', { name: 'Read with vision model' })
  expect(fixture.onReadiness).toHaveBeenLastCalledWith(expect.objectContaining({ ready: false, busy: false }))
  fireEvent.click(read)
  const dialog = screen.getByRole('alertdialog')
  expect(within(dialog).getByText(/full image “notes.jpg”/)).toBeVisible()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
  expect(fixture.retry).not.toHaveBeenCalled()
  fireEvent.click(read)
  const submit = within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Send and read' })
  await waitFor(() => expect(submit).toBeEnabled())
  fireEvent.click(submit)
  await waitFor(() => expect(fixture.retry).toHaveBeenCalledExactlyOnceWith('course-1', 'material-1', { version: 'photo-v2', recipient: 'a'.repeat(64) }))
})

it('P3-03 makes replacement the primary recovery and rereads the stored original only on explicit retry', async () => {
  await fc.assert(fc.asyncProperty(fc.constantFrom('encrypted', 'corrupt', 'image_only', 'read_failed'), fc.nat(1000),
    async (reason, fileNumber) => {
      const failed = material({ filename: `lecture-${fileNumber}.pdf`, status: 'failed', reason, knowledge_points: [] })
      fixture.list.mockResolvedValue({ materials: [failed], capability: null })
      fixture.retry.mockClear().mockResolvedValue({ material: { ...failed, status: 'ready' }, job: null })
      const surface = render(<CourseMaterials courseId="course-1" view="materials" />)
      try {
        const replace = await screen.findByRole('button', { name: 'Choose another file' })
        const reread = within(replace.parentElement!).getByRole('button', { name: 'Read again' })
        expect(replace.compareDocumentPosition(reread) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
        expect(replace.className).toBe(primaryClass)
        expect(reread.className).toBe(secondaryClass)
        const picker = vi.spyOn(screen.getByLabelText('Choose replacement file'), 'click')
        fireEvent.click(replace)
        expect(picker).toHaveBeenCalledTimes(1)
        expect(fixture.retry).not.toHaveBeenCalled()
        fireEvent.click(reread)
        await waitFor(() => expect(fixture.retry).toHaveBeenCalledExactlyOnceWith('course-1', failed.id))
      } finally { surface.unmount() }
    }), { numRuns: 12, seed: 303 })
})

it('opens an original quote in the interface language first and preserves genuine single-language source text', async () => {
  await fc.assert(fc.asyncProperty(fc.boolean(), fc.boolean(), async (chinese, bilingual) => {
    fixture.language = chinese ? 'zh' : 'en'
    const excerpt = (page: number, quote: string): KnowledgePoint => ({ ...point, id: 'point-' + page, page,
      evidence: [{ page, quote, start: 0, end: quote.length, quote_hash: 'synthetic', ocr: false }] })
    const en = excerpt(1, 'Every outcome belongs to the sample space.')
    const zh = excerpt(2, '样本空间包含每个可能的结果。')
    fixture.list.mockResolvedValue({ materials: [material({ page_count: 2, knowledge_points: bilingual ? [en, zh] : [en] })], capability: null })
    fixture.reading.mockClear().mockRejectedValue(new Error('not needed for this selection'))
    const surface = render(<CourseMaterials courseId="course-1" view="materials" />)
    try {
      const box = await screen.findByRole('complementary', { name: chinese ? '第一条引文' : 'First citation' })
      const expected = chinese && bilingual ? zh : en
      expect(box.querySelector('blockquote')).toHaveTextContent(expected.evidence[0].quote)
      fireEvent.click(within(box).getByRole('button', { name: chinese ? '查看原页' : 'View original page' }))
      await waitFor(() => expect(fixture.reading).toHaveBeenCalledWith('course-1', expected.id))
    } finally { surface.unmount() }
  }), { numRuns: 8, seed: 110, examples: [[true, false], [true, true], [false, true], [false, false]] })
})
