import { act, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { acceptExternalStudyDraft, beginStudyDraftSave, clearStudyDraft, endStudyDraftSave, listStudyDrafts, manualDraftKey, readStudyDraft, rebaseStudyDraftAfterSave, useStudyDraft, writeStudyDraft } from '@/lib/manual-study-drafts'

let sequence = 0
const identity = () => ({ account: `user:${++sequence}`, workspace: 'w1', kind: 'attempt' as const, entity: 'new' })
const data = (answer: string) => ({ topic: '自由主题', question: '为什么？', answer, reflection: '', rating: 'good' })

it('isolates verified account, workspace, exercise, notebook and record identities', () => {
  const owner = identity()
  const original = manualDraftKey(owner)
  writeStudyDraft(original, data('only mine'))
  for (const change of [{ account: 'other-user' }, { workspace: 'w2' }, { entity: 'other-exercise' }, { notebook: 'n2' }, { record: 'r2' }])
    expect(readStudyDraft(manualDraftKey({ ...owner, ...change })).entry).toBeUndefined()
  expect(() => manualDraftKey({ ...owner, account: '' })).toThrow(/verified account/)
  expect(listStudyDrafts(owner.account, owner.workspace)).toHaveLength(1)
  expect(listStudyDrafts('different', owner.workspace)).toEqual([])
})

it('keeps the request UUID for a retry, rotates on every changed field, and only clears the submitted revision', () => {
  const key = manualDraftKey(identity())
  const first = writeStudyDraft(key, data('v1'))
  expect(writeStudyDraft(key, data('v1')).requestId).toBe(first.requestId)
  let previous = first
  for (const patch of [{ answer: 'v2' }, { reflection: 'new reflection' }, { rating: 'hard' }, { topic: 'changed' }, { question: 'new question' }]) {
    const next = writeStudyDraft(key, { ...previous.data, ...patch })
    expect(next.requestId).not.toBe(previous.requestId); previous = next
  }
  expect(clearStudyDraft(key, first.requestId)).toBe(false)
  expect(readStudyDraft(key).entry).toEqual(previous)
  expect(clearStudyDraft(key, previous.requestId)).toBe(true)
  expect(localStorage.getItem(key)).toBeNull()
})

function Probe({ draftKey, name }: { draftKey: string; name: string }) {
  const snapshot = useStudyDraft(draftKey)
  return <output aria-label={name}>{snapshot.entry?.data.answer || ''}:{snapshot.issue || ''}</output>
}

it('synchronizes two editors in the same tab and requires explicit action for a different tab', () => {
  const key = manualDraftKey(identity())
  render(<><Probe draftKey={key} name="one" /><Probe draftKey={key} name="two" /></>)
  let first: ReturnType<typeof writeStudyDraft>
  act(() => { first = writeStudyDraft(key, data('local')) })
  expect(screen.getByLabelText('one')).toHaveTextContent('local:')
  expect(screen.getByLabelText('two')).toHaveTextContent('local:')
  const external = { ...first!, requestId: crypto.randomUUID(), data: data('external') }
  // The rendered test setup uses a Storage shim, so dispatch the event fields directly.
  const storageChange = (storageArea: Storage) => Object.assign(new Event('storage'), {
    key, newValue: JSON.stringify(external), storageArea,
  })
  act(() => window.dispatchEvent(storageChange(sessionStorage)))
  expect(screen.getByLabelText('one')).toHaveTextContent('local:')
  localStorage.setItem(key, JSON.stringify(external))
  act(() => window.dispatchEvent(storageChange(localStorage)))
  expect(screen.getByLabelText('one')).toHaveTextContent('local:conflict')
  expect(() => writeStudyDraft(key, data('silent overwrite'))).toThrow()
  expect(clearStudyDraft(key, first!.requestId)).toBe(false)
  act(() => acceptExternalStudyDraft(key))
  expect(screen.getByLabelText('two')).toHaveTextContent('external:')
})

it('preserves text in memory on storage quota failures and rejects malformed persisted drafts', () => {
  const badKey = manualDraftKey(identity())
  localStorage.setItem(badKey, '{bad JSON')
  expect(readStudyDraft(badKey)).toMatchObject({ durable: false, issue: 'corrupt' })
  const shapeKey = manualDraftKey(identity())
  localStorage.setItem(shapeKey, JSON.stringify({ version: 1, requestId: crypto.randomUUID(), updatedAt: 1, data: { topic: '', answer: { unsafe: true } } }))
  expect(readStudyDraft(shapeKey).issue).toBe('corrupt')
  const key = manualDraftKey(identity())
  vi.spyOn(localStorage, 'setItem').mockImplementation(() => { throw new DOMException('Full', 'QuotaExceededError') })
  const saved = writeStudyDraft(key, data('keep me'))
  expect(readStudyDraft(key)).toMatchObject({ durable: false, issue: 'storage', entry: saved })
  expect(listStudyDrafts(JSON.parse(key.slice(key.indexOf('[')))[0], 'w1')).toHaveLength(1)
})

it('CAS checks the persisted draft too, so a missed storage event cannot remove another tab’s version', () => {
  const key = manualDraftKey(identity())
  const local = writeStudyDraft(key, data('local'))
  const remote = { ...local, requestId: crypto.randomUUID(), data: data('remote') }
  localStorage.setItem(key, JSON.stringify(remote))
  expect(clearStudyDraft(key, local.requestId)).toBe(false)
  expect(JSON.parse(localStorage.getItem(key)!).data.answer).toBe('remote')
  expect(readStudyDraft(key).issue).toBe('conflict')
})

it('keeps an edit in memory and leaves the disk copy intact when storage cannot be read', () => {
  const key = manualDraftKey(identity())
  writeStudyDraft(key, data('preserve this disk copy'))
  const previous = localStorage.getItem(key)
  const read = vi.spyOn(localStorage, 'getItem').mockImplementation(() => {
    throw new DOMException('Storage cannot be read', 'SecurityError')
  })
  try {
    const edit = writeStudyDraft(key, data('preserve this edit in memory'))
    expect(readStudyDraft(key)).toMatchObject({ entry: edit, durable: false, issue: 'storage' })
    expect(clearStudyDraft(key, edit.requestId)).toBe(false)
    expect(readStudyDraft(key).entry).toEqual(edit)
  } finally {
    read.mockRestore()
  }
  expect(localStorage.getItem(key)).toBe(previous)
})

it('hydrates a cold editor from the persisted envelope, including its idempotency ID and server binding', () => {
  const key = manualDraftKey(identity())
  const persisted = { version: 1, requestId: crypto.randomUUID(), lineageId: crypto.randomUUID(), updatedAt: Date.now(), data: { ...data('restored after refresh'), exerciseId: 'server-exercise', expectedRevision: 4 } }
  localStorage.setItem(key, JSON.stringify(persisted))
  expect(readStudyDraft(key).entry).toEqual(persisted)
})

it('a discarded draft or an accepted external draft is a different editing chain and cannot be rebound by an old save', () => {
  const key = manualDraftKey(identity())
  const submitted = writeStudyDraft(key, data('submitted'))
  clearStudyDraft(key, submitted.requestId)
  const fresh = writeStudyDraft(key, data('brand new'))
  expect(fresh.lineageId).not.toBe(submitted.lineageId)
  expect(rebaseStudyDraftAfterSave(key, submitted, { recordId: 'old-note', expectedRevision: 1 })).toBe(false)
  expect(readStudyDraft(key).entry).toEqual(fresh)

  const old = writeStudyDraft(key, data('saved from this chain'))
  render(<Probe draftKey={key} name="external conflict" />)
  const external = { ...old, requestId: crypto.randomUUID(), data: data('other tab') }
  localStorage.setItem(key, JSON.stringify(external))
  act(() => window.dispatchEvent(new StorageEvent('storage', { key, newValue: JSON.stringify(external) })))
  act(() => acceptExternalStudyDraft(key))
  expect(readStudyDraft(key).entry?.requestId).toBe(external.requestId)
  expect(readStudyDraft(key).entry?.lineageId).not.toBe(old.lineageId)
  expect(rebaseStudyDraftAfterSave(key, old, { recordId: 'old-note', expectedRevision: 1 })).toBe(false)
})

it('never changes a different saved entity binding or reduces a newer revision', () => {
  const key = manualDraftKey(identity())
  const old = writeStudyDraft(key, { ...data('old'), recordId: 'r', expectedRevision: 1 })
  const newer = writeStudyDraft(key, { ...data('newer'), recordId: 'r', expectedRevision: 4 })
  expect(rebaseStudyDraftAfterSave(key, old, { recordId: 'r', expectedRevision: 2 })).toBe(false)
  expect(readStudyDraft(key).entry).toEqual(newer)
  expect(rebaseStudyDraftAfterSave(key, old, { recordId: 'different-r', expectedRevision: 5 })).toBe(false)
  expect(readStudyDraft(key).entry).toEqual(newer)
})

it('shares one in-flight save across editors of the same draft chain and releases only that request', () => {
  const key = manualDraftKey(identity())
  const first = writeStudyDraft(key, data('v1'))
  expect(beginStudyDraftSave(key, first)).toBe(true)
  const next = writeStudyDraft(key, data('v2'))
  expect(beginStudyDraftSave(key, next)).toBe(false)
  expect(readStudyDraft(key).pending?.requestId).toBe(first.requestId)
  endStudyDraftSave(key, 'not-the-current-request')
  expect(beginStudyDraftSave(key, next)).toBe(false)
  endStudyDraftSave(key, first.requestId)
  expect(beginStudyDraftSave(key, next)).toBe(true)
  endStudyDraftSave(key, next.requestId)
})
