import { act, fireEvent, render } from '@testing-library/react'
import fc from 'fast-check'
import { afterEach, expect, it, vi } from 'vitest'
import { SourceConversationAction } from '@/features/learner-studio/SourceConversationAction'
import { courseScope, studioDraftSlot } from '@/lib/studio-conversation'
import { readWorkspaceDraft, saveWorkspaceDraft, type WorkspaceDraft } from '@/lib/workspace-drafts'

const account = vi.hoisted(() => ({ id: 'learner' }))
vi.mock('@/lib/auth', () => ({
  fetchAuthStatus: async () => ({ enabled: true, authenticated: true, user_id: account.id }),
}))
vi.mock('@/lib/session-api', () => ({ listSessions: async () => [] }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ i18n: { language: 'zh' } }) }))
afterEach(() => vi.unstubAllGlobals())

// jsdom has no IndexedDB. Run each transaction's requests in order, including
// writes queued by a read's success handler, before the next transaction.
// Returns the raw records so a test can assert what actually persisted.
function installDraftStore() {
  const records = new Map<string, WorkspaceDraft>()
  function transaction() {
    const pending: (() => void)[] = []
    const store = {
      get(key: string) {
        const request = { result: undefined as WorkspaceDraft | undefined, onsuccess() {} }
        pending.push(() => {
          request.result = structuredClone(records.get(key))
          request.onsuccess()
        })
        return request
      },
      put(draft: WorkspaceDraft, key: string) { pending.push(() => records.set(key, structuredClone(draft))) },
      delete(key: string) { pending.push(() => records.delete(key)) },
    }
    const tx = { objectStore: () => store, oncomplete() {} }
    queueMicrotask(() => {
      for (const request of pending) request()
      tx.oncomplete()
    })
    return tx
  }
  vi.stubGlobal('indexedDB', {
    open() {
      const request = { result: { transaction, close() {} }, onsuccess() {} }
      queueMicrotask(() => request.onsuccess())
      return request
    },
  })
  return records
}

it('keeps each page prompt once through concurrent clicks, edits and revisits, preserving attachments and draft ownership', async () => {
  const workspace = 'study'
  history.replaceState(null, '', '/courses/course?dt_workspace=study')
  const slot = studioDraftSlot(courseScope('course'))
  const card = 'doubt:question'
  const cardSlot = studioDraftSlot(courseScope('course'), card)
  const prose = fc.array(fc.constantFrom('课', 'é', '🌿', ' ', '\n', '\r', '\r\n', '\n\n'), { maxLength: 20 })
    .map(chars => chars.join(''))
  const files = fc.array(fc.record({
    filename: fc.string({ minLength: 1 }),
    mimeType: fc.constant('text/plain'),
    base64: fc.base64String(),
  }), { maxLength: 3 })
  await fc.assert(fc.asyncProperty(prose, prose, prose, files, async (existing, passage, followup, attachments) => {
    installDraftStore()
    account.id = 'learner'
    await saveWorkspaceDraft({ text: existing, attachments }, workspace, slot)
    const cardDraft = { text: '已有疑问' + existing, attachments }
    await saveWorkspaceDraft(cardDraft, workspace, cardSlot)
    const first = '请用「讲义」的第1页解释这段原文：\n\n第一行\r\n' + passage
    const second = '请用「讲义」的第2页解释这段原文：\n\n' + passage
    const pages = render(<>
      <SourceConversationAction workspace={workspace} courseId="course" label="页一" prompt={first} />
      <SourceConversationAction workspace={workspace} courseId="course" label="另一个页一入口" prompt={first} />
      <SourceConversationAction workspace={workspace} courseId="course" label="页二" prompt={second} />
      <SourceConversationAction workspace={workspace} courseId="course" label="疑问卡" prompt="卡片原题" card={card} mode="deep_solve" />
    </>)
    const click = (name: string) => fireEvent.click(pages.getByRole('button', { name }))
    try {
      await act(async () => {
        click('页一')
        click('页二')
        click('另一个页一入口')
      })
      const saved = await readWorkspaceDraft(workspace, slot)
      const prefix = existing ? existing + '\n\n' : ''
      expect(saved?.attachments).toEqual(attachments)
      expect([prefix + first + '\n\n' + second, prefix + second + '\n\n' + first]).toContain(saved?.text)

      const editor = document.createElement('textarea')
      editor.value = saved!.text + '\n' + followup
      await saveWorkspaceDraft({ text: editor.value, attachments }, workspace, slot)
      await act(async () => {
        click('页二')
        click('疑问卡')
      })
      await act(async () => { click('页一') })
      expect(await readWorkspaceDraft(workspace, slot)).toEqual({ text: editor.value, attachments })
      expect(await readWorkspaceDraft(workspace, cardSlot)).toEqual(cardDraft)
      expect(await readWorkspaceDraft('other-workspace', slot)).toBeUndefined()
      expect(await readWorkspaceDraft(workspace, studioDraftSlot(courseScope('other-course')))).toBeUndefined()
      account.id = 'other-learner'
      expect(await readWorkspaceDraft(workspace, slot)).toBeUndefined()
    } finally {
      pages.unmount()
    }
  }), {
    numRuns: 30,
    examples: [['已有的疑问', '第一段\n\n第二段', '这一步为什么成立？', [
      { filename: '笔记.txt', mimeType: 'text/plain', base64: 'QQ==' },
    ]]],
  })
})

