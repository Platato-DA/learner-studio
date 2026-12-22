import { scopedUrl } from '@/lib/workspace-scope'
import type { LearnerEvidenceState, LearnerTaskKind, LearnerTaskLanguage, SessionTaskLinks, TaskBoard, TaskCard } from '@/lib/task-board-api'

export const LEARNER_TASK_KINDS: readonly LearnerTaskKind[] = ['understand', 'exam', 'coursework']

export type LearnerTask = TaskCard & {
  kind: LearnerTaskKind
  course_id: string
  due_at: string | null
  next_action: string
  artifact: string
  explanation_language: LearnerTaskLanguage
  output_language: LearnerTaskLanguage
  evidence_state: LearnerEvidenceState
}

export function normalizeLearnerTask(task: TaskCard): LearnerTask {
  return {
    ...task,
    kind: task.kind ?? 'understand',
    course_id: task.course_id ?? '',
    due_at: task.due_at ?? null,
    next_action: task.next_action ?? '',
    artifact: task.artifact ?? '',
    explanation_language: task.explanation_language ?? 'auto',
    output_language: task.output_language ?? 'auto',
    evidence_state: task.evidence_state ?? 'unverified',
  }
}

function matchingTaskLinks(task: TaskCard, sessionLinks: SessionTaskLinks[]) {
  return sessionLinks.filter(link => link.task_ids.includes(task.id) && link.workspace_id === (task.workspace_id ?? ''))
}

export function learnerTaskChatHref(task: TaskCard, sessionLinks: SessionTaskLinks[] = []): string {
  const linked = matchingTaskLinks(task, sessionLinks).at(-1)
  if (linked) return scopedUrl(`/chat/${encodeURIComponent(linked.session_id)}`, linked.workspace_id)
  const params = new URLSearchParams({ task: task.id, capability: 'chat' })
  if (task.course_id) params.set('course', task.course_id)
  return scopedUrl(`/chat?${params}`, task.workspace_id ?? '')
}

export function createdLearnerTask(before: TaskBoard | null, after: TaskBoard): TaskCard | undefined {
  if (after.created_card_id) return after.cards.find(task => task.id === after.created_card_id)
  const known = new Set(before?.cards.map(task => task.id) ?? [])
  const added = after.cards.filter(task => !known.has(task.id))
  return added.length === 1 ? added[0] : undefined
}

export function localDeadlineValue(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** Local calendar fields must round-trip, including DST gaps and impossible dates. */
export function validLocalDeadline(value: string): boolean {
  if (value === '') return true
  if (!/^(20\d{2}|2100)-\d{2}-\d{2}(T\d{2}:\d{2})?$/.test(value)) return false
  const local = value.length === 10 ? value + 'T23:59' : value
  const date = new Date(local)
  return Number.isFinite(date.getTime()) && localDeadlineValue(date.toISOString()) === local
}

/** Why a deadline entry is unusable, so the form can name the real problem. */
export function localDeadlineIssue(value: string, badInput = false): 'invalid_day' | 'year_range' | '' {
  if (badInput) return 'invalid_day'
  if (value === '' || validLocalDeadline(value)) return ''
  const year = /^(\d{4})-\d{2}-\d{2}/.exec(value)?.[1]
  return year && (Number(year) < 2000 || Number(year) > 2100) ? 'year_range' : 'invalid_day'
}

export function deadlineToIso(value: string): string | null {
  if (!validLocalDeadline(value)) throw new Error('Invalid deadline')
  if (!value) return null
  const local = value.length === 10 ? value + 'T23:59' : value
  const date = new Date(local)
  // At the endpoints, preserve the entered local year when the UTC day differs.
  if (date.getUTCFullYear() < 2000 || date.getUTCFullYear() > 2100) {
    const offset = -date.getTimezoneOffset()
    const units = (n: number) => String(n).padStart(2, '0')
    return local + (offset < 0 ? '-' : '+') + units(Math.floor(Math.abs(offset) / 60)) + ':' + units(Math.abs(offset) % 60)
  }
  return date.toISOString()
}

export function orderedLearnerTasks(cards: TaskCard[]): LearnerTask[] {
  const rank = { doing: 0, todo: 1, done: 2 }
  return cards.filter(card => !card.archived && card.kind !== 'idea').map(normalizeLearnerTask).sort((a, b) => {
    const status = rank[a.status] - rank[b.status]
    if (status) return status
    const dueA = a.due_at ? Date.parse(a.due_at) : Number.POSITIVE_INFINITY
    const dueB = b.due_at ? Date.parse(b.due_at) : Number.POSITIVE_INFINITY
    if (dueA !== dueB) return dueA - dueB
    return Date.parse(b.updated_at) - Date.parse(a.updated_at)
  })
}
