import fc from 'fast-check'
import React from 'react'
import { act, fireEvent, render, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { ReadingLibraryPage } from '@/components/reading/library/ReadingLibrary'
import { MaterialLibraryPage } from '@/components/reading/library/MaterialLibrary'
import { ReadingFolderPage } from '@/components/reading/library/ReadingFolder'
import PersonasSection from '@/components/space/PersonasSection'
import SkillsSection from '@/components/space/SkillsSection'
import { STUDIO_ROUTE_CHANGED } from '@/hooks/useCloseOnNavigation'

const fixture = vi.hoisted(() => ({
  t: (key: string) => key,
  router: { push: vi.fn(), replace: vi.fn() },
  item: { name: 'algebra', description: 'Personal notes', source: 'user', tags: [] },
  createCollection: vi.fn(),
  persona: vi.fn(),
  skill: vi.fn(),
}))
vi.mock('next/navigation', () => ({
  useRouter: () => fixture.router,
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: fixture.t, i18n: { language: 'en' } }),
}))
vi.mock('@/hooks/useChatWorkspaces', () => ({ useChatWorkspaces: () => ({ workspaces: [] }) }))
vi.mock('@/components/courses/CourseScope', () => ({
  useCourseScope: () => null,
  CourseScopeChip: () => null,
}))
vi.mock('@/lib/learning-library', () => ({
  learningLibrary: async (kind: string) => ({
    items:
      kind === 'materials'
        ? [
            {
              material_id: 'book',
              content_workspace_id: '',
              title: 'Old textbook',
              filename: 'text.txt',
              source_kind: 'text',
              render_mode: 'text',
              status: 'ready',
              collections: [],
              updated_at: 1,
            },
          ]
        : [],
    unavailable_workspaces: [],
  }),
  libraryItemKey: (_row: unknown, id: string) => id,
}))
vi.mock('@/lib/reading-workspace-api', async load => ({
  ...(await load<typeof import('@/lib/reading-workspace-api')>()),
  createReadingWorkspace: fixture.createCollection,
  getReadingWorkspace: async () => ({
    workspace: { workspace_id: 'notes', title: 'Notes', tabs: [] },
    sessions: [],
  }),
}))
vi.mock('@/components/reading/library/InvidiousAccountFeedback', () => ({ default: () => null }))
vi.mock('@/lib/personas-api', () => ({
  listPersonas: async () => [fixture.item],
  getPersona: fixture.persona,
}))
vi.mock('@/lib/skills-api', () => ({
  listSkills: async () => [fixture.item],
  listSkillTags: async () => [],
  getSkill: fixture.skill,
  fetchHubCatalog: async () => ({ skills: [] }),
}))
vi.mock('next/dynamic', () => ({ default: () => () => null }))

const surfaces = [
  { path: '/learning/reading', mount: () => <ReadingLibraryPage />, opener: 'New collection' },
  {
    path: '/learning/reading/folders/notes',
    mount: () => <ReadingFolderPage folderId="notes" />,
    opener: 'Add material',
  },
  { path: '/space/personas', mount: () => <PersonasSection />, opener: 'New persona' },
  { path: '/space/skills', mount: () => <SkillsSection />, opener: 'New skill' },
  { path: '/space/skills', mount: () => <SkillsSection />, opener: 'Import from EduHub' },
] as const

it.each(surfaces)(
  'P11 closes $path · $opener on a committed navigation',
  async ({ path, mount, opener }) => {
    await fc.assert(
      fc.asyncProperty(
        fc.array(fc.constantFrom('query', 'hash', 'back'), { minLength: 1, maxLength: 5 }),
        async actions => {
          window.history.replaceState({}, '', path)
          const page = render(mount())
          try {
            const ui = within(document.body)
            for (const [index, action] of actions.entries()) {
              const [button] = await ui.findAllByRole('button', { name: opener })
              fireEvent.click(button)
              expect(await ui.findByRole('dialog')).toBeVisible()
              await act(async () => {
                window.history.replaceState(
                  {},
                  '',
                  path + (action === 'hash' ? '#entry-' : '?view=') + index
                )
                window.dispatchEvent(
                  new Event(
                    action === 'hash'
                      ? 'hashchange'
                      : action === 'back'
                        ? 'popstate'
                        : STUDIO_ROUTE_CHANGED
                  )
                )
              })
              page.rerender(mount())
              expect(ui.queryByRole('dialog')).toBeNull()
            }
          } finally {
            page.unmount()
          }
        }
      ),
      { numRuns: 8 }
    )
  }
)

