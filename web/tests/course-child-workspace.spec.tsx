import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import CourseProgress from '@/components/courses/CourseProgress'
import CourseNextStep from '@/components/courses/CourseNextStep'
import { CourseHandoffCards } from '@/components/chat/home/CourseHandoffCard'
import CourseResources from '@/components/courses/CourseResources'
import { CourseScopeChip, type CourseScope } from '@/components/courses/CourseScope'
import type { CourseState } from '@/lib/courses-api'
import { takePendingReadingHandoff } from '@/lib/reading-handoff'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

const fixture = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), prompt: vi.fn(), candidates: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string, values?: Record<string, unknown>) => values ? key.replace(/\{\{(\w+)\}\}/g, (_, field) => String(values[field])) : key }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: fixture.push, replace: fixture.replace }), usePathname: () => location.pathname, useSearchParams: () => new URLSearchParams(location.search) }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/lib/pending-prompt', () => ({ setPendingPrompt: fixture.prompt }))
vi.mock('@/lib/courses-api', () => ({ listCourseResourceCandidates: fixture.candidates, listCourses: vi.fn(async () => []), attachCourseResource: vi.fn() }))
vi.mock('@/shared/ui/Tooltip', () => ({ default: ({ children }: { children: ReactNode }) => <>{children}</> }))

beforeEach(() => {
  vi.clearAllMocks()
  fixture.candidates.mockResolvedValue({})
  history.replaceState(null, '', '/courses/course-1?dt_workspace=research')
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'learner' })
})

function state(overrides: Record<string, unknown> = {}): CourseState {
  return { resources: [{ id: 'material', kind: 'knowledge_base', ref_id: 'kb', label: 'Lecture notes', available: true }], mastery: { paths: [] }, question_bank: { total: 0, wrong: 0, weak_categories: [] }, reading: { workspaces: [] }, ...overrides } as unknown as CourseState
}

it('keeps all three course overview destinations inside the active workspace', () => {
  render(<CourseProgress state={null} courseId="course-1" />)
  expect(screen.queryByRole('link', { name: /^Mastery Path/ })).toBeNull()
  expect(screen.getByRole('link', { name: /^Question Bank/ })).toHaveAttribute('href', '/learning/practice?course=course-1&dt_workspace=research')
  expect(screen.getByRole('link', { name: /^Immersive Reading/ })).toHaveAttribute('href', '/learning/reading?course=course-1&dt_workspace=research')
  expect(screen.getByRole('link', { name: /^Notebooks/ })).toHaveAttribute('href', '/notebooks?course=course-1&dt_workspace=research')
})

it('keeps direct attached learning resources in the same content workspace', () => {
  render(<CourseProgress state={state({ mastery: { paths: [{ path_id: 'path-1', name: 'Calculus', objectives_total: 3, objectives_mastered: 1, weak_points: [] }] }, reading: { workspaces: [{ workspace_id: 'reading-1', title: 'Textbook', materials: 1 }] } })} courseId="course-1" />)
  expect(screen.queryByRole('link', { name: /^Mastery Path/ })).toBeNull()
  expect(screen.getByRole('link', { name: /^Immersive Reading/ })).toHaveAttribute('href', '/learning/reading/reading-1?dt_workspace=research')
})

it.each([
  ['mistakes', { question_bank: { total: 4, wrong: 2, weak_categories: [{ name: 'Inference', wrong: 2 }] } }, 'Work through them', '/chat?course=course-1&capability=course_study&dt_workspace=research'],
  ['path', { mastery: { paths: [{ path_id: 'path-1', name: 'Calculus', objectives_total: 3, objectives_mastered: 1, weak_points: [] }] } }, 'Keep going', '/chat?course=course-1&capability=course_study&dt_workspace=research'],
  ['reading', { reading: { workspaces: [{ workspace_id: 'reading-1', title: 'Textbook', materials: 1 }] } }, 'Read on', '/learning/reading/reading-1?course=course-1&dt_workspace=research'],
  ['planning', {}, 'Plan this course', '/chat?course=course-1&capability=course_study&dt_workspace=research'],
])('opens the %s recommendation in its original workspace', (_label, overrides, action, href) => {
  render(<CourseNextStep state={state(overrides)} courseId="course-1" />)
  fireEvent.click(screen.getByRole('button', { name: action }))
  expect(fixture.push).toHaveBeenCalledWith(href)
  if (_label === 'reading') {
    expect(fixture.prompt).not.toHaveBeenCalled()
    history.replaceState(null, '', href)
    expect(takePendingReadingHandoff('reading-1')).toBe('Summarise where I left off, then continue from there.')
  } else {
    expect(fixture.prompt).toHaveBeenCalledOnce()
  }
})

it('hands the edited Course Study opening line to its exact reading destination', () => {
  render(<CourseHandoffCards handoffs={[{
    target: 'immersive_reading', prompt: 'Start at page one', reason: '',
    ref_id: 'reading-1', label: 'Textbook', course_id: 'course-1',
  }]} />)
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Start at the next example' } })
  fireEvent.click(screen.getByRole('button', { name: /Immersive Reading/ }))
  const href = '/learning/reading/reading-1?course=course-1&dt_workspace=research'
  expect(fixture.push).toHaveBeenCalledWith(href)
  expect(fixture.prompt).not.toHaveBeenCalled()
  history.replaceState(null, '', href)
  expect(takePendingReadingHandoff('reading-1')).toBe('Start at the next example')
})

it('keeps the creation shortcuts in the course workspace when the resource picker is empty', async () => {
  render(<CourseResources courseId="course-1" resources={[]} onAttach={vi.fn()} onDetach={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Add' }))
  expect(await screen.findByRole('link', { name: 'New knowledge base' })).toHaveAttribute('href', '/knowledge-bases?dt_workspace=research')
  expect(screen.queryByRole('link', { name: 'New mastery path' })).toBeNull()
  expect(screen.getByRole('link', { name: 'New reading collection' })).toHaveAttribute('href', '/learning/reading?course=course-1&dt_workspace=research')
  expect(screen.getByRole('link', { name: 'New notebook' })).toHaveAttribute('href', '/notebooks?course=course-1&dt_workspace=research')
})

it('clears only the course filter, preserving workspace and other learning filters', () => {
  history.replaceState(null, '', '/learning/practice?course=course-1&dt_workspace=research&source=manual')
  const scope: CourseScope = { id: 'course-1', course: null, refIds: () => [], attach: vi.fn() }
  render(<CourseScopeChip scope={scope} />)
  expect(screen.getByRole('link', { name: 'This course' })).toHaveAttribute('href', '/courses/course-1?dt_workspace=research')
  fireEvent.click(screen.getByRole('button', { name: 'Show every course' }))
  expect(fixture.replace).toHaveBeenCalledWith('/learning/practice?dt_workspace=research&source=manual')
})
