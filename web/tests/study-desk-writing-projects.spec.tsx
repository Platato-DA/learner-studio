import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { LibraryOutputs } from '@/features/study-desk/LibraryOutputs'
import type { LibrarySource, LibraryView } from '@/features/study-desk/api'

const fixture = vi.hoisted(() => {
  const copy: Record<string, string> = {
    'writingEntry.tab': 'Papers/reports',
    'writingEntry.title': 'Writing projects',
    'writingEntry.promptLabel': 'Assignment prompt',
    'writingEntry.promptPlaceholder': 'Describe the assignment, requirements and grading focus.',
    'writingEntry.presetLabel': 'Discipline preset',
    'writingEntry.preset.general_academic': 'General academic report',
    'writingEntry.preset.law_case_analysis': 'Legal case analysis',
    'writingEntry.preset.social_business_report': 'Social and business report',
    'writingEntry.preset.custom': 'Custom format',
    'writingEntry.targetPages': 'Target pages',
    'writingEntry.selectedSources': 'Selected sources for writing: {{count}}',
    'writingEntry.validationError': 'Enter the assignment prompt and choose 1 to 200 target pages.',
    'writingEntry.createError': 'Could not create the writing project. Try again.',
    'writingEntry.create': 'Create and open',
    'writingEntry.creating': 'Creating…',
    'writingEntry.listError': 'Could not load writing projects.',
    'writingEntry.retry': 'Try again',
    'writingEntry.loading': 'Loading writing projects…',
    'writingEntry.empty': 'No writing projects in this library yet.',
    'writingEntry.openProject': 'Open writing project {{task}}',
    'writingEntry.phase.phase_01_digest': '0–1 Digest',
    'writingEntry.phase.phase_2_blueprint': '2 Blueprint',
    'writingEntry.phase.phase_34_verify_draft': '3–4 Verify and draft',
    'writingEntry.phase.phase_5_polish': '5 Polish',
    'writingEntry.phase.phase_6_layout': '6 Layout',
    'writingEntry.phase.phase_65_revision': '6.5 Targeted revision',
    'writingEntry.phase.signed_off': 'Signed off',
    'writingEntry.phase.unknown': 'Unknown phase',
    'writingEntry.preset.unknown': 'Unknown preset',
    'writingEntry.gates': 'Gates',
    'writingEntry.gate1': 'Gate 1',
    'writingEntry.gate2': 'Gate 2',
    'writingEntry.gate3': 'Gate 3',
    'writingEntry.gate.locked': 'Locked',
    'writingEntry.gate.unlocked': 'Unlocked',
    'writingEntry.gate.unknown': 'Unknown',
    'writingEntry.updated': 'Updated',
    'writingEntry.timeUnknown': 'Time unknown',
    'writingEntry.taskId': 'Task',
  }
  const t = (key: string, values?: Record<string, unknown>) => Object.entries(values ?? {}).reduce(
    (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
    copy[key] ?? key,
  )
  return {
    copy,
    t,
    locale: 'en',
    push: vi.fn(),
    listProjects: vi.fn(),
    createProject: vi.fn(),
    refreshTaskBoard: vi.fn(),
    request: vi.fn(),
  }
})

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: fixture.t,
    i18n: { language: fixture.locale, resolvedLanguage: fixture.locale },
  }),
}))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: fixture.push, replace: vi.fn() }) }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ language: 'en' }) }))
vi.mock('@/features/writing-workbench/api', () => ({
  listLibraryWritingProjects: fixture.listProjects,
  createWritingProjectFromLibrary: fixture.createProject,
}))
vi.mock('@/lib/task-board-store', () => ({ refreshTaskBoard: fixture.refreshTaskBoard }))
vi.mock('@/features/study-desk/api', async original => ({
  ...await original<typeof import('@/features/study-desk/api')>(),
  studyRequest: fixture.request,
}))
vi.mock('@/components/common/MarkdownRenderer', () => ({ default: ({ content }: { content: string }) => <div>{content}</div> }))
vi.mock('@/components/common/Modal', () => ({ default: ({ children, title }: { children: ReactNode; title: string }) => <div aria-label={title}>{children}</div> }))
vi.mock('@/features/chat/messages/CourseCitationCards', () => ({ CourseCitationSources: () => null }))
vi.mock('@/features/learner-studio/CourseCitationDialog', () => ({ CourseCitationDialog: () => null }))

const owner = { kind: 'course' as const, id: 'statistics' }

const view = (changes: Partial<LibraryView> = {}): LibraryView => ({
  library: { id: 'course:statistics', title: 'Statistics materials', owner, status: 'ready' },
  sources: [],
  links: [],
  related: [],
  ...changes,
})

function source(changes: Partial<LibrarySource>): LibrarySource {
  return {
    key: 'm1',
    kind: 'material',
    ref_id: 'm1',
    label: 'Chapter.pdf',
    qa_ready: true,
    qa_scope: 'default',
    ref: {},
    ...changes,
  }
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
  fixture.request.mockImplementation(async (path: string) => {
    if (path.endsWith('/notes')) return { notebook_id: 'nb-primary', records: [] }
    throw new Error(`unexpected request ${path}`)
  })
  fixture.listProjects.mockResolvedValue({ total: 0, items: [] })
  fixture.refreshTaskBoard.mockResolvedValue(undefined)
})

