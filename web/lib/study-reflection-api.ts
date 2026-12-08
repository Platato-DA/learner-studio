import { scopedUrl, activeWorkspaceId } from '@/lib/workspace-scope'
import { requestJson, requestVoid } from '@/shared/api/client'

export type SubjectFamily = 'general' | 'stem' | 'humanities'
export type TeachingStyle = 'explain' | 'hint' | 'independent' | 'socratic' | 'exam' | 'feynman'
export type MistakeReason = 'concept' | 'condition' | 'calculation' | 'unit' | 'interpretation'
export type LocalLanguage = 'zh' | 'en'

export interface ReflectionSuggestion {
  id: string
  reason: MistakeReason
  count: number
  subject_family: SubjectFamily
  text: Record<LocalLanguage, string>
}

export interface MistakeTag {
  attempt_key: string
  course_name: string
  date: string
  answer: string
  expected: string
  reason: MistakeReason | null
}

export interface Retrospective {
  week_start: string
  week_end: string
  timezone: string
  days: { date: string; answers: number; reviews: number }[]
  activity_dates: string[]
  independent_cleared: number
  independent_attempts: number
  assisted_attempts: number
  unknown_conditions: number
  review_count: number
  due_plan_items: number
  completed_plan_items: number
  coverage: { course_id: string; course_name: string; covered: number; total: number }[]
  reasons: { reason: MistakeReason; count: number }[]
  untagged_mistakes: number
  mistakes: MistakeTag[]
  suggestions: ReflectionSuggestion[]
}

export interface StudyMethodCard {
  id: string
  text: string
  subject_family: SubjectFamily
  created_at: string
  updated_at: string
  revision: number
  evidence: {
    suggestion_id: string
    week_start: string
    reason: MistakeReason
    count: number
  } | null
}

export interface StudyMethods {
  teaching_style: TeachingStyle
  cards: StudyMethodCard[]
}

const root = '/api/learner'
const methods = `${root}/study-methods`
const review = `${root}/retrospective`
const timezone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

function write(method: 'POST' | 'PUT', body: object): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export function getStudyActivity(
  start: string,
  end: string,
  signal?: AbortSignal,
  workspaceId = activeWorkspaceId()
) {
  const query = new URLSearchParams({ start, end, timezone: timezone() })
  return requestJson<{ activity_dates: string[] }>(
    scopedUrl(`${root}/study-activity?${query}`, workspaceId),
    { signal, cache: 'no-store' }
  )
}

export function getRetrospective(
  week: string | null,
  signal?: AbortSignal,
  workspaceId = activeWorkspaceId()
) {
  const query = new URLSearchParams({ timezone: timezone() })
  if (week) query.set('week', week)
  return requestJson<Retrospective>(scopedUrl(`${review}?${query}`, workspaceId), {
    signal,
    cache: 'no-store',
  })
}

export function tagStudyMistake(
  attemptKey: string,
  reason: MistakeReason,
  period: Retrospective,
  workspaceId = activeWorkspaceId()
) {
  return requestVoid(
    scopedUrl(`${review}/reasons/${encodeURIComponent(attemptKey)}`, workspaceId),
    write('PUT', {
      reason,
      week: period.week_start,
      timezone: period.timezone,
    })
  )
}

export function phrasedStudySuggestion(
  id: string,
  period: Retrospective,
  language: LocalLanguage,
  workspaceId = activeWorkspaceId()
) {
  return requestJson<{ text: string; source: 'local' | 'ai' }>(
    scopedUrl(`${review}/suggestions/${encodeURIComponent(id)}/phrase`, workspaceId),
    write('POST', { week: period.week_start, timezone: period.timezone, language })
  )
}

export function adoptStudySuggestion(
  id: string,
  text: string,
  period: Retrospective,
  language: LocalLanguage,
  workspaceId = activeWorkspaceId()
) {
  return requestJson<StudyMethodCard>(
    scopedUrl(`${review}/suggestions/${encodeURIComponent(id)}/adopt`, workspaceId),
    write('POST', {
      week: period.week_start,
      timezone: period.timezone,
      language,
      text,
      confirmed: true,
    })
  )
}

export function getStudyMethods(signal?: AbortSignal) {
  return requestJson<StudyMethods>(methods, { signal, cache: 'no-store', scope: 'settings' })
}

export function saveTeachingStyle(teaching_style: TeachingStyle) {
  return requestJson<StudyMethods>(methods, write('PUT', { teaching_style }))
}

export function createStudyMethod(text: string, subject_family: SubjectFamily) {
  return requestJson<StudyMethodCard>(`${methods}/cards`, write('POST', { text, subject_family }))
}

export function editStudyMethod(
  card: StudyMethodCard,
  text: string,
  subject_family: SubjectFamily
) {
  return requestJson<StudyMethodCard>(
    `${methods}/cards/${encodeURIComponent(card.id)}`,
    write('PUT', { text, subject_family, revision: card.revision })
  )
}

export function deleteStudyMethod(card: StudyMethodCard) {
  return requestVoid(`${methods}/cards/${encodeURIComponent(card.id)}?revision=${card.revision}`, {
    method: 'DELETE',
  })
}

export function studyMethodExportHref(format: 'skill' | 'markdown') {
  return scopedUrl(`${methods}/export?format=${format}`)
}
