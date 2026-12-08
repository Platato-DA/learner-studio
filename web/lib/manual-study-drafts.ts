import { useSyncExternalStore } from 'react'
import { browserStorage } from '@/shared/storage'
import { randomUuid } from './random-uuid'
import type { SourceRef, NoteLink } from './manual-study-api'

export type DraftIdentity = { account: string; workspace: string; kind: 'attempt' | 'note'; entity?: string; notebook?: string; record?: string }
export type StudyDraftData = {
  topic: string; tagText?: string; question?: string; answer?: string; reflection?: string; rating?: string
  title?: string; output?: string; containsAiContent?: boolean; notebookId?: string
  exerciseId?: string; recordId?: string; expectedRevision?: number
  tags?: string[]; relatedNotes?: NoteLink[]; relatedExercises?: string[]; relatedAttempts?: string[]; sources?: SourceRef[]
}
export type StudyDraft = { version: 1; requestId: string; lineageId: string; updatedAt: number; data: StudyDraftData }
type PendingSave = { requestId: string; lineageId: string }
export type DraftSnapshot = { entry?: StudyDraft; durable: boolean; issue?: 'storage' | 'corrupt' | 'conflict'; external?: StudyDraft | null; pending?: PendingSave }
const PREFIX = 'deeptutor.manual-study.v1:'
const records = new Map<string, DraftSnapshot>()
const listeners = new Map<string, Set<() => void>>()
const pendingSaves = new Map<string, PendingSave>()
const EMPTY: DraftSnapshot = { durable: true }
let installed = false

