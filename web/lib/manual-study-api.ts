import { apiFetch } from '@/lib/api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import type { NotebookRecordItem } from '@/lib/notebook-api'

export type SelfRating = 'again' | 'hard' | 'good' | 'easy'
export type SourceRef = { kind: 'local_original' | 'selected_text'; kb_ref: string; document_key: string; source_digest: string; origin_account?: string; page_index?: number; [key: string]: unknown }
export type NoteLink = { notebook_id: string; record_id: string }
export interface StudyLinks { tags?: string[]; related_notes?: NoteLink[]; related_attempts?: string[]; sources?: SourceRef[] }
export interface ManualExercise {
  id: string; topic: string; question: string; revision: number; due_at: number
  last_attempt_id: string; attempt_count: number; updated_at: number
  status?: 'active' | 'paused' | 'archived'; tags?: string[]; related_notes?: NoteLink[]; related_attempts?: string[]; sources?: SourceRef[]
}
export interface ManualAttempt {
  id: string; exercise_id: string; revision: number; topic: string; question: string
  answer: string; reflection: string; rating: SelfRating; created_at: number
  due_at: number; source: 'self_assessment'
  tags?: string[]; related_notes?: NoteLink[]; related_attempts?: string[]; sources?: SourceRef[]
}
export interface ManualSummary {
  stats: { attempt_count: number; exercise_count: number; due_count: number; notes_count: number | null; today_count: number | null }
  stats_known?: Record<string, number>; counts_complete?: Record<string, boolean>; errors?: string[]
  due: ManualExercise[]; recent_attempts: ManualAttempt[]
  recent_notes: (NotebookRecordItem & { notebook_id: string; notebook_name: string })[]
}
export interface AttemptInput extends StudyLinks {
  request_id: string; exercise_id?: string; expected_revision?: number; topic: string
  question: string; answer: string; reflection: string; rating: SelfRating
}
export class ManualStudyError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

async function request<T>(path: string, workspaceId: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(scopedUrl(path, workspaceId), { cache: 'no-store', ...init })
  if (!response.ok) {
    let detail = ''
    try { const body = await response.json(); if (typeof body.detail === 'string') detail = body.detail } catch { /* Status remains actionable. */ }
    throw new ManualStudyError(response.status, detail || `Request failed: ${response.status}`)
  }
  return response.json() as Promise<T>
}

export function getManualSummary(timezone: string, workspaceId = activeWorkspaceId()) {
  return request<ManualSummary>(`/api/manual-study/summary?timezone=${encodeURIComponent(timezone)}`, workspaceId)
}
export function getManualExercise(id: string, workspaceId = activeWorkspaceId()) {
  return request<ManualExercise>(`/api/manual-study/exercises/${encodeURIComponent(id)}`, workspaceId)
}
export function getManualAttempt(id: string, workspaceId: string) {
  return request<ManualAttempt>(`/api/manual-study/attempts/${encodeURIComponent(id)}`, workspaceId)
}
export function listManualAttempts(exerciseId?: string, workspaceId = activeWorkspaceId(), offset = 0) {
  const query = new URLSearchParams({ limit: '20', offset: String(offset) })
  if (exerciseId) query.set('exercise_id', exerciseId)
  return request<{ items: ManualAttempt[]; total: number }>(`/api/manual-study/attempts?${query}`, workspaceId)
}
export function saveManualAttempt(input: AttemptInput, workspaceId = activeWorkspaceId()) {
  return request<{ attempt: ManualAttempt; exercise: ManualExercise; replayed: boolean }>('/api/manual-study/attempts', workspaceId, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input),
  })
}

