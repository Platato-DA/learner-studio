import type { PageKind } from '@/lib/course-materials-api'

/**
 * The narrowest thing a citation needs from a stream event. `StreamEvent`
 * already satisfies it; keeping the shape local lets the message layer hand
 * over anything that carries `type` plus `metadata`.
 */
export type ChatEventLike = {
  type: string
  turn_id?: string
  metadata?: Record<string, unknown>
}

export type CourseCitation = {
  /** The knowledge point behind the passage. The quote is read back by this. */
  pointId: string
  title: string
  pageKind: PageKind
  page: number | null
  materialId: string
  version: string
  quote?: string
  label?: string
  filename?: string
}

export type NotebookCourseCitation = {
  course_id: string
  point_id: string
  title: string
  page_kind: PageKind
  page: number | null
  material_id: string
  version: string
  quote?: string
  label?: string
  filename?: string
}

export function courseCitationInstanceKey(
  sessionId: string | null | undefined,
  courseId: string | null | undefined,
  events: ChatEventLike[],
  answerId: number | string | undefined,
): string {
  const turnId = events.find((event) => asText(event.turn_id))?.turn_id
  return JSON.stringify([sessionId, courseId, turnId || answerId])
}

const PAGE_KINDS: readonly PageKind[] = ['page', 'slide', 'block']

function asText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function asPage(value: unknown): number | null {
  const page = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(page) && page > 0 ? Math.trunc(page) : null
}

/**
 * Where the server's verdict about a course answer rides on a result event.
 *
 * A capability result carries its own fields at the event's top level and its
 * annotations one level down, under the payload's `metadata`. Both are read
 * here so a turn looks the same whether it is streaming, settled in memory, or
 * replayed from the stored trace.
 */
function groundingOf(event: ChatEventLike): Record<string, unknown> | null {
  const meta = event.metadata
  if (!meta || typeof meta !== 'object') return null
  const record = meta as Record<string, unknown>
  const nested = record.metadata
  const candidates = [
    nested && typeof nested === 'object'
      ? (nested as Record<string, unknown>).course_citations
      : null,
    record.course_citations,
  ]
  for (const candidate of candidates) {
    if (candidate && typeof candidate === 'object') {
      return candidate as Record<string, unknown>
    }
  }
  return null
}

function asCitation(value: unknown): CourseCitation | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Record<string, unknown>
  const pointId = asText(row.point_id)
  if (!pointId) return null
  const kind = asText(row.page_kind) as PageKind
  return {
    pointId,
    title: asText(row.title) || asText(row.filename),
    pageKind: PAGE_KINDS.includes(kind) ? kind : 'page',
    page: asPage(row.page),
    materialId: asText(row.material_id),
    version: asText(row.version),
    ...(typeof row.quote === 'string' ? { quote: row.quote } : {}),
    ...(typeof row.label === 'string' ? { label: row.label } : {}),
    ...(typeof row.filename === 'string' ? { filename: row.filename } : {}),
  }
}

function courseCitations(rows: unknown[]) {
  const seen = new Map<string, CourseCitation>()
  for (const value of rows) {
    const citation = asCitation(value)
    if (citation && !seen.has(citation.pointId)) seen.set(citation.pointId, citation)
  }
  return [...seen.values()]
}

export type AnswerSegment = {
  text: string
  basis: 'verbatim' | 'source_excerpt' | 'model_interpretation' | 'model_derivation' | 'practice_exercise'
  citations: string[]
}

export type EvidenceLabels = { source: string; model: string; derivation?: string; practice?: string }
export const englishEvidenceLabels: EvidenceLabels = {
  source: 'Source excerpt',
  model: 'Model explanation',
  derivation: 'Model derivation (not source text)',
  practice: 'Practice exercise (model-written)',
}

/** Localized labels for the four evidence roles. */
export function courseEvidenceLabels(t: (key: string) => string): EvidenceLabels {
  return {
    source: t('Source excerpt'),
    model: t('Model explanation'),
    derivation: t('Model derivation (not source text)'),
    practice: t('Practice exercise (model-written)'),
  }
}

export function evidenceLabelFor(basis: AnswerSegment['basis'], labels: EvidenceLabels): string {
  if (basis === 'model_derivation') return labels.derivation ?? labels.model
  if (basis === 'practice_exercise') return labels.practice ?? labels.model
  return basis === 'model_interpretation' ? labels.model : labels.source
}

export function readAnswerSegments(rows: unknown): AnswerSegment[] {
  if (!Array.isArray(rows)) return []
  const segments: AnswerSegment[] = []
  for (const row of rows) {
    if (!row || typeof row.text !== 'string' || !row.text.trim()) continue
    if (!['verbatim', 'source_excerpt', 'model_interpretation', 'model_derivation', 'practice_exercise'].includes(row.basis)) continue
    const citations = Array.isArray(row.citations) ? row.citations.filter((id: unknown) => typeof id === 'string' && id.length > 0) : []
    if (citations.length) segments.push({ text: row.text, basis: row.basis, citations })
  }
  return segments
}