it('keeps one page snapshot per filename, replacing the stale one instead of accumulating base64-less duplicates', async () => {
  installDraftStore()
  history.replaceState(null, '', '/courses/course?dt_workspace=study')
  const slot = studioDraftSlot(courseScope('course'))
  const image = { filename: 'page-2.jpg', mimeType: 'image/jpeg', base64: '/9j/2Q==' }
  const prior = { ...image, base64: 'YWJj' }
  await saveWorkspaceDraft({ text: '原问题', attachments: [prior] }, 'study', slot)
  const view = render(<SourceConversationAction workspace="study" courseId="course" label="带画面提问"
    prompt="讲解正弦曲线" pageImage={async () => image} />)
  for (let index = 0; index < 2; index++) {
    await act(async () => { fireEvent.click(view.getByRole('button', { name: '带画面提问' })) })
  }
  // The same filename cannot accumulate copies: the newest click wins, and
  // the in-session read still carries its image for the current turn.
  expect(await readWorkspaceDraft('study', slot)).toEqual({
    text: '原问题\n\n讲解正弦曲线', attachments: [image],
  })
})

it('persists the draft text but never the page image base64, while ordinary user images persist in full', async () => {
  const records = installDraftStore()
  history.replaceState(null, '', '/courses/course?dt_workspace=study')
  const slot = studioDraftSlot(courseScope('course'))
  const image = { filename: 'page-2.jpg', mimeType: 'image/jpeg', base64: '/9j/2Q==' }
  const own = { filename: 'whiteboard.jpg', mimeType: 'image/jpeg', base64: 'c2hvdA==' }
  await saveWorkspaceDraft({ text: '看图提问', attachments: [image, own] }, 'study', slot)

  const stored = [...records.values()].find(record => record.text === '看图提问')
  expect(stored).toBeDefined()
  // The write boundary strips only the material page snapshot.
  expect(stored?.attachments).toEqual([
    { filename: 'page-2.jpg', mimeType: 'image/jpeg' },
    own,
  ])
  // In the same session the image still restores for the current turn…
  expect(await readWorkspaceDraft('study', slot)).toEqual({ text: '看图提问', attachments: [image, own] })
  // …but the persisted record is all a refresh has, and it carries no base64.
  expect(stored?.attachments[0].base64).toBeUndefined()
})
