import { apiFetch } from '@/lib/api'
import { scopedUrl } from '@/lib/workspace-scope'

export interface StudyBackupCoverage {
  manual_practice?: string
  native_notebooks?: string
  request_intents?: string
  relations?: string
  source_originals?: string
  browser_drafts?: string
  credentials?: string
  settings?: string
  personal_courses?: string
  learner_tasks?: string
  artifact_versions?: string
  task_sources?: string
  learner_doubts?: string
  study_pages?: string
  study_methods?: string
  [key: string]: unknown
}
export interface StudyBackupPreview {
  preview_token: string
  package_sha256: string
  schema_version: string
  source: { workspace_id: string; display_name: string; exported_at: string }
  counts: Record<string, number>
  warnings: string[]
  coverage: StudyBackupCoverage
  expires_at: number
}
export interface StudyBackupRestore {
  workspace_id: string
  display_name: string
  counts: Record<string, number>
  replayed: boolean
  source_unchanged: boolean
  coverage: StudyBackupCoverage
}
export class StudyBackupError extends Error {
  constructor(public status: number, message: string) { super(message) }
}
async function checked(path: string, workspace: string, init: RequestInit) {
  const response = await apiFetch(scopedUrl(`/api/study-backup${path}`, workspace), { cache: 'no-store', ...init })
  if (!response.ok) {
    let detail = ''
    try { const data = await response.json(); if (typeof data.detail === 'string') detail = data.detail } catch { /* Retain actionable status. */ }
    throw new StudyBackupError(response.status, detail || `Request failed: ${response.status}`)
  }
  return response
}
export async function exportStudyBackup(workspace: string) {
  return (await checked('/export', workspace, { method: 'POST' })).blob()
}
export async function previewStudyBackup(file: File, workspace: string): Promise<StudyBackupPreview> {
  const body = new FormData(); body.append('file', file)
  const data = await (await checked('/preview', workspace, { method: 'POST', body })).json() as StudyBackupPreview
  if (typeof data.preview_token !== 'string' || !data.preview_token || !data.counts || !data.coverage || !Array.isArray(data.warnings) || typeof data.source?.display_name !== 'string' || typeof data.source?.exported_at !== 'string' || !Number.isFinite(Date.parse(data.source.exported_at))) throw new StudyBackupError(502, 'The backup preview receipt is incomplete.')
  return data
}
export async function restoreStudyBackup(token: string, workspaceName: string, workspace: string): Promise<StudyBackupRestore> {
  const data = await (await checked('/restore', workspace, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ preview_token: token, workspace_name: workspaceName.trim() || undefined, confirmed: true }),
  })).json() as StudyBackupRestore
  if (!data.workspace_id || data.source_unchanged !== true) throw new StudyBackupError(502, 'The restored workspace could not be verified.')
  return data
}
export function downloadStudyFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = filename
  document.body.appendChild(anchor); anchor.click(); anchor.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