export function courseAnswerSegments(events: ChatEventLike[]): AnswerSegment[] {
  for (let i = events.length - 1; i >= 0; i--) {
    const event = events[i]
    if (event.type === 'result') {
      const report = groundingOf(event)
      if (report) {
        if (Array.isArray(report.answer_segments)) return readAnswerSegments(report.answer_segments)
        // Course results from before segment receipts retain their checked paragraphs.
        if (!Array.isArray(report.checks)) return []
        return readAnswerSegments(report.checks
          .filter(check => ['grounded', 'interpretation', 'derivation', 'practice'].includes(check?.kind))
          .map(check => ({ ...check, basis: check.reason || 'verbatim' })))
      }
      if (event.metadata?.completed === false) return []
    }
    if (event.type === 'content' && event.metadata?.course_grounding && Array.isArray(event.metadata.answer_segments)) {
      return readAnswerSegments(event.metadata.answer_segments)
    }
  }
  return []
}

export type AnswerEvidenceTextPart =
  | { kind: 'markdown'; text: string }
  | { kind: 'label'; label: string }

export type AnswerEvidenceLayout =
  | { kind: 'inline'; parts: AnswerEvidenceTextPart[] }
  | { kind: 'summary'; text: string; evidence: { phrase: string; label: string }[] }

type AnswerSegmentLabeling = {
  changes: { start: number; label: string }[]
  matched: { phrase: string; label: string }[]
  inline: boolean
}

function answerSegmentLabeling(text: string, segments: AnswerSegment[], labels: EvidenceLabels): AnswerSegmentLabeling {
  const changes: { start: number; label: string }[] = []
  const matched: { phrase: string; label: string }[] = []
  let cursor = 0
  for (const segment of segments) {
    const phrase = segment.text.trim()
    const start = text.indexOf(phrase, cursor)
    if (start < 0) continue
    const label = evidenceLabelFor(segment.basis, labels)
    if (label !== matched.at(-1)?.label) changes.push({ start, label })
    matched.push({ phrase, label })
    cursor = start + phrase.length
  }
  const plainBoundaries = changes.every(({ start }) => start === 0 || /\n[ \t]*\n$/.test(text.slice(0, start)))
  const structuredMarkdown = /^\s*(?:[|>]|[-+*]\s|\d+[.)]\s|`{3}|~{3})/m.test(text)
  return {
    changes,
    matched,
    inline: plainBoundaries && (!structuredMarkdown || (changes.length === 1 && changes[0].start === 0)),
  }
}

/**
 * The display form of evidence labels. Markdown export still uses
 * ``labelAnswerSegments``; chat and note surfaces render these blocks so a
 * label is a semantic element rather than source syntax that can leak onto
 * the screen while streaming or while the Markdown bundle is loading.
 */
export function answerEvidenceLayout(text: string, segments: AnswerSegment[], labels: EvidenceLabels): AnswerEvidenceLayout {
  const { changes, matched, inline } = answerSegmentLabeling(text, segments, labels)
  if (!changes.length) return { kind: 'inline', parts: [{ kind: 'markdown', text }] }
  // Reference-style links and footnotes are document-scoped: their definitions
  // often live after the final paragraph. Splitting the answer into separately
  // rendered Markdown parts would sever those references, so richer documents
  // use the same evidence key as structured Markdown instead.
  const documentScopedReferences = /^[ \t]{0,3}\[[^\]\n]+\]:/m.test(text)
  if (!inline || documentScopedReferences) return { kind: 'summary', text, evidence: matched }

  const parts: AnswerEvidenceTextPart[] = []
  let cursor = 0
  for (const { start, label } of changes) {
    if (start > cursor) parts.push({ kind: 'markdown', text: text.slice(cursor, start) })
    parts.push({ kind: 'label', label })
    cursor = start
  }
  if (cursor < text.length) parts.push({ kind: 'markdown', text: text.slice(cursor) })
  return { kind: 'inline', parts }
}

/** Keep the original Markdown intact when claims share a list, table or code block. */
export function labelAnswerSegments(text: string, segments: AnswerSegment[], labels: EvidenceLabels): string {
  const { changes, matched, inline } = answerSegmentLabeling(text, segments, labels)
  if (!changes.length) return text
  if (inline) {
    let result = text
    for (const { start, label } of [...changes].reverse()) result = result.slice(0, start) + '**' + label + '**\n\n' + result.slice(start)
    return result
  }
  const evidence = matched.map(({ phrase, label }) => {
    const flat = phrase.replace(/\s+/g, ' ')
    // An enclosing code span keeps symbols and links literal in the evidence key.
    const delimiter = '`'.repeat(Math.max(0, ...Array.from(flat.matchAll(/`+/g), match => match[0].length)) + 1)
    return '- **' + label + '** · ' + delimiter + ' ' + flat + ' ' + delimiter
  })
  return text + '\n\n' + evidence.join('\n')
}

