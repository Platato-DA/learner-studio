import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import fc from 'fast-check'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import type { LearnerTaskSuggestion, TaskBoard, TaskCard } from '@/lib/task-board-api'
import { TaskBoardError } from '@/lib/task-board-api'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import { manualDraftKey, readStudyDraft } from '@/lib/manual-study-drafts'
import { subscribeNotifications } from '@/lib/notifications'
import { readTaskDraft } from '@/features/learner-studio/drafts'
import { StudioHome } from '@/features/learner-studio/StudioHome'
import { IdeaCanvas, type IdeaCanvasApi } from '@/features/learner-studio/canvas/IdeaCanvas'
import type { CamTarget } from '@/features/learner-studio/canvas/use-camera'
import { StudioQuickAsk } from '@/features/learner-studio/StudioQuickAsk'
import { TaskComposer } from '@/features/learner-studio/TaskComposer'
import { TaskDetail } from '@/features/learner-studio/TaskDetail'
import { TaskList } from '@/features/learner-studio/TaskList'
import type { StudyCourse } from '@/lib/courses-api'
import { browserStorage } from '@/shared/storage'
import type { SourceRef } from '@/lib/manual-study-api'
import { ApiError } from '@/shared/api/errors'

const fixture = vi.hoisted(() => ({ board: null as TaskBoard | null, error: false, locale: 'en', courses: vi.fn(), sample: vi.fn(), sampleSpaces: vi.fn(), openSample: vi.fn(), clearSamples: vi.fn(), upload: vi.fn(), importFirst: vi.fn(), practiceSummary: vi.fn(), doubts: vi.fn(), createCourse: vi.fn(), create: vi.fn(), update: vi.fn(), resolveTask: vi.fn(), replace: vi.fn(), push: vi.fn(), select: vi.fn(), ask: vi.fn(), today: vi.fn(), assign: vi.fn(), auth: vi.fn(), refresh: vi.fn(), suggestions: vi.fn(), confirm: vi.fn(), sources: vi.fn(), saveSources: vi.fn(), history: vi.fn(), libraries: vi.fn(), sourceFiles: vi.fn(), resolveSource: vi.fn(), sessions: vi.fn(), query: new URLSearchParams(), setup: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (text: string) => text, i18n: { language: fixture.locale, resolvedLanguage: fixture.locale } }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: fixture.push, replace: fixture.replace }), useSearchParams: () => fixture.query }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
// The wide home mounts its conversation lazily. These canvas tests exercise
// the shell and its real controls without mounting a separate chat runtime.
vi.mock('@/features/chat/components/ChatWorkspace', () => ({ default: () => null }))
vi.mock('@/lib/courses-api', async original => ({ ...await original<typeof import('@/lib/courses-api')>(), listCourses: fixture.courses, createSampleCourse: fixture.sample, createCourse: fixture.createCourse }))
vi.mock('@/lib/today-api', async original => ({
  ...await original<typeof import('@/lib/today-api')>(),
  getTodayAgenda: fixture.today,
  getStudyAgenda: async () => ({ tasks: [] }),
}))
vi.mock('@/lib/sample-spaces-api', () => ({ listSampleSpaces: fixture.sampleSpaces, openSampleSpace: fixture.openSample, clearSampleSpaces: fixture.clearSamples }))
vi.mock('@/lib/learner-doubts-api', async original => ({ ...await original<typeof import('@/lib/learner-doubts-api')>(), listDoubts: fixture.doubts }))
vi.mock('@/lib/practice-api', () => ({ getPracticeSummary: fixture.practiceSummary }))
vi.mock('@/lib/course-materials-api', async original => ({ ...await original<typeof import('@/lib/course-materials-api')>(), uploadCourseMaterial: fixture.upload, importCourseWithMaterial: fixture.importFirst }))
vi.mock('@/lib/workspace-drafts', () => ({ saveWorkspaceDraft: fixture.ask }))
vi.mock('@/lib/task-board-store', () => ({ useTaskBoard: () => ({ board: fixture.board, error: fixture.error }), refreshTaskBoard: fixture.refresh }))
vi.mock('@/lib/task-board-api', async original => ({ ...await original<typeof import('@/lib/task-board-api')>(), createTaskCard: fixture.create, updateTaskCard: fixture.update, resolveTaskCard: fixture.resolveTask, getTaskSources: fixture.sources, updateTaskSources: fixture.saveSources, getTaskSuggestions: fixture.suggestions, confirmTaskSuggestion: fixture.confirm, getTaskArtifactVersions: fixture.history }))
vi.mock('@/lib/manual-study-api', async original => ({ ...await original<typeof import('@/lib/manual-study-api')>(), getManualSummary: async () => ({ stats: { due_count: 0 } }), getStudySourceLibraries: fixture.libraries, getStudySourceFiles: fixture.sourceFiles, resolveStudySource: fixture.resolveSource }))
vi.mock('@/lib/workspace-scope', async original => ({ ...await original<typeof import('@/lib/workspace-scope')>(), selectWorkspace: fixture.select }))
vi.mock('@/lib/studio-setup-api', () => ({ getStudioSetup: fixture.setup }))
vi.mock('@/lib/auth', () => ({ fetchAuthStatus: fixture.auth }))
vi.mock('@/lib/session-api', async original => ({ ...await original<typeof import('@/lib/session-api')>(), listSessions: fixture.sessions }))
vi.mock('@/components/common/MarkdownRenderer', () => ({ default: ({ content }: { content: string }) => <div>{content}</div> }))

const card = (changes: Partial<TaskCard> = {}): TaskCard => ({ id: 'task-1', title: 'Interpret the confidence interval', note: '', status: 'todo', archived: false, workspace_id: 'study', created_at: '2026-11-03T10:00:00Z', updated_at: '2026-11-03T10:00:00Z', ...changes })
const course = { id: 'statistics', name: 'Statistics', status: 'active', resources: [] } as unknown as StudyCourse
const board = (cards: TaskCard[] = []): TaskBoard => ({ cards, colors: { todo: '', doing: '', done: '' }, session_links: [], revision: 1 })
const original: SourceRef = { kind: 'local_original', kb_ref: 'statistics-kb', document_key: 'chapter.pdf', source_digest: '1'.repeat(64), origin_account: 'a'.repeat(64), page_index: 2 }
const suggestion = (changes: Partial<LearnerTaskSuggestion> = {}): LearnerTaskSuggestion => ({
  id: 'suggestion-1', task_id: 'task-1', session_id: 'conversation-1', kind: 'understand',
  expected_updated_at: card().updated_at, next_action: 'Explain what the interval means.',
  artifact_append: 'Confidence interval practice: explain the sampling process.',
  sources: [original], created_at: '2026-11-03T10:00:05Z', applied_updated_at: null, ...changes,
})

const agenda = (courses: unknown[] = []) => ({
  today: '2026-11-13',
  timezone: 'America/New_York',
  courses,
  totals: { courses: courses.length, open_tasks: 0, due_today: 0, to_review: 0, exams_this_week: 0 },
  window: { starts: '2026-11-13', ends: '2026-11-20' },
})

// jsdom has neither the Web Animations API used for card entrances nor the
// frame scheduler the canvas camera springs with.
if (!Element.prototype.animate) Element.prototype.animate = vi.fn() as never

/** Renders the home hub and settles the course/agenda fetches inside act so no state update lands in a later test. */
async function settleStudioReads() {
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
}

async function renderStudio(wide = false) {
  if (wide) {
    const matchMedia = window.matchMedia.bind(window)
    vi.stubGlobal('matchMedia', (query: string) => query === '(min-width: 1280px)'
      ? { ...matchMedia(query), matches: true } : matchMedia(query))
    vi.stubGlobal('innerWidth', 1280)
  }
  render(<StudioHome />)
  await settleStudioReads()
}

