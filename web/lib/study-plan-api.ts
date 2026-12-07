import { apiFetch, apiUrl } from '@/lib/api'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { publishTaskBoard, type TaskBoard } from '@/lib/task-board-api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'

export interface PlanExam {
  unit_id: string
  title: string
  date: string
  days: number
}

export interface PlanItem {
  point_id: string
  material_id: string
  title: string
  page: number
  page_kind: string
  unit_id: string | null
  unit_title: string | null
  weight: number | null
  mastery: number | null
  priority: number
  reason: string
  diagnosis: 'undiagnosed' | 'claimed' | 'evidenced'
  minutes: number
  due: string
}

export interface StudyPlan {
  course_id: string
  course_name: string
  generated_at: string
  /** Content digest; confirming expects the plan this version identifies. */
  plan_version: string
  timezone: string
  exam: PlanExam | null
  basis: { has_syllabus: boolean; has_weights: boolean; has_mastery: boolean }
  items: PlanItem[]
  notes: string[]
}

export async function getStudyPlan(
  courseId: string,
  dailyMinutes?: number,
  workspaceId = activeWorkspaceId(),
  signal?: AbortSignal
): Promise<StudyPlan> {
  const query = new URLSearchParams({
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
  })
  if (dailyMinutes) query.set('daily_minutes', String(dailyMinutes))
  const suffix = query.toString() ? `?${query.toString()}` : ''
  const response = await apiFetch(
    scopedUrl(`/api/learner/study-plan/${encodeURIComponent(courseId)}${suffix}`, workspaceId),
    { cache: 'no-store', signal }
  )
  if (!response.ok) {
    throw new Error(`Study plan request failed (${response.status})`)
  }
  return response.json()
}

export function studyPlanCalendarUrl(courseId: string, workspaceId = activeWorkspaceId()): string {
  const query = new URLSearchParams({
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
  })
  return scopedUrl(
    `/api/learner/study-plan/${encodeURIComponent(courseId)}/calendar.ics?${query.toString()}`,
    workspaceId
  )
}

export interface ConfirmPlanResult {
  board: TaskBoard
  plan_version: string
  created_card_ids: string[]
  existing_card_ids: string[]
  /** Existing open cards whose confirmed deadline changed in this write. */
  updated_card_ids?: string[]
}

export type PlanDueOverride = Pick<PlanItem, 'material_id' | 'point_id' | 'due'>

/**
 * Confirm the reviewed plan into task-board cards. The server refuses a plan
 * that changed since it was read with `409 plan_changed`; the caller refetches
 * rather than retrying the same version.
 */
export async function confirmStudyPlan(
  courseId: string,
  input: {
    expected_plan_version: string
    limit?: number
    workspace_id?: string
    tz?: string
    daily_minutes?: number
    due_overrides?: PlanDueOverride[]
  }
): Promise<ConfirmPlanResult> {
  const epoch = recoveryPrincipalEpoch()
  const response = await apiFetch(
    input.workspace_id === undefined
      ? apiUrl(`/api/learner/study-plan/${encodeURIComponent(courseId)}/confirm`)
      : scopedUrl(
          `/api/learner/study-plan/${encodeURIComponent(courseId)}/confirm`,
          input.workspace_id
        ),
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected_plan_version: input.expected_plan_version,
        limit: input.limit ?? 3,
        workspace_id: input.workspace_id ?? '',
        tz: input.tz ?? 'UTC',
        ...(input.daily_minutes !== undefined ? { daily_minutes: input.daily_minutes } : {}),
        ...(input.due_overrides?.length ? { due_overrides: input.due_overrides } : {}),
      }),
    }
  )
  if (!response.ok) {
    const detail = await response
      .json()
      .then(data => String(data?.detail ?? ''))
      .catch(() => '')
    const error = new Error(detail || `Plan confirm failed (${response.status})`) as Error & {
      status?: number
      code?: string
    }
    error.status = response.status
    error.code = detail
    throw error
  }
  const result: ConfirmPlanResult = await response.json()
  if (epoch !== recoveryPrincipalEpoch()) throw new Error('The account changed during confirmation')
  if (result.board) publishTaskBoard(result.board)
  return result
}
