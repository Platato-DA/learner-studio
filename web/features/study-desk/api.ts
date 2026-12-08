import { apiFetch } from '@/lib/api'
import { scopedUrl } from '@/lib/workspace-scope'

export interface LibrarySummary {
  id: string
  title: string
  owner: { kind: 'course' | 'topic' | 'knowledge_base' | 'notebook'; id: string }
  status: string
  standalone?: boolean
  counts?: { sources?: number }
}

export interface LibrarySource {
  key: string
  kind: string
  ref_id: string
  label: string
  qa_ready: boolean
  qa_scope: string
  qa_reason?: string
  ref: { course_id?: string; material_id?: string; version?: string; url?: string; notebook_id?: string; kb_ref?: string }
  detail?: {
    status?: string
    reason?: string
    page_kind?: 'page' | 'slide' | 'block'
    page_count?: number
    owner?: { name: string }
    book_id?: string
  }
}

export type LibraryNote = {
  id: string; title: string; output?: string; summary?: string; created_at?: number; revision?: number
  citations: LibraryCitation[]
  metadata?: { answer_segments?: unknown; course_citations?: unknown; original_answer_course_citations?: unknown; edited_answer?: boolean }
}
export type LibraryNotebook = { notebook_id: string | null; records: LibraryNote[]; unreadable?: boolean }

export interface LibraryLink {
  id: string
  url: string
  label: string
  status: string
  readable: boolean
  error?: string
  body_state?: string
}

export interface LibraryView {
  library: LibrarySummary
  sources: LibrarySource[]
  links: LibraryLink[]
  related: { kind: string; ref_id: string; label?: string }[]
}

export interface LibraryConversationRow {
  session_id: string
  title: string
  binding: 'study_library' | 'course'
}

export interface LibraryCitation {
  id?: string
  kind: string
  title: string
  scope?: 'library' | 'web'
  quote?: string
  source_key?: string
  url?: string
  point_id?: string
  material_id?: string
  version?: string
  file?: string
  digest?: string
  record_id?: string
  revision?: string
  locator?: { kind: string; page?: number; label?: string; url?: string; record_id?: string; file?: string; digest?: string }
}

export interface LocatedCitation {
  status: string
  reason?: string
  locator?: LibraryCitation['locator']
  citation?: LibraryCitation & { quote?: string }
}

export class StudyRequestError extends Error {
  /** Stable machine code when the server returned structured detail. */
  readonly code?: string
  /** String/number parameters from that structured detail (for example `suffix`). */
  readonly details?: Record<string, string | number>

  constructor(
    message: string,
    readonly status: number,
    options: { code?: string; details?: Record<string, string | number> } = {},
  ) {
    super(message)
    this.code = options.code
    this.details = options.details
  }
}

export async function studyRequest<T>(path: string, workspace: string, body?: object, signal?: AbortSignal): Promise<T> {
  const upload = body instanceof FormData
  const response = await apiFetch(scopedUrl(path, workspace), {
    cache: 'no-store',
    signal,
    ...(body ? {
      method: 'POST',
      headers: upload ? undefined : { 'Content-Type': 'application/json' },
      body: upload ? body : JSON.stringify(body),
    } : {}),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const rawDetail = data && typeof data === 'object'
      ? (data as { detail?: unknown }).detail
      : undefined
    const detailObject = rawDetail && typeof rawDetail === 'object'
      ? rawDetail as { code?: unknown; message?: unknown } & Record<string, unknown>
      : null
    const rawCode = detailObject?.reason_code ?? detailObject?.code
    const structuredCode = typeof rawCode === 'string' ? rawCode : undefined
    const structured = structuredCode !== undefined ? detailObject : null
    const detail = typeof rawDetail === 'string'
      ? rawDetail
      : typeof detailObject?.message === 'string'
        ? detailObject.message
        : ''
    const details: Record<string, string | number> = {}
    if (structured) {
      for (const [key, value] of Object.entries(structured)) {
        if (key === 'code' || key === 'message') continue
        if (typeof value === 'string' || typeof value === 'number') details[key] = value
      }
    }
    throw new StudyRequestError(detail || `Request failed (${response.status})`, response.status, {
      code: structured ? structuredCode : undefined,
      details: structured && Object.keys(details).length ? details : undefined,
    })
  }
  if (data === null) throw new Error('The server returned an unreadable response.')
  return data as T
}

export const studyLibraryApi = (id?: string) => `/api/study-libraries${id ? `/${encodeURIComponent(id)}` : ''}`

export function libraryMaterialPath(library: string, material: string, source: string, version: string | undefined, suffix = '') {
  const query = new URLSearchParams({ source })
  if (version) query.set('version', version)
  return `${studyLibraryApi(library)}/materials/${encodeURIComponent(material)}${suffix}?${query}`
}

export function listStudyLibraries(workspace: string, signal?: AbortSignal) {
  return studyRequest<{ libraries: LibrarySummary[] }>(studyLibraryApi(), workspace, undefined, signal)
}

export function locateLibraryCitation(library: string, citation: LibraryCitation, workspace: string, signal: AbortSignal) {
  const query = new URLSearchParams({ source: citation.source_key || '' })
  for (const field of ['point_id', 'material_id', 'version', 'record_id', 'revision', 'file', 'digest'] as const) {
    if (citation[field]) query.set(field, String(citation[field]))
  }
  if (citation.locator?.kind === 'document' || citation.kind === 'knowledge_base') {
    const file = citation.file || citation.locator?.file
    const digest = citation.digest || citation.locator?.digest || citation.version
    if (file) query.set('file', file)
    if (digest) query.set('digest', digest)
  }
  const page = citation.locator?.kind === 'document' && citation.locator.page === 0
    ? 1 : Number(citation.locator?.page)
  if (Number.isSafeInteger(page) && page > 0) query.set('page', String(page))
  return studyRequest<LocatedCitation>(`${studyLibraryApi(library)}/locate?${query}`, workspace, undefined, signal)
}

export function libraryKindLabel(library: LibrarySummary, copy: (zh: string, en: string) => string) {
  switch (library.owner.kind) {
    case 'course': return copy('课程', 'Course')
    case 'knowledge_base': return copy('知识库', 'Knowledge base')
    case 'notebook': return copy('笔记本', 'Notebook')
    case 'topic': return copy('独立主题', 'Independent topic')
  }
}
