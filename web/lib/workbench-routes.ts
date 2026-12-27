import type { StudyTarget } from './workbench-entry'
import { questionDraftSlot } from './learner-composer'
import { courseWorkbenchHref, studyLibraryHref } from './study-desk-routes'
import { courseScope, scopedCourseId, studioConversationHref, studioReturnPath } from './studio-conversation'
import { scopedUrl } from './workspace-scope'

export function deskConversationHref(library: string, workspace: string, sessionId: string, returnTo?: string) {
  const course = scopedCourseId(library)
  if (!course) return studyLibraryHref(library, workspace, sessionId)
  return courseWorkbenchHref(course, workspace, sessionId) + (returnTo ? '&return=' + encodeURIComponent(returnTo) : '')
}

export function matchesWorkspace(query: URLSearchParams, workspace: string) {
  const values = [...query.getAll('dt_workspace'), ...query.getAll('workspace')]
  return !values.length || (values.length === 1 && values[0] === workspace)
}

export function deskDraftSlot(library: string, session: string, draft: string | null) {
  const slot = questionDraftSlot(draft)
  return `study-desk:${library}:${session}${slot ?? ''}`
}

function single(query: URLSearchParams, key: string) {
  const values = query.getAll(key)
  return values.length === 1 && values[0].trim() ? values[0] : undefined
}

export function positiveParam(query: URLSearchParams, key: string) {
  const value = single(query, key)
  return value && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : undefined
}

function copySource(query: URLSearchParams, target: URLSearchParams) {
  for (const field of ['material', 'version', 'point', 'citation']) {
    const value = single(query, field)
    if (value) target.set(field, value)
  }
  const page = positiveParam(query, 'page')
  if (page) target.set('page', String(page))
}

/** A consumed conversation/answer must not trigger another resume on Back. */
export function courseReturnHref(courseId: string, workspace: string, query: URLSearchParams, hash: string) {
  const path = new URL('/courses/' + encodeURIComponent(courseId), 'http://localhost')
  copySource(query, path.searchParams)
  path.hash = hash
  return scopedUrl(path.pathname + path.search + path.hash, workspace)
}

export function courseSourceHref(target: Extract<StudyTarget, { kind: 'page' }>, workspace: string) {
  const query = new URLSearchParams({ material: target.materialId, version: target.version, page: String(target.page) })
  const returnTo = courseReturnHref(target.courseId, workspace, query, '#materials')
  return studioConversationHref({ workspace, scope: courseScope(target.courseId), returnTo }) + '&bench=source&' + query
}

/** After shouldWriteStudioSessionUrl passes, replace with this URL using the existing history.state. */
export function firstSessionHref(current: string, workspace: string, scope: string, sessionId: string): string | null {
  const url = new URL(current, 'http://localhost')
  const query = url.searchParams
  if (!sessionId || !['/chat', '/studio'].includes(url.pathname) || query.has('conversation') ||
      !matchesWorkspace(query, workspace)) return null
  const returnTo = workbenchReturnHref(query, workspace)
  const path = studioConversationHref({
    workspace, scope, sessionId, embedded: url.pathname === '/studio',
    taskId: single(query, 'task'), card: single(query, 'card'), returnTo,
  })
  const result = new URL(path, url.origin)
  if (scopedCourseId(scope) && query.get('scope') === scope && single(query, 'bench') === 'source') {
    result.searchParams.set('bench', 'source')
    copySource(query, result.searchParams)
  }
  const draft = single(query, 'draft')
  if (draft && questionDraftSlot(draft)) result.searchParams.set('draft', draft)
  return result.pathname + result.search + url.hash
}

export function workbenchReturnHref(query: URLSearchParams, workspace: string, courseId?: string) {
  const back = studioReturnPath(single(query, 'return') ?? null)
  if (!back) return undefined
  const target = new URL(back, 'http://localhost')
  if (courseId && target.pathname !== '/courses/' + encodeURIComponent(courseId)) return undefined
  target.searchParams.delete('conversation')
  target.searchParams.delete('answer')
  return scopedUrl(target.pathname + target.search + target.hash, workspace)
}
