import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CourseMaterials } from '@/features/learner-studio/CourseMaterials'
import type { CourseMaterial, CourseMaterialPage, MaterialJob, PageRow } from '@/lib/course-materials-api'

const fixture = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  pages: vi.fn(),
  page: vi.fn(),
  remove: vi.fn(),
  removed: vi.fn(),
  restore: vi.fn(),
  replace: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) =>
      params ? `${key}:${Object.values(params).join('/')}` : key,
    i18n: { language: 'en', resolvedLanguage: 'en' },
  }),
}))
vi.mock('@/features/learner-studio/CoursePractice', () => ({ CoursePractice: () => null }))
vi.mock('@/features/learner-studio/CourseGlossary', () => ({ CourseGlossary: () => null }))
vi.mock('@/features/learner-studio/SourceConversationAction', () => ({ SourceConversationAction: () => null }))
vi.mock('@/lib/course-materials-api', async original => ({
  ...await original<typeof import('@/lib/course-materials-api')>(),
  listCourseMaterials: fixture.list,
  listMaterialPages: fixture.pages,
  getCourseMaterial: fixture.get,
  confirmKnowledgePoint: vi.fn(),
  deleteCourseMaterial: fixture.remove,
  listRemovedCourseMaterials: fixture.removed,
  restoreCourseMaterial: fixture.restore,
  getMaterialPage: fixture.page,
  readPointEvidence: vi.fn(),
  retryCourseMaterial: vi.fn(),
  uploadCourseMaterial: vi.fn(),
  replaceCourseMaterial: fixture.replace,
}))

const material = (changes: Partial<CourseMaterial> = {}): CourseMaterial => ({
  id: 'material-1', course_id: 'course-1', filename: 'lecture.pdf', version: 'v1',
  size_bytes: 10, page_count: 2, page_kind: 'page', parser: 'text', parser_signature: 'sig',
  status: 'ready', reason: '', created_at: 0, updated_at: 0, task_id: '',
  counts: { available: 2, partial: 0, unavailable: 0, ocr: 1 }, chapters: [],
  knowledge_points: [], units: [], alignment_version: '', alignment_source: '',
  alignment_updated_at: 0, resource_id: '', ...changes,
})

const job = (changes: Partial<MaterialJob> = {}): MaterialJob => ({
  task_id: 'task-1', state: 'parsing', course_id: 'course-1', material_id: 'material-1',
  attempt: 1, pages_done: 4, pages_total: 10, message: 'Reading 4 of 10',
  started_at: 0, updated_at: 0, ...changes,
})

beforeEach(() => {
  fixture.list.mockReset()
  fixture.get.mockReset()
  fixture.pages.mockReset()
  fixture.pages.mockResolvedValue({ version: 'v1', pages: [] })
  fixture.page.mockReset()
  fixture.remove.mockReset()
  fixture.replace.mockReset()
})

