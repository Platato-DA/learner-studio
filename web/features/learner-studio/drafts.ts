import { validLocalDeadline } from '@/lib/learner-studio'
import { browserStorage } from '@/shared/storage'
import type { LearnerEvidenceState, LearnerTaskKind, LearnerTaskLanguage, TaskStatus } from '@/lib/task-board-api'

export interface LearnerTaskDraftValues {
  title: string
  note: string
  kind: LearnerTaskKind
  course_id: string
  status: TaskStatus
  deadline: string
  next_action: string
  artifact: string
  explanation_language: LearnerTaskLanguage
  output_language: LearnerTaskLanguage
  evidence_state: LearnerEvidenceState
}

export interface LearnerTaskDraftRecord {
  version: 1
  account: string
  task_id: string
  workspace_id: string
  base_updated_at: string
  values: LearnerTaskDraftValues
}

function key(account: string, taskId: string, workspaceId: string) {
  return `learner-studio.task-draft.v1:${encodeURIComponent(account)}:${encodeURIComponent(workspaceId)}:${encodeURIComponent(taskId)}`
}

function validValues(value: unknown): value is LearnerTaskDraftValues {
  if (!value || typeof value !== 'object') return false
  const row = value as Record<string, unknown>
  const limits = { title: 160, note: 2000, course_id: 200, deadline: 32, next_action: 1000, artifact: 80000 }
  if (Object.entries(limits).some(([field, length]) => typeof row[field] !== 'string' || (row[field] as string).length > length)) return false
  return ['understand', 'exam', 'coursework', 'idea'].includes(String(row.kind)) &&
    ['todo', 'doing', 'done'].includes(String(row.status)) &&
    ['auto', 'zh', 'en'].includes(String(row.explanation_language)) &&
    ['auto', 'zh', 'en'].includes(String(row.output_language)) &&
    ['unverified', 'assisted', 'independent', 'needs_review'].includes(String(row.evidence_state))
}

export function readTaskDraft(account: string | null, taskId: string, workspaceId: string, savedDeadline = ''): LearnerTaskDraftRecord | null {
  if (!account) return null
  try {
    const raw = browserStorage.readRaw('session', key(account, taskId, workspaceId))
    if (!raw) return null
    const record: unknown = JSON.parse(raw)
    if (!record || typeof record !== 'object') return null
    const row = record as Partial<LearnerTaskDraftRecord>
    if (row.version !== 1 || row.account !== account || row.task_id !== taskId || row.workspace_id !== workspaceId || typeof row.base_updated_at !== 'string' || !validValues(row.values)) return null
    if (!validLocalDeadline(row.values.deadline)) row.values = { ...row.values, deadline: savedDeadline }
    return row as LearnerTaskDraftRecord
  } catch { return null }
}

export function writeTaskDraft(record: LearnerTaskDraftRecord): boolean {
  if (!record.account || !validValues(record.values)) return false
  return browserStorage.writeRaw('session', key(record.account, record.task_id, record.workspace_id), JSON.stringify(record))
}

export function clearTaskDraft(account: string | null, taskId: string, workspaceId: string): void {
  if (account) browserStorage.removeRaw('session', key(account, taskId, workspaceId))
}

export interface CourseWorkDraftRecord {
  version: 1
  account: string
  task_id: string
  workspace_id: string
  task_updated_at: string
  text: string
}

const COURSEWORK_TEXT_LIMIT = 80000

function courseWorkKey(account: string, taskId: string, workspaceId: string) {
  return `learner-studio.course-work-draft.v1:${encodeURIComponent(account)}:${encodeURIComponent(workspaceId)}:${encodeURIComponent(taskId)}`
}

function validRecord(record: unknown, account: string, taskId: string, workspaceId: string): record is CourseWorkDraftRecord {
  if (!record || typeof record !== 'object') return false
  const row = record as Partial<CourseWorkDraftRecord>
  return row.version === 1 && row.account === account && row.task_id === taskId && row.workspace_id === workspaceId &&
    typeof row.task_updated_at === 'string' && typeof row.text === 'string' && row.text.length <= COURSEWORK_TEXT_LIMIT
}

export function readCourseWorkDraft(account: string | null, taskId: string, workspaceId: string): CourseWorkDraftRecord | null {
  if (!account) return null
  try {
    const raw = browserStorage.readRaw('session', courseWorkKey(account, taskId, workspaceId))
    if (!raw) return null
    const record: unknown = JSON.parse(raw)
    return validRecord(record, account, taskId, workspaceId) ? record : null
  } catch { return null }
}

export function writeCourseWorkDraft(record: CourseWorkDraftRecord): boolean {
  if (!record.account || !validRecord(record, record.account, record.task_id, record.workspace_id)) return false
  return browserStorage.writeRaw('session', courseWorkKey(record.account, record.task_id, record.workspace_id), JSON.stringify(record))
}

export function clearCourseWorkDraft(account: string | null, taskId: string, workspaceId: string): void {
  if (account) browserStorage.removeRaw('session', courseWorkKey(account, taskId, workspaceId))
}