/** Read only the verdict that settled this turn, never provisional tool snippets. */
export function courseHasInterpretations(events: ChatEventLike[]): boolean {
  return events.some(event => {
    const checks = event.type === 'result' && groundingOf(event)?.checks
    return Array.isArray(checks) && checks.some(check =>
      ['model_interpretation', 'model_derivation', 'practice_exercise'].includes(check?.reason))
  })
}

export function settledCourseEvidence(events: ChatEventLike[]) {
  for (const event of events) {
    if (event.type !== 'result') continue
    const record = groundingOf(event)
    if (!record || !Array.isArray(record.citations)) continue
    const citations = courseCitations(record.citations)
    const withheld = typeof record.withheld === 'number'
      ? record.withheld
      : Array.isArray(record.withheld_reasons) ? record.withheld_reasons.length : 0
    const partial = record.partial === true || withheld > 0 || record.notice === 'withheld_content'
    const segments = Array.isArray(record.answer_segments) ? readAnswerSegments(record.answer_segments) : []
    const allTeaching = segments.length > 0 && segments.every(segment =>
      segment.basis === 'model_derivation' || segment.basis === 'practice_exercise')
    const basis = record.knowledge_basis === 'general'
      ? 'general' as const
      : citations.length
        ? (partial ? 'partial' as const : allTeaching ? 'derived' as const : 'course' as const)
        : 'gap' as const
    return {
      courseId: asText(record.course_id),
      basis,
      citations,
    }
  }
  return null
}

/**
 * Every distinct course passage a turn cited, in citation order.
 *
 * `point_id` is what makes a chip openable: it names the knowledge point whose
 * quote the server can read back out of the original. A source without one is
 * a different kind of citation and is left to the surface that owns it rather
 * than shown as a chip that cannot open anything.
 *
 * The settled turn wins: after the answer is checked, the result event lists
 * exactly the passages the answer kept. A reload only carries that result, so
 * reading it here is what makes the chips survive a refresh instead of
 * emptying the row the reader had just watched fill in.
 */
export function collectCourseCitations(events: ChatEventLike[]): CourseCitation[] {
  const settled = settledCourseEvidence(events)
  if (settled) return settled.citations
  return courseCitations(events.flatMap(event => {
    const rows = event?.type === 'sources' ? event.metadata?.sources : null
    return Array.isArray(rows) ? rows : []
  }))
}

/**
 * What the server settled about a course answer, read off the result event:
 * the out-of-course sentences it kept apart from the answer, and the gap that
 * stopped it from answering in course terms (if any).
 */
export type CourseGrounding = {
  gap: string
  supplements: string[]
  withheld: number
  notice: string
}

export function collectCourseGrounding(events: ChatEventLike[]): CourseGrounding {
  const empty: CourseGrounding = { gap: '', supplements: [], withheld: 0, notice: '' }
  for (const event of events) {
    if (event?.type !== 'result') continue
    const record = groundingOf(event)
    if (!record) continue
    const gap = asText(record.gap)
    const supplements = Array.isArray(record.supplements)
      ? record.supplements.map(asText).filter(Boolean)
      : []
    const withheld = typeof record.withheld === 'number'
      ? record.withheld
      : Array.isArray(record.withheld_reasons) ? record.withheld_reasons.length : 0
    const notice = asText(record.notice) || (record.partial === true || withheld > 0 ? 'withheld_content' : '')
    if (gap || supplements.length > 0 || notice) return { gap, supplements, withheld, notice }
  }
  return empty
}

/** Keep only citations confirmed by the answer result, never text markers or draft sources. */
export function notebookCourseCitations(events: ChatEventLike[]): NotebookCourseCitation[] {
  const evidence = settledCourseEvidence(events)
  if (!evidence?.courseId || evidence.basis !== 'course') return []
  return evidence.citations.filter(citation => citation.materialId && citation.version).map(citation => ({
    course_id: evidence.courseId,
    point_id: citation.pointId,
    title: citation.title,
    page_kind: citation.pageKind,
    page: citation.page,
    material_id: citation.materialId,
    version: citation.version,
    ...(citation.quote !== undefined ? { quote: citation.quote } : {}),
    ...(citation.label !== undefined ? { label: citation.label } : {}),
    ...(citation.filename !== undefined ? { filename: citation.filename } : {}),
  }))
}

export function notebookCitationKey(source: NotebookCourseCitation) {
  return JSON.stringify([source.course_id, source.material_id, source.version, source.point_id, source.page])
}

export function savedCourseCitationGroups(value: unknown) {
  const groups = new Map<string, CourseCitation[]>()
  if (!Array.isArray(value)) return groups
  const seen = new Set<string>()
  for (const row of value) {
    const course = asText(row?.course_id)
    const citation = asCitation(row)
    if (!course || !citation?.materialId || !citation.version || citation.version.length > 64) continue
    const key = notebookCitationKey({
      course_id: course, point_id: citation.pointId, title: citation.title,
      page_kind: citation.pageKind, page: citation.page, material_id: citation.materialId, version: citation.version,
    })
    if (seen.has(key)) continue
    seen.add(key)
    const group = groups.get(course) ?? []
    group.push(citation)
    groups.set(course, group)
  }
  return groups
}
