import { act, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { StudyDeskIndex } from '@/features/study-desk/StudyDeskIndex'
import type { LibrarySummary } from '@/features/study-desk/api'

const fixture = vi.hoisted(() => ({ request: vi.fn(), locale: 'en', list: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (text: string) => text, i18n: { language: fixture.locale, resolvedLanguage: fixture.locale } }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), useSearchParams: () => new URLSearchParams() }))
vi.mock('next/link', () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }))
vi.mock('@/features/study-desk/api', async original => ({
  ...await original<typeof import('@/features/study-desk/api')>(),
  studyRequest: fixture.request,
  listStudyLibraries: fixture.list,
}))

const library = (changes: Partial<LibrarySummary> = {}): LibrarySummary => ({
  id: 'course:statistics', title: 'Statistics materials', owner: { kind: 'course', id: 'statistics' }, status: 'ready',
  ...changes,
})

async function renderIndex(libraries: LibrarySummary[]) {
  fixture.list.mockResolvedValue({ libraries })
  await act(async () => { render(<StudyDeskIndex />) })
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)) })
}

beforeEach(() => {
  vi.clearAllMocks()
  fixture.locale = 'en'
  history.replaceState(null, '', '/study-desk?dt_workspace=study')
})

describe('study desk index', () => {
  it('shows material counts for stocked libraries and an empty hint for empty ones', async () => {
    await renderIndex([
      library({ counts: { sources: 4 } }),
      library({ id: 'topic:abc', title: 'Spare topic', owner: { kind: 'topic', id: 'abc' }, counts: { sources: 0 } }),
    ])
    expect(screen.getByText('4 materials')).toBeVisible()
    expect(screen.getByText('No materials yet')).toBeVisible()
  })

  it('shows no fake count when the library has no count data', async () => {
    await renderIndex([library({ counts: undefined })])
    expect(screen.queryByText(/^\d+ materials$/)).toBeNull()
    expect(screen.queryByText('No materials yet')).toBeNull()
    expect(screen.getByText('Statistics materials')).toBeVisible()
  })

  it('keeps row links pointing at the original library', async () => {
    await renderIndex([library({ counts: { sources: 2 } })])
    expect(screen.getByRole('link', { name: /Statistics materials/ }))
      .toHaveAttribute('href', expect.stringContaining('/courses/statistics'))
  })

  it('keeps only the course-management link and drops the redundant global links', async () => {
    await renderIndex([library()])
    expect(screen.getByRole('link', { name: 'Manage courses' })).toHaveAttribute('href', expect.stringContaining('/courses'))
    expect(screen.queryByRole('link', { name: 'All history' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'New general chat' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Learning paths' })).toBeNull()
  })

  it('guides the empty state toward a next step', async () => {
    await renderIndex([])
    expect(screen.getByText('You have no libraries yet.')).toBeVisible()
    expect(screen.getByText(/Create a topic library, or start from a course/)).toBeVisible()
    expect(screen.getByRole('button', { name: /New library/ })).toBeVisible()
  })

  it('labels counts in Chinese', async () => {
    fixture.locale = 'zh'
    await renderIndex([library({ counts: { sources: 4 } }), library({ id: 'topic:x', title: 'T', owner: { kind: 'topic', id: 'x' }, counts: { sources: 0 } })])
    expect(screen.getByText('4 份资料')).toBeVisible()
    expect(screen.getByText('暂无资料')).toBeVisible()
  })
})
