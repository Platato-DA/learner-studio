import { listSessions, sessionWorkspaceId, type SessionSummary } from "@/lib/session-api";
import { scopedUrl } from "@/lib/workspace-scope";

export const STUDY_AGENDA = "study_agenda";
export const AGENDA_SCOPE = "agenda";
export const GENERAL_SCOPE = "general";
export const courseScope = (id: string) => `course:${id}`;
export const scopedCourseId = (scope: string) => scope.startsWith("course:") ? scope.slice(7) : "";
export type AgendaView = "today" | "week" | "progress";

/** Before a route's session arrives, its URL is the only known scope. */
export function composerScope(input: {
  requested: string;
  task: boolean;
  course: string;
  agenda: boolean;
  selected: string | null;
  route: string | null;
}): string {
  if (input.selected && input.selected === input.route) return studioStateScope(input.course, input.agenda);
  return input.task && input.course ? courseScope(input.course) : input.requested;
}

/** A stale bookmark may name a different course from the selected durable conversation. */
export function canonicalSessionScope(href: string, session: string, scope: string): string | null {
  const url = new URL(href)
  const id = encodeURIComponent(session)
  const belongs = url.pathname.replace(/\/$/, '') === `/chat/${id}` ||
    (url.pathname === '/studio' && url.searchParams.get('conversation') === session)
  if (!belongs) return null
  const requested = url.searchParams.get('scope')
  const course = url.searchParams.get('course')
  const conflictingCourse = course !== null && course !== scopedCourseId(scope)
  if (requested === scope && !conflictingCourse) return null
  url.searchParams.set('scope', scope)
  if (conflictingCourse || (requested !== null && requested !== scope)) {
    url.searchParams.delete('course')
    url.searchParams.delete('card')
  }
  return url.pathname + url.search + url.hash
}

export function studioDraftSlot(scope: string, card?: string | null): string {
  return `/studio-conversation/${encodeURIComponent(scope)}${card ? `/${encodeURIComponent(card)}` : ""}`;
}

export function studySessionScope(session: SessionSummary): string {
  const course = session.preferences?.course_id;
  if (course) return courseScope(course);
  return session.preferences?.capability === STUDY_AGENDA ? AGENDA_SCOPE : GENERAL_SCOPE;
}

export function studySessions(sessions: SessionSummary[], workspace: string): SessionSummary[] {
  return sessions.filter(session =>
    sessionWorkspaceId(session) === workspace &&
    !session.preferences?.archived &&
    !session.preferences?.workspace_mode &&
    (!session.preferences?.session_kind || session.preferences.session_kind === "chat") &&
    (session.message_count || session.active_turn_id),
  ).sort((left, right) => right.updated_at - left.updated_at);
}

export async function recentStudySessions(workspace: string, force = false) {
  return studySessions(await listSessions(60, 0, { workspaceId: workspace, force }), workspace);
}


export interface StudioDraftConfiguration {
  workspaceId: string | null;
  courseId?: string;
  capability?: string;
  enabledTools?: string[];
  knowledgeBases?: string[];
}

/** Empty-draft configuration for one study scope. */
export function studioScopeDraftConfiguration(scope: string, workspaceId: string | null): StudioDraftConfiguration {
  const courseId = scopedCourseId(scope);
  return {
    workspaceId,
    ...(courseId ? { courseId } : {}),
    ...(scope === AGENDA_SCOPE
      ? { capability: STUDY_AGENDA, enabledTools: [], knowledgeBases: [] }
      : {}),
  };
}

/** The scope a loaded conversation itself declares, independent of the URL. */
export function studioStateScope(courseId: string, agendaChat: boolean): string {
  return courseId ? courseScope(courseId) : agendaChat ? AGENDA_SCOPE : GENERAL_SCOPE;
}

/**
 * Decide which conversation a studio scope switch opens and what URL names it.
 *
 * ``sessionId`` is deliberately ``null`` for a fresh scope draft. Carrying the
 * previous session across the navigation would keep its old course binding on
 * screen while the new scope is being prepared.
 */
