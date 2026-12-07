import { apiFetch } from '@/shared/api/client'
import { scopedUrl } from '@/lib/workspace-scope'
import type { EvidenceReading, PageKind } from '@/lib/course-materials-api'

export type AnalysisMode = 'argument' | 'legal_case' | 'business_case' | 'compare'

export interface SourcePage {
  page: number
  text: string
  characters: number
  offset: number
  next_offset: number | null
  parsed_limit: boolean
}

export interface AnalysisReference {
  point_id: string
  material_id: string
  filename: string
  page: number
  page_kind: PageKind
  version: string
}

export interface SourceAnalysis {
  concepts: string[]
  fields: { key: string; text: string | null; references: AnalysisReference[] }[]
  next: { page: number; offset: number } | null
  external_literature: 'unverified'
}

export interface DraftFeedbackRow {
  criterion: string
  excerpt: string | null
  observation: string | null
  next_step: string | null
  /** Normalised formative score, 0..1. Optional only for compatibility with older servers. */
  score?: number
  /** Criterion weight/maximum points; the server defaults every criterion to 1. */
  weight?: number
  score_basis?: 'model' | 'fallback_partial' | 'insufficient_evidence'
}

export interface DraftFeedbackSummary {
  /** Weighted points earned, out of max_score. */
  score: number
  max_score: number
  /** Weighted score normalised to 0..1. */
  normalized_score: number
  weaknesses: {
    criterion_index: number
    criterion: string
    score: number
    weight: number
    reason: 'insufficient_evidence' | 'below_threshold'
  }[]
}

export interface DraftFeedback {
  revision: string
  feedback: DraftFeedbackRow[]
  summary?: DraftFeedbackSummary
}

export class HumanitiesRequestError extends Error {
  constructor(readonly status: number) {
    super(`Study request failed (${status})`)
  }
}

async function request<T>(path: string, workspace: string, signal: AbortSignal, body?: object): Promise<T> {
  const response = await apiFetch(scopedUrl(path, workspace), {
    signal,
    cache: 'no-store',
    ...(body && {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) throw new HumanitiesRequestError(response.status)
  return response.json() as Promise<T>
}

const coursePath = (course: string) => `/api/courses/${encodeURIComponent(course)}`

export function readSourcePage(course: string, material: string, version: string, page: number, offset: number, workspace: string, signal: AbortSignal) {
  const query = new URLSearchParams({ version, page: String(page), offset: String(offset) })
  return request<SourcePage>(`${coursePath(course)}/humanities/${encodeURIComponent(material)}/reading?${query}`, workspace, signal)
}

export function readHumanitiesReference(course: string, ref: AnalysisReference, workspace: string, signal: AbortSignal) {
  return request<EvidenceReading>(
    `${coursePath(course)}/points/${encodeURIComponent(ref.point_id)}/evidence?version=${encodeURIComponent(ref.version)}`,
    workspace, signal,
  )
}

export function analyzeSource(course: string, input: {
  material_id: string; version: string; page: number; offset: number
  mode: AnalysisMode; focus: string; concepts: string[]; language: 'en' | 'zh'
}, workspace: string, signal: AbortSignal) {
  return request<SourceAnalysis>(`${coursePath(course)}/humanities/analysis`, workspace, signal, input)
}

export function requestDraftFeedback(course: string, task: string, input: {
  revision: string; section_id: string; rubric: string[]; language: 'en' | 'zh'
}, workspace: string, signal: AbortSignal) {
  return request<DraftFeedback>(
    `/api/learner/course-work/${encodeURIComponent(course)}/${encodeURIComponent(task)}/feedback`,
    workspace, signal, input,
  )
}
