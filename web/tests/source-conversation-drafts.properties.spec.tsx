import { act, fireEvent, render } from '@testing-library/react'
import fc from 'fast-check'
import { afterEach, expect, it, vi } from 'vitest'
import { SourceConversationAction } from '@/features/learner-studio/SourceConversationAction'
import { courseScope, studioDraftSlot } from '@/lib/studio-conversation'
import { readWorkspaceDraft, saveWorkspaceDraft, type CoursePageAttachment, type WorkspaceDraft } from '@/lib/workspace-drafts'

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
function installDraftStore(control: { abortNext?: boolean } = {}) {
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
    const tx = {
      objectStore: () => store, error: new DOMException('Aborted', 'AbortError'),
      oncomplete() {}, onabort() {},
    }
    queueMicrotask(() => {
      const prior = new Map(records)
      for (const request of pending) request()
      if (control.abortNext) {
        control.abortNext = false
        records.clear()
        for (const [key, value] of prior) records.set(key, value)
        tx.onabort()
        return
      }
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

it.each([false, true])("rejects stale overwrites and deletes after another tab saves (legacy=%s)", async legacy => {
  const records = installDraftStore()
  const slot = "study-desk:course:math:old-session"
  const older = { text: "prior", attachments: [] }
  if (legacy) records.set("learner:study:" + slot, older)
  const currentTab = {}
  const oldTab = {}
  for (const version of [currentTab, oldTab]) {
    expect(await readWorkspaceDraft("study", slot, version)).toEqual(legacy ? older : undefined)
  }
  const latest = { text: "new", attachments: [{ filename: "formula.txt", base64: "QQ==" }] }
  await saveWorkspaceDraft(older, "study", slot, { version: currentTab })
  await saveWorkspaceDraft(latest, "study", slot, { version: currentTab })
  for (const next of [older, { text: "", attachments: [] }]) {
    await expect(saveWorkspaceDraft(next, "study", slot, { version: oldTab }))
      .rejects.toMatchObject({ name: "VersionError" })
    expect(await readWorkspaceDraft("study", slot)).toEqual(latest)
  }
  const beforeDelete = {}
  await readWorkspaceDraft("study", slot, beforeDelete)
  await saveWorkspaceDraft({ text: "", attachments: [] }, "study", slot, { version: currentTab })
  expect(await readWorkspaceDraft("study", slot)).toBeUndefined()
  await expect(saveWorkspaceDraft(older, "study", slot, { version: beforeDelete }))
    .rejects.toMatchObject({ name: "VersionError" })
  await saveWorkspaceDraft(latest, "study", slot, { version: currentTab })
  expect(await readWorkspaceDraft("study", slot)).toEqual(latest)
})

it("allows only one simultaneous replacement or deletion based on the same read", async () => {
  installDraftStore()
  const slot = "/chat"
  const original = { text: "before", attachments: [] }
  await saveWorkspaceDraft(original, "study", slot)
  const first = {}
  const second = {}
  await Promise.all([first, second].map(version => readWorkspaceDraft("study", slot, version)))
  const replacement = { text: "after", attachments: [] }
  const results = await Promise.allSettled([
    saveWorkspaceDraft(replacement, "study", slot, { version: first }),
    saveWorkspaceDraft({ text: "", attachments: [] }, "study", slot, { version: second }),
  ])
  expect(results.filter(result => result.status === "fulfilled")).toHaveLength(1)
  expect(results.find(result => result.status === "rejected")).toMatchObject({ reason: { name: "VersionError" } })
  expect(await readWorkspaceDraft("study", slot)).toEqual(results[0].status === "fulfilled" ? replacement : undefined)
})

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

const pageImage = (snapshotId: string, base64 = '/9j/2Q==', materialId = 'book', version = 'v1'): CoursePageAttachment => ({
  filename: 'page-2.jpg', mimeType: 'image/jpeg', base64,
  source: { kind: 'course_page_snapshot', courseId: 'course', materialId, version, page: 2, snapshotId },
})

it('preserves different contents and origins with the same filename while repeating one page handoff only once', async () => {
  const records = installDraftStore()
  history.replaceState(null, '', '/courses/course?dt_workspace=study')
  const slot = studioDraftSlot(courseScope('course'))
  const upload = { filename: 'page-2.jpg', mimeType: 'image/jpeg', base64: 'YWJj' }
  const other = pageImage('other', 'T1RIRVI=', 'other-book')
  const old = pageImage('prior-version', 'dmVyc2lvbg==', 'book', 'v0')
  await saveWorkspaceDraft({ text: '原问题', attachments: [upload, other, old] }, 'study', slot)
  let count = 0
  const view = render(<SourceConversationAction workspace="study" courseId="course" label="带画面提问"
    prompt="讲解正弦曲线" pageImage={async () => pageImage('click-' + ++count)} />)
  for (let index = 0; index < 2; index++) {
    await act(async () => { fireEvent.click(view.getByRole('button', { name: '带画面提问' })) })
  }
  expect(await readWorkspaceDraft('study', slot)).toEqual({
    text: '原问题\n\n讲解正弦曲线', attachments: [upload, other, old, pageImage('click-2')],
  })
  expect([...records.values()][0].attachments.map(file => file.base64)).toEqual(['YWJj', undefined, undefined, undefined])
})

it('persists the draft text and same-named ordinary uploads but never a page JPEG, even after a second save', async () => {
  const records = installDraftStore()
  const slot = studioDraftSlot(courseScope('course'))
  const image = pageImage('reference')
  const own = { filename: 'page-7.jpg', mimeType: 'image/jpeg', base64: 'c2hvdA==' }
  const also = { ...own, filename: 'whiteboard.jpg' }
  const draft = { text: '看图提问', attachments: [image, own, also] }
  await saveWorkspaceDraft(draft, 'study', slot)
  const read = await readWorkspaceDraft('study', slot)
  expect(read).toEqual(draft)
  await saveWorkspaceDraft({ ...read!, text: '继续提问' }, 'study', slot)
  const stored = [...records.values()][0]
  expect(stored).toEqual({
    revision: expect.any(String),
    text: '继续提问',
    attachments: [{ filename: image.filename, mimeType: image.mimeType, source: image.source }, own, also],
  })
  expect(stored.attachments[0]).not.toHaveProperty('base64')
  expect((await readWorkspaceDraft('study', slot))?.attachments).toEqual(draft.attachments)
  vi.resetModules()
  const fresh = await import('@/lib/workspace-drafts')
  expect(await fresh.readWorkspaceDraft('study', slot)).toEqual({ text: stored.text, attachments: stored.attachments })
})

it('does not publish an aborted replacement or deletion to the session cache', async () => {
  const control = { abortNext: false }
  installDraftStore(control)
  const original = { text: 'original', attachments: [pageImage('original', 'QQ==')] }
  await saveWorkspaceDraft(original, 'study', '/chat')
  const version = {}
  await readWorkspaceDraft('study', '/chat', version)
  const beforeAbort = { ...version }
  for (const next of [
    { text: 'other', attachments: [pageImage('other', 'Qg==')] },
    { text: 'changed', attachments: [pageImage('original', 'Qg==')] },
    { text: '', attachments: [] },
  ]) {
    control.abortNext = true
    await expect(saveWorkspaceDraft(next, 'study', '/chat', { version })).rejects.toMatchObject({ name: 'AbortError' })
    expect(version).toEqual(beforeAbort)
    expect(await readWorkspaceDraft('study', '/chat')).toEqual(original)
  }
  control.abortNext = true
  await expect(saveWorkspaceDraft({ text: 'append', attachments: [pageImage('next')] },
    'study', '/chat', { append: true })).rejects.toMatchObject({ name: 'AbortError' })
  expect(await readWorkspaceDraft('study', '/chat')).toEqual(original)
})

it('does not hydrate another tab’s new snapshot from a same-name image in the old tab', async () => {
  const records = installDraftStore()
  const first = { text: 'doc A', attachments: [pageImage('tab-a', 'QQ==')] }
  await saveWorkspaceDraft(first, 'study', '/chat')
  vi.resetModules()
  const secondTab = await import('@/lib/workspace-drafts')
  for (const book of ['book', 'other-book']) {
    const id = book === 'book' ? 'tab-b' : 'tab-a'
    const second = { text: 'doc B', attachments: [pageImage(id, 'Qg==', book)] }
    await secondTab.saveWorkspaceDraft(second, 'study', '/chat')
    const stale = await readWorkspaceDraft('study', '/chat')
    expect([...records.values()][0]).toEqual({ ...stale, revision: expect.any(String) })
    expect(stale?.text).toBe('doc B')
    expect(stale?.attachments[0]).not.toHaveProperty('base64')
    expect(await secondTab.readWorkspaceDraft('study', '/chat')).toEqual(second)
  }
})
