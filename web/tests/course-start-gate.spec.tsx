import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import type { CourseMaterialsReadiness } from '@/features/learner-studio/CourseMaterials'
import type { CourseState, StudyCourse } from '@/lib/courses-api'
import CourseDetailPage from '@/app/(utility)/courses/[courseId]/page'

const fixture = vi.hoisted(() => ({
  listCourses: vi.fn(),
  getCourseState: vi.fn(),
  listAllSessions: vi.fn(),
  readiness: { courseId: 'course-1', ready: false, busy: false, reason: 'no-materials', knowledgePointCount: 0 } as CourseMaterialsReadiness,
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'en', resolvedLanguage: 'en' } }),
}))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useParams: () => ({ courseId: 'course-1' }),
}))
vi.mock('next/link', () => ({
  default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a>,
}))
vi.mock('@/features/learner-studio/CourseMaterials', () => ({
  CourseMaterials: ({ onReadinessChange, visible }: { visible: boolean; onReadinessChange: (readiness: CourseMaterialsReadiness) => void }) => (
    <button type="button" data-testid="materials" hidden={!visible} onClick={() => onReadinessChange(fixture.readiness)}>materials</button>
  ),
}))
vi.mock('@/features/learner-studio/CourseTasks', () => ({ CourseTasks: () => <div data-testid="tasks" /> }))
vi.mock('@/features/learner-studio/CourseStudyPlan', () => ({ CourseStudyPlan: () => null }))
vi.mock('@/features/learner-studio/CourseReviewPack', () => ({ CourseReviewPack: () => null }))
vi.mock('@/features/learner-studio/CourseChatRail', () => ({ CourseChatRail: () => null }))
vi.mock('@/components/courses/CourseDialog', () => ({ default: () => null }))
vi.mock('@/components/courses/CourseNextStep', () => ({ default: () => null }))
vi.mock('@/components/courses/CourseProgress', () => ({ default: () => null }))
vi.mock('@/components/courses/CourseResources', () => ({ default: () => null }))
vi.mock('@/components/courses/CourseSyllabus', () => ({ default: () => null }))
vi.mock('@/components/courses/OrganizedSessionList', () => ({ default: () => null }))
vi.mock('@/components/courses/CourseConventions', () => ({ default: () => null }))
vi.mock('@/components/ui/ConfirmDialog', () => ({ ConfirmDialog: () => null }))
vi.mock('@/lib/courses-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/courses-api')>()),
  listCourses: (...args: unknown[]) => fixture.listCourses(...args),
  getCourseState: (...args: unknown[]) => fixture.getCourseState(...args),
}))
vi.mock('@/lib/session-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/session-api')>()),
  listAllSessions: (...args: unknown[]) => fixture.listAllSessions(...args),
}))

const makeCourse = (): StudyCourse => ({
  id: 'course-1', name: 'Linear Algebra', description: 'Vectors and matrices', color: '#C65D2E',
  created_at: 1, updated_at: 1, instructions: '', agent_notes: '', default_capability: '',
  default_persona: '', resources: [], syllabus: [], status: 'active', archived_at: 0,
})

const makeState = (): CourseState => ({
  course: makeCourse(), resources: [], sessions: { active: 0, archived: 0, recent: [] },
  mastery: { paths: [] }, question_bank: { total: 0, wrong: 0, weak_categories: [] },
  reading: { workspaces: [] }, syllabus: { total: 0, covered: 0, next: null, units: [] },
} as unknown as CourseState)

beforeEach(() => {
  window.history.replaceState({}, '', '/courses/course-1')
  window.history.replaceState(null, '', '/courses/course-1')
  fixture.listCourses.mockReset()
  fixture.getCourseState.mockReset()
  fixture.listAllSessions.mockReset()
  fixture.listCourses.mockResolvedValue([makeCourse()])
  fixture.getCourseState.mockResolvedValue(makeState())
  fixture.listAllSessions.mockResolvedValue([])
  fixture.readiness = { courseId: 'course-1', ready: false, busy: false, reason: 'no-materials', knowledgePointCount: 0 }
})

it('closes course study until the material panel reports a readable point', async () => {
  render(<CourseDetailPage />)
  expect(await screen.findByText('Linear Algebra')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Import courseware' })).toBeVisible()
  fireEvent.click(screen.getByTestId('materials'))
  expect(await screen.findByText('Add the file this course is taught from before starting course study.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Syllabus' }))
  expect(screen.queryByRole('link', { name: 'Study from the syllabus' })).toBeNull()
})

it('opens course study and removes the notice when a point is ready', async () => {
  fixture.readiness = { courseId: 'course-1', ready: true, busy: false, reason: null, knowledgePointCount: 1 }
  render(<CourseDetailPage />)
  expect(await screen.findByText('Linear Algebra')).toBeVisible()
  fireEvent.click(screen.getByTestId('materials'))
  expect(await screen.findByRole('button', { name: 'Practise one question' })).toBeVisible()
  expect(screen.queryByRole('link', { name: 'Study from the syllabus' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Syllabus' }))
  expect(screen.getByRole('link', { name: 'Study from the syllabus' })).toHaveAttribute('href', expect.stringContaining('capability=course_study'))
  expect(screen.queryByText('Add the file this course is taught from before starting course study.')).toBeNull()
})

it("does not let another course's readiness open this course", async () => {
  fixture.readiness = { courseId: 'course-2', ready: true, busy: false, reason: null, knowledgePointCount: 4 }
  render(<CourseDetailPage />)
  expect(await screen.findByText('Linear Algebra')).toBeVisible()
  fireEvent.click(screen.getByTestId('materials'))
  fireEvent.click(screen.getByRole('button', { name: 'Syllabus' }))
  expect(screen.queryByRole('link', { name: 'Study from the syllabus' })).toBeNull()
  expect(screen.getByText('Checking this course’s material…')).toBeVisible()
})

it('opens on Materials and keeps its gate active when switching to Tasks', async () => {
  render(<CourseDetailPage />)
  expect(await screen.findByText('Linear Algebra')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Materials' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByTestId('materials')).toBeVisible()
  expect(screen.queryByTestId('tasks')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Tasks' }))
  expect(screen.getByTestId('tasks')).toBeVisible()
  expect(screen.getByTestId('materials')).not.toBeVisible()
  expect(screen.queryByRole('link', { name: 'Study from the syllabus' })).toBeNull()
})

it('opens a material-free goal on its roadmap and allows a scope-preserving ordinary question', async () => {
  const goal = {
    ...makeCourse(),
    kind: 'goal' as const,
    goal: { description: 'Work through a regression example.', deadline: null, weekly_minutes: 90 },
  }
  fixture.listCourses.mockResolvedValue([goal])
  fixture.getCourseState.mockResolvedValue({ ...makeState(), course: goal })
  render(<CourseDetailPage />)
  expect(await screen.findByRole('heading', { name: 'Roadmap proposal' })).toBeVisible()
  expect(screen.getByRole('button', { name: 'Roadmap' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.queryByRole('link', { name: 'Study from the syllabus' })).toBeNull()
  expect(screen.getByRole('link', { name: 'Ask about this goal' })).toHaveAttribute(
    'href', '/chat?scope=course%3Acourse-1&course=course-1&return=%2Fcourses%2Fcourse-1%23roadmap&from=studio&dt_workspace='
  )
  fireEvent.click(screen.getByRole('button', { name: 'Materials' }))
  fireEvent.click(screen.getByTestId('materials'))
  expect(await screen.findByText('General knowledge · no attached source')).toBeVisible()
})