export function manualDraftKey(identity: DraftIdentity): string {
  if (!identity.account.trim()) throw new Error('Drafts require a verified account identity.')
  return PREFIX + JSON.stringify([identity.account, identity.workspace, identity.kind, identity.entity || 'new', identity.notebook || '', identity.record || 'new'])
}
function parse(raw: string | null): StudyDraft | undefined {
  if (!raw) return undefined
  const value: unknown = JSON.parse(raw)
  if (!value || typeof value !== 'object') throw new Error('Invalid draft')
  const d = value as StudyDraft
  if (d.version !== 1 || typeof d.requestId !== 'string' || !/^[0-9a-f-]{36}$/i.test(d.requestId) ||
      typeof d.updatedAt !== 'number' || !d.data || typeof d.data !== 'object' || typeof d.data.topic !== 'string') throw new Error('Invalid draft')
  // Preserve drafts written by the first local preview without this field.
  if (d.lineageId === undefined) d.lineageId = d.requestId
  if (typeof d.lineageId !== 'string' || !/^[0-9a-f-]{36}$/i.test(d.lineageId)) throw new Error('Invalid draft')
  for (const name of ['question', 'answer', 'reflection', 'rating', 'title', 'output', 'notebookId', 'exerciseId', 'recordId', 'tagText'] as const)
    if (d.data[name] !== undefined && typeof d.data[name] !== 'string') throw new Error('Invalid draft')
  if (d.data.rating && !['again', 'hard', 'good', 'easy'].includes(d.data.rating)) throw new Error('Invalid draft')
  if (d.data.containsAiContent !== undefined && typeof d.data.containsAiContent !== 'boolean') throw new Error('Invalid draft')
  if (d.data.expectedRevision !== undefined && (!Number.isSafeInteger(d.data.expectedRevision) || d.data.expectedRevision < 1)) throw new Error('Invalid draft')
  const limits = { topic: 200, tagText: 2000, question: 12000, answer: 40000, reflection: 12000, title: 200, output: 80000, notebookId: 200, recordId: 200, exerciseId: 200 }
  for (const [name, limit] of Object.entries(limits)) {
    const text = d.data[name as keyof StudyDraftData]
    if (typeof text === 'string' && (text.length > limit || text.includes('\0'))) throw new Error('Invalid draft text')
  }
  if (!Number.isFinite(d.updatedAt) || d.updatedAt < 0) throw new Error('Invalid draft date')
  for (const name of ['tags', 'relatedExercises', 'relatedAttempts'] as const) if (d.data[name] !== undefined && (!Array.isArray(d.data[name]) || d.data[name]!.length > 100 || d.data[name]!.some(value => typeof value !== 'string' || value.length > 200 || value.includes('\0')))) throw new Error('Invalid draft links')
  if (d.data.relatedNotes !== undefined && (!Array.isArray(d.data.relatedNotes) || d.data.relatedNotes.length > 100 || d.data.relatedNotes.some(ref => !ref || typeof ref.notebook_id !== 'string' || typeof ref.record_id !== 'string' || [ref.notebook_id, ref.record_id].some(value => value.length > 200 || value.includes('\0'))))) throw new Error('Invalid note links')
  if (d.data.sources !== undefined && (!Array.isArray(d.data.sources) || d.data.sources.length > 100 || d.data.sources.some(ref => !ref || !['local_original', 'selected_text'].includes(ref.kind) || typeof ref.kb_ref !== 'string' || typeof ref.document_key !== 'string' || [ref.kb_ref, ref.document_key].some(value => !value || value.length > 500 || value.includes('\0')) || !/^[a-f0-9]{64}$/i.test(ref.source_digest) || (ref.origin_account !== undefined && (typeof ref.origin_account !== 'string' || !/^[a-f0-9]{64}$/i.test(ref.origin_account))) || (ref.page_index !== undefined && (!Number.isSafeInteger(ref.page_index) || ref.page_index < 0))))) throw new Error('Invalid source links')
  return d
}
function emit(key: string, snapshot: DraftSnapshot) {
  records.set(key, { ...snapshot, pending: pendingSaves.get(key) })
  listeners.get(key)?.forEach(fn => fn())
}
function persistDraft(key: string, entry: StudyDraft): boolean {
  let durable = false
  try { durable = browserStorage.writeRaw('local', key, JSON.stringify(entry)) }
  catch { /* Keep a usable copy in memory if serialization fails. */ }
  emit(key, durable ? { entry, durable } : { entry, durable, issue: 'storage' })
  return durable
}
export function readStudyDraft(key: string): DraftSnapshot {
  const cached = records.get(key)
  if (cached) return cached
  let snapshot: DraftSnapshot
  const stored = browserStorage.readRawResult('local', key)
  if (stored.ok) {
    try { snapshot = { entry: parse(stored.value), durable: true } }
    catch { snapshot = { durable: false, issue: 'corrupt' } }
  } else snapshot = { durable: false, issue: 'storage' }
  records.set(key, snapshot)
  return snapshot
}
function install() {
  if (installed || typeof window === 'undefined') return
  installed = true
  browserStorage.subscribeRaw('local', event => {
    const keys = event.key === null ? [...records.keys()] : [event.key]
    for (const key of keys) {
      if (!key.startsWith(PREFIX) || !records.has(key)) continue
      const current = readStudyDraft(key)
      try {
        const external = parse(event.key === null ? null : event.newValue)
        if (external?.requestId === current.entry?.requestId) continue
        // Retain the text already on screen until the learner explicitly chooses.
        emit(key, { ...current, durable: false, issue: 'conflict', external: external ?? null })
      } catch { emit(key, { ...current, durable: false, issue: 'corrupt' }) }
    }
  })
}
export function useStudyDraft(key: string) {
  return useSyncExternalStore(listener => {
    install()
    let set = listeners.get(key)
    if (!set) { set = new Set(); listeners.set(key, set) }
    set.add(listener)
    return () => { set.delete(listener) }
  }, () => readStudyDraft(key), () => EMPTY)
}
export function writeStudyDraft(key: string, data: StudyDraftData): StudyDraft {
  const current = readStudyDraft(key)
  if (current.issue === 'conflict') throw new Error('A draft changed in another tab.')
  const stored = browserStorage.readRawResult('local', key)
  if (current.durable && stored.ok) {
    let external: StudyDraft | undefined
    let valid = false
    try { external = parse(stored.value); valid = true } catch { /* A corrupt envelope cannot identify a newer draft. */ }
    if (valid && external?.requestId !== current.entry?.requestId) {
      emit(key, { ...current, durable: false, issue: 'conflict', external: external ?? null })
      throw new Error('A draft changed in another tab.')
    }
  }
  if (current.entry && JSON.stringify(current.entry.data) === JSON.stringify(data)) return current.entry
  const entry: StudyDraft = { version: 1, requestId: randomUuid(), lineageId: current.entry?.lineageId ?? randomUuid(), updatedAt: Date.now(), data }
  // If the disk copy could not be read, keep the edit without overwriting it.
  if (stored.ok) persistDraft(key, entry)
  else emit(key, { entry, durable: false, issue: 'storage' })
  return entry
}
/** No asynchronous gap between comparing the saved revision and removing it. */
export function clearStudyDraft(key: string, requestId: string): boolean {
  const current = readStudyDraft(key)
  if (current.issue === 'conflict' || current.entry?.requestId !== requestId) return false
  const stored = browserStorage.readRawResult('local', key)
  if (stored.ok) {
    try {
      const disk = parse(stored.value)
      if (disk && disk.requestId !== requestId) {
        emit(key, { ...current, durable: false, issue: 'conflict', external: disk })
        return false
      }
      if (browserStorage.removeRaw('local', key)) {
        emit(key, { durable: true })
        return true
      }
    } catch { /* Preserve the draft when the disk envelope is unreadable. */ }
  }
  emit(key, { ...current, durable: false, issue: 'storage' })
  return false
}
export function acceptExternalStudyDraft(key: string) {
  const current = readStudyDraft(key)
  if (current.issue !== 'conflict') return
  const entry = current.external ? { ...current.external, lineageId: crypto.randomUUID() } : undefined
  // An explicit external restore starts a new local editing chain, while its
  // request UUID still allows safe retries of that exact external payload.
  emit(key, { entry, durable: true })
}
/** Rebase only newer local text onto this editor's own acknowledged write. */
export function rebaseStudyDraftAfterSave(key: string, submitted: StudyDraft, binding: { exerciseId?: string; recordId?: string; expectedRevision: number }): boolean {
  const current = readStudyDraft(key)
  if (!current.entry || current.entry.requestId === submitted.requestId || current.entry.lineageId !== submitted.lineageId || current.issue === 'conflict') return false
  if ((current.entry.data.expectedRevision ?? 0) > binding.expectedRevision) return false
  if (binding.recordId && current.entry.data.recordId && binding.recordId !== current.entry.data.recordId) return false
  if (binding.exerciseId && current.entry.data.exerciseId && binding.exerciseId !== current.entry.data.exerciseId) return false
  try { writeStudyDraft(key, { ...current.entry.data, ...binding }); return true }
  catch { return false }
}
export function beginStudyDraftSave(key: string, entry: StudyDraft): boolean {
  const current = readStudyDraft(key)
  if (current.issue === 'conflict' || current.entry?.requestId !== entry.requestId || pendingSaves.get(key)?.lineageId === entry.lineageId) return false
  pendingSaves.set(key, { requestId: entry.requestId, lineageId: entry.lineageId })
  emit(key, current)
  return true
}
export function endStudyDraftSave(key: string, requestId: string) {
  if (pendingSaves.get(key)?.requestId !== requestId) return
  pendingSaves.delete(key)
  emit(key, readStudyDraft(key))
}
export function listStudyDrafts(account: string, workspace: string): { key: string; identity: DraftIdentity; entry: StudyDraft }[] {
  const keys = new Set(records.keys())
  const ownerPrefix = `${PREFIX}[${JSON.stringify(account)},${JSON.stringify(workspace)},`
  for (const [key] of browserStorage.listRaw('local', ownerPrefix)) keys.add(key)
  const result: ReturnType<typeof listStudyDrafts> = []
  for (const key of keys) {
    try {
      const [owner, scope, kind, entity, notebook, record] = JSON.parse(key.slice(PREFIX.length))
      if (owner !== account || scope !== workspace || !['attempt', 'note'].includes(kind)) continue
      const entry = readStudyDraft(key).entry
      if (entry) result.push({ key, identity: { account, workspace, kind, entity, notebook, record }, entry })
    } catch { /* Invalid keys cannot identify an owner. */ }
  }
  return result.sort((a, b) => b.entry.updatedAt - a.entry.updatedAt)
}