export async function saveManualNote(input: {
  requestId: string; notebookId: string; recordId?: string; expectedRevision?: number
  title: string; output: string; topic: string; containsAiContent: boolean
  tags?: string[]; relatedExercises?: string[]; relatedAttempts?: string[]; relatedNotes?: NoteLink[]; sources?: SourceRef[]
}, workspaceId = activeWorkspaceId()): Promise<NotebookRecordItem> {
  const metadata = { topic: input.topic, contains_ai_content: input.containsAiContent, authorship: input.containsAiContent ? 'mixed' : 'human',
    ...(input.tags !== undefined ? { tags: input.tags } : {}), ...(input.relatedExercises !== undefined ? { related_exercises: input.relatedExercises } : {}), ...(input.relatedAttempts !== undefined ? { related_attempts: input.relatedAttempts } : {}), ...(input.relatedNotes !== undefined ? { related_notes: input.relatedNotes } : {}), ...(input.sources !== undefined ? { sources: input.sources } : {}) }
  if (input.recordId) {
    const data = await request<{ record: NotebookRecordItem }>(`/api/notebooks/${encodeURIComponent(input.notebookId)}/records/${encodeURIComponent(input.recordId)}`, workspaceId, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: input.title, summary: input.title, output: input.output, metadata, expected_revision: input.expectedRevision }),
    })
    if (data.record?.id !== input.recordId) throw new ManualStudyError(502, 'The note save receipt did not match this record.')
    return data.record
  }
  const data = await request<{ record: NotebookRecordItem; added_to_notebooks: string[] }>('/api/notebooks/actions/add-record', workspaceId, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ record_type: 'manual', client_request_id: input.requestId, title: input.title,
      summary: input.title, user_query: '', output: input.output, metadata, notebook_ids: [input.notebookId] }),
  })
  if (!data.added_to_notebooks?.includes(input.notebookId) || !data.record?.id)
    throw new ManualStudyError(502, 'The note was not confirmed in the selected notebook.')
  return data.record
}

export type ExerciseFilter = { q?: string; topic?: string; tags?: string[]; status?: string; offset?: number; limit?: number }
export function listManualExercises(filter: ExerciseFilter, workspaceId = activeWorkspaceId()) {
  const query = new URLSearchParams({ limit: String(filter.limit ?? 20), offset: String(filter.offset ?? 0), status: filter.status || 'active' })
  if (filter.q) query.set('q', filter.q)
  if (filter.topic) query.set('topic', filter.topic)
  filter.tags?.forEach(tag => query.append('tag', tag))
  return request<{ items: ManualExercise[]; total: number }>(`/api/manual-study/exercises?${query}`, workspaceId)
}
export function updateManualExercise(id: string, changes: StudyLinks & { expected_revision: number; status?: string }, workspaceId = activeWorkspaceId()) {
  return request<{ exercise: ManualExercise }>(`/api/manual-study/exercises/${encodeURIComponent(id)}`, workspaceId, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(changes) })
}
export interface StudySearchItem { kind: 'note' | 'exercise'; id: string; title: string; topic: string; tags: string[]; excerpt: string; notebook_id?: string; notebook_name?: string; record_type?: string; exercise?: ManualExercise }
export function searchManualStudy(filter: { q?: string; kind?: string; tags?: string[]; offset?: number }, workspaceId: string) {
  const query = new URLSearchParams({ q: filter.q || '', kind: filter.kind || 'all', limit: '20', offset: String(filter.offset || 0) })
  filter.tags?.forEach(tag => query.append('tag', tag))
  return request<{ items: StudySearchItem[]; total: number; complete: boolean; errors: string[] }>(`/api/manual-study/search?${query}`, workspaceId)
}
export interface SourceCheckItem { source_ref: SourceRef; available: boolean; title?: string; url?: string; error?: string }
export interface StudyRelations { notes: (NotebookRecordItem & { notebook_id: string; notebook_name?: string })[]; exercises: ManualExercise[]; attempts: ManualAttempt[]; sources: SourceCheckItem[]; complete: boolean; errors: string[] }
export function getStudyRelations(kind: string, id: string, notebookId: string | undefined, workspaceId: string) {
  const query = new URLSearchParams({ kind, id }); if (notebookId) query.set('notebook_id', notebookId)
  return request<StudyRelations>(`/api/manual-study/relations?${query}`, workspaceId)
}
export function resolveStudySource(kb: string, file: string, page: number | undefined, workspaceId: string) {
  return request<{ source_ref: SourceRef; title: string; url: string }>('/api/manual-study/sources/resolve', workspaceId, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kb_ref: kb, document_key: file, ...(page !== undefined ? { page_index: page } : {}) }) })
}
export function checkStudySources(sources: SourceRef[], workspaceId: string) {
  return request<{ items: SourceCheckItem[] }>('/api/manual-study/sources/check', workspaceId, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ sources }) })
}
export function getStudySourceLibraries(workspaceId: string) {
  return request<{ items: { id?: string; name: string; content_workspace_id?: string; available?: boolean }[] }>('/api/dashboard/source-library/knowledge', workspaceId)
}
export function getStudySourceFiles(kb: string, workspaceId: string) {
  return request<{ files: { name: string; type?: string }[] }>(`/api/knowledge-bases/${encodeURIComponent(kb)}/files?resource_library=true`, workspaceId)
}
