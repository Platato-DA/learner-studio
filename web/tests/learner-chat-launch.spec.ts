import { describe, expect, it } from 'vitest'
import { resolveLearnerTaskLaunch } from '@/lib/learner-chat-launch'
import { DEFAULT_TASK_COLORS, type TaskBoard, type TaskCard } from '@/lib/task-board-api'

const card: TaskCard = { id: 'task-a', title: 'Limits', note: '', status: 'todo', archived: false, workspace_id: 'math', created_at: '2026-11-03T12:00:00Z', updated_at: '2026-11-03T12:00:00Z' }
const board: TaskBoard = { cards: [card], canvas_positions: {}, colors: DEFAULT_TASK_COLORS, session_links: [], revision: 1 }

describe('learning task chat admission', () => {
  it('waits for the actual board and surfaces a failed fetch', () => {
    expect(resolveLearnerTaskLaunch(null, 'task-a', 'math').status).toBe('loading')
    expect(resolveLearnerTaskLaunch(null, 'task-a', 'math', true).status).toBe('unavailable')
  })
  it('binds only the real task in its own content workspace', () => {
    expect(resolveLearnerTaskLaunch(board, 'task-a', 'math')).toEqual({ status: 'ready', task: card })
    expect(resolveLearnerTaskLaunch(board, 'task-a', '').status).toBe('unavailable')
    expect(resolveLearnerTaskLaunch(board, 'other', 'math').status).toBe('unavailable')
    expect(resolveLearnerTaskLaunch({ ...board, cards: [{ ...card, archived: true }] }, 'task-a', 'math').status).toBe('unavailable')
  })
  it('keeps ordinary chat independent of task loading', () => {
    expect(resolveLearnerTaskLaunch(null, null, '', true).status).toBe('none')
  })
})
