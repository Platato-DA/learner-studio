// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { apiFetch } from '@/shared/api/client'
import { scopedUrl } from '@/lib/workspace-scope'
import { recoveryPrincipal, recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import type { SourceCheckItem, SourceRef } from '@/lib/manual-study-api'

export type TaskStatus = 'todo' | 'doing' | 'done'
export type LearnerTaskKind = 'understand' | 'exam' | 'coursework' | 'idea'
export interface CanvasPos { x: number; y: number; r: number }
export type LearnerTaskLanguage = 'auto' | 'zh' | 'en'
export type LearnerEvidenceState = 'unverified' | 'assisted' | 'independent' | 'needs_review'
export type TaskColors = Record<TaskStatus, string>
export const DEFAULT_TASK_COLORS: TaskColors = {
  todo: '#2563eb',
  doing: '#a16207',
  done: '#15803d',
}

export interface TaskCard {
  id: string
  title: string
  note: string
  status: TaskStatus
  archived: boolean
  /** A skipped card stays on the board but no longer counts as open work. */
  skipped?: boolean
  created_at: string
  updated_at: string
  workspace_id: string | null
  /** Optional for compatibility with task cards saved before the student workspace. */
  kind?: LearnerTaskKind
  course_id?: string
  due_at?: string | null
  next_action?: string
  artifact?: string
  explanation_language?: LearnerTaskLanguage
  output_language?: LearnerTaskLanguage
  evidence_state?: LearnerEvidenceState
  sources?: SourceRef[]
  pos?: CanvasPos | null
}

export interface LearnerTaskSuggestion {
  id: string
  task_id: string
  kind: LearnerTaskKind
  session_id: string
  sources: SourceRef[]
  expected_updated_at: string
  next_action: string | null
  artifact_append: string | null
  created_at: string
  applied_updated_at: string | null
}

export interface LearnerTaskArtifactVersion {
  version: number
  artifact: string
  created_at: string
  origin: 'learner' | 'agent_confirmed' | 'legacy' | 'agent_baseline'
}

/** The two versions an accepted draft suggestion became: proposal and copy. */
export interface StagedDraft {
  baseline_version: number
  working_version: number
  origin: 'agent_baseline'
}
export interface SessionTaskLinks {
  workspace_id: string
  session_id: string
  task_ids: string[]
  status_link_enabled: boolean
}
export interface TaskBoard {
  cards: TaskCard[]
  /** Optional for compatibility with boards served before the canvas. */
  canvas_positions?: Record<string, CanvasPos>
  colors: TaskColors
  session_links: SessionTaskLinks[]
  revision: number
  /** Mutation receipt; absent on older servers and non-create responses. */
  created_card_id?: string
}

export type TaskCardChanges = Partial<Pick<TaskCard,
  'title' | 'note' | 'status' | 'archived' | 'skipped' | 'workspace_id' | 'kind' | 'course_id' |
  'due_at' | 'next_action' | 'artifact' | 'explanation_language' | 'output_language' | 'evidence_state' | 'pos'
>>

const endpoint = '/api/task-board'
const listeners = new Set<(board: TaskBoard) => void>()
export function subscribeTaskBoardChanges(listener: (board: TaskBoard) => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
export function normalizeTaskBoard(board: TaskBoard): TaskBoard {
  return {
    ...board,
    canvas_positions: board.canvas_positions ?? {},
    colors: board.colors ?? DEFAULT_TASK_COLORS,
    session_links: board.session_links ?? [],
    revision: board.revision ?? 0,
  }
}
export function publishTaskBoard(board: TaskBoard) {
  listeners.forEach(listener => listener(normalizeTaskBoard(board)))
}
export function taskBoardUrl(path = '') {
  return scopedUrl(`${endpoint}${path}`, '')
}

async function requestJson<T>(path: string, init?: RequestInit, accept?: (data: T) => T): Promise<T> {
  const principal = recoveryPrincipal()
  const principalEpoch = recoveryPrincipalEpoch()
  const response = await apiFetch(taskBoardUrl(path), init)
  if (!response.ok) {
    if (response.status === 422) {
      const body = await response.json().catch(() => null)
      const field = Array.isArray(body?.detail) && body.detail.some((issue: { loc?: unknown[] }) => Array.isArray(issue?.loc) && issue.loc.at(-1) === 'due_at') ? 'due_at' : undefined
      throw new TaskBoardError(422, field)
    }
    throw new TaskBoardError(response.status)
  }
  const data: T = await response.json()
  if (principal !== recoveryPrincipal() || principalEpoch !== recoveryPrincipalEpoch()) throw new TaskBoardError(401)
  return accept ? accept(data) : data
}

function request(path: string, init?: RequestInit): Promise<TaskBoard> {
  return requestJson<TaskBoard>(path, init, data => {
    const board = normalizeTaskBoard(data)
    if (init?.method) publishTaskBoard(board)
    return board
  })
}
export class TaskBoardError extends Error {
  constructor(readonly status: number, readonly field?: 'due_at') { super(`Task board request failed (${status})`) }
}
export function getTaskBoard(signal?: AbortSignal): Promise<TaskBoard> {
  return request('', { signal, cache: 'no-store' })
}
export function createTaskCard(title: string, fields: Omit<TaskCardChanges, 'title'> = {}): Promise<TaskBoard> {
  return request('/cards', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...fields, title }),
  })
}
export function setCanvasPosition(ref: string, pos: CanvasPos | null, workspaceId = '', expectedPos?: CanvasPos | null): Promise<TaskBoard> {
  return request(`/canvas-positions/${encodeURIComponent(ref)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pos, workspace_id: workspaceId, expected_pos: expectedPos }),
  })
}
export function updateTaskCard(
  id: string,
  changes: TaskCardChanges & { expected_updated_at?: string },
  signal?: AbortSignal
): Promise<TaskBoard> {
  return request(`/cards/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  })
}