describe('study desk writing project entry', () => {
  it('lists only available project fields and links rows to the workspace-scoped write route', async () => {
    fixture.listProjects.mockResolvedValue({
      total: 1,
      items: [{
        task_id: 'task-9',
        workspace_id: 'study',
        phase: 'phase_2_blueprint',
        discipline_preset: 'social_business_report',
        target_pages: 12,
        title: 'Statistics methods report',
        gate1_state: 'unlocked',
        gate2_state: 'locked',
        gate3_state: 'unlocked',
        updated_at: '2026-12-01T10:30:00+00:00',
      }],
    })
    renderOutputs(view())

    await userEvent.click(screen.getByRole('button', { name: 'Papers/reports' }))

    const link = await screen.findByRole('link', { name: 'Open writing project task-9' })
    expect(link).toHaveAttribute('href', '/tasks/task-9/write?dt_workspace=study')
    expect(within(link).getByText('Statistics methods report')).toBeVisible()
    expect(within(link).getByText('2 Blueprint')).toBeVisible()
    expect(within(link).getByText('Social and business report')).toBeVisible()
    expect(within(link).getByText(/Gate 1/)).toBeVisible()
    expect(within(link).getByText(/Gate 2/)).toBeVisible()
    expect(within(link).getByText(/Gate 3/)).toBeVisible()
    expect(within(link).getAllByText(/Unlocked/)).toHaveLength(2)
    expect(within(link).getByText(/Locked/)).toBeVisible()
    expect(within(link).getByText('12')).toBeVisible()
    expect(within(link).getByText('task-9')).toBeVisible()
    expect(fixture.listProjects).toHaveBeenCalledWith('course:statistics')
  })

  it('creates a project with explicit source refs, refreshes the task board, then opens its write route', async () => {
    fixture.createProject.mockResolvedValue({
      created: true,
      project: { task_id: 'task-10', workspace_id: 'study' },
    })
    const selected = [
      source({
        key: 'course_material:m1', kind: 'course_material', ref_id: 'm1', label: 'Chapter.pdf',
        ref: { course_id: 'statistics', material_id: 'm1', version: 'v1' },
      }),
      source({
        key: 'web_link:l1', kind: 'web_link', ref_id: 'l1', label: 'Methods article',
        ref: { url: 'https://example.test/article', version: 'web-v1' },
      }),
      source({
        key: 'nb1', kind: 'notebook', ref_id: 'nb1', label: 'Notebook excluded by the backend schema',
        ref: { notebook_id: 'nb1' },
      }),
    ]
    renderOutputs(view({ sources: selected }), selected)

    await userEvent.click(screen.getByRole('button', { name: 'Papers/reports' }))
    await userEvent.type(screen.getByLabelText('Assignment prompt'), 'Write the methods report.')
    await userEvent.selectOptions(screen.getByLabelText('Discipline preset'), 'law_case_analysis')
    const pages = screen.getByLabelText('Target pages')
    await userEvent.clear(pages)
    await userEvent.type(pages, '12')
    await userEvent.click(screen.getByRole('button', { name: 'Create and open' }))

    await waitFor(() => expect(fixture.createProject).toHaveBeenCalledWith({
      library_id: 'course:statistics',
      assignment_prompt: 'Write the methods report.',
      discipline_preset: 'law_case_analysis',
      target_pages: 12,
      selected_sources: [
        {
          kind: 'course_material',
          library_id: 'course:statistics',
          source_key: 'course_material:m1',
          label: 'Chapter.pdf',
          course_id: 'statistics',
          version: 'v1',
        },
        {
          kind: 'web_link',
          library_id: 'course:statistics',
          source_key: 'web_link:l1',
          label: 'Methods article',
          version: 'web-v1',
        },
      ],
    }))
    expect(fixture.refreshTaskBoard).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(fixture.push).toHaveBeenCalledWith('/tasks/task-10/write?dt_workspace=study'))
    expect(fixture.refreshTaskBoard.mock.invocationCallOrder[0]).toBeLessThan(fixture.push.mock.invocationCallOrder[0])
  })

  it('keeps invalid input local and shows actionable validation instead of calling the API', async () => {
    renderOutputs(view())

    await userEvent.click(screen.getByRole('button', { name: 'Papers/reports' }))
    const pages = screen.getByLabelText('Target pages')
    await userEvent.clear(pages)
    await userEvent.type(pages, '0')
    await userEvent.click(screen.getByRole('button', { name: 'Create and open' }))

    expect(await screen.findByText('Enter the assignment prompt and choose 1 to 200 target pages.')).toBeVisible()
    expect(fixture.createProject).not.toHaveBeenCalled()
    expect(fixture.push).not.toHaveBeenCalled()
  })

  it('preserves the draft create form while switching output sections', async () => {
    renderOutputs(view())

    await userEvent.click(screen.getByRole('button', { name: 'Papers/reports' }))
    const prompt = screen.getByLabelText('Assignment prompt')
    await userEvent.type(prompt, 'Keep this draft input.')
    await userEvent.click(screen.getByRole('button', { name: 'Notes' }))
    await userEvent.click(screen.getByRole('button', { name: 'Papers/reports' }))

    expect(screen.getByLabelText('Assignment prompt')).toHaveValue('Keep this draft input.')
  })

  it('shows a localized list failure and retries without exposing machine errors', async () => {
    fixture.listProjects.mockRejectedValueOnce(new Error('boom database detail'))
    renderOutputs(view())

    await userEvent.click(screen.getByRole('button', { name: 'Papers/reports' }))

    expect(await screen.findByText('Could not load writing projects.')).toBeVisible()
    expect(screen.queryByText(/boom database detail/)).toBeNull()
    fixture.listProjects.mockResolvedValue({ total: 0, items: [] })
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('No writing projects in this library yet.')).toBeVisible()
    expect(fixture.listProjects).toHaveBeenCalledTimes(2)
  })
})