describe('CourseMaterials job progress', () => {
  it('distinguishes duplicate names with tied page counts and date', async () => {
    fixture.list.mockResolvedValue({ materials: [
      material(), material({ id: 'material-2', version: 'v2' }), material({ id: 'different', filename: 'other.pdf' }),
    ], capability: null })
    render(<CourseMaterials courseId="course-1" />)
    expect(await screen.findByRole('button', { name: 'lecture.pdf · 2 pages · ID material-1' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'lecture.pdf · 2 pages · ID material-2' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'other.pdf' })).toBeVisible()
  })

  it('confirms the selected replacement and reads back the same ID after a lost response', async () => {
    const user = userEvent.setup()
    const target = material({ id: 'material-2', version: 'v2', page_count: 1 })
    fixture.list.mockResolvedValue({ materials: [material(), target], capability: null })
    fixture.get.mockResolvedValue({ material: { ...target, version: 'v3', filename: 'new.pdf' } })
    fixture.replace.mockRejectedValue(new Error('The response was interrupted.'))
    render(<CourseMaterials courseId="course-1" />)
    await user.click(await screen.findByRole('button', { name: 'lecture.pdf · 1 page' }))
    await user.click(screen.getByRole('button', { name: 'Replace this file' }))
    const input = screen.getByLabelText('Choose replacement file')
    const newFile = new File(['test data'], 'new.pdf', { type: 'application/pdf' })
    await user.upload(input, newFile)
    const dialog = screen.getByRole('alertdialog', { name: 'Replace this file' })
    expect(dialog).toHaveTextContent('lecture.pdf · 1 page')
    expect(dialog).toHaveTextContent('new.pdf')
    expect(fixture.replace).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(fixture.replace).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Replace this file' }))
    await user.upload(input, newFile)
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Replace' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('The replacement could not be confirmed.')
    expect(alert).toHaveTextContent('The current file has been refreshed from the server.')
    expect(alert).not.toHaveTextContent('The response was interrupted.')
    expect(fixture.replace).toHaveBeenCalledExactlyOnceWith('course-1', 'material-2', newFile, 'v2', undefined)
    expect(fixture.get).toHaveBeenCalledExactlyOnceWith('course-1', 'material-2')
    expect(screen.getByRole('button', { name: 'new.pdf' })).toHaveAttribute('aria-pressed', 'true')
    const originalHref = screen.getByRole('link', { name: 'Download original file' }).getAttribute('href') ?? ''
    expect(originalHref).toContain('materials/material-2/original?version=v3')
    expect(originalHref.endsWith('#page=1')).toBe(true)
    expect(originalHref.match(/#page=/g)).toHaveLength(1)
  })

  it('shows the reader progress while a file is being read', async () => {
    fixture.list.mockResolvedValue({
      materials: [material({ page_count: 0, status: 'parsing', counts: { available: 0, partial: 0, unavailable: 0, ocr: 0 } })],
      capability: null,
    })
    fixture.get.mockResolvedValue({ material: material({ status: 'parsing', page_count: 0 }), job: job() })

    const { getByText, getByRole } = render(<CourseMaterials courseId="course-1" />)

    await waitFor(
      () => expect(getByText('learner.courseMaterials.jobProgress:4/10')).toBeTruthy(),
      { timeout: 3000 },
    )
    expect(screen.queryByText('Reading 4 of 10')).toBeNull()
    expect(getByRole('progressbar')).toHaveAttribute('aria-valuenow', '4')
    expect(getByRole('progressbar').firstElementChild).toHaveStyle({ transform: 'scaleX(0.4)' })
    expect(getByRole('button', { name: 'Read again' })).toBeDisabled()
  })

  it('identifies the original and waits for confirmation before removal', async () => {
    const user = userEvent.setup()
    fixture.list.mockResolvedValue({ materials: [material()], capability: null })
    fixture.remove.mockRejectedValueOnce(new Error('Unavailable')).mockResolvedValueOnce(undefined)
    render(<CourseMaterials courseId="course-1" />)

    await user.click(await screen.findByRole('button', { name: 'Remove material' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Remove material' })
    expect(within(dialog).getByText('lecture.pdf')).toBeVisible()
    expect(fixture.remove).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(fixture.remove).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Remove material' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Remove' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('This file could not be removed.')
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(fixture.remove).toHaveBeenCalledTimes(2)
    expect(fixture.remove).toHaveBeenLastCalledWith('course-1', 'material-1')
  })
})

describe('CourseMaterials page rows and alignment', () => {
  it('bounds long page lists and keeps the latest page and focus through invalid and overlapping jumps', async () => {
    const user = userEvent.setup()
    const page = (number: number): { version: string; page: CourseMaterialPage } => ({
      version: 'v1',
      page: { number, status: 'available', reason: '', characters: 100, ocr: false, images: 0, text: `Original text ${number}` },
    })
    let finishEarlierPage!: (payload: ReturnType<typeof page>) => void
    const earlierPage = new Promise<ReturnType<typeof page>>(resolve => { finishEarlierPage = resolve })
    fixture.list.mockResolvedValue({ materials: [material({ page_count: 400 })], capability: null })
    fixture.page.mockImplementation((_courseId: string, _materialId: string, number: number) =>
      number === 386 ? earlierPage : Promise.resolve(page(number)))

    render(<CourseMaterials courseId="course-1" />)
    const pages = within(await screen.findByRole('group', { name: 'Pages' }))
    expect(pages.getAllByRole('button')).toHaveLength(2)
    const trigger = pages.getByRole('button', { name: 'Page 1 of 400' })
    await user.click(trigger)
    const reader = within(screen.getByRole('dialog', { name: 'Original page' }))
    await user.click(await reader.findByRole('button', { name: 'Extracted text' }))
    expect(await reader.findByText('Original text 1')).toBeVisible()
    const input = reader.getByRole('textbox', { name: 'Page number' })
    async function enter(value: string) {
      await user.clear(input)
      await user.type(input, value + '{Enter}')
    }
    await enter('401')
    expect(input).toHaveValue('401')
    expect(input).toHaveFocus()
    expect(reader.getByRole('alert')).toHaveTextContent('Enter a whole number from 1 to 400.')
    expect(reader.getByText('Original text 1')).toBeVisible()
    expect(fixture.page).toHaveBeenCalledTimes(1)

    await enter('386')
    await enter('387')
    expect(await reader.findByText('Original text 387')).toBeVisible()
    await act(async () => { finishEarlierPage(page(386)) })
    expect(reader.queryByText('Original text 386')).toBeNull()
    expect(input).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(pages.getByRole('button', { name: 'Page 387 of 400' })).toHaveFocus()
  })

  it('marks OCR pages with the read-by-OCR label and confidence', async () => {
    const rows: PageRow[] = [
      { number: 1, status: 'available', reason: '', characters: 100, ocr: true, images: 2, ocr_confidence: 0.82 },
      { number: 2, status: 'available', reason: '', characters: 100, ocr: false, images: 0 },
    ]
    fixture.list.mockResolvedValue({ materials: [material()], capability: null })
    fixture.pages.mockResolvedValue({ version: 'v1', pages: rows })

    const { getByRole } = render(<CourseMaterials courseId="course-1" />)

    await waitFor(() =>
      expect(getByRole('button', { name: 'Page 1' })).toHaveAccessibleDescription(
        'Read by OCR (learner.courseMaterials.ocrConfidence:82)',
      ),
    )
  })

  it('lists matched syllabus units with status and candidates', async () => {
    fixture.list.mockResolvedValue({
      materials: [material({
        units: [{
          unit_id: 'u-1', title: 'Limits', weight: 40, exam_date: '2026-12-15',
          status: 'candidate', candidates: [{ point_id: 'kp-1', title: 'A claim', score: 0.8 }],
        }],
      })],
      capability: null,
    })

    const { getByText } = render(<CourseMaterials courseId="course-1" />)

    await waitFor(() => expect(getByText('Limits')).toBeTruthy())
    expect(getByText('Suggested')).toBeTruthy()
    expect(getByText('learner.courseMaterials.unitCandidates:1')).toBeTruthy()
  })
})

it('P1-06 restores a confirmed removal from the receipt or after the materials page is reopened', async () => {
  const user = userEvent.setup({ delay: null })
  const original = material()
  fixture.list.mockResolvedValue({ materials: [original], capability: null })
  fixture.remove.mockResolvedValue(undefined)
  fixture.restore.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(original)
  const first = render(<CourseMaterials courseId="course-1" view="materials" />)
  await user.click(await screen.findByRole('button', { name: 'Remove material' }))
  await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Remove' }))
  const undo = await screen.findByRole('button', { name: 'Undo' })
  await user.click(undo)
  expect(await screen.findByRole('alert')).toHaveTextContent('could not be restored')
  expect(screen.queryByRole('button', { name: 'Remove material' })).toBeNull()
  await user.click(undo)
  expect(await screen.findByRole('button', { name: 'Remove material' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
  first.unmount()

  fixture.list.mockResolvedValue({ materials: [], capability: null })
  fixture.removed.mockResolvedValue([original])
  render(<CourseMaterials courseId="course-1" view="materials" />)
  await user.click(await screen.findByRole('button', { name: 'Removed materials' }))
  const drawer = await screen.findByRole('dialog', { name: 'Removed materials' })
  expect(await within(drawer).findByText(original.filename)).toBeVisible()
  await user.click(within(drawer).getByRole('button', { name: 'Restore' }))
  expect(await screen.findByRole('button', { name: 'Remove material' })).toBeVisible()
  expect(fixture.restore).toHaveBeenLastCalledWith('course-1', original.id)
  expect(screen.getByRole('link', { name: 'Download original file' })).toHaveAttribute('href', expect.stringContaining('version=v1'))
})
