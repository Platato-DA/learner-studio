import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createdLearnerTask, deadlineToIso, learnerTaskChatHref, localDeadlineValue, normalizeLearnerTask, orderedLearnerTasks } from '@/lib/learner-studio'
import { clearTaskDraft, readTaskDraft, writeTaskDraft, type LearnerTaskDraftRecord } from '@/features/learner-studio/drafts'
import type { TaskBoard, TaskCard } from '@/lib/task-board-api'


const card: TaskCard = { id: 'task-1', title: 'Understand inference', note: 'Use the lecture notes', status: 'doing', archived: false, workspace_id: 'study', created_at: '2026-11-03T10:00:00Z', updated_at: '2026-11-03T10:00:00Z' }
const board = (cards: TaskCard[]): TaskBoard => ({ cards, canvas_positions: {}, colors: { todo: '', doing: '', done: '' }, session_links: [], revision: 1 })

beforeEach(() => { vi.clearAllMocks(); sessionStorage.clear() })

describe('learner task continuity', () => {
  it('keeps old cards readable without inventing independent learning evidence', () => {
    const value = normalizeLearnerTask(card)
    expect(value.note).toBe(card.note)
    expect(value).toMatchObject({ kind: 'understand', course_id: '', due_at: null, artifact: '', evidence_state: 'unverified' })
    expect(card).not.toHaveProperty('kind')
  })

  it('launches a new task in plain chat with course and authoritative workspace', () => {
    const href = learnerTaskChatHref({ ...card, course_id: 'course /1' })
    const url = new URL(href, location.origin)
    expect(url.pathname).toBe('/chat')
    expect(Object.fromEntries(url.searchParams)).toEqual({ task: 'task-1', capability: 'chat', course: 'course /1', dt_workspace: 'study' })
  })

  it('resumes only a matching workspace link without rewriting its composer', () => {
    const links = [
      { session_id: 'actual /chat', workspace_id: 'study', task_ids: ['task-1'], status_link_enabled: true },
      { session_id: 'wrong-scope', workspace_id: 'elsewhere', task_ids: ['task-1'], status_link_enabled: true },
    ]
    expect(learnerTaskChatHref(card, links)).toBe('/chat/actual%20%2Fchat?dt_workspace=study')
    expect(Object.keys(sessionStorage).some(key => key.startsWith('learner-studio.task-prompt.'))).toBe(false)
    expect(learnerTaskChatHref(card, links.slice(1))).toContain('/chat?task=task-1&capability=chat')
  })

  it('carries only task identifiers, including when a task contains long private drafts', () => {
    const task = { ...card, artifact: 'confidential note'.repeat(6000), title: 'Private exam topic' }
    const href = learnerTaskChatHref(task)
    expect(href).toContain('task=task-1')
    expect(href).not.toContain('confidential')
    expect(href).not.toContain('Private')
    expect(Object.keys(sessionStorage).some(key => key.startsWith('learner-studio.task-prompt.'))).toBe(false)
  })

  it('uses a creation receipt and refuses an ambiguous old-server response', () => {
    const first = { ...card, id: 'new-1' }, second = { ...card, id: 'new-2' }
    expect(createdLearnerTask(board([card]), { ...board([card, first, second]), created_card_id: 'new-2' })?.id).toBe('new-2')
    expect(createdLearnerTask(board([card]), board([card, first]))?.id).toBe('new-1')
    expect(createdLearnerTask(board([card]), board([card, first, second]))).toBeUndefined()
    expect(createdLearnerTask(board([card]), { ...board([card, first]), created_card_id: 'missing' })).toBeUndefined()
  })

  it('round-trips the local deadline and keeps unset deadlines empty', () => {
    const iso = '2026-11-03T12:30:00.000Z'
    expect(deadlineToIso(localDeadlineValue(iso))).toBe(iso)
    expect(deadlineToIso('')).toBeNull()
    expect(localDeadlineValue(null)).toBe('')
    expect(() => deadlineToIso('not a date')).toThrow()
  })

  it('prioritizes in-progress tasks and never mixes archived tasks into active work', () => {
    const tasks = orderedLearnerTasks([{ ...card, id: 'done', status: 'done' }, { ...card, id: 'todo', status: 'todo' }, { ...card, id: 'archive', archived: true }, card])
    expect(tasks.map(task => task.id)).toEqual(['task-1', 'todo', 'done'])
  })

  it('keeps canvas idea cards out of coursework lists', () => {
    const tasks = orderedLearnerTasks([{ ...card, id: 'spark', kind: 'idea' }, card])
    expect(tasks.map(task => task.id)).toEqual(['task-1'])
  })
})

describe('private task recovery', () => {
  const values = { title: 'Draft', note: '', kind: 'coursework' as const, course_id: '', status: 'doing' as const, deadline: '', next_action: '', artifact: 'Private argument', explanation_language: 'auto' as const, output_language: 'en' as const, evidence_state: 'unverified' as const }
  const record: LearnerTaskDraftRecord = { version: 1, account: 'user:a', task_id: 'task-1', workspace_id: 'study', base_updated_at: card.updated_at, values }

  it('restores only the verified owner, exact task and workspace', () => {
    expect(writeTaskDraft(record)).toBe(true)
    expect(readTaskDraft('user:a', 'task-1', 'study')?.values.artifact).toBe('Private argument')
    expect(readTaskDraft('user:b', 'task-1', 'study')).toBeNull()
    expect(readTaskDraft(null, 'task-1', 'study')).toBeNull()
    expect(readTaskDraft('user:a', 'task-1', 'elsewhere')).toBeNull()
    clearTaskDraft('user:b', 'task-1', 'study')
    expect(readTaskDraft('user:a', 'task-1', 'study')).not.toBeNull()
    clearTaskDraft('user:a', 'task-1', 'study')
    expect(readTaskDraft('user:a', 'task-1', 'study')).toBeNull()
  })

  it('does not restore corrupted or oversized recovery records', () => {
    expect(writeTaskDraft({ ...record, values: { ...values, artifact: 'x'.repeat(80001) } })).toBe(false)
    sessionStorage.setItem('learner-studio.task-draft.v1:user%3Aa:study:task-1', '{broken')
    expect(readTaskDraft('user:a', 'task-1', 'study')).toBeNull()
  })
})