function cardPath(id: string) {
  return `/cards/${encodeURIComponent(id)}`
}

export function resolveTaskCard(id: string, workspaceId: string | null, signal?: AbortSignal): Promise<TaskCard> {
  const query = workspaceId === null ? '' : `?${new URLSearchParams({ workspace_id: workspaceId })}`
  return requestJson(`${cardPath(id)}/resolve${query}`, { cache: 'no-store', signal })
}

export function getTaskSources(id: string, signal?: AbortSignal) {
  return requestJson<{ items: SourceCheckItem[] }>(`${cardPath(id)}/sources`, { cache: 'no-store', signal })
}

export function updateTaskSources(id: string, sources: SourceRef[], expectedUpdatedAt: string) {
  return request(`${cardPath(id)}/sources`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sources, expected_updated_at: expectedUpdatedAt }),
  })
}

export function getTaskSuggestions(id: string, signal?: AbortSignal) {
  return requestJson<{ items: LearnerTaskSuggestion[] }>(`${cardPath(id)}/suggestions`, { cache: 'no-store', signal })
}

export function confirmTaskSuggestion(id: string, suggestionId: string) {
  return requestJson<{
    suggestion: LearnerTaskSuggestion
    board: TaskBoard
    replayed: boolean
    staged_draft?: StagedDraft | null
  }>(
    `${cardPath(id)}/suggestions/${encodeURIComponent(suggestionId)}/confirm`,
    { method: 'POST' },
    result => {
      if (result.suggestion?.id !== suggestionId || result.suggestion.task_id !== id ||
          !result.suggestion.applied_updated_at || !result.board?.cards?.some(card => card.id === id)) {
        throw new TaskBoardError(502)
      }
      publishTaskBoard(result.board)
      return result
    },
  )
}

export function getTaskArtifactVersions(id: string, signal?: AbortSignal) {
  return requestJson<{ items: LearnerTaskArtifactVersion[] }>(`${cardPath(id)}/artifact-versions`, { cache: 'no-store', signal })
}
export function updateTaskColors(colors: TaskColors): Promise<TaskBoard> {
  return request('/colors', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(colors),
  })
}
export function linkSessionTasks(
  sessionId: string,
  workspaceId: string,
  taskIds: string[]
): Promise<TaskBoard> {
  return request(`/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workspace_id: workspaceId, task_ids: taskIds }),
  })
}
export function setTaskStatusLink(
  sessionId: string,
  workspaceId: string,
  enabled: boolean
): Promise<TaskBoard> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/status`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workspace_id: workspaceId, enabled }),
  })
}
export function sessionTaskLinks(
  board: TaskBoard | null,
  sessionId: string | null,
  workspaceId: string
): SessionTaskLinks | undefined {
  return board?.session_links.find(
    row => row.session_id === sessionId && row.workspace_id === workspaceId
  )
}
export function sessionTaskColor(
  board: TaskBoard | null,
  sessionId: string,
  workspaceId: string
): string | undefined {
  const links = sessionTaskLinks(board, sessionId, workspaceId)
  if (!links || !links.status_link_enabled) return undefined
  const card = board?.cards.find(card => card.id === links.task_ids.at(-1))
  return card ? board?.colors[card.status] : undefined
}