/** TaskList lazily reads suggestion state for the visible tasks; drain that chain inside act. */
async function settleTaskReads() {
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => setTimeout(() => callback(0), 16))
  vi.stubGlobal('cancelAnimationFrame', (id: number) => clearTimeout(id))
  sessionStorage.clear()
  history.replaceState(null, '', '/studio?dt_workspace=study')
  fixture.board = board()
  fixture.error = false
  fixture.locale = 'en'
  fixture.courses.mockResolvedValue([course])
  fixture.today.mockResolvedValue(agenda())
  fixture.practiceSummary.mockResolvedValue({ due: 0 })
  fixture.doubts.mockResolvedValue([])
  fixture.sampleSpaces.mockResolvedValue([
    { key: 'probability', subject_family: 'stem', title: { zh: '概率论', en: 'Probability' }, description: { zh: '原创讲义', en: 'Original worked examples' }, course_id: null },
    { key: 'contract-law', subject_family: 'humanities', title: { zh: '合同法', en: 'Contract law' }, description: { zh: '模拟法域与案例', en: 'A fictional jurisdiction and worked case' }, course_id: null },
  ])
  fixture.upload.mockResolvedValue({})
  fixture.ask.mockImplementation(async (_draft, _scope, _pathname, options: { assertCurrent: () => void }) => options.assertCurrent())
  fixture.openSample.mockResolvedValue('probability-space')
  fixture.clearSamples.mockResolvedValue({ removed: ['probability-space'], retained: [] })
  fixture.auth.mockResolvedValue({ enabled: true, authenticated: true, user_id: 'learner' })
  fixture.sessions.mockResolvedValue([])
  fixture.suggestions.mockResolvedValue({ items: [] })
  fixture.sources.mockResolvedValue({ items: [] })
  fixture.history.mockResolvedValue({ items: [] })
  fixture.query = new URLSearchParams()
  fixture.setup.mockResolvedValue({ completed: true, configured: true, intent: null, providers: [] })
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'learner' })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('student workspace', () => {
  it.each([false, true])('preserves the camera when the scatter column collapses before unmount (zoomed=%s)', zoomed => {
    let size = { width: 870, height: 652 }
    const width = vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(() => size.width)
    const height = vi.spyOn(Element.prototype, 'clientHeight', 'get').mockImplementation(() => size.height)
    const cam: { current: IdeaCanvasApi | null } = { current: null }
    const persistedCamera: { current: CamTarget | undefined } = { current: undefined }
    const canvas = <IdeaCanvas cam={cam} persistedCamera={persistedCamera} items={[]} renderCard={() => null} onMove={() => {}} onOpen={() => {}} />
    try {
      const first = render(canvas)
      const initialScale = cam.current!.snapshot().s
      if (zoomed) act(() => cam.current!.zoomAt(1.3, 40, 60))
      const expected = cam.current!.snapshot()
      expect(expected.s).toBe(zoomed ? initialScale * 1.3 : initialScale)
      size = { width: 390, height: 775 }
      first.unmount()
      expect(persistedCamera.current).toEqual(expected)
      size = { width: 870, height: 652 }
      const restored = render(canvas)
      expect(cam.current!.snapshot()).toEqual(expected)
      restored.unmount()
    } finally { width.mockRestore(); height.mockRestore() }
  })

  it('shows the canvas home — hero capture, dock, and a task card that opens its page', async () => {
    fixture.board = board([card()])
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Note' }))
    expect(await screen.findByLabelText('Capture an idea')).toBeVisible()
    const dock = screen.getByRole('toolbar', { name: 'Canvas view' })
    expect(within(dock).queryByRole('button', { name: 'Scatter' })).toBeNull()
    expect(within(dock).getByRole('combobox', { name: 'Filter cards' })).toHaveValue('all')
    expect(within(dock).getByRole('option', { name: 'Ideas' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('heading', { name: 'Interpret the confidence interval' }))
    expect(fixture.push).toHaveBeenCalledWith('/tasks/task-1?from=canvas&dt_workspace=study')
    expect(screen.queryByText(/87%|mastered/i)).toBeNull()
  })

  it('carries a missed question into its saved draft on an HTTP phone without randomUUID', async () => {
    vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Note' }))
    const input = screen.getByRole('textbox', { name: 'Capture an idea' })
    const question = 'Why did I use the wrong denominator?'
    fireEvent.change(input, { target: { value: question } })
    fireEvent.click(screen.getByRole('button', { name: 'Record a missed question' }))
    const destination = new URL(fixture.push.mock.lastCall![0], 'http://localhost')
    expect(destination.pathname).toBe('/learning/today')
    expect(destination.searchParams.get('dt_workspace')).toBe('study')
    expect(destination.searchParams.get('kind')).toBe('mistake')
    const id = destination.searchParams.get('draft')
    const v4 = /^[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/i
    expect(id).toMatch(v4)
    const key = manualDraftKey({ account: 'user:learner', workspace: 'study', kind: 'attempt', entity: 'mistake:' + id })
    const { entry, durable } = readStudyDraft(key)
    expect(durable).toBe(true)
    expect(entry?.data.question).toBe(question)
    expect(entry?.data.tags).toEqual(['Mistakes'])
    expect(entry?.requestId).toMatch(v4)
    expect(entry?.lineageId).toMatch(v4)
    expect(new Set([id, entry?.requestId, entry?.lineageId]).size).toBe(3)
    expect(input).toHaveValue('')
  })

  it('opens the missed-question filter with the English tag and the current workspace', async () => {
    await renderStudio()
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter cards' }), { target: { value: 'mistake' } })
    const destination = new URL(fixture.push.mock.lastCall![0], 'http://localhost')
    expect(destination.searchParams.get('view')).toBe('library')
    expect(destination.searchParams.get('dt_workspace')).toBe('study')
    expect(destination.searchParams.get('tag')).toBe('Mistakes')
  })

  it('keeps the question and reports an ID generation failure before navigating', async () => {
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Note' }))
    const input = screen.getByRole('textbox', { name: 'Capture an idea' })
    fireEvent.change(input, { target: { value: 'Which sign is correct?' } })
    vi.stubGlobal('crypto', { getRandomValues: () => { throw new Error('randomness unavailable') } })
    const notice = vi.fn()
    const unsubscribe = subscribeNotifications(notice)
    try {
      fireEvent.click(screen.getByRole('button', { name: 'Record a missed question' }))
      expect(notice).toHaveBeenCalledWith(expect.objectContaining({ message: 'Could not save this draft. Try again.', tone: 'error' }))
      expect(fixture.push).not.toHaveBeenCalled()
      expect(input).toHaveValue('Which sign is correct?')
    } finally { unsubscribe() }
  })

  it.each([
    {
      view: 'Feed', locale: 'en', dialog: 'Idea', edit: 'Write', title: 'Title',
      open: 'Open idea “Compare two models”', ask: 'Ask about “Compare two models”',
    },
    {
      view: '散落', locale: 'zh', dialog: '灵感', edit: '编辑', title: '标题',
      open: '打开灵感「Compare two models」', ask: '就「Compare two models」向助手提问',
    },
  ])('opens the named idea and returns focus in $view', async ({ view, locale, open, ask, dialog, edit, title }) => {
    const user = userEvent.setup()
    const idea = card({ id: 'idea-1', title: 'Compare two models', kind: 'idea' })
    fixture.locale = locale
    fixture.board = board([idea])
    await renderStudio(true)
    await user.click(screen.getByRole('button', { name: view }))

    const opener = screen.getByRole('button', { name: open })
    const askButton = screen.getByRole('button', { name: ask })
    expect(askButton.closest('button button, [role="button"] button')).toBeNull()

    for (let attempt = 0; attempt < 3; attempt++) {
      fireEvent.click(opener)
      expect(screen.getByRole('dialog', { name: dialog })).toBeVisible()
      fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
      const remaining = screen.queryByRole('dialog', { name: dialog })
      await act(async () => {})
      expect(remaining).toBeNull()
      expect(opener).toHaveFocus()
    }

    for (const key of ['{Enter}', ' ']) {
      opener.focus()
      await user.keyboard(key)
      const details = screen.getByRole('dialog', { name: dialog })
      expect(within(details).getByText(idea.title)).toBeVisible()
      await waitFor(() => expect(within(details).getByRole('button', { name: 'Close' })).toHaveFocus())
      await user.keyboard('{Escape}')
      expect(screen.queryByRole('dialog', { name: dialog })).toBeNull()
      await waitFor(() => expect(opener).toHaveFocus())
    }

    await user.click(opener)
    const details = screen.getByRole('dialog', { name: dialog })
    await user.click(within(details).getByRole('button', { name: edit }))
    expect(within(details).getByRole('textbox', { name: title })).toHaveValue(idea.title)
    await user.click(within(details).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(opener).toHaveFocus())

    askButton.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith(expect.stringContaining('card=task%3Aidea-1'), { scroll: false }))
    expect(fixture.ask).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog', { name: dialog })).toBeNull()
  })

  it('offers the original examples inside the hero on first run', async () => {
    fixture.courses.mockResolvedValue([])
    await renderStudio()
    const sample = (await screen.findByRole('heading', { name: 'Probability' })).closest('article')!
    expect(within(sample).getByText('Original worked examples')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Contract law' })).toBeVisible()
    fireEvent.click(within(sample).getByRole('button', { name: 'Open example' }))
    await waitFor(() => expect(fixture.openSample).toHaveBeenCalledWith('probability', 'study'))
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith('/courses/probability-space?dt_workspace=study'))
  })

  it('lands the no-model first-run example chooser on the existing course citation card', async () => {
    fixture.courses.mockResolvedValue([])
    fixture.setup.mockResolvedValue({ completed: true, configured: false, intent: null, providers: [] })
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Try examples' }))
    const chooser = screen.getByRole('dialog', { name: 'Example study spaces' })
    fireEvent.click(within(chooser).getAllByRole('button', { name: 'Open example' })[0])
    await waitFor(() => expect(fixture.openSample).toHaveBeenCalledExactlyOnceWith('probability', 'study'))
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith('/courses/probability-space?dt_workspace=study#materials'))
  })

  it('keeps the samples anchor when the example entry is hidden behind resumable work', async () => {
    fixture.sessions.mockResolvedValue([
      {
        content_workspace_id: 'study',
        id: 'recent-study',
        session_id: 'recent-study',
        title: 'Recent study',
        created_at: 1,
        updated_at: 2,
        message_count: 2,
        last_message: 'Where should I continue?',
        preferences: {},
      },
    ])
    history.replaceState(null, '', '/studio?dt_workspace=study#studio-samples')
    await renderStudio()

    expect(document.getElementById('studio-samples')).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Try examples' })).toBeNull()
    expect(await screen.findByRole('dialog', { name: 'Example study spaces' })).toBeVisible()
  })

  it('P2-15 opens the examples dialog from the header query in either language with existing coursework', async () => {
    const word = fc.stringMatching(/^[a-zA-Z0-9_-]{1,12}$/)
    await fc.assert(fc.asyncProperty(word, fc.uniqueArray(word, { minLength: 1, maxLength: 3 }), fc.boolean(), async (workspace, courses, withHash) => {
      fixture.courses.mockResolvedValue(courses.map(id => ({ ...course, id, name: 'Course ' + id })))
      for (const language of ['en', 'zh']) {
        fixture.locale = language
        const query = new URLSearchParams({ dt_workspace: workspace, examples: '1' })
        fixture.query = query
        history.replaceState(null, '', '/studio?' + query + (withHash ? '#studio-samples' : ''))
        const surface = render(<StudioHome />)
        try {
          await settleStudioReads()
          const chooser = within(surface.container.parentElement!).getByRole('dialog', { name: language === 'en' ? 'Example study spaces' : '示例学习空间' })
          expect(chooser).toBeVisible()
          expect(within(chooser).getAllByRole('button', { name: language === 'en' ? 'Open example' : '打开示例' }).length).toBeGreaterThan(0)
        } finally { surface.unmount() }
      }
    }), { numRuns: 8 })
  })

  it('stays in the current workspace when sample creation resolves after a query-only switch', async () => {
    fixture.courses.mockResolvedValue([])
    let complete!: (id: string) => void
    fixture.openSample.mockReturnValueOnce(new Promise<string>(resolve => { complete = resolve }))
    await renderStudio()
    const sample = screen.getByRole('heading', { name: 'Probability' }).closest('article')!
    fireEvent.click(within(sample).getByRole('button', { name: 'Open example' }))
    expect(fixture.openSample).toHaveBeenCalledWith('probability', 'study')
    history.replaceState(null, '', '/studio?dt_workspace=another')
    await act(async () => complete('probability-study'))
    expect(fixture.push).not.toHaveBeenCalled()
  })

  it('requires explicit confirmation before clearing examples and reports retained work', async () => {
    fixture.courses.mockResolvedValue([])
    fixture.sampleSpaces.mockResolvedValueOnce([
      { key: 'probability', subject_family: 'stem', title: { zh: '概率论', en: 'Probability' }, description: { zh: '原创讲义', en: 'Original handout' }, course_id: 'probability-space' },
    ])
    fixture.clearSamples.mockResolvedValueOnce({ removed: [], retained: ['probability-space'] })
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Try examples' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Clear example spaces' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Clear example spaces' })
    expect(fixture.clearSamples).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Clear example spaces' }))
    expect(await screen.findByText('Example spaces with learning records were kept.')).toBeVisible()
    expect(fixture.clearSamples).toHaveBeenCalledExactlyOnceWith('study')
    await settleStudioReads()
  })

  it('creates a course from the chosen filename and retries an upload without creating another course', async () => {
    fixture.importFirst.mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce({ course: { ...course, id: 'imported' }, material: { id: 'material-new' } })
    render(<StudioQuickAsk courses={[]} />)
    const file = new File(['Condition and example'], 'Physics.txt', { type: 'text/plain' })
    fireEvent.change(screen.getByLabelText('Choose courseware file'), { target: { files: [file] } })

    await waitFor(() => expect(fixture.importFirst).toHaveBeenCalledWith(
      file, expect.objectContaining({ name: 'Physics' }), expect.any(String)
    ))
    expect(await screen.findByText(/The import result did not arrive/)).toBeVisible()
    expect(screen.queryByText(/Unavailable/)).toBeNull()
    expect(fixture.push).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Retry upload' }))
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith('/courses/imported?material=material-new&dt_workspace=study'))
    expect(fixture.createCourse).not.toHaveBeenCalled()
    expect(fixture.importFirst).toHaveBeenCalledTimes(2)
    expect(fixture.importFirst.mock.calls[1]).toEqual(fixture.importFirst.mock.calls[0])
  })

  it('refuses oversized files on the home screen before writing a course or uploading', () => {
    fixture.locale = 'zh'
    render(<StudioQuickAsk courses={[]} />)
    const file = new File([new Uint8Array(26_214_401)], 'large.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('选择课件文件'), { target: { files: [file] } })
    expect(screen.getByRole('alert')).toHaveTextContent(/25 MiB.*拆分章节.*保留文字层.*更小的文本版/)
    expect(fixture.createCourse).not.toHaveBeenCalled()
    expect(fixture.upload).not.toHaveBeenCalled()
    expect(fixture.importFirst).not.toHaveBeenCalled()
  })

  it.each([
    ['.pdf', /cannot be read yet/i],
    ['..pdf', /cannot be read yet/i],
    [' ... ', /no usable name/i],
  ])('refuses the server-sanitized edge filename %s before writing a course or uploading', (name, copy) => {
    render(<StudioQuickAsk courses={[]} />)
    const file = new File([' readable bytes '], name, { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('Choose courseware file'), { target: { files: [file] } })

    expect(screen.getByRole('alert')).toHaveTextContent(copy)
    expect(screen.queryByRole('button', { name: 'Retry upload' })).toBeNull()
    expect(fixture.createCourse).not.toHaveBeenCalled()
    expect(fixture.upload).not.toHaveBeenCalled()
    expect(fixture.importFirst).not.toHaveBeenCalled()
  })

  it('localizes a coded server rejection in file-first import and does not offer it as retryable', async () => {
    fixture.importFirst.mockRejectedValueOnce(new ApiError({
      code: 'unsupported_file_type',
      message: 'Unsupported file type: none',
      retryable: false,
      scope: 'network',
      status: 400,
      details: { suffix: '' },
    }))
    render(<StudioQuickAsk courses={[]} />)
    const file = new File(['readable bytes'], 'physics.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('Choose courseware file'), { target: { files: [file] } })

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/cannot be read yet/i)
    expect(alert).not.toHaveTextContent('Unsupported file type: none')
    expect(within(alert).queryByRole('button', { name: 'Retry upload' })).toBeNull()
    expect(fixture.createCourse).not.toHaveBeenCalled()
    expect(fixture.importFirst).toHaveBeenCalledTimes(1)
  })

  it('F-06 offers both first-run actions without a model and opens the chosen example in the current workspace', async () => {
    fixture.courses.mockResolvedValue([])
    const workspace = fc.oneof(fc.constant(''), fc.stringMatching(/^[a-z][a-z0-9-]{1,8}$/))
    await fc.assert(fc.asyncProperty(workspace, fc.boolean(), fc.boolean(), fc.integer({ min: 0, max: 1 }), async (scope, chinese, completed, choice) => {
      fixture.locale = chinese ? 'zh-CN' : 'en'
      fixture.setup.mockResolvedValue({ completed, configured: false, intent: null, providers: [] })
      fixture.openSample.mockClear().mockResolvedValue('chosen-course')
      fixture.push.mockClear()
      fixture.query = new URLSearchParams({ dt_workspace: scope })
      history.replaceState(null, '', '/studio?' + fixture.query)
      const view = render(<StudioHome />)
      try {
        await settleStudioReads()
        const examples = screen.getByRole('button', { name: chinese ? '试用示例' : 'Try examples' })
        const upload = screen.getByRole('button', { name: chinese ? '导入第一份课件' : 'Import your first handout' })
        expect(examples).toBeVisible()
        expect(examples).toBeEnabled()
        expect(upload).toBeVisible()
        expect(upload).toBeEnabled()
        expect(examples.compareDocumentPosition(upload) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
        expect(examples.className).not.toEqual(upload.className)
        fireEvent.click(examples)
        const dialog = screen.getByRole('dialog', { name: chinese ? '示例学习空间' : 'Example study spaces' })
        fireEvent.click(within(dialog).getAllByRole('button', { name: chinese ? '打开示例' : 'Open example' })[choice])
        await waitFor(() => expect(fixture.openSample).toHaveBeenCalledExactlyOnceWith(['probability', 'contract-law'][choice], scope))
        await waitFor(() => expect(fixture.push).toHaveBeenCalledExactlyOnceWith('/courses/chosen-course?dt_workspace=' + scope + '#materials'))
      } finally { view.unmount() }
    }), { numRuns: 16 })
  })

  it('reads actual review due and opens practice from the review card', async () => {
    fixture.practiceSummary.mockResolvedValue({ due: 3 })
    await renderStudio()
    expect(fixture.practiceSummary).toHaveBeenCalledWith('', 'study')
    const review = await screen.findByRole('button', { name: /3.*Question-bank practice/ })
    fireEvent.click(review)
    expect(fixture.push).toHaveBeenCalledWith('/learning/practice?source=native&view=due&dt_workspace=study')
  })

  it('asks straight into chat — focused, submittable, and honest about lacking a course', async () => {
    render(<StudioQuickAsk courses={[course]} />)
    const input = screen.getByLabelText('Ask a question')
    expect(input).toHaveFocus()
    expect(screen.getByText(/A general answer — it will not cite course materials/)).toBeVisible()
    expect(screen.getByLabelText('Learning space')).toBeVisible()
    fireEvent.change(input, { target: { value: 'What is a derivative?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(fixture.ask).toHaveBeenCalledWith(
      { text: 'What is a derivative?', attachments: [] }, 'study', expect.stringMatching(/^\/question-draft\/[0-9a-f-]{36}$/),
      { assertCurrent: expect.any(Function) },
    )
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith('/chat?dt_workspace=study&draft=' + fixture.ask.mock.calls[0][2].split('/').pop()))
    expect(browserStorage.readRaw('session', 'deeptutor.pendingPrompt.chat')).toBeNull()
  })

  it('hands the question to chat inside the selected course', async () => {
    render(<StudioQuickAsk courses={[course]} />)
    fireEvent.change(await screen.findByLabelText('Learning space'), { target: { value: 'statistics' } })
    const input = screen.getByLabelText('Ask a question')
    fireEvent.change(input, { target: { value: 'Explain hypothesis testing' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(fixture.ask).toHaveBeenCalledWith(
      { text: 'Explain hypothesis testing', attachments: [] }, 'study', expect.stringMatching(/^\/question-draft\/[0-9a-f-]{36}$/),
      { assertCurrent: expect.any(Function) },
    )
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith('/chat?course=statistics&dt_workspace=study&draft=' + fixture.ask.mock.calls[0][2].split('/').pop()))
    expect(screen.queryByText(/will not cite course materials/)).toBeNull()
  })

  it.each(['workspace', 'account'])('blocks a draft write and navigation if the %s changes while storage is preparing', async boundary => {
    let ready!: () => void
    const saved = vi.fn()
    const waitForStorage = new Promise<void>(resolve => { ready = resolve })
    fixture.ask.mockImplementationOnce(async (_draft, _scope, _pathname, options: { assertCurrent: () => void }) => {
      await waitForStorage
      options.assertCurrent()
      saved()
    })
    render(<StudioQuickAsk courses={[course]} />)
    fireEvent.change(screen.getByLabelText('Ask a question'), { target: { value: 'Private question in Study' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(fixture.ask).toHaveBeenCalledWith(
      { text: 'Private question in Study', attachments: [] }, 'study', expect.stringMatching(/^\/question-draft\/[0-9a-f-]{36}$/),
      { assertCurrent: expect.any(Function) },
    )
    if (boundary === 'workspace') history.replaceState(null, '', '/studio?dt_workspace=another')
    else await act(async () => updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'another' }))
    await act(async () => ready())
    expect(saved).not.toHaveBeenCalled()
    expect(fixture.push).not.toHaveBeenCalled()
    expect(browserStorage.readRaw('session', 'deeptutor.pendingPrompt.chat')).toBeNull()
  })

  it('keeps the text editable if local draft storage fails', async () => {
    fixture.ask.mockRejectedValueOnce(new Error('Unavailable'))
    render(<StudioQuickAsk courses={[course]} />)
    fireEvent.change(screen.getByLabelText('Ask a question'), { target: { value: 'My question' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Your question is still here.')
    expect(screen.getByLabelText('Ask a question')).toHaveValue('My question')
    expect(fixture.push).not.toHaveBeenCalled()
  })

  it('captures an idea through the hero input and keeps the text on failure', async () => {
    fixture.create.mockRejectedValueOnce(new Error('offline'))
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Note' }))
    const input = await screen.findByLabelText('Capture an idea')
    fireEvent.change(input, { target: { value: 'A thought worth keeping' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save idea' }))
    await waitFor(() => expect(fixture.create).toHaveBeenCalledWith(
      'A thought worth keeping', expect.objectContaining({ kind: 'idea', workspace_id: 'study' })))
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be saved')
    expect(input).toHaveValue('A thought worth keeping')
  })

  it('stores a pasted link as the idea card note', async () => {
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Note' }))
    fireEvent.change(await screen.findByLabelText('Capture an idea'), { target: { value: 'https://example.com/read' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save idea' }))
    await waitFor(() => expect(fixture.create).toHaveBeenCalledWith(
      'https://example.com/read',
      expect.objectContaining({ kind: 'idea', note: 'https://example.com/read', workspace_id: 'study' })))
  })

  it('filters canvas cards by kind chip', async () => {
    fixture.board = board([card({ id: 'task-2', title: 'Task one' }), card({ id: 'idea-1', title: 'Idea one', kind: 'idea' })])
    await renderStudio()
    expect(await screen.findByText('Task one')).toBeVisible()
    expect(screen.getByText('Idea one')).toBeVisible()
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter cards' }), { target: { value: 'task' } })
    expect(screen.getByText('Task one')).toBeVisible()
    expect(screen.queryByText('Idea one')).toBeNull()
  })

  it('opens the question wall in a sheet from a doubt card', async () => {
    fixture.doubts.mockResolvedValue([{
      id: 'doubt-1', course_id: 'statistics', text: 'Why does variance shrink?', resolved: false,
      revision: 1, created_at: 1731628800000, updated_at: 1731628800000, matches: [], related_questions: [],
    }])
    await renderStudio()
    fireEvent.click(await screen.findByRole('heading', { name: 'Why does variance shrink?' }))
    expect(await screen.findByRole('dialog', { name: 'Question wall' })).toBeVisible()
    await waitFor(() => expect(document.getElementById('doubt-doubt-1')).toHaveFocus())
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    await settleStudioReads()
  })

  it('lists cards newest first in feed mode', async () => {
    fixture.board = board([
      card({ id: 'old', title: 'Older task', created_at: '2026-11-01T10:00:00Z' }),
      card({ id: 'new', title: 'Newer task', created_at: '2026-11-03T10:00:00Z' }),
    ])
    await renderStudio(true)
    fireEvent.click(await screen.findByRole('button', { name: 'Feed' }))
    const cell = (await screen.findByText('Newer task')).closest('[class*="wallCell"]')
    const wall = cell?.parentElement
    expect(wall?.children[0]).toHaveTextContent('Newer task')
    expect(wall?.children[1]).toHaveTextContent('Older task')
  })

  it('creates the selected task kind within backend title and note limits and keeps its scope', async () => {
    const existing = board()
    fixture.create.mockImplementation(async (title: string, changes: Partial<TaskCard>) => ({ ...board([card({ id: 'new-task', title, ...changes })]), created_card_id: 'new-task' }))
    render(<TaskComposer board={existing} courses={[course]} />)
    fireEvent.click(screen.getByRole('button', { name: 'Prepare for an exam' }))
    const goal = 'a'.repeat(200) + '\nExam on Friday'
    fireEvent.change(screen.getByLabelText('What would you like to work on?'), { target: { value: goal } })
    expect(screen.getByLabelText('What would you like to work on?')).toHaveAttribute('maxlength', '2000')
    fireEvent.change(screen.getByLabelText('Course (optional)'), { target: { value: 'statistics' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create a task' }))
    await waitFor(() => expect(fixture.create).toHaveBeenCalledWith('a'.repeat(160), expect.objectContaining({ note: goal, kind: 'exam', course_id: 'statistics', workspace_id: 'study' })))
    expect(fixture.push).toHaveBeenCalledWith('/tasks/new-task?dt_workspace=study')
    expect(Object.keys(sessionStorage).some(key => key.startsWith('learner-studio.task-prompt.'))).toBe(false)
  })

  it('blocks creation and explains a browser-rejected impossible date without discarding the draft', async () => {
    fixture.locale = 'zh-CN'
    render(<TaskComposer board={board()} courses={[]} initialDate="2026-02-20" />)
    const dateInput = screen.getByLabelText('截止日期（可选）')
    Object.defineProperty(dateInput, 'validity', { configurable: true, value: { badInput: true } })
    fireEvent.change(dateInput, { target: { value: '' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('请输入真实存在的有效日期（如 2 月没有 30 日）。')
    fireEvent.change(screen.getByLabelText('今天想推进什么？'), { target: { value: '整理期中复习范围' } })
    fireEvent.click(screen.getByRole('button', { name: '创建学习任务' }))
    expect(fixture.create).not.toHaveBeenCalled()
    expect(fixture.push).not.toHaveBeenCalled()
    expect(screen.getByLabelText('今天想推进什么？')).toHaveValue('整理期中复习范围')
    expect(dateInput).toHaveAttribute('aria-invalid', 'true')
    await waitFor(() => expect(dateInput).toHaveFocus())
  })

  it('distinguishes an out-of-range year from an impossible day and focuses the date field', async () => {
    fixture.locale = 'zh-CN'
    render(<TaskComposer board={board()} courses={[]} />)
    const dateInput = screen.getByLabelText('截止日期（可选）')
    fireEvent.change(dateInput, { target: { value: '1999-12-31' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('年份需在 2000 至 2100 年之间，请选择有效日期。')
    fireEvent.change(screen.getByLabelText('今天想推进什么？'), { target: { value: '准备期末考试' } })
    fireEvent.click(screen.getByRole('button', { name: '创建学习任务' }))
    expect(fixture.create).not.toHaveBeenCalled()
    expect(dateInput).toHaveFocus()
  })

  it('explains the six-stage writing workbench near the new-task kinds without adding navigation entries', () => {
    fixture.locale = 'zh-CN'
    render(<TaskComposer board={board()} courses={[]} />)
    expect(screen.getByText('选择「推进课业」（课程作业／论文）类型创建任务后，可在任务详情页打开 6 阶段写作工作台。')).toBeVisible()
  })

  it('creates a task with a valid deadline', async () => {
    fixture.create.mockImplementation(async (title: string, changes: Partial<TaskCard>) => ({ ...board([card({ id: 'new-task', title, ...changes })]), created_card_id: 'new-task' }))
    render(<TaskComposer board={board()} courses={[]} />)
    fireEvent.change(screen.getByLabelText('What would you like to work on?'), { target: { value: 'Review chapter 4' } })
    fireEvent.change(screen.getByLabelText('Due date (optional)'), { target: { value: '2026-02-20' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create a task' }))
    await waitFor(() => expect(fixture.create).toHaveBeenCalledWith('Review chapter 4', expect.objectContaining({ due_at: expect.any(String) })))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('retains the goal after a save failure and never invents a task', async () => {
    fixture.create.mockRejectedValue(new Error('Unavailable'))
    render(<TaskComposer board={board()} courses={[]} />)
    fireEvent.change(screen.getByLabelText('What would you like to work on?'), { target: { value: 'Prepare an argument' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create a task' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Your text is still here')
    expect(screen.getByLabelText('What would you like to work on?')).toHaveValue('Prepare an argument')
    expect(fixture.push).not.toHaveBeenCalled()
  })

  it('applies an initial course when available without replacing a later user selection', async () => {
    const view = render(<TaskComposer board={board()} courses={[]} initialCourseId="statistics" />)
    view.rerender(<TaskComposer board={board()} courses={[course]} initialCourseId="statistics" />)
    await waitFor(() => expect(screen.getByLabelText('Course (optional)')).toHaveValue('statistics'))
    fireEvent.change(screen.getByLabelText('Course (optional)'), { target: { value: '' } })
    view.rerender(<TaskComposer board={board()} courses={[{ ...course }]} initialCourseId="statistics" />)
    expect(screen.getByLabelText('Course (optional)')).toHaveValue('')
  })

  it('clears the unsent capture text immediately on an account boundary', async () => {
    await renderStudio()
    fireEvent.click(screen.getByRole('button', { name: 'Note' }))
    fireEvent.change(await screen.findByLabelText('Capture an idea'), { target: { value: 'Private unsent idea' } })
    await act(async () => { updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'another' }) })
    fireEvent.click(screen.getByRole('button', { name: 'Note' }))
    expect(screen.getByLabelText('Capture an idea')).toHaveValue('')
    await settleStudioReads()
  })
})

describe('task workspace', () => {
  it('resolves a scoped old link before offering an editor and saves only the resolved task', async () => {
    const scope = fc.constantFrom('dt_workspace', 'workspace')
    await fc.assert(fc.asyncProperty(fc.uuid(), fc.uuid(), scope, fc.boolean(), fc.constantFrom('', 'week 1', 'a&b', '复习'), async (rawId, canonicalId, scopeParam, isDefault, hint) => {
      fixture.resolveTask.mockClear()
      fixture.replace.mockClear()
      fixture.update.mockClear()
      const workspace = isDefault ? '' : 'history'
      const wrong = card({ id: rawId, workspace_id: 'other', title: 'Other workbook', artifact: 'Private draft A' })
      const right = card({ id: canonicalId, workspace_id: workspace, title: 'History workbook', artifact: 'Draft B' })
      fixture.board = board([wrong, right])
      fixture.query = new URLSearchParams({ [scopeParam]: workspace, hint, from: 'canvas' })
      history.replaceState(null, '', `/tasks/${rawId}?${fixture.query}#work`)
      fixture.resolveTask.mockResolvedValue(right)
      const view = render(<TaskDetail taskId={rawId} />)
      try {
        expect(screen.queryByRole('textbox', { name: 'Your working draft' })).toBeNull()
        await waitFor(() => expect(fixture.replace).toHaveBeenCalledTimes(1))
        expect(fixture.resolveTask).toHaveBeenCalledExactlyOnceWith(rawId, workspace, expect.any(AbortSignal))
        const target = new URL(fixture.replace.mock.calls[0][0], window.location.origin)
        expect(target.pathname).toBe('/tasks/' + canonicalId)
        expect(target.searchParams.get('dt_workspace')).toBe(workspace)
        expect(target.searchParams.get('from')).toBe('canvas')
        expect(target.searchParams.get('hint')).toBe(hint)
        expect(target.hash).toBe('#work')
        expect(fixture.select).not.toHaveBeenCalled()
        history.replaceState(null, '', target)
        fixture.query = target.searchParams
        view.rerender(<TaskDetail taskId={canonicalId} />)
        const editor = await screen.findByRole('textbox', { name: 'Your working draft' })
        expect(editor).toHaveValue('Draft B')
        fireEvent.change(editor, { target: { value: 'My revised history notes' } })
        fixture.update.mockResolvedValue(board([wrong, { ...right, artifact: 'My revised history notes' }]))
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
        await waitFor(() => expect(fixture.update).toHaveBeenCalledExactlyOnceWith(canonicalId, { artifact: 'My revised history notes', expected_updated_at: right.updated_at }, expect.any(AbortSignal)))
        expect(fixture.resolveTask).toHaveBeenCalledTimes(1)
      } finally { view.unmount() }
    }), { numRuns: 12 })
  })

  it.each(['en', 'zh-CN'])('offers a task picker in %s for an ambiguous unscoped old link', async locale => {
    fixture.locale = locale
    fixture.board = board([card({ id: 'canonical-a', title: 'Workbook A' }), card({ id: 'canonical-b', title: 'Workbook B' })])
    history.replaceState(null, '', '/tasks/together')
    fixture.resolveTask.mockRejectedValue(new TaskBoardError(409))
    render(<TaskDetail taskId="together" />)
    expect(await screen.findByRole('heading', { name: locale === 'en' ? 'This old link matches more than one task' : '这条旧链接对应多个任务' })).toBeVisible()
    expect(screen.getByRole('link', { name: locale === 'en' ? 'Choose a task' : '选择任务' })).toHaveAttribute('href', '/tasks?dt_workspace=')
    expect(fixture.resolveTask).toHaveBeenCalledExactlyOnceWith('together', null, expect.any(AbortSignal))
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(fixture.replace).not.toHaveBeenCalled()
    expect(fixture.update).not.toHaveBeenCalled()
  })

  it('keeps an explicitly mismatched exact id closed when that workspace has no matching old task', async () => {
    fixture.board = board([card({ id: 'old', workspace_id: 'archive', artifact: 'Other workspace draft' })])
    fixture.query = new URLSearchParams({ dt_workspace: 'science' })
    history.replaceState(null, '', '/tasks/old?dt_workspace=science')
    fixture.resolveTask.mockRejectedValue(new TaskBoardError(404))
    render(<TaskDetail taskId="old" />)
    expect(await screen.findByRole('heading', { name: 'This task is unavailable.' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Choose a task' })).toHaveAttribute('href', '/tasks?dt_workspace=science')
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(fixture.select).not.toHaveBeenCalled()
  })

  it('ignores a late old-link response after the account changes', async () => {
    let complete!: (task: TaskCard) => void
    fixture.resolveTask.mockImplementation(() => new Promise<TaskCard>(resolve => { complete = resolve }))
    render(<TaskDetail taskId="old" />)
    await waitFor(() => expect(fixture.resolveTask).toHaveBeenCalledTimes(1))
    const signal = fixture.resolveTask.mock.calls[0][2] as AbortSignal
    await act(async () => updateRecoveryPrincipal(null))
    await act(async () => complete(card({ id: 'foreign' })))
    expect(signal.aborted).toBe(true)
    expect(fixture.replace).not.toHaveBeenCalled()
  })

  it('puts existing tasks first and retains input when the new-task form is collapsed', async () => {
    fixture.board = board([card()])
    render(<TaskList />)
    expect(fixture.resolveTask).not.toHaveBeenCalled()
    expect(screen.getAllByRole('link', { name: 'Interpret the confidence interval' })).toHaveLength(1)
    expect(screen.queryByRole('textbox', { name: 'What would you like to work on?' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'New task' }))
    const goal = screen.getByRole('textbox', { name: 'What would you like to work on?' })
    fireEvent.change(goal, { target: { value: 'Keep my idea' } })
    fireEvent.click(screen.getByRole('button', { name: 'Close task form' }))
    expect(goal).not.toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'New task' }))
    expect(goal).toHaveValue('Keep my idea')
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search tasks' }), { target: { value: 'No result' } })
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(screen.getByRole('link', { name: 'Interpret the confidence interval' })).toBeVisible()
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Course (optional)' })).toBeVisible())
  })

  it('opens the task form for a course link and preselects the right course', async () => {
    fixture.board = board([card()])
    fixture.query = new URLSearchParams({ course: 'statistics', kind: 'exam' })
    render(<TaskList />)
    expect(screen.getByRole('button', { name: 'Close task form' })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: 'Prepare for an exam' })).toHaveAttribute('aria-pressed', 'true')
    expect(await screen.findByRole('combobox', { name: 'Course (optional)' })).toHaveValue('statistics')
  })

  it.each([
    ['understand', /After the explanation, try a different question/],
    ['exam', /Check one exam topic/],
    ['coursework', /Compare one proposed improvement/],
  ] as const)('offers a scoped next step for %s without writing', async (kind, guidance) => {
    fixture.board = board([card({ kind, course_id: 'statistics' })])
    render(<TaskDetail taskId="task-1" />)
    expect(await screen.findByText(guidance)).toBeVisible()
    if (kind === 'exam') expect(await screen.findByRole('link', { name: 'Review this course' })).toHaveAttribute('href', '/learning/practice?course=statistics&dt_workspace=study')
    expect(fixture.confirm).not.toHaveBeenCalled()
    expect(fixture.saveSources).not.toHaveBeenCalled()
    expect(fixture.update).not.toHaveBeenCalled()
  })

  it('opens only a saved file version whose identity matches the checked source', async () => {
    fixture.board = board([card({ sources: [original] })])
    fixture.sources.mockResolvedValue({ items: [{ source_ref: original, available: true, title: 'Lecture notes', url: `/api/knowledge-bases/statistics-kb/files/chapter.pdf?source_digest=${original.source_digest}#page=3` }] })
    render(<TaskDetail taskId="task-1" />)
    expect(await screen.findByText('Lecture notes · 3')).toBeVisible()
    expect(screen.getByRole('link', { name: 'Open saved original' })).toHaveAttribute('href', `/api/knowledge-bases/statistics-kb/files/chapter.pdf?source_digest=${original.source_digest}&dt_workspace=study#page=3`)
  })

  it('keeps a changed original visible and saves its replacement only after confirming the selection', async () => {
    const replacement = { ...original, source_digest: '2'.repeat(64) }
    fixture.board = board([card({ sources: [original] })])
    fixture.sources.mockResolvedValue({ items: [{ source_ref: original, available: false }] })
    fixture.libraries.mockResolvedValue({ items: [{ id: original.kb_ref, name: 'Statistics readings', content_workspace_id: 'study' }] })
    fixture.sourceFiles.mockResolvedValue({ files: [{ name: original.document_key }] })
    fixture.resolveSource.mockResolvedValue({ source_ref: replacement, title: original.document_key, url: '' })
    fixture.saveSources.mockImplementation(async () => {
      fixture.board = board([card({ sources: [replacement], updated_at: '2026-11-03T11:00:00Z' })])
      return fixture.board
    })
    render(<TaskDetail taskId="task-1" />)
    expect(await screen.findByText(/A linked original changed/)).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Open saved original' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Choose task materials' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove link' }))
    fireEvent.click(screen.getByRole('button', { name: 'Link an original file' }))
    await screen.findByRole('option', { name: 'Statistics readings' })
    fireEvent.change(screen.getByLabelText('Source library'), { target: { value: original.kb_ref } })
    await screen.findByRole('option', { name: original.document_key })
    fireEvent.change(screen.getByLabelText('Original file'), { target: { value: original.document_key } })
    fireEvent.change(screen.getByLabelText('Physical PDF page (optional)'), { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm source link' }))
    expect(await screen.findByText('2'.repeat(12))).toBeVisible()
    expect(fixture.resolveSource).toHaveBeenCalledWith(original.kb_ref, original.document_key, 2, 'study')
    expect(fixture.saveSources).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Save material links' }))
    expect(await screen.findByText('Material links saved.')).toBeVisible()
    expect(fixture.saveSources).toHaveBeenCalledWith('task-1', [replacement], card().updated_at)
  })

  it('previews a proposal and keeps it out of the saved draft until the learner confirms it', async () => {
    const proposed = suggestion()
    fixture.board = board([card({ artifact: 'My own attempt', evidence_state: 'unverified' })])
    fixture.suggestions.mockResolvedValue({ items: [proposed] })
    fixture.confirm.mockImplementation(async () => {
      const updated = card({ artifact: `My own attempt\n\n${proposed.artifact_append}`, evidence_state: 'unverified', updated_at: '2026-11-03T11:00:00Z' })
      fixture.board = board([updated])
      return {
        suggestion: { ...proposed, applied_updated_at: updated.updated_at }, board: fixture.board, replayed: false,
        staged_draft: { baseline_version: 2, working_version: 3, origin: 'agent_baseline' as const },
      }
    })
    render(<TaskDetail taskId="task-1" />)
    fireEvent.click((await screen.findByText('Awaiting your confirmation')).closest('summary')!)
    expect(screen.getByText(proposed.artifact_append!)).toBeVisible()
    expect(screen.getByRole('textbox', { name: 'Your working draft' })).toHaveValue('My own attempt')
    expect(fixture.confirm).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Use this draft' }))
    // The proposal became the baseline; the student still decides when it is
    // handed in, so the notice names the next step instead of "saved".
    expect(await screen.findByText(/The AI draft is now your starting point/)).toBeVisible()
    expect(fixture.confirm).toHaveBeenCalledExactlyOnceWith('task-1', proposed.id)
    expect(screen.getByLabelText('Your learning check')).toHaveValue('unverified')
  })

  it('blocks a stale proposal and preserves the ability to refresh new suggestions', async () => {
    fixture.board = board([card({ updated_at: '2026-11-03T11:00:00Z' })])
    fixture.suggestions.mockResolvedValue({ items: [suggestion()] })
    render(<TaskDetail taskId="task-1" />)
    fireEvent.click((await screen.findByText(/The task or its materials have changed/)).closest('summary')!)
    expect(screen.getByRole('button', { name: 'Use this draft' })).toBeDisabled()
    fixture.suggestions.mockResolvedValue({ items: [suggestion({ id: 'fresh', expected_updated_at: '2026-11-03T11:00:00Z', next_action: 'Use the current original.' })] })
    fireEvent.click(screen.getByRole('button', { name: 'Refresh suggestions' }))
    await waitFor(() => expect(screen.queryByText(/The task or its materials have changed/)).toBeNull())
    expect(fixture.confirm).not.toHaveBeenCalled()
  })

  it('offers retry after a confirmation error while keeping the learner’s draft', async () => {
    fixture.board = board([card({ artifact: 'Saved private draft' })])
    fixture.suggestions.mockResolvedValue({ items: [suggestion()] })
    fixture.confirm.mockRejectedValue(new TaskBoardError(503))
    render(<TaskDetail taskId="task-1" />)
    fireEvent.click((await screen.findByText('Awaiting your confirmation')).closest('summary')!)
    fireEvent.click(screen.getByRole('button', { name: 'Use this draft' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The suggestion could not be confirmed')
    expect(screen.getByRole('button', { name: 'Use this draft' })).toBeEnabled()
    expect(screen.getByRole('textbox', { name: 'Your working draft' })).toHaveValue('Saved private draft')
  })

  it('loads draft history on demand and distinguishes earlier versions', async () => {
    fixture.board = board([card({ artifact: 'Newest draft' })])
    fixture.history.mockResolvedValue({ items: [
      { version: 3, artifact: 'Newest draft', created_at: card().updated_at, origin: 'learner' },
      { version: 2, artifact: 'The AI proposal', created_at: card().updated_at, origin: 'agent_baseline' },
      { version: 1, artifact: 'Earlier saved text', created_at: card().updated_at, origin: 'legacy' },
    ] })
    render(<TaskDetail taskId="task-1" />)
    const label = await screen.findByText('Draft history')
    expect(fixture.history).not.toHaveBeenCalled()
    fireEvent.click(label)
    expect(await screen.findByText(/Earlier saved draft/)).toBeVisible()
    // A staged proposal is readable as its own version, not as the student's.
    expect(screen.getByText(/AI draft you started from/)).toBeVisible()
    expect(fixture.history).toHaveBeenCalledWith('task-1', expect.any(AbortSignal))
  })

  it('labels the workflow in Chinese while keeping the original title unchanged', async () => {
    fixture.locale = 'zh-CN'
    fixture.board = board([card({ title: 'Contrastive analysis', kind: 'coursework' })])
    render(<TaskDetail taskId="task-1" />)
    expect(await screen.findByRole('heading', { name: 'Contrastive analysis' })).toBeVisible()
    expect(screen.getByRole('heading', { name: 'AI 建议' })).toBeVisible()
    expect(screen.getByRole('heading', { name: '任务资料' })).toBeVisible()
  })

  it('blocks saving a browser-rejected impossible deadline without overwriting the working draft', async () => {
    fixture.locale = 'zh-CN'
    fixture.board = board([card({ due_at: '2026-02-20T12:00:00Z' })])
    render(<TaskDetail taskId="task-1" />)
    const dateInput = await screen.findByLabelText('截止日期')
    Object.defineProperty(dateInput, 'validity', { configurable: true, value: { badInput: true } })
    fireEvent.change(dateInput, { target: { value: '' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('请填写 2000 至 2100 年之间的有效本地日期和时间。')
    const workingDraft = screen.getByRole('textbox', { name: '正在形成的草稿' })
    fireEvent.change(workingDraft, { target: { value: '先保留这一版分析' } })
    fireEvent.click(screen.getByRole('button', { name: '保存修改' }))
    await act(async () => {})
    expect(fixture.update).not.toHaveBeenCalled()
    expect(workingDraft).toHaveValue('先保留这一版分析')
  })

  it('saves actual progress with a version guard without inventing learning evidence', async () => {
    fixture.board = board([card()])
    fixture.update.mockImplementation(async (_id: string, changes: Partial<TaskCard>) => {
      fixture.board = board([card({ ...changes, updated_at: '2026-11-03T11:00:00Z' })])
      return fixture.board
    })
    render(<TaskDetail taskId="task-1" />)
    fireEvent.change(await screen.findByLabelText('Progress'), { target: { value: 'done' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(fixture.update).toHaveBeenCalledWith('task-1', { status: 'done', expected_updated_at: '2026-11-03T10:00:00Z' }, expect.any(AbortSignal)))
    expect(screen.getByLabelText('Your learning check')).toHaveValue('unverified')
    expect(fixture.courses).toHaveBeenCalledWith({ force: true, workspaceId: 'study' })
  })

  it('keeps unsaved private draft across SPA unmount and restores only the same account', async () => {
    fixture.board = board([card()])
    const view = render(<TaskDetail taskId="task-1" />)
    fireEvent.change(await screen.findByRole('textbox', { name: 'Your working draft' }), { target: { value: 'My unfinished argument' } })
    await waitFor(() => expect(readTaskDraft('user:learner', 'task-1', 'study')?.values.artifact).toBe('My unfinished argument'))
    view.unmount()
    render(<TaskDetail taskId="task-1" />)
    expect(await screen.findByRole('textbox', { name: 'Your working draft' })).toHaveValue('My unfinished argument')
    expect(screen.getByText(/Recovered unsaved changes/)).toBeVisible()
    expect(readTaskDraft('user:another', 'task-1', 'study')).toBeNull()
  })

  it('P6 restores the saved task in one action after edits, invalid dates, failed saves and refreshes', async () => {
    const action = fc.constantFrom('edit', 'deadline', 'failed-save', 'refresh', 'discard', 'pending-save')
    await fc.assert(fc.asyncProperty(
      fc.array(action, { minLength: 1, maxLength: 8 }),
      fc.string({ minLength: 1, maxLength: 30 }),
      fc.integer({ min: 2101, max: 99999 }),
      async (actions, text, year) => {
        sessionStorage.clear()
        fixture.board = board([card()])
        fixture.update.mockRejectedValue(new TaskBoardError(503))
        let view = render(<TaskDetail taskId="task-1" />)
        try {
          for (const step of actions) {
            const artifact = await screen.findByRole('textbox', { name: 'Your working draft' })
            if (step === 'edit') fireEvent.change(artifact, { target: { value: 'Draft ' + text } })
            if (step === 'deadline') fireEvent.change(screen.getByLabelText('Due date'), { target: { value: year + '-02-20' } })
            if (step === 'failed-save') {
              fireEvent.change(artifact, { target: { value: 'Fail ' + text } })
              await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save changes' })) })
            }
            if (step === 'pending-save') {
              fireEvent.change(artifact, { target: { value: 'Waiting ' + text } })
              const save = screen.queryByRole('button', { name: 'Save changes' })
              if (save && !save.hasAttribute('disabled')) {
                fixture.update.mockImplementationOnce((_id, _patch, signal: AbortSignal) =>
                  new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new Error('Cancelled')), { once: true })))
                fireEvent.click(save)
                const discard = screen.getByRole('button', { name: 'Discard changes' })
                await act(async () => { fireEvent.click(discard) })
                fixture.update.mockReset().mockRejectedValue(new TaskBoardError(503))
              }
            }
            if (step === 'refresh') { view.unmount(); view = render(<TaskDetail taskId="task-1" />) }
            if (step === 'discard') {
              const discard = screen.queryByRole('button', { name: 'Discard changes' })
              if (discard) await act(async () => { fireEvent.click(discard) })
            }
          }
          const discard = screen.queryByRole('button', { name: 'Discard changes' })
          if (discard) await act(async () => { fireEvent.click(discard) })
          expect(await screen.findByRole('textbox', { name: 'Your working draft' })).toHaveValue(card().artifact || '')
          expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull()
          expect(readTaskDraft('user:learner', 'task-1', 'study')).toBeNull()
        } finally { view.unmount() }
      },
    ), { numRuns: 15 })
  }, 30000)

  it('retains edits on a server conflict and requests a fresh snapshot', async () => {
    fixture.board = board([card()])
    fixture.update.mockRejectedValue(new TaskBoardError(409))
    render(<TaskDetail taskId="task-1" />)
    fireEvent.change(await screen.findByRole('textbox', { name: 'Your working draft' }), { target: { value: 'Do not lose this' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('changed elsewhere')
    expect(screen.getByRole('textbox', { name: 'Your working draft' })).toHaveValue('Do not lose this')
    expect(fixture.refresh).toHaveBeenCalledOnce()
  })

  it('resumes an existing scoped conversation without changing its prompt', async () => {
    fixture.board = { ...board([card()]), session_links: [{ workspace_id: 'study', session_id: 'conversation-1', task_ids: ['task-1'], status_link_enabled: true }] }
    render(<TaskDetail taskId="task-1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Continue conversation' }))
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith('/chat/conversation-1?dt_workspace=study'))
    expect(Object.keys(sessionStorage).some(key => key.startsWith('learner-studio.task-prompt.'))).toBe(false)
    expect(fixture.update).not.toHaveBeenCalled()
  })

  it('prepares a new task conversation for the learner to send', async () => {
    fixture.board = board([card({ course_id: 'statistics' })])
    render(<TaskDetail taskId="task-1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Work on this with AI' }))
    await waitFor(() => expect(fixture.push).toHaveBeenCalled())
    expect(Object.keys(sessionStorage).some(key => key.startsWith('learner-studio.task-prompt.'))).toBe(false)
    expect(fixture.push.mock.calls[0][0]).toContain('task=task-1&capability=chat&course=statistics')
    expect(fixture.update).not.toHaveBeenCalled()
  })

  it.each(['another account', 'the same account after sign-out'])('does not stage a private task after its async opening crosses into %s', async change => {
    fixture.board = board([card({ artifact: 'Private account A draft' })])
    render(<TaskDetail taskId="task-1" />)
    const button = await screen.findByRole('button', { name: 'Work on this with AI' })
    await act(async () => {
      fireEvent.click(button)
      updateRecoveryPrincipal(null)
      updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: change === 'another account' ? 'another' : 'learner' })
    })
    expect(Object.keys(sessionStorage).some(key => key.startsWith('learner-studio.task-prompt.'))).toBe(false)
    expect(fixture.push).not.toHaveBeenCalled()
  })

  it('uses the task scope for courses and corrects an unscoped direct entry', async () => {
    history.replaceState(null, '', '/tasks/task-1')
    fixture.board = board([card()])
    render(<TaskDetail taskId="task-1" />)
    await waitFor(() => expect(fixture.select).toHaveBeenCalledWith('study', '/tasks/task-1?dt_workspace=study'))
    expect(fixture.courses).toHaveBeenCalledWith({ force: true, workspaceId: 'study' })
    expect(screen.queryByRole('textbox', { name: 'Your working draft' })).toBeNull()
  })

  it('closes private draft content when the verified account becomes unavailable', async () => {
    fixture.board = board([card({ artifact: 'Private content' })])
    render(<TaskDetail taskId="task-1" />)
    expect(await screen.findByRole('textbox', { name: 'Your working draft' })).toHaveValue('Private content')
    await act(async () => updateRecoveryPrincipal(null))
    expect(screen.queryByRole('textbox', { name: 'Your working draft' })).toBeNull()
    expect(screen.getByText(/Your account is being verified/)).toBeVisible()
  })

  it('blocks an internal sidebar navigation when browser recovery fails and the learner declines to discard', async () => {
    vi.spyOn(browserStorage, 'writeRaw').mockReturnValue(false)
    fixture.board = board([card()])
    render(<><a href="/courses?dt_workspace=study">External sidebar courses</a><TaskDetail taskId="task-1" /></>)
    fireEvent.change(await screen.findByRole('textbox', { name: 'Your working draft' }), { target: { value: 'Unsaved argument' } })
    await screen.findByText(/browser could not keep a recovery copy/)
    expect(fireEvent.click(screen.getByRole('link', { name: 'External sidebar courses' }))).toBe(false)
    expect(await screen.findByRole('alertdialog')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Keep editing' }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(screen.getByRole('textbox', { name: 'Your working draft' })).toHaveValue('Unsaved argument')
  })

  it('filters uncategorized tasks separately from course tasks', async () => {
    fixture.board = board([
      card({ id: 'task-1', title: 'Course assignment', course_id: 'statistics' }),
      card({ id: 'task-2', title: 'Floating idea' }),
    ])
    render(<TaskList />)
    expect(screen.getByRole('link', { name: 'Course assignment' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Floating idea' })).toBeVisible()
    fireEvent.click(screen.getByText('Filter tasks'))
    const picker = await screen.findByLabelText('Course')
    expect(within(picker).getByRole('option', { name: 'No course' })).toBeInTheDocument()
    fireEvent.change(picker, { target: { value: '__none__' } })
    expect(screen.queryByRole('link', { name: 'Course assignment' })).toBeNull()
    expect(screen.getByRole('link', { name: 'Floating idea' })).toBeVisible()
    fireEvent.change(picker, { target: { value: 'statistics' } })
    expect(screen.getByRole('link', { name: 'Course assignment' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Floating idea' })).toBeNull()
    fireEvent.change(picker, { target: { value: '' } })
    expect(screen.getByRole('link', { name: 'Course assignment' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Floating idea' })).toBeVisible()
    await settleTaskReads()
  })

  it('labels the uncategorized filter in Chinese', async () => {
    fixture.locale = 'zh'
    fixture.board = board([card()])
    render(<TaskList />)
    fireEvent.click(screen.getByText('筛选任务'))
    expect(within(await screen.findByLabelText('课程')).getByRole('option', { name: '未归课' })).toBeInTheDocument()
    await settleTaskReads()
  })

  it('keeps task section tabs up front and planning links inside the filter panel', async () => {
    fixture.board = board([card()])
    render(<TaskList />)
    const nav = screen.getByRole('navigation', { name: 'Tasks' })
    const tabs = within(nav).getAllByRole('link')
    expect(tabs.map(link => link.textContent)).toEqual(['Tasks', 'Task Board', 'Practice'])
    expect(within(nav).getByRole('link', { name: 'Tasks' })).toHaveAttribute('data-active', 'true')
    expect(tabs.filter(link => link.getAttribute('data-active') === 'true')).toHaveLength(1)
    expect(tabs.every(link => link.getAttribute('aria-current') !== 'page')).toBe(true)
    expect(within(nav).getByRole('link', { name: 'Tasks' })).toHaveAttribute('href', '/tasks?dt_workspace=study')
    expect(within(nav).getByRole('link', { name: 'Task Board' })).toHaveAttribute('href', '/kanban?from_tasks=study')
    expect(within(nav).getByRole('link', { name: 'Practice' })).toHaveAttribute('href', '/learning/practice?dt_workspace=study')
    const reviewPlan = screen.getByRole('link', { name: 'Review plan' })
    expect(reviewPlan.closest('details')).not.toBeNull()
    expect(nav.contains(reviewPlan)).toBe(false)
    fireEvent.click(screen.getByText('Filter tasks'))
    expect(screen.getByRole('link', { name: 'Review plan' })).toHaveAttribute('href', '/studio/plan?dt_workspace=study')
    expect(screen.getByRole('link', { name: 'Due practice' })).toHaveAttribute('href', '/learning/practice?dt_workspace=study')
    await settleTaskReads()
  })

  it('surfaces tasks awaiting confirmation and filters down to them', async () => {
    fixture.board = board([
      card({ id: 'task-1', title: 'Task with proposal' }),
      card({ id: 'task-2', title: 'Plain task' }),
    ])
    fixture.suggestions.mockImplementation(async (id: string) => ({
      items: id === 'task-1' ? [suggestion()] : [],
    }))
    render(<TaskList />)
    const toggle = await screen.findByRole('button', { name: 'Awaiting confirmation · 1' })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(fixture.suggestions).toHaveBeenCalledWith('task-1', expect.anything())
    const row = screen.getByRole('link', { name: 'Task with proposal' })
    expect(within(row).getByText('Awaiting confirmation')).toBeVisible()
    expect(within(screen.getByRole('link', { name: 'Plain task' })).queryByText('Awaiting confirmation')).toBeNull()
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('link', { name: 'Task with proposal' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Plain task' })).toBeNull()
    fireEvent.click(toggle)
    expect(screen.getByRole('link', { name: 'Plain task' })).toBeVisible()
    await settleTaskReads()
  })

  it('keeps the pending exit visible while searching and restores the full list on clear', async () => {
    fixture.board = board([
      card({ id: 'task-1', title: 'Task with proposal' }),
      card({ id: 'task-2', title: 'Plain task' }),
    ])
    fixture.suggestions.mockImplementation(async (id: string) => ({
      items: id === 'task-1' ? [suggestion()] : [],
    }))
    render(<TaskList />)
    const toggle = await screen.findByRole('button', { name: 'Awaiting confirmation · 1' })
    fireEvent.click(toggle)
    expect(screen.queryByRole('link', { name: 'Plain task' })).toBeNull()
    fireEvent.change(screen.getByPlaceholderText('Search tasks'), { target: { value: 'Plain' } })
    await settleTaskReads()
    expect(screen.getByRole('button', { name: /Awaiting confirmation/ })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(await screen.findByRole('link', { name: 'Plain task' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Task with proposal' })).toBeVisible()
    await settleTaskReads()
  })

  it.each([
    ['applied', suggestion({ applied_updated_at: '2026-11-03T11:00:00Z' })],
    ['stale', suggestion({ expected_updated_at: '2026-11-03T09:00:00Z' })],
  ])('does not count %s proposals as awaiting confirmation', async (_label, row) => {
    fixture.board = board([card({ id: 'task-1' })])
    fixture.suggestions.mockResolvedValue({ items: [row] })
    render(<TaskList />)
    await waitFor(() => expect(fixture.suggestions).toHaveBeenCalled())
    await settleTaskReads()
    expect(screen.queryByRole('button', { name: /Awaiting confirmation/ })).toBeNull()
  })
})
