import { expect, it, vi } from 'vitest'
import { exportStudyDrafts, importStudyDrafts, manualDraftKey, previewStudyDraftImport, readStudyDraft, writeStudyDraft } from '@/lib/manual-study-drafts'

let sequence = 0
function owner() { return { account: `import:${++sequence}`, workspace: 'original-workspace', kind: 'note' as const, notebook: 'n', record: 'r' } }
function document(identity: ReturnType<typeof owner>) {
  return { format: 'deeptutor-study-drafts', version: 1, account: identity.account, workspace: identity.workspace, exportedAt: 1, items: [{ identity, entry: { version: 1, requestId: crypto.randomUUID(), lineageId: crypto.randomUUID(), updatedAt: 1, data: { topic: '', title: 'Draft', output: 'Original text', recordId: 'r', expectedRevision: 3 } } }] }
}
it('imports only the original verified scope, keeps UUID/revision and starts a new local editing chain', () => {
  const identity = owner()
  const doc = document(identity)
  expect(previewStudyDraftImport(doc, identity)).toMatchObject({ count: 1, conflicts: 0 })
  expect(importStudyDrafts(doc, identity)).toEqual({ imported: 1, skipped: 0, volatile: 0 })
  const entry = readStudyDraft(manualDraftKey(identity)).entry
  expect(entry?.requestId).toBe(doc.items[0].entry.requestId)
  expect(entry?.lineageId).not.toBe(doc.items[0].entry.lineageId)
  expect(entry?.data.expectedRevision).toBe(3)
  expect(exportStudyDrafts(identity).items).toHaveLength(1)
  expect(() => previewStudyDraftImport(doc, { ...identity, workspace: 'restored-workspace' })).toThrow(/original verified account and workspace/)
  expect(() => previewStudyDraftImport(doc, { ...identity, account: 'someone-else' })).toThrow()
  expect(importStudyDrafts(doc, identity)).toEqual({ imported: 0, skipped: 1, volatile: 0 })
})
it('rechecks conflicts at import time and never replaces a newer in-page draft', () => {
  const identity = owner()
  const doc = document(identity)
  previewStudyDraftImport(doc, identity)
  const current = writeStudyDraft(manualDraftKey(identity), { topic: '', title: 'Newer', output: 'Do not overwrite' })
  expect(importStudyDrafts(doc, identity).skipped).toBe(1)
  expect(readStudyDraft(manualDraftKey(identity)).entry).toEqual(current)
})
it('rejects invalid shape, duplicates, NUL, oversized fields and malformed links before writing anything', () => {
  const identity = owner()
  const original = document(identity)
  const variants: unknown[] = [{ ...original, version: 9 }, { ...original, items: [...original.items, ...original.items] }]
  for (const data of [{ topic: '', output: 'x\0y' }, { topic: 'x'.repeat(201) }, { topic: '', sources: [{ kind: 'local_original', kb_ref: 'k', document_key: 'f', source_digest: 'wrong' }] }, { topic: '', relatedNotes: [{ notebook_id: 123, record_id: 'r' }] }])
    variants.push({ ...original, items: [{ ...original.items[0], entry: { ...original.items[0].entry, data } }] })
  for (const invalid of variants) expect(() => importStudyDrafts(invalid, identity)).toThrow()
  expect(() => importStudyDrafts({ ...original, items: [{ ...original.items[0], entry: { ...original.items[0].entry, data: { topic: '', recordId: 'some-other-record', expectedRevision: 1 } } }] }, identity)).toThrow(/target/)
  expect(readStudyDraft(manualDraftKey(identity)).entry).toBeUndefined()
})
it('reports volatile imported text honestly when the quota fails', () => {
  const identity = owner()
  const doc = document(identity)
  vi.spyOn(localStorage, 'setItem').mockImplementation(() => { throw new DOMException('full', 'QuotaExceededError') })
  expect(importStudyDrafts(doc, identity)).toEqual({ imported: 1, skipped: 0, volatile: 1 })
  expect(readStudyDraft(manualDraftKey(identity))).toMatchObject({ durable: false, issue: 'storage', entry: { data: { output: 'Original text' } } })
})

it('treats unreadable storage as a conflict instead of an empty import slot', () => {
  const identity = owner()
  const key = manualDraftKey(identity)
  const doc = document(identity)
  expect(readStudyDraft(key)).toEqual({ entry: undefined, durable: true })
  const read = vi.spyOn(localStorage, 'getItem').mockImplementation(() => {
    throw new DOMException('Storage cannot be read', 'SecurityError')
  })
  try {
    expect(previewStudyDraftImport(doc, identity).conflicts).toBe(1)
    expect(importStudyDrafts(doc, identity)).toEqual({ imported: 0, skipped: 1, volatile: 0 })
  } finally {
    read.mockRestore()
  }
  expect(localStorage.getItem(key)).toBeNull()
})
