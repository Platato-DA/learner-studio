import type { Language } from '@/lib/datetime'
import { formatDate } from '@/lib/datetime'
import { studyLibraryApi, studyRequest, type LibraryCitation, type LibrarySource } from './api'

export type OutputSection = 'quizzes' | 'mindmaps'
export type OutputDate = string | number
export type Verdict = 'correct' | 'incorrect' | 'needs_review'

export type OutputRow = { id: string; created_at?: OutputDate; status: string }
export type OutputReference = { citation?: LibraryCitation; citation_status?: string }
export type MapNode = OutputReference & { title: string; question?: string; children?: MapNode[] }
export type QuizItem = OutputReference & {
  item_id: string
  kind: 'choice' | 'truefalse' | 'short' | 'numeric' | 'free'
  prompt: string
  options?: string[]
  answer: string
  explanation: string
}
export type QuizAttempt = {
  id: string
  submitted_at?: OutputDate
  client_attempt_id?: string
  redo_of?: string
  states?: Record<Verdict, number>
  summary?: Record<Verdict, number>
  redo_items: string[]
  answers: { item_id: string; response: string; verdict: Verdict; review?: { verdict: Verdict } }[]
}
type ScopeIssue = { key?: string; label?: string; reason: string }
export type OutputReceipt = {
  id?: string
  created_at?: OutputDate
  status: string
  scope?: { excluded?: ScopeIssue[] }
  skipped?: ScopeIssue[]
  reason_code?: string
  dropped?: number
}

export type Quiz = OutputRow & { items: QuizItem[] }
export type MindMap = OutputRow & { tree: MapNode }
export type OpenOutput = { kind: 'quiz'; quiz: Quiz; attempts: QuizAttempt[] } | { kind: 'mindmap'; map: MindMap }

export function studySelection(source: LibrarySource) {
  return {
    key: source.key,
    ...(source.ref.version ? { version: source.ref.version } : {}),
    ...(source.ref.course_id ? { course_id: source.ref.course_id } : {}),
  }
}

export function outputDate(value: OutputDate | undefined, language: Language, fallback: string) {
  const timestamp = typeof value === 'number' ? value * 1000 : typeof value === 'string' ? Date.parse(value) : NaN
  const date = new Date(timestamp)
  return Number.isFinite(date.getTime())
    ? formatDate(date, language, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
    : fallback
}

export function quizPath(library: string, quiz: string) {
  return `${studyLibraryApi(library)}/quizzes/${encodeURIComponent(quiz)}`
}

export async function readOutput(library: string, workspace: string, section: OutputSection, id: string): Promise<OpenOutput> {
  if (section === 'mindmaps') {
    const map = await studyRequest<MindMap>(`${studyLibraryApi(library)}/mindmaps/${encodeURIComponent(id)}`, workspace)
    return { kind: 'mindmap', map }
  }
  const path = quizPath(library, id)
  const [quiz, { attempts }] = await Promise.all([
    studyRequest<Quiz>(path, workspace),
    studyRequest<{ attempts: QuizAttempt[] }>(`${path}/attempts`, workspace),
  ])
  return { kind: 'quiz', quiz, attempts }
}
