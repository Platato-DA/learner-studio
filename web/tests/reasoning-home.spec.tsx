import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import { StudioHero, useIdeaCapture } from '@/features/learner-studio/canvas/StudioHero'
import { AskPortContext } from '@/features/learner-studio/canvas/LearnerCommandBar'
import { WorkbenchEntry } from '@/features/learner-studio/reasoning/WorkbenchEntry'
import { cases, entryCopy, type CaseId } from '@/features/learner-studio/launch/entry-copy'

const f = vi.hoisted(() => ({ save: vi.fn(), create: vi.fn(), push: vi.fn(), load: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ i18n: { language: 'en' }, t: (s: string) => s }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: f.push }) }))
vi.mock('@/lib/workspace-drafts', () => ({ saveWorkspaceDraft: f.save }))
vi.mock('@/lib/task-board-api', () => ({ createTaskCard: f.create }))
vi.mock('@/features/learner-studio/reasoning/LocalWorkbench', () => {
  f.load()
  return { default: ({ target }: { target: { id: string; rev: number } }) => <p>{target.id}@{target.rev}</p> }
})

function Home() {
  const capture = useIdeaCapture('study')
  const [id, launch] = useState<CaseId | null>(null)
  return <>
    <StudioHero capture={capture} onLaunch={launch} />
    {id && <WorkbenchEntry target={{ kind: 'pack', id, rev: 1 }} onClose={() => launch(null)} />}
  </>
}

beforeEach(() => {
  window.history.replaceState({}, '', '/studio?dt_workspace=study')
  f.create.mockResolvedValue({ created_card_id: 'new' })
})

it('prepares exactly one isolated question draft and never writes an idea on Enter', async () => {
  const user = userEvent.setup()
  render(<Home />)
  expect(screen.getByRole('button', { name: 'Ask' })).toHaveAttribute('aria-pressed', 'true')
  const input = screen.getByRole('textbox')
  await user.type(input, 'My private question')
  for (const options of [{ keyCode: 229 }, { isComposing: true }, { repeat: true }]) {
    expect(fireEvent.keyDown(input, { key: 'Enter', ...options })).toBe(false)
  }
  expect(f.save).not.toHaveBeenCalled()
  await user.keyboard('{Enter}')
  await waitFor(() => expect(f.push).toHaveBeenCalledTimes(1))
  expect(f.save).toHaveBeenCalledExactlyOnceWith({ text: 'My private question', attachments: [] }, 'study',
    expect.stringMatching(/^\/question-draft\/[\da-f-]{36}$/), expect.anything())
  const url = new URL(f.push.mock.calls[0][0], location.origin)
  expect(url.pathname).toBe('/chat')
  expect(url.searchParams.get('draft')).toBeTruthy()
  expect(url.href).not.toContain('private')
  expect(f.create).not.toHaveBeenCalled()
})

it('keeps the active course conversation and both drafts until the side editor is empty', async () => {
  history.replaceState({}, '', '/studio?dt_workspace=study&scope=course%3AC&conversation=S')
  let draft = 'Keep my original'
  const editor = {
    focus: vi.fn(),
    stage: vi.fn((text: string) => {
      if (draft) return false
      draft = text
      return true
    }),
  }
  const view = render(<AskPortContext.Provider value={null}><Home /></AskPortContext.Provider>)
  const input = screen.getByRole('textbox')
  fireEvent.change(input, { target: { value: 'Second question' } })
  fireEvent.submit(input.closest('form')!)
  expect(input).toHaveValue('Second question')
  view.rerender(<AskPortContext.Provider value={editor}><Home /></AskPortContext.Provider>)
  fireEvent.submit(input.closest('form')!)
  expect(draft).toBe('Keep my original')
  expect(input).toHaveValue('Second question')
  expect(editor.focus).toHaveBeenCalledOnce()
  draft = ''
  fireEvent.submit(input.closest('form')!)
  expect(draft).toBe('Second question')
  expect(input).toHaveValue('')
  expect(editor.focus).toHaveBeenCalledTimes(2)
  const user = userEvent.setup()
  input.focus()
  expect(input).toHaveFocus()
  await user.tab()
  expect(screen.getByRole('button', { name: 'Prepare question' })).toHaveFocus()
  await user.keyboard('{Enter}')
  for (const id of cases) {
    await user.tab()
    expect(screen.getByRole('button', { name: entryCopy.en[id] })).toHaveFocus()
  }
  expect(editor.focus).toHaveBeenCalledTimes(2)
  expect(editor.stage).toHaveBeenCalledTimes(2)
  expect(location.search).toContain('scope=course%3AC&conversation=S')
  expect(f.save).not.toHaveBeenCalled()
  expect(f.push).not.toHaveBeenCalled()
})

it('keeps independent drafts, protects IME and preserves the long-note title and original text', async () => {
  render(<Home />)
  const input = screen.getByRole('textbox')
  fireEvent.change(input, { target: { value: 'Why?' } })
  f.save.mockRejectedValueOnce(new Error('storage unavailable'))
  fireEvent.click(screen.getByText('Prepare question'))
  expect(await screen.findByRole('alert')).toHaveTextContent('Your question is still here')
  fireEvent.click(screen.getByText('Note'))
  expect(input).toHaveValue('')
  expect(input).toHaveAttribute('maxlength', '2000')
  const note = 'n'.repeat(2000)
  fireEvent.change(input, { target: { value: note } })
  expect(fireEvent.keyDown(input, { key: 'Enter', keyCode: 229 })).toBe(false)
  fireEvent.click(screen.getByText('Ask'))
  expect(input).toHaveValue('Why?')
  fireEvent.click(screen.getByText('Note'))
  expect(input).toHaveValue(note)
  fireEvent.submit(input.closest('form')!)
  fireEvent.submit(input.closest('form')!)
  await waitFor(() => expect(input).toHaveValue(''))
  expect(f.create).toHaveBeenCalledExactlyOnceWith('n'.repeat(60), { kind: 'idea', note, workspace_id: 'study' })
  fireEvent.click(screen.getByText('Ask'))
  expect(input).toHaveValue('Why?')
})

it.each(cases)('loads %s only after one deliberate click, outside the saved node set', async id => {
  const { container } = render(<Home />)
  expect(f.load).not.toHaveBeenCalled()
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(container.querySelector('[data-node]')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: entryCopy.en[id] }))
  expect(await screen.findByText(id + '@1')).toBeVisible()
  expect(f.create).not.toHaveBeenCalled()
  expect(f.save).not.toHaveBeenCalled()
})