export function planStudioScopeSwitch({
  workspace, scope, sessions, embedded = false, taskId, card, returnTo,
}: {
  workspace: string;
  scope: string;
  sessions: SessionSummary[];
  embedded?: boolean;
  taskId?: string;
  card?: string | null;
  returnTo?: string;
}): {
  sessionId: string | null;
  href: string;
  draftConfiguration: StudioDraftConfiguration | null;
} {
  const session = sessions.find((row) => studySessionScope(row) === scope);
  const sessionId = session?.session_id ?? null;
  return {
    sessionId,
    href: studioConversationHref({
      workspace, scope, embedded, sessionId, taskId, card, returnTo,
    }),
    draftConfiguration: sessionId ? null : studioScopeDraftConfiguration(scope, workspace),
  };
}

/**
 * Guard the session-id URL write that happens after a first turn is admitted.
 *
 * While React is between a scope URL and the draft for it, the previous
 * session is still in memory. Its id must never be written back onto the new
 * scope URL: doing so reloads the old conversation and cancels the switch.
 * A draft that really belongs to this route remains allowed to write its new
 * id even if the learner changed the course pill after opening a deep link.
 */
export function shouldWriteStudioSessionUrl({
  studioChat,
  stateSessionId,
  routeSessionId,
  entrySessionId,
  stateScope,
  requestedScope,
  currentRouteDraft,
}: {
  studioChat: boolean;
  stateSessionId: string | null;
  routeSessionId: string | null;
  entrySessionId: string | null;
  stateScope: string;
  requestedScope: string;
  currentRouteDraft: boolean;
}): boolean {
  if (!stateSessionId || routeSessionId || stateSessionId === entrySessionId) return false;
  // Embedded course history on the desk is owned by its conversation query.
  if (typeof window !== "undefined" && window.location.pathname.startsWith("/study-desk/")) return false;
  if (!studioChat) return true;
  return currentRouteDraft || stateScope === requestedScope;
}

export function studioReturnPath(value: string | null, allowConversation = false): string | undefined {
  if (!value) return undefined;
  const studySpace = /^\/(?:courses|tasks)\/[^/?#\\]+(?:[?#].*)?$/.test(value);
  const conversation = allowConversation && /^\/(?:chat\/[^/?#\\]+|studio)(?:[?#].*)?$/.test(value);
  if (!studySpace && !conversation) return undefined;
  const origin = "http://localhost";
  const path = new URL(value, origin);
  if (path.origin !== origin) return undefined;
  if (studySpace && !/^\/(?:courses|tasks)\/[^/]+$/.test(path.pathname)) return undefined;
  if (conversation && !/^\/chat\/[^/]+$/.test(path.pathname) &&
      !(path.pathname === "/studio" && path.searchParams.get("conversation")?.trim())) return undefined;
  path.searchParams.delete("dt_workspace");
  path.searchParams.delete("workspace");
  return path.pathname + path.search + path.hash;
}

export function studioConversationHref({
  workspace, scope, sessionId, embedded = false, taskId, card, returnTo, answer,
}: {
  workspace: string;
  scope?: string;
  sessionId?: string | null;
  embedded?: boolean;
  taskId?: string;
  card?: string | null;
  returnTo?: string;
  answer?: number;
}): string {
  const query = new URLSearchParams();
  if (scope) {
    query.set("scope", scope);
    const course = scopedCourseId(scope);
    if (course && !sessionId) query.set("course", course);
  }
  if (taskId) query.set("task", taskId);
  if (card) query.set("card", card);
  if (returnTo) query.set("return", returnTo);
  if (sessionId && answer && Number.isSafeInteger(answer) && answer > 0) query.set("answer", String(answer));
  if (embedded && sessionId) query.set("conversation", sessionId);
  if (!embedded) query.set("from", "studio");
  const path = embedded ? "/studio" : sessionId ? `/chat/${encodeURIComponent(sessionId)}` : "/chat";
  return scopedUrl(`${path}?${query}`, workspace);
}

export async function flushConversationDraft() {
  const pending: Promise<void>[] = [];
  window.dispatchEvent(new CustomEvent("deeptutor:before-workspace-switch", { detail: pending }));
  await Promise.all(pending);
}
