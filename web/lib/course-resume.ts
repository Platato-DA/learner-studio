import { recoveryPrincipalEpoch } from './recovery-principal'
import type { SessionDetail } from './session-api'
import { courseWorkbenchHref } from './study-desk-routes'
import { courseScope, flushConversationDraft, scopedCourseId } from './studio-conversation'
import { courseReturnHref, matchesWorkspace, positiveParam, workbenchReturnHref } from './workbench-routes'
import { activeWorkspaceId } from './workspace-scope'

export type DeskBinding = { library: string; workspace: string; binding: 'course' | 'study_library' }
type Member = { session_id: string; binding: DeskBinding['binding']; content_workspace_id?: string }
type History = { library_id: string; conversations: Member[] }

/** null means ordinary navigation. An empty result is an explicit, invalid request. */
export function requestedConversation(query: URLSearchParams): string | null {
  const ids = query.getAll('conversation')
  if (!ids.length) return null
  return ids.length === 1 && /^[A-Za-z0-9_-]+$/.test(ids[0]) && matchesWorkspace(query, activeWorkspaceId()) ? ids[0] : ''
}

// Reject at the deadline even if a transport ignores AbortSignal.
function cancellable<T>(promise: Promise<T>, signal: AbortSignal) {
  return new Promise<T>((resolve, reject) => {
    const abort = () => reject(signal.reason)
    if (signal.aborted) abort()
    else signal.addEventListener('abort', abort, { once: true })
    promise.then(resolve, reject).finally(() => signal.removeEventListener('abort', abort))
  })
}

export async function boundedRead<T>(read: (signal: AbortSignal) => Promise<T>, signal?: AbortSignal) {
  const controller = new AbortController()
  const abort = () => controller.abort()
  signal?.throwIfAborted()
  signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(() => controller.abort(new DOMException('Read timed out', 'TimeoutError')), 15000)
  try {
    return await cancellable(read(controller.signal), controller.signal)
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', abort)
  }
}

// Share in-flight reads only. Dropping a consumer never cancels a sibling.
const histories = new Map<string, Promise<History>>()
export function readDeskHistory<T extends History>(library: string, workspace: string,
    signal: AbortSignal, read: (signal: AbortSignal) => Promise<T>) {
  signal.throwIfAborted()
  const key = JSON.stringify([recoveryPrincipalEpoch(), workspace, library])
  let pending = histories.get(key)
  if (!pending) {
    pending = boundedRead(read).finally(() => histories.delete(key))
    histories.set(key, pending)
  }
  return cancellable(pending as Promise<T>, signal)
}

export function deskMember<T extends Member>(history: { library_id: string; conversations: T[] },
    library: string, workspace: string, session: string) {
  if (history.library_id !== library) throw new Error('Library unavailable')
  const matches = history.conversations.filter(row => row.session_id === session)
  const row = matches[0]
  if (!session || matches.length !== 1 ||
      (row.content_workspace_id !== undefined && row.content_workspace_id !== workspace) ||
      !(row.binding === 'study_library' || (row.binding === 'course' && scopedCourseId(library)))) return
  return row
}

export function verifyCourseSession(detail: SessionDetail, session: string, expected: DeskBinding) {
  const { binding, workspace, library } = expected
  const prefs = detail.preferences
  const bound = binding === 'course'
    ? !!prefs?.course_id && courseScope(prefs.course_id) === library && !prefs.study_library_id
    : prefs?.study_library_id === library && !prefs.course_id
  if (!bound || detail.session_id !== session || prefs?.archived || prefs?.workspace_mode ||
      (prefs?.workspace_id !== undefined && (prefs.workspace_id ?? '') !== workspace) ||
      (prefs?.session_kind !== undefined && prefs.session_kind !== 'chat') ||
      ('content_workspace_id' in detail && detail.content_workspace_id !== workspace)) {
    throw new Error('Conversation binding is unavailable')
  }
}

export class DraftFlushError extends Error {}

export async function prepareConversationSwitch() {
  try {
    await flushConversationDraft()
  } catch (cause) {
    throw new DraftFlushError('Could not save the draft', { cause })
  }
}

// The course page owns only the handoff. The desk owns authorization and rendering.
export async function resolveCourseConversation(courseId: string, workspace: string, query: URLSearchParams, signal: AbortSignal) {
  const sessionId = requestedConversation(query)
  const epoch = recoveryPrincipalEpoch()
  const route = window.location.href
  if (!sessionId || !courseId || workspace !== activeWorkspaceId()) throw new Error('Invalid conversation link')
  signal.throwIfAborted()
  await prepareConversationSwitch()
  signal.throwIfAborted()
  if (recoveryPrincipalEpoch() !== epoch || activeWorkspaceId() !== workspace || route !== window.location.href)
    throw new DOMException('Conversation changed', 'AbortError')
  const returnTo = query.has('material') || query.has('page') || window.location.hash
    ? courseReturnHref(courseId, workspace, query, window.location.hash) : workbenchReturnHref(query, workspace, courseId)
  const href = courseWorkbenchHref(courseId, workspace, sessionId, positiveParam(query, 'answer'))
  return { sessionId, href: href + (returnTo ? '&return=' + encodeURIComponent(returnTo) : '') }
}
