import { apiFetch, apiUrl } from '@/lib/api'

export type CourseWorkGateReason = 'no_baseline' | 'empty_draft' | 'no_change' | 'changed' | 'baseline_unverified'
export type CourseWorkBaselineState = 'current' | 'recovered' | 'unverified'
export type CourseWorkPageKind = 'page' | 'slide' | 'block'
export type CourseWorkOrigin = 'learner' | 'agent_confirmed' | 'legacy' | 'agent_baseline'

export interface CourseWorkGate {
  reason: CourseWorkGateReason
  requires_confirmation: boolean
  changed_sections: string[]
  unchanged_sections: string[]
  changed_characters: number
}

export interface CourseWorkEvidence {
  point_id: string
  title: string
  filename: string
  page: number
  page_kind: CourseWorkPageKind
  quote: string
  stale: boolean
  reason: string
}

export interface CourseWorkOutlineSection {
  id: string
  title: string
  intent: string
  body: string
  point_ids: string[]
  evidence: CourseWorkEvidence[]
}

export interface CourseWorkNote {
  code: 'no_courseware' | 'no_points' | 'no_requirements' | 'stale_points' | 'unquoted_points' | 'stale_quotes'
  count: number | null
}

export interface CourseWorkOutline {
  course_id: string
  course_name: string
  task_id: string
  task_title: string
  language: 'en' | 'zh'
  sections: CourseWorkOutlineSection[]
  notes: CourseWorkNote[]
}

export interface CourseWorkVersion {
  version: number
  artifact: string
  created_at: string
  /** Null only for the version-0 placeholder of a blank card with no stored draft row. */
  origin: CourseWorkOrigin | null
}

export interface CourseWorkVersionReference {
  version: number
  created_at: string
  origin: CourseWorkOrigin
}

export interface CourseWorkDraftSection {
  id: string
  title: string
  body: string
}

export interface CourseWorkSubmission {
  version: number
  submitted_at: string
  changed_sections: string[]
  changed_characters: number
  baseline_version?: number | null
}

export interface CourseWorkState {
  course_id: string
  course_name: string
  task_id: string
  task_title: string
  task_updated_at: string
  language: 'en' | 'zh'
  baseline: CourseWorkVersion | null
  baseline_state?: CourseWorkBaselineState
  draft: CourseWorkVersion
  versions: CourseWorkVersionReference[]
  sections: CourseWorkDraftSection[]
  gate: CourseWorkGate
  submission: CourseWorkSubmission | null
  outline: CourseWorkOutline | null
  baseline_version?: number
  working_version?: number
  replayed?: boolean
}

export interface CourseWorkHistoryItem {
  version: number
  origin: CourseWorkOrigin
  created_at: string
  summary: 'baseline' | 'working_copy' | 'edited' | 'formatting_only' | 'cleared' | 'confirmed_suggestion' | 'legacy'
  sections_changed: string[]
  changed_characters: number
  submitted?: boolean
}

export interface CourseWorkHistory {
  course_id: string
  task_id: string
  baseline_version: number | null
  baseline_state?: CourseWorkBaselineState
  working_version: number
  submission_version?: number | null
  items: CourseWorkHistoryItem[]
}

export interface CourseWorkExport {
  filename: string
  markdown: string
}

/** A refusal the service named: the reason code is what the UI switches on. */
export class CourseWorkError extends Error {
  constructor(readonly status: number, readonly reason: string, readonly gate: CourseWorkGate | null = null) {
    super(reason)
    this.name = 'CourseWorkError'
  }
}

function path(courseId: string, taskId: string, suffix = ''): string {
  return `/api/learner/course-work/${encodeURIComponent(courseId)}/${encodeURIComponent(taskId)}${suffix}`
}

async function failure(response: Response): Promise<CourseWorkError> {
  const body = await response.json().catch(() => null)
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return new CourseWorkError(response.status, detail)
  const named = detail as { reason?: string; gate?: CourseWorkGate | null } | null
  return new CourseWorkError(response.status, named?.reason ?? 'request_failed', named?.gate ?? null)
}

async function request<T>(target: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetch(apiUrl(target), { cache: 'no-store', ...init })
  if (!response.ok) throw await failure(response)
  return (await response.json()) as T
}

export function getCourseWork(courseId: string, taskId: string, signal?: AbortSignal): Promise<CourseWorkState> {
  return request<CourseWorkState>(path(courseId, taskId), { signal })
}

export function startCourseWorkDraft(
  courseId: string,
  taskId: string,
  sections: string[],
  expectedUpdatedAt: string,
): Promise<CourseWorkState> {
  return request<CourseWorkState>(path(courseId, taskId, '/draft'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sections, expected_updated_at: expectedUpdatedAt }),
  })
}

export function saveCourseWorkDraft(
  courseId: string,
  taskId: string,
  artifact: string,
  expectedUpdatedAt: string,
): Promise<CourseWorkState> {
  return request<CourseWorkState>(path(courseId, taskId, '/draft'), {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ artifact, expected_updated_at: expectedUpdatedAt }),
  })
}

export function checkCourseWorkSubmit(courseId: string, taskId: string): Promise<CourseWorkGate & { task_updated_at: string; working_version: number; baseline_state?: CourseWorkBaselineState }> {
  return request(path(courseId, taskId, '/submit-check'), { method: 'POST' })
}

export function rebaseCourseWorkDraft(
  courseId: string,
  taskId: string,
  expectedUpdatedAt: string,
): Promise<CourseWorkState> {
  return request<CourseWorkState>(path(courseId, taskId, '/rebase'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ expected_updated_at: expectedUpdatedAt }),
  })
}

export function submitCourseWork(
  courseId: string,
  taskId: string,
  expectedUpdatedAt: string,
): Promise<{ submission: CourseWorkSubmission; replayed: boolean; gate: CourseWorkGate }> {
  return request(path(courseId, taskId, '/submit'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ expected_updated_at: expectedUpdatedAt, confirmed: true }),
  })
}

export function getCourseWorkHistory(
  courseId: string,
  taskId: string,
  signal?: AbortSignal,
): Promise<CourseWorkHistory> {
  return request<CourseWorkHistory>(path(courseId, taskId, '/history'), { signal })
}

export function exportCourseWork(
  courseId: string,
  taskId: string,
  signal?: AbortSignal,
): Promise<CourseWorkExport> {
  return apiFetch(apiUrl(path(courseId, taskId, '/export')), { cache: 'no-store', signal }).then(
    async response => {
      if (!response.ok) throw await failure(response)
      const disposition = response.headers.get('content-disposition') ?? ''
      const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)
      const plain = /filename="([^"]+)"/i.exec(disposition)
      let filename = plain?.[1] ?? 'coursework-draft.md'
      if (encoded) {
        try {
          filename = decodeURIComponent(encoded[1])
        } catch {
          filename = plain?.[1] ?? filename
        }
      }
      return { filename, markdown: await response.text() }
    },
  )
}
