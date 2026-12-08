import type { ChatEventLike } from './course-citations'

export type StudyOutcome = 'material_unreadable' | 'no_evidence' | 'unverified_answer' | 'needs_scope' | 'model_error'

const outcomes = new Set<StudyOutcome>(['material_unreadable', 'no_evidence', 'unverified_answer', 'needs_scope', 'model_error'])

/** Replay and live result envelopes carry the same disposition at either metadata level. */
export function studyOutcome(events: ChatEventLike[]): StudyOutcome | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const { type, metadata } = events[i]
    if (type !== 'result' || !metadata) continue
    const inner = metadata.metadata as Record<string, unknown> | undefined
    const kind = (metadata.outcome_kind || inner?.outcome_kind) as StudyOutcome
    if (outcomes.has(kind)) return kind
    if (metadata.agenda_view === 'choose_course') return 'needs_scope'
    const grounding = (metadata.course_citations || inner?.course_citations) as Record<string, unknown> | undefined
    if (grounding?.gap === 'no_evidence' || grounding?.status === 'no_evidence' || metadata.status === 'no_evidence') return 'no_evidence'
    if (grounding?.status === 'unverified' || metadata.status === 'unverified') return 'unverified_answer'
  }
  return null
}
