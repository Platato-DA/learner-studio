import { apiFetch, apiUrl } from '@/lib/api'
import { scopedUrl } from '@/lib/workspace-scope'

export const MAX_DOUBT_LENGTH = 1200

export interface DoubtMatch {
  point_id: string
  material_id: string
  title: string
  filename: string
  page: number
  page_kind: 'page' | 'slide' | 'block'
  version: string
  matched_by: 'title' | 'keyword'
}

export interface LearnerDoubt {
  id: string
  course_id: string
  text: string
  resolved: boolean
  revision: number
  created_at: number
  updated_at: number
  matches: DoubtMatch[]
  related_questions: { id: string; text: string }[]
}

export class LearnerDoubtError extends Error {
  constructor(readonly status: number) {
    super(`Question wall: HTTP ${status}`)
  }
}

const root = '/api/learner/doubts'

function doubtPath(doubtId: string, courseId: string): string {
  const query = new URLSearchParams({ course_id: courseId })
  return `${root}/${encodeURIComponent(doubtId)}?${query}`
}

async function request<T>(path: string, workspace: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(apiUrl(scopedUrl(path, workspace)), {
    cache: 'no-store',
    ...init,
  })
  if (!response.ok) throw new LearnerDoubtError(response.status)
  return response.json()
}

export async function listDoubts(workspace: string): Promise<LearnerDoubt[]> {
  const { items } = await request<{ items: LearnerDoubt[] }>(root, workspace)
  return items
}

export function getDoubt(doubtId: string, courseId: string, workspace: string): Promise<LearnerDoubt> {
  return request(doubtPath(doubtId, courseId), workspace)
}

export function createDoubt(
  courseId: string,
  text: string,
  workspace: string
): Promise<LearnerDoubt> {
  return request(root, workspace, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ course_id: courseId, text }),
  })
}

export function setDoubtResolved(
  doubt: LearnerDoubt,
  resolved: boolean,
  workspace: string
): Promise<LearnerDoubt> {
  return request(doubtPath(doubt.id, doubt.course_id), workspace, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ resolved, expected_revision: doubt.revision }),
  })
}