export type StudyDraftExport = { format: 'deeptutor-study-drafts'; version: 1; account: string; workspace: string; exportedAt: number; items: { identity: DraftIdentity; entry: StudyDraft }[] }
export function exportStudyDrafts(identity: DraftIdentity): StudyDraftExport {
  manualDraftKey(identity)
  return { format: 'deeptutor-study-drafts', version: 1, account: identity.account, workspace: identity.workspace, exportedAt: Date.now(),
    items: listStudyDrafts(identity.account, identity.workspace).map(({ identity: owner, entry }) => ({ identity: owner, entry })) }
}
function draftSlotOccupied(key: string): boolean {
  const stored = browserStorage.readRawResult('local', key)
  return !stored.ok || stored.value !== null
}
export function previewStudyDraftImport(raw: unknown, identity: DraftIdentity) {
  manualDraftKey(identity)
  if (!raw || typeof raw !== 'object') throw new Error('Invalid draft document.')
  const doc = raw as StudyDraftExport
  if (doc.format !== 'deeptutor-study-drafts' || doc.version !== 1 || !Array.isArray(doc.items) || doc.items.length > 500 || typeof doc.exportedAt !== 'number') throw new Error('Unsupported or invalid draft document.')
  if (doc.account !== identity.account || doc.workspace !== identity.workspace) throw new Error('Drafts can only be imported into their original verified account and workspace.')
  const seen = new Set<string>()
  const items = doc.items.map(item => {
    const owner = item?.identity
    if (!owner || owner.account !== identity.account || owner.workspace !== identity.workspace || !['attempt', 'note'].includes(owner.kind)) throw new Error('Invalid draft owner.')
    for (const key of ['entity', 'notebook', 'record'] as const) if (owner[key] !== undefined && typeof owner[key] !== 'string') throw new Error('Invalid draft target.')
    const key = manualDraftKey(owner)
    if (seen.has(key)) throw new Error('Duplicate draft target.')
    seen.add(key)
    const entry = parse(JSON.stringify(item.entry))
    if (!entry || JSON.stringify(entry).length > 300000) throw new Error('Invalid or oversized draft.')
    if (owner.kind === 'note' && ((entry.data.notebookId && entry.data.notebookId !== owner.notebook) || (owner.record && owner.record !== 'new' && entry.data.recordId !== owner.record))) throw new Error('Draft target does not match its saved identity.')
    if (owner.kind === 'attempt' && owner.entity && owner.entity !== 'new' && !owner.entity.startsWith('note:') && entry.data.exerciseId !== owner.entity) throw new Error('Draft target does not match its saved identity.')
    const conflict = Boolean(readStudyDraft(key).entry) || draftSlotOccupied(key)
    return { identity: owner, entry, conflict }
  })
  return { document: doc, count: items.length, conflicts: items.filter(item => item.conflict).length, items }
}
export function importStudyDrafts(raw: unknown, identity: DraftIdentity) {
  const preview = previewStudyDraftImport(raw, identity)
  let imported = 0, skipped = 0, volatile = 0
  for (const item of preview.items) {
    const key = manualDraftKey(item.identity)
    // Check again at mutation time. Imported files never replace an active draft.
    const conflict = item.conflict || Boolean(readStudyDraft(key).entry) || draftSlotOccupied(key)
    if (conflict) { skipped++; continue }
    const entry = { ...item.entry, lineageId: crypto.randomUUID() }
    if (!persistDraft(key, entry)) volatile++
    imported++
  }
  return { imported, skipped, volatile }
}