it.each([
  {
    path: '/learning/reading',
    command: 'create=1',
    name: 'New collection',
    mount: () => <ReadingLibraryPage />,
  },
  {
    path: '/learning/reading/materials',
    command: 'assign=book',
    name: 'Add to a collection',
    mount: () => <MaterialLibraryPage />,
  },
])(
  'keeps the requested $name open while consuming its command, then dismisses it on the next navigation',
  async ({ path, command, name, mount }) => {
    const original = path + '?' + command + '&section=archive#recent'
    const consumed = path + '?section=archive#recent'
    window.history.replaceState({}, '', original)
    const page = render(mount())
    const ui = within(document.body)
    expect(await ui.findByRole('dialog', { name })).toBeVisible()
    expect(fixture.router.replace).toHaveBeenCalledWith(consumed, { scroll: false })
    act(() => {
      window.history.replaceState({}, '', consumed)
      window.dispatchEvent(new Event(STUDIO_ROUTE_CHANGED))
    })
    expect(ui.getByRole('dialog', { name })).toBeVisible()
    act(() => {
      window.location.hash = 'different'
      window.dispatchEvent(new Event('hashchange'))
    })
    expect(ui.queryByRole('dialog')).toBeNull()
    page.unmount()
  }
)

it.each([
  { mount: () => <SkillsSection />, detail: fixture.skill, viewer: 'View skill: algebra' },
  { mount: () => <PersonasSection />, detail: fixture.persona, viewer: 'View persona: algebra' },
])(
  'does not reopen $viewer or its editor when an earlier read finishes',
  async ({ mount, detail, viewer }) => {
    for (const action of [viewer, 'Edit']) {
      let finish!: (value: typeof fixture.item & { content: string }) => void
      const response = new Promise<typeof fixture.item & { content: string }>(resolve => {
        finish = resolve
      })
      detail.mockReturnValueOnce(response)
      const page = render(mount())
      const ui = within(document.body)
      const opener = await ui.findByRole('button', { name: action })
      fireEvent.click(opener)
      expect(await ui.findByRole('dialog')).toBeVisible()
      act(() => window.dispatchEvent(new PopStateEvent('popstate')))
      expect(ui.queryByRole('dialog')).toBeNull()
      await act(async () => {
        finish({ ...fixture.item, content: 'Earlier answer' })
        await response
      })
      expect(ui.queryByRole('dialog')).toBeNull()
      page.unmount()
    }
  }
)

it('does not send a learner back to a collection when a submitted creation finishes after navigation', async () => {
  window.history.replaceState({}, '', '/learning/reading')
  let finish!: (row: { workspace_id: string; title: string }) => void
  const saved = new Promise<{ workspace_id: string; title: string }>(resolve => {
    finish = resolve
  })
  fixture.createCollection.mockReturnValueOnce(saved)
  const page = render(<ReadingLibraryPage />)
  const ui = within(document.body)
  fireEvent.click((await ui.findAllByRole('button', { name: 'New collection' }))[0])
  const form = await ui.findByRole('dialog')
  fireEvent.submit(form)
  expect(fixture.createCollection).toHaveBeenCalledOnce()
  act(() => {
    window.history.pushState({}, '', '/learning/reading?course=next')
    window.dispatchEvent(new Event(STUDIO_ROUTE_CHANGED))
  })
  expect(ui.queryByRole('dialog')).toBeNull()
  await act(async () => {
    finish({ workspace_id: 'earlier', title: 'Earlier collection' })
    await saved
  })
  expect(fixture.router.push).not.toHaveBeenCalled()
  page.unmount()
})
