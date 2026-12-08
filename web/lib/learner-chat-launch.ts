import type { TaskBoard, TaskCard } from './task-board-api'

export type LearnerTaskLaunch =
  | { status: 'none' | 'loading' | 'unavailable'; task: null }
  | { status: 'ready'; task: TaskCard }

/** An account-wide board must never bind another content workspace's task. */
export function resolveLearnerTaskLaunch(
  board: TaskBoard | null,
  taskId: string | null,
  workspaceId: string,
  failed = false,
): LearnerTaskLaunch {
  if (!taskId) return { status: 'none', task: null }
  if (!board) return { status: failed ? 'unavailable' : 'loading', task: null }
  const task = board.cards.find(card => card.id === taskId && !card.archived && (card.workspace_id ?? '') === workspaceId)
  return task ? { status: 'ready', task } : { status: 'unavailable', task: null }
}
