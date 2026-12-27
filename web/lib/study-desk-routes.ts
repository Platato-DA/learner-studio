import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'

export const STUDY_DESK = '/study-desk'

const COURSE_LIBRARY_PREFIX = 'course:'

type QueryRecord = Record<string, string | string[] | undefined>

export function studyDeskQueryString(record: QueryRecord): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(record)) {
    if (Array.isArray(value)) {
      for (const item of value) query.append(key, item)
    } else if (typeof value === 'string') {
      query.append(key, value)
    }
  }
  return query.toString()
}

function withQuery(path: string, query: string): string {
  return `${path}${query ? `?${query}` : ''}`
}

export function studyDeskIndexRedirect(query: string): string {
  return withQuery('/courses', query)
}

/** Course libraries live on the course route; every other library keeps its direct study-desk URL. */
export function studyDeskCourseRedirect(libraryId: string, query: string): string | null {
  if (!libraryId.startsWith(COURSE_LIBRARY_PREFIX) || new URLSearchParams(query).get('view') === 'desk') return null
  const courseId = libraryId.slice(COURSE_LIBRARY_PREFIX.length)
  if (!courseId) return null
  return withQuery(`/courses/${encodeURIComponent(courseId)}`, query)
}

export function studyLibraryHref(id: string, workspace = activeWorkspaceId(), conversation?: string) {
  const query = conversation ? `?conversation=${encodeURIComponent(conversation)}` : ''
  const path = id.startsWith(COURSE_LIBRARY_PREFIX) && id.length > COURSE_LIBRARY_PREFIX.length
    ? `/courses/${encodeURIComponent(id.slice(COURSE_LIBRARY_PREFIX.length))}`
    : `${STUDY_DESK}/${encodeURIComponent(id)}`
  return scopedUrl(`${path}${query}`, workspace)
}

/** Explicit workbench links preserve the original course-detail URLs and bookmarks. */
export function courseWorkbenchHref(courseId: string, workspace = activeWorkspaceId(), sessionId?: string, answer?: number) {
  const query = new URLSearchParams({ view: 'desk' })
  if (sessionId) query.set('conversation', sessionId)
  if (sessionId && answer && Number.isSafeInteger(answer) && answer > 0) query.set('answer', String(answer))
  return scopedUrl(`${STUDY_DESK}/${encodeURIComponent(COURSE_LIBRARY_PREFIX + courseId)}?${query}`, workspace)
}
